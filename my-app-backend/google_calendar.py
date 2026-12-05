"""Google Calendar integration, owned by the backend.

The student connects Google once and the backend keeps the refresh token from
then on. The browser is deliberately not in that relationship: it cannot hold a
refresh token, so the student would re-consent about hourly and nothing would
sync while the page is shut.

What lives here:
  * the OAuth dance -- building the consent URL (PKCE S256), signing and
    claiming `state`, exchanging the code, refreshing and revoking tokens;
  * storage of the integration row, with the refresh and access tokens
    encrypted at rest (Fernet, GOOGLE_TOKEN_ENCRYPTION_KEY);
  * a thin Calendar v3 client over `requests` -- list a range, insert, patch,
    delete -- with backoff on Google's rate limits;
  * the mapping between a Google event and a calendar_events row, in both
    directions, including all-day events and timezones.

The HTTP routes are in routes/integrations.py; routes/calendar.py calls the
sync and write-through helpers. Tokens are never logged.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
import requests
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app

import recurrence
from supabase_client import get_supabase_admin

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"

# Read and write events: the student's existing events show up in our calendar,
# and events they create in our app appear in theirs.
#
# openid + email are here only to learn which Google account was connected, so
# the UI can show it. They are non-sensitive and do not make the verification
# review any stricter. They are NOT a way to read the calendar itself.
#
# Note what is deliberately absent: calendar.readonly / calendar. The
# calendars.get endpoint (GET /calendars/primary) is not covered by
# calendar.events and answers 403 "insufficient authentication scopes" -- so
# the account email comes from the id_token and the calendar timezone from the
# events list response, both of which this scope does allow.
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
SCOPE = f"openid email {CALENDAR_SCOPE}"

STATE_TTL = timedelta(minutes=10)
HTTP_TIMEOUT = 20
# A refreshed token is treated as stale a minute early, so a request cannot
# start with 20 seconds of validity left and finish unauthorised.
EXPIRY_SKEW = timedelta(seconds=60)

# Marks the events we wrote, so the next import recognises them as ours
# instead of mirroring them back in as duplicates.
APP_MARKER_KEY = "myAppSource"
APP_MARKER_VALUE = "my-app-backend"
APP_EVENT_ID_KEY = "myAppEventId"

# Event colours. None means the calendar's default. The colour is a setting of
# its own and has nothing to do with the event's type.
#
# "1".."11" (Lavender to Tomato) are Google's own event colorIds and sync both
# ways unchanged.
GOOGLE_COLOR_IDS = tuple(str(n) for n in range(1, 12))
# "12".."24" are the rest of the 24 colours Google Calendar's picker offers
# for a calendar. Google's API refuses them on an event, so the ids are ours
# and each one is sent to Google as the nearest colour an event can have; the
# exact colour is kept only in calendar_events.
APP_COLOR_GOOGLE_FALLBACK = {
    "12": "11",  # Radicchio      -> Tomato
    "13": "4",  # Cherry Blossom -> Flamingo
    "14": "6",  # Pumpkin        -> Tangerine
    "15": "5",  # Mango          -> Banana
    "16": "2",  # Pistachio      -> Sage
    "17": "2",  # Avocado        -> Sage
    "18": "10",  # Eucalyptus     -> Basil
    "19": "7",  # Cobalt         -> Peacock
    "20": "5",  # Citron         -> Banana
    "21": "1",  # Wisteria       -> Lavender
    "22": "3",  # Amethyst       -> Grape
    "23": "8",  # Birch          -> Graphite
    "24": "8",  # Cocoa          -> Graphite
}
# Every colour an event may be saved with.
COLOR_IDS = GOOGLE_COLOR_IDS + tuple(APP_COLOR_GOOGLE_FALLBACK)


def google_color_id(color_id: str | None) -> str | None:
    """The colorId Google is sent for one of ours."""
    return APP_COLOR_GOOGLE_FALLBACK.get(color_id, color_id)

MAX_PAGES = 20  # a range fetch that needs more than this is not a calendar
PAGE_SIZE = 250
RATE_LIMIT_RETRIES = 3


class GoogleNotConnected(Exception):
    """The student has not connected Google, or the grant is gone."""


class GoogleAuthRevoked(Exception):
    """Google refused the refresh token: the student revoked access."""


class GoogleUnavailable(Exception):
    """Google could not be reached, or kept saying no. Never fatal to a read."""


class GoogleConfigError(Exception):
    """The deployment is missing Google credentials."""


class GoogleSyncTokenExpired(Exception):
    """410 GONE: discard the stored sync token and resync the range."""


# -- config (read lazily: app.py loads .env.local after importing this) ----


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise GoogleConfigError(f"{name} must be configured")
    return value


def _client_id() -> str:
    return _env("GOOGLE_CLIENT_ID")


def _client_secret() -> str:
    return _env("GOOGLE_CLIENT_SECRET")


def _redirect_uri() -> str:
    """Must match a redirect URI registered in the Google Cloud Console
    character for character; they are compared exactly, not by prefix."""
    return _env("GOOGLE_REDIRECT_URI")


def is_configured() -> bool:
    return all(
        os.environ.get(name)
        for name in (
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "GOOGLE_REDIRECT_URI",
            "GOOGLE_TOKEN_ENCRYPTION_KEY",
        )
    )


def allowed_return_origins() -> list[str]:
    """Origins a callback may bounce the browser back to."""
    raw = os.environ.get("ALLOWED_RETURN_ORIGINS", "")
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


# -- secrets at rest ------------------------------------------------------


def _fernet() -> Fernet:
    try:
        return Fernet(_env("GOOGLE_TOKEN_ENCRYPTION_KEY").encode())
    except (ValueError, TypeError) as exc:
        # A malformed key is a deploy problem; say so without echoing the key.
        raise GoogleConfigError(
            "GOOGLE_TOKEN_ENCRYPTION_KEY is not a valid Fernet key "
            "(generate one with: python -c \"from cryptography.fernet import "
            'Fernet; print(Fernet.generate_key().decode())")'
        ) from exc


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _decrypt(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        # Key rotated out from under the stored ciphertext: the student has to
        # reconnect. Never log the ciphertext.
        current_app.logger.error("Stored Google token could not be decrypted")
        return None


def _state_signing_key() -> bytes:
    """Derived from the encryption key rather than adding a second secret to
    every deploy. Domain-separated so it is not the encryption key itself."""
    return hashlib.sha256(b"google-oauth-state:" + _env("GOOGLE_TOKEN_ENCRYPTION_KEY").encode()).digest()


# -- the consent URL ------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def validate_return_to(return_to: str) -> str:
    """The URL the callback may send the browser back to.

    Checked when the authorisation starts and again before the redirect: an
    unchecked value here is an open redirect with our domain's name on it.
    """
    if not isinstance(return_to, str) or not return_to.strip():
        raise ValueError("'return_to' is required")
    candidate = return_to.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("'return_to' must be an absolute http(s) URL")

    allowed = allowed_return_origins()
    if not allowed:
        raise GoogleConfigError("ALLOWED_RETURN_ORIGINS must be configured")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin.rstrip("/") not in allowed:
        raise ValueError("'return_to' is not an allowed origin")
    return candidate


def start_authorization(user_id: str, return_to: str) -> str:
    """Build the Google consent URL. Does not call Google.

    Stores the PKCE verifier and the vetted return_to against a single-use
    row, and signs that row's id into `state`. The callback arrives as a
    top-level browser GET with no Authorization header, so this is the only
    thing that will tie the grant back to this user.
    """
    return_to = validate_return_to(return_to)

    code_verifier = _b64url(secrets.token_bytes(64))
    challenge = _b64url(hashlib.sha256(code_verifier.encode()).digest())
    expires_at = datetime.now(timezone.utc) + STATE_TTL

    rows = (
        get_supabase_admin()
        .table("google_oauth_states")
        .insert(
            {
                "user_id": user_id,
                "code_verifier": code_verifier,
                "return_to": return_to,
                "expires_at": expires_at.isoformat(),
            }
        )
        .execute()
        .data
    )
    if not rows:
        raise GoogleUnavailable("Could not start the Google connection")

    state = jwt.encode(
        {
            "jti": rows[0]["state_id"],
            "sub": user_id,
            "exp": int(expires_at.timestamp()),
            "iat": int(time.time()),
        },
        _state_signing_key(),
        algorithm="HS256",
    )

    params = {
        "client_id": _client_id(),
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": SCOPE,
        # offline + consent: without prompt=consent a returning student is sent
        # straight back with no refresh token at all, and the integration is
        # dead an hour later.
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_ENDPOINT}?{urlencode(params)}"


def claim_state(state: str) -> dict:
    """Verify `state` and consume its row. Raises ValueError if it does not
    hold up: tampered, expired, unknown or already used."""
    if not state:
        raise ValueError("Missing state")
    try:
        claims = jwt.decode(state, _state_signing_key(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise ValueError("This link has expired. Please try connecting again.") from None
    except jwt.PyJWTError:
        raise ValueError("Invalid state") from None

    supabase = get_supabase_admin()
    rows = (
        supabase.table("google_oauth_states")
        .select("state_id, user_id, code_verifier, return_to, expires_at, used_at")
        .eq("state_id", claims.get("jti", ""))
        .execute()
        .data
    )
    if not rows:
        raise ValueError("Invalid state")
    row = rows[0]
    if row["user_id"] != claims.get("sub"):
        raise ValueError("Invalid state")
    if row["used_at"]:
        raise ValueError("This link has already been used. Please try connecting again.")
    if parse_instant(row["expires_at"]) <= datetime.now(timezone.utc):
        raise ValueError("This link has expired. Please try connecting again.")

    # Claim it before the code is exchanged: a replay loses the race rather
    # than getting a second exchange.
    claimed = (
        supabase.table("google_oauth_states")
        .update({"used_at": datetime.now(timezone.utc).isoformat()})
        .eq("state_id", row["state_id"])
        .is_("used_at", "null")
        .execute()
        .data
    )
    if not claimed:
        raise ValueError("This link has already been used. Please try connecting again.")
    return row


def purge_expired_states() -> None:
    """Housekeeping, called from the callback. Cheap, and keeps the table from
    growing without a scheduled job -- which this deploy has nowhere to run."""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        get_supabase_admin().table("google_oauth_states").delete().lt("expires_at", cutoff).execute()
    except Exception:
        current_app.logger.warning("Could not purge expired OAuth states", exc_info=True)


# -- tokens ---------------------------------------------------------------


def _token_request(payload: dict) -> dict:
    try:
        resp = requests.post(TOKEN_ENDPOINT, data=payload, timeout=HTTP_TIMEOUT)
    except requests.RequestException as exc:
        raise GoogleUnavailable("Google could not be reached") from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        error = body.get("error", "")
        if error == "invalid_grant":
            raise GoogleAuthRevoked(body.get("error_description") or error)
        current_app.logger.error("Google token endpoint said %s: %s", resp.status_code, error)
        raise GoogleUnavailable("Google refused the request")
    return body


def exchange_code(code: str, code_verifier: str) -> dict:
    return _token_request(
        {
            "code": code,
            "client_id": _client_id(),
            "client_secret": _client_secret(),
            "redirect_uri": _redirect_uri(),
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
    )


def _refresh(refresh_token: str) -> dict:
    return _token_request(
        {
            "refresh_token": refresh_token,
            "client_id": _client_id(),
            "client_secret": _client_secret(),
            "grant_type": "refresh_token",
        }
    )


def revoke(token: str) -> bool:
    """Tell Google the grant is over. Returns False if it would not confirm."""
    try:
        resp = requests.post(REVOKE_ENDPOINT, data={"token": token}, timeout=HTTP_TIMEOUT)
    except requests.RequestException:
        current_app.logger.warning("Google revoke could not be reached", exc_info=True)
        return False
    if resp.status_code >= 400:
        # An already-invalid token is as revoked as it gets; anything else is
        # worth a line in the log, without the token in it.
        current_app.logger.warning("Google revoke returned %s", resp.status_code)
        return False
    return True


# -- the integration row --------------------------------------------------


INTEGRATION_COLUMNS = (
    "user_id, refresh_token_encrypted, access_token_encrypted, access_token_expires_at, "
    "scopes, google_email, calendar_timezone, sync_token, disconnected_at, connected_at, updated_at"
)


def refresh_token_for(integration: dict) -> str | None:
    """The stored refresh token in the clear, for revoking it at Google."""
    return _decrypt(integration.get("refresh_token_encrypted"))


def get_integration(user_id: str) -> dict | None:
    rows = (
        get_supabase_admin()
        .table("google_integrations")
        .select(INTEGRATION_COLUMNS)
        .eq("user_id", user_id)
        .execute()
        .data
    )
    return rows[0] if rows else None


def is_connected(integration: dict | None) -> bool:
    return bool(integration and not integration.get("disconnected_at"))


def save_integration(user_id: str, tokens: dict, profile: dict) -> dict:
    """Store a fresh grant. Upsert: reconnecting replaces what was there."""
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        # access_type=offline + prompt=consent should always yield one; if it
        # did not, storing the access token alone would break in an hour.
        raise GoogleUnavailable(
            "Google did not return a refresh token. Remove this app at "
            "myaccount.google.com/permissions and connect again."
        )
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    row = {
        "user_id": user_id,
        "refresh_token_encrypted": _encrypt(refresh_token),
        "access_token_encrypted": _encrypt(tokens["access_token"]) if tokens.get("access_token") else None,
        "access_token_expires_at": expires_at.isoformat(),
        "scopes": tokens.get("scope") or SCOPE,
        "google_email": profile.get("email"),
        "calendar_timezone": profile.get("timezone"),
        "disconnected_at": None,
        "connected_at": datetime.now(timezone.utc).isoformat(),
    }
    data = (
        get_supabase_admin()
        .table("google_integrations")
        .upsert(row, on_conflict="user_id")
        .execute()
        .data
    )
    return data[0] if data else row


def mark_disconnected(user_id: str) -> None:
    """The student revoked us from their side. Keep the row so the UI can say
    'reconnect' instead of pretending nothing happened."""
    try:
        get_supabase_admin().table("google_integrations").update(
            {
                "disconnected_at": datetime.now(timezone.utc).isoformat(),
                "access_token_encrypted": None,
                "access_token_expires_at": None,
            }
        ).eq("user_id", user_id).execute()
    except Exception:
        current_app.logger.exception("Could not mark Google disconnected for %s", user_id)


def delete_integration(user_id: str) -> None:
    get_supabase_admin().table("google_integrations").delete().eq("user_id", user_id).execute()


def access_token(integration: dict) -> str:
    """A usable access token, refreshed if the cached one is stale.

    Raises GoogleAuthRevoked if the student has revoked access, having marked
    the integration disconnected first.
    """
    user_id = integration["user_id"]
    cached = _decrypt(integration.get("access_token_encrypted"))
    expires_at = integration.get("access_token_expires_at")
    if cached and expires_at:
        if parse_instant(expires_at) - EXPIRY_SKEW > datetime.now(timezone.utc):
            return cached

    refresh_token = _decrypt(integration.get("refresh_token_encrypted"))
    if not refresh_token:
        mark_disconnected(user_id)
        raise GoogleAuthRevoked("Stored Google credentials are unusable")

    try:
        tokens = _refresh(refresh_token)
    except GoogleAuthRevoked:
        mark_disconnected(user_id)
        raise

    token = tokens.get("access_token")
    if not token:
        raise GoogleUnavailable("Google did not return an access token")
    new_expiry = datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    update = {
        "access_token_encrypted": _encrypt(token),
        "access_token_expires_at": new_expiry.isoformat(),
    }
    # Google rotates the refresh token only rarely, but when it does the old
    # one stops working.
    if tokens.get("refresh_token"):
        update["refresh_token_encrypted"] = _encrypt(tokens["refresh_token"])
    try:
        get_supabase_admin().table("google_integrations").update(update).eq("user_id", user_id).execute()
    except Exception:
        current_app.logger.warning("Could not cache refreshed Google token", exc_info=True)
    integration.update(update)
    return token


# -- Calendar v3 ----------------------------------------------------------


def _is_rate_limited(resp) -> bool:
    if resp.status_code == 429:
        return True
    if resp.status_code != 403:
        return False
    try:
        reasons = {e.get("reason") for e in resp.json().get("error", {}).get("errors", [])}
    except ValueError:
        return False
    return bool(reasons & {"rateLimitExceeded", "userRateLimitExceeded"})


def _call(method: str, path: str, token: str, *, allow_missing: bool = False, **kwargs):
    """One Calendar API call, backing off while Google says slow down.

    allow_missing treats 404/410 as success, for a delete of an event the
    student has already removed on their side.
    """
    url = f"{CALENDAR_API}{path}"
    headers = {"Authorization": f"Bearer {token}"}
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            resp = requests.request(method, url, headers=headers, timeout=HTTP_TIMEOUT, **kwargs)
        except requests.RequestException as exc:
            raise GoogleUnavailable("Google Calendar could not be reached") from exc

        if _is_rate_limited(resp) and attempt < RATE_LIMIT_RETRIES:
            time.sleep(2**attempt * 0.5)
            continue
        if resp.status_code == 401:
            raise GoogleAuthRevoked("Google rejected the access token")
        if resp.status_code in (404, 410) and allow_missing:
            return None
        if resp.status_code == 410:
            # Sync token expired: the caller must start the range again.
            raise GoogleSyncTokenExpired()
        if resp.status_code >= 400:
            current_app.logger.error(
                "Google Calendar %s %s -> %s: %.200s", method, path, resp.status_code, resp.text
            )
            raise GoogleUnavailable("Google Calendar refused the request")
        return resp
    raise GoogleUnavailable("Google Calendar is rate limiting this account")


def fetch_profile(token: str, id_token: str | None = None) -> dict:
    """Which Google account this is, and what timezone its calendar runs in.

    Best effort on both counts: neither is worth failing a connection over, and
    a missing timezone falls back to UTC. Deliberately avoids
    GET /calendars/primary, which needs a broader scope than we hold.
    """
    profile: dict = {"email": None, "timezone": None}

    if id_token:
        try:
            # Straight from Google's token endpoint over TLS in a server-side
            # call, so the signature adds nothing here -- this is not a token
            # arriving from a browser.
            claims = jwt.decode(id_token, options={"verify_signature": False})
            profile["email"] = claims.get("email")
        except jwt.PyJWTError:
            current_app.logger.warning("Could not read the Google id_token")

    try:
        # The events list response carries the calendar's own timezone, and
        # this endpoint IS covered by calendar.events. One cheap call.
        body = _call(
            "GET",
            "/calendars/primary/events",
            token,
            params={"maxResults": 1, "timeMin": datetime.now(timezone.utc).isoformat()},
        ).json()
        profile["timezone"] = body.get("timeZone")
    except Exception as exc:
        current_app.logger.warning("Could not read the Google calendar timezone: %s", exc)

    return profile


def list_range(token: str, start: datetime, end: datetime) -> list[dict]:
    """Every instance on the primary calendar overlapping [start, end).

    singleEvents expands recurrences into instances, which is what a calendar
    grid needs; showDeleted brings back the cancelled ones so a deletion on
    Google can be mirrored rather than lingering in our copy.
    """
    events: list[dict] = []
    page_token = None
    for _ in range(MAX_PAGES):
        params = {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "showDeleted": "true",
            "maxResults": PAGE_SIZE,
        }
        if page_token:
            params["pageToken"] = page_token
        body = _call("GET", "/calendars/primary/events", token, params=params).json()
        events.extend(body.get("items", []))
        page_token = body.get("nextPageToken")
        if not page_token:
            break
    return events


def insert_event(token: str, body: dict) -> dict:
    return _call("POST", "/calendars/primary/events", token, json=body).json()


def patch_event(token: str, google_event_id: str, body: dict) -> dict | None:
    """Update the event on Google. None if Google has no such event: deleted
    there, or it lives in a Google account the student has since swapped out."""
    resp = _call(
        "PATCH", f"/calendars/primary/events/{google_event_id}", token, allow_missing=True, json=body
    )
    return resp.json() if resp is not None else None


def delete_event(token: str, google_event_id: str) -> None:
    """Remove the event from Google. An event the student already deleted
    there is the outcome we wanted, not an error."""
    _call("DELETE", f"/calendars/primary/events/{google_event_id}", token, allow_missing=True)


# -- mapping --------------------------------------------------------------


def parse_instant(value: str | datetime) -> datetime:
    """ISO-8601 (or a datetime) -> an aware UTC-comparable instant."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _zone(name: str | None) -> ZoneInfo:
    """The student's calendar timezone. Never hardcoded: it is read from
    Google at connect time and stored."""
    if not name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        current_app.logger.warning("Unknown calendar timezone %r, using UTC", name)
        return ZoneInfo("UTC")


