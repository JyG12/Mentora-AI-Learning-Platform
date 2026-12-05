"""Connecting the student's Google account.

Four routes. Three are ordinary Bearer-authenticated JSON, like the rest of
the API. The fourth -- the OAuth callback -- is not: Google sends the browser
there as a top-level GET with no Authorization header, so `state` is the only
thing tying the grant back to a user. It is signed, short-lived and single-use,
and it carries the (allowlisted) URL to bounce the student back to.

  POST   /api/integrations/google/connect   -> {"url": "https://accounts.google.com/..."}
  GET    /api/integrations/google/callback  -> 302 back to the app
  GET    /api/integrations/google           -> {"connected": ..., "email": ...}
  DELETE /api/integrations/google           -> revoke at Google, then forget

The connect route builds a URL and nothing else; it never calls Google.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from flask import Blueprint, current_app, g, jsonify, redirect, request

import google_calendar as gcal
import google_sync
from auth import require_auth

bp = Blueprint("integrations", __name__, url_prefix="/api/integrations")


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _redirect_back(return_to: str, **params):
    """Back to the page the student started from, with a flag for the UI."""
    parsed = urlparse(return_to)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(params)
    return redirect(urlunparse(parsed._replace(query=urlencode(query))), code=302)


@bp.post("/google/connect")
@require_auth
def connect():
    """Build the consent URL for this student.

    The frontend refuses any URL that is not on accounts.google.com, so this
    returns one or an error -- never a redirect of its own.
    """
    body = request.get_json(silent=True) or {}
    try:
        url = gcal.start_authorization(g.user_id, body.get("return_to", ""))
    except ValueError as invalid:
        return _error(str(invalid), 400)
    except gcal.GoogleConfigError as misconfigured:
        current_app.logger.error("Google integration not configured: %s", misconfigured)
        return _error("Google Calendar is not set up on this server yet.", 503)
    except gcal.GoogleUnavailable:
        return _error("Could not start the Google connection. Please try again.", 502)
    except Exception:
        current_app.logger.exception("Google connect failed for %s", g.user_id)
        return _error("Could not start the Google connection. Please try again.", 502)
    return jsonify({"url": url})


@bp.get("/google/callback")
def callback():
    """Where Google sends the browser back. Deliberately unauthenticated.

    Everything trustworthy about this request is inside `state`: which student
    it belongs to, and where they may be sent afterwards. If state does not
    hold up there is no safe destination, so this answers with a plain error
    rather than redirecting somewhere an attacker chose.
    """
    gcal.purge_expired_states()

    try:
        claimed = gcal.claim_state(request.args.get("state", ""))
    except ValueError as invalid:
        return _error(str(invalid), 400)
    except gcal.GoogleConfigError:
        return _error("Google Calendar is not set up on this server yet.", 503)
    except Exception:
        current_app.logger.exception("Google callback could not verify state")
        return _error("Could not complete the Google connection.", 502)

    # Checked when it was stored, and again now: the allowlist may have been
    # tightened since, and this is the moment it actually matters.
    try:
        return_to = gcal.validate_return_to(claimed["return_to"])
    except (ValueError, gcal.GoogleConfigError):
        current_app.logger.error("Stored return_to is no longer allowed")
        return _error("Could not complete the Google connection.", 400)

    # The student pressed Cancel, or Google refused the consent. Google's own
    # error code is passed through: usually access_denied, occasionally
    # something like admin_policy_enforced, so the frontend needs a default
    # case rather than an exhaustive match.
    denied = request.args.get("error")
    if denied:
        return _redirect_back(return_to, calendar="error", reason=denied)

    code = request.args.get("code")
    if not code:
        return _redirect_back(return_to, calendar="error", reason="no_code")

    try:
        tokens = gcal.exchange_code(code, claimed["code_verifier"])
        profile = gcal.fetch_profile(tokens["access_token"], tokens.get("id_token"))
        gcal.save_integration(claimed["user_id"], tokens, profile)
    except gcal.GoogleAuthRevoked:
        # Google refused the authorisation code. Same story for the student as
        # a cancelled consent, so it gets the same reason rather than a second
        # spelling of it.
        return _redirect_back(return_to, calendar="error", reason="access_denied")
    except gcal.GoogleUnavailable as exc:
        current_app.logger.warning("Google exchange failed: %s", exc)
        return _redirect_back(return_to, calendar="error", reason="unavailable")
    except gcal.GoogleConfigError:
        return _redirect_back(return_to, calendar="error", reason="not_configured")
    except Exception:
        current_app.logger.exception("Google callback failed for %s", claimed["user_id"])
        return _redirect_back(return_to, calendar="error", reason="unavailable")

    return _redirect_back(return_to, calendar="connected")


@bp.get("/google")
@require_auth
def status():
    """What the Connect button should say."""
    try:
        integration = gcal.get_integration(g.user_id)
    except Exception:
        current_app.logger.exception("Could not read Google integration for %s", g.user_id)
        return _error("Unable to check your Google connection. Please try again.", 502)

    if not gcal.is_connected(integration):
        return jsonify(
            {
                "connected": False,
                "email": integration.get("google_email") if integration else None,
                "connected_at": None,
                # True once we held a grant and lost it: "Reconnect", not "Connect".
                "reauthorize": bool(integration and integration.get("disconnected_at")),
            }
        )
    return jsonify(
        {
            "connected": True,
            "email": integration.get("google_email"),
            "connected_at": integration.get("connected_at"),
        }
    )


@bp.delete("/google")
@require_auth
def disconnect():
    """Drop the imported Google events, revoke at Google, then forget the row.

    Dropping the row on its own would leave a live grant sitting in the
    student's Google account with nothing in our UI to remove it.
    """
    try:
        integration = gcal.get_integration(g.user_id)
    except Exception:
        current_app.logger.exception("Could not read Google integration for %s", g.user_id)
        return _error("Unable to disconnect Google. Please try again.", 502)

    # Before anything else, and even with no integration row: a retry after a
    # half-finished disconnect has to be able to finish the cleanup.
    try:
        google_sync.forget_mirrors(g.user_id)
    except Exception:
        current_app.logger.exception("Could not remove Google events for %s", g.user_id)
        return _error("Unable to disconnect Google. Please try again.", 502)

    if not integration:
        return jsonify({"connected": False, "revoked": False})

    revoked = False
    try:
        refresh_token = gcal.refresh_token_for(integration)
        if refresh_token:
            revoked = gcal.revoke(refresh_token)
    except gcal.GoogleConfigError:
        current_app.logger.error("Cannot revoke: Google integration is not configured")
    except Exception:
        current_app.logger.exception("Google revoke failed for %s", g.user_id)

    try:
        gcal.delete_integration(g.user_id)
    except Exception:
        current_app.logger.exception("Could not delete Google integration for %s", g.user_id)
        return _error("Unable to disconnect Google. Please try again.", 502)

    # revoked=False means Google would not confirm; the grant may still be
    # listed at myaccount.google.com/permissions.
    return jsonify({"connected": False, "revoked": revoked})