def is_ours(event: dict) -> bool:
    """True if we wrote this event, so an import should leave it alone."""
    private = (event.get("extendedProperties") or {}).get("private") or {}
    return private.get(APP_MARKER_KEY) == APP_MARKER_VALUE


def app_event_id(event: dict) -> str | None:
    """The calendar_events id we stamped on an event we wrote, if it is one."""
    private = (event.get("extendedProperties") or {}).get("private") or {}
    try:
        return str(UUID(str(private.get(APP_EVENT_ID_KEY))))
    except (ValueError, TypeError, AttributeError):
        return None


def to_row(event: dict, tz_name: str | None) -> dict | None:
    """A Google event -> the calendar_events columns for its mirror.

    Returns None for an event with no usable start, which Google sends for
    cancelled instances. A colorId we do not know reads as the default
    colour rather than failing the import.
    """
    start, end = event.get("start") or {}, event.get("end") or {}
    zone = _zone(tz_name)

    if start.get("date"):  # all-day: `date`, and the end date is exclusive
        try:
            starts_at = datetime.fromisoformat(start["date"]).replace(tzinfo=zone)
            end_date = end.get("date") or start["date"]
            ends_at = datetime.fromisoformat(end_date).replace(tzinfo=zone)
        except ValueError:
            return None
        if ends_at <= starts_at:
            ends_at = starts_at + timedelta(days=1)
        all_day = True
    elif start.get("dateTime"):
        try:
            starts_at = parse_instant(start["dateTime"])
            ends_at = parse_instant(end["dateTime"]) if end.get("dateTime") else starts_at + timedelta(hours=1)
        except ValueError:
            return None
        if ends_at <= starts_at:
            ends_at = starts_at + timedelta(hours=1)
        all_day = False
    else:
        return None

    color_id = str(event.get("colorId") or "")
    return {
        "title": (event.get("summary") or "(no title)")[:200],
        "description": (event.get("description") or None),
        "location": (event.get("location") or None),
        "starts_at": starts_at.astimezone(timezone.utc).isoformat(),
        "ends_at": ends_at.astimezone(timezone.utc).isoformat(),
        "all_day": all_day,
        "color_id": color_id if color_id in GOOGLE_COLOR_IDS else None,
        "google_event_id": event.get("id"),
        "source": "google",
    }


def to_google(row: dict, tz_name: str | None) -> dict:
    """A calendar_events row -> the Google event body.

    Always names a timezone: a naive dateTime would be read in whatever zone
    the calendar happens to be in, which is how an exam ends up eight hours out.
    """
    rule = row.get("recurrence")
    if rule:
        # A repeat is counted in its own zone, so Google must count it there
        # too or a 9am lecture drifts wherever the two zones' DST differs.
        tz_name = rule.get("tz") or tz_name
    zone = _zone(tz_name)
    zone_name = tz_name or "UTC"
    starts_at = parse_instant(row["starts_at"])
    ends_at = parse_instant(row["ends_at"])

    if row.get("all_day"):
        # Google wants plain dates here, with the end exclusive.
        start_local: date = starts_at.astimezone(zone).date()
        end_local: date = ends_at.astimezone(zone).date()
        if end_local <= start_local:
            end_local = start_local + timedelta(days=1)
        start_field = {"date": start_local.isoformat()}
        end_field = {"date": end_local.isoformat()}
    else:
        start_field = {"dateTime": starts_at.isoformat(), "timeZone": zone_name}
        end_field = {"dateTime": ends_at.isoformat(), "timeZone": zone_name}

    body = {
        "summary": row["title"],
        "start": start_field,
        "end": end_field,
        "extendedProperties": {
            "private": {
                APP_MARKER_KEY: APP_MARKER_VALUE,
                APP_EVENT_ID_KEY: str(row["event_id"]),
            }
        },
    }
    # Sent even when None: on a patch that is what puts an event back on the
    # calendar's default colour, where leaving it out would keep the old one.
    if "color_id" in row:
        body["colorId"] = google_color_id(row["color_id"])
    # One Google event with an RRULE, not one per occurrence. A one-off sends
    # nothing; null, on the patch of an event that stopped repeating, is what
    # stops it repeating on Google too.
    if rule:
        body["recurrence"] = recurrence.to_rrule(row)
    elif row.get("stopped_repeating"):
        body["recurrence"] = None
    if row.get("description") is not None:
        body["description"] = row["description"]
    if row.get("location") is not None:
        body["location"] = row["location"]
    return body
