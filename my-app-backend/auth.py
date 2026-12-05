"""Authentication routes: the Flask backend owns all Auth0 calls.

The frontend keeps its own email/password forms and never talks to Auth0.
It posts credentials here, stores the returned tokens, and sends the token
as a Bearer header on later requests.

Under the hood every call goes to the Auth0 Authentication API:
  register        -> POST /dbconnections/signup (Auth0 emails a verification
                     link; no session until it is clicked)
  login / refresh -> POST /oauth/token (password-realm / refresh_token grants)
  logout          -> POST /oauth/revoke (refresh token)
  forgot-password -> POST /dbconnections/change_password (Auth0 emails a link;
                     the new password is chosen on Auth0's reset page)

The Bearer token is the Auth0 ID token: an RS256 JWT for this application,
verified locally against the tenant's JWKS, so /me and require_auth need no
round trip to Auth0.

Routes (all JSON, all under /api):
  POST /register         -> create account + profile row (confirmation_required)
  POST /login            -> email + password -> tokens (verified emails only)
  POST /logout           -> revoke the refresh token
  POST /refresh          -> refresh_token -> new tokens
  POST /forgot-password  -> send a reset email
  GET  /me               -> current user + profile row (Bearer token)
  PATCH /me              -> edit the profile
  POST /me/avatar        -> multipart `file`: set the profile photo
  DELETE /me/avatar      -> remove the profile photo
"""

from __future__ import annotations

import os
import re
from functools import wraps

import jwt
import requests
from flask import Blueprint, current_app, g, jsonify, request

import storage
from supabase_client import get_supabase_admin

auth_bp = Blueprint("auth", __name__, url_prefix="/api")

HTTP_TIMEOUT = 15

# Friendlier copy for the Auth0 error codes users actually hit.
_ERROR_MESSAGES = {
    "invalid_grant": "Incorrect email or password",
    "invalid_user_password": "Incorrect email or password",
    "too_many_attempts": "Too many attempts. Please wait a moment and try again.",
    "too_many_requests": "Too many attempts. Please wait a moment and try again.",
    "invalid_signup": "An account with this email already exists. Try logging in.",
    "user_exists": "An account with this email already exists. Try logging in.",
    "username_exists": "An account with this email already exists. Try logging in.",
    "session_expired": "Your session has expired. Please log in again.",
    "invalid_token": "Your session is invalid. Please log in again.",
    "email_not_confirmed": "Please confirm your email first. Check your inbox for the link.",
}


# -- config (read lazily: app.py loads .env.local after importing this module)


def _domain() -> str:
    return os.environ["AUTH0_DOMAIN"].rstrip("/")


def _issuer() -> str:
    return f"https://{_domain()}/"


def _client_id() -> str:
    return os.environ["AUTH0_CLIENT_ID"]


def _client_secret() -> str:
    return os.environ["AUTH0_CLIENT_SECRET"]


def _connection() -> str:
    """The Auth0 database connection that holds email/password users."""
    return os.environ.get("AUTH0_CONNECTION", "Username-Password-Authentication")


_jwks_client: jwt.PyJWKClient | None = None


def _jwks() -> jwt.PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(f"{_issuer()}.well-known/jwks.json", cache_keys=True)
    return _jwks_client


# -- helpers --------------------------------------------------------------


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _json_body() -> dict:
    return request.get_json(silent=True) or {}


def _bearer_token() -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def _leading_int(value) -> int | None:
    """'Year 2' -> 2, '50 minutes' -> 50, 3 -> 3, 'abc' -> None."""
    if isinstance(value, (int, float)):
        return int(value)
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else None


def _auth0_post(path: str, payload: dict) -> tuple[dict, int]:
    """POST JSON to the Auth0 Authentication API; returns (body, status)."""
    resp = requests.post(f"{_issuer().rstrip('/')}{path}", json=payload, timeout=HTTP_TIMEOUT)
    try:
        body = resp.json()
    except ValueError:
        body = {}
    return body, resp.status_code


def _auth0_error(body: dict, status: int, fallback: str):
    """Translate an Auth0 error body into a JSON error response."""
    code = body.get("error") or body.get("code") or ""
    description = body.get("error_description") or body.get("description") or body.get("message")
    if isinstance(description, dict):  # password policy failures nest the rules
        description = None
    message = _ERROR_MESSAGES.get(code, description or fallback)

    if code in ("invalid_password", "password_strength_error", "password_dictionary_error",
                "password_no_user_info_error"):
        # Spell out the connection's password policy ("* At least 15 characters
        # in length\n* ...") so the user knows what to change.
        rules = [line.strip(" *") for line in str(body.get("policy") or "").splitlines() if line.strip(" *")]
        message = "Password is too weak" + (": " + "; ".join(rules).lower() if rules else "")
        return _error(message, 400)

    if code in ("invalid_grant", "invalid_user_password", "invalid_token"):
        return _error(message, 401)
    if code in ("too_many_attempts", "too_many_requests") or status == 429:
        return _error(message, 429)
    if code in ("invalid_signup", "user_exists", "username_exists"):
        return _error(message, 409)
    if code in ("unauthorized_client", "access_denied", "server_error") and status in (401, 403, 500):
        # The grant type is not enabled on the Auth0 application, or the
        # connection is not enabled for it: a setup problem, not the user's.
        current_app.logger.error("Auth0 rejected the request: %s %s", code, description)
        return _error("Login is not configured correctly. Please contact support.", 500)
    return _error(message, 400 if status < 500 else 502)


def _verify_id_token(token: str) -> dict:
    """Decode and verify an Auth0 ID token issued to this application."""
    signing_key = _jwks().get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=_client_id(),
        issuer=_issuer(),
        leeway=30,
    )


def _user_payload(claims: dict, profile: dict | None = None) -> dict:
    name = claims.get("name") or ""
    if "@" in name:  # Auth0 defaults name to the email for password users
        name = ""
    if profile and profile.get("full_name"):
        name = profile["full_name"]
    return {
        "id": claims.get("sub"),
        "email": claims.get("email"),
        "email_confirmed": bool(claims.get("email_verified")),
        "metadata": {"full_name": name or None},
    }


class EmailNotVerified(Exception):
    """The account exists but its verification link has not been clicked."""


def _session_payload(tokens: dict) -> dict:
    """Shape the frontend stores: the ID token is the Bearer token.

    Raises EmailNotVerified for accounts that have not clicked Auth0's
    verification link. Auth0 itself would happily issue tokens for them; the
    backend is the only holder of the client secret, so refusing here is
    what makes confirmation mandatory."""
    id_token = tokens.get("id_token")
    if not id_token:
        raise ValueError("Auth0 token response has no id_token")
    claims = _verify_id_token(id_token)
    if not claims.get("email_verified"):
        raise EmailNotVerified(claims.get("email") or "")
    return {
        "token": id_token,
        "refresh_token": tokens.get("refresh_token"),
        "expires_at": claims.get("exp"),
        "user": _user_payload(claims),
    }


def _password_login(email: str, password: str) -> tuple[dict, int]:
    return _auth0_post(
        "/oauth/token",
        {
            "grant_type": "http://auth0.com/oauth/grant-type/password-realm",
            "realm": _connection(),
            "username": email,
            "password": password,
            "client_id": _client_id(),
            "client_secret": _client_secret(),
            "scope": "openid profile email offline_access",
        },
    )


def _profile_row(claims: dict) -> dict | None:
    """The user's public.users row, created from the token claims if it is
    missing (e.g. Supabase was unreachable when they registered)."""
    user_id = claims["sub"]
    try:
        users = get_supabase_admin().table("users")
        rows = users.select("*").eq("user_id", user_id).execute().data
        if rows:
            return rows[0]
        email = claims.get("email")
        if not email:
            return None
        name = claims.get("name") or ""
        row = {"user_id": user_id, "user_email": email, "full_name": None if "@" in name else name or None}
        # A Supabase-era row with this email is re-linked (FK cascades on update).
        if users.select("user_id").eq("user_email", email).execute().data:
            rows = users.update({"user_id": user_id}).eq("user_email", email).execute().data
        else:
            rows = users.insert(row).execute().data
        current_app.logger.info("Created missing profile row for %s", user_id)
        return rows[0] if rows else None
    except Exception:
        current_app.logger.exception("Failed to load profile for %s", user_id)
        return None


def require_auth(view):
    """Reject the request unless it carries a valid Auth0 ID token.

    On success, g.user is the token's claims (sub, email, name, ...) and
    g.user_id the Auth0 user id used as users.user_id in the database.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        token = _bearer_token()
        if not token:
            return _error("Authentication required", 401)
        try:
            claims = _verify_id_token(token)
        except jwt.ExpiredSignatureError:
            return _error(_ERROR_MESSAGES["session_expired"], 401)
        except jwt.PyJWTError:
            return _error(_ERROR_MESSAGES["invalid_token"], 401)
        if not claims.get("email_verified"):
            return _error(_ERROR_MESSAGES["email_not_confirmed"], 403)
        g.user = claims
        g.user_id = claims["sub"]
        g.access_token = token
        return view(*args, **kwargs)

    return wrapper


def is_admin(claims: dict) -> bool:
    """ADMIN_EMAILS (comma-separated) lists who may change shared data such as
    the academic calendar. Unset, nobody can."""
    allowed = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
    return str(claims.get("email") or "").strip().lower() in allowed


def require_admin(view):
    """require_auth, and the caller's email must be in ADMIN_EMAILS."""

    @require_auth
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin(g.user):
            return _error("Only an administrator can do that.", 403)
        return view(*args, **kwargs)

    return wrapper


# -- routes ---------------------------------------------------------------


@auth_bp.post("/register")
def register():
    """Create an account. Body matches the registration form:
    name, email, password, school, year, module, goal, time."""
    body = _json_body()
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    name = str(body.get("name", "")).strip()

    if not email or "@" not in email:
        return _error("Please enter a valid email address", 400)
    if not password:
        return _error("Please enter a password", 400)
    if not name:
        return _error("Please enter your full name", 400)

    profile = {
        "full_name": name,
        "school": str(body.get("school", "")).strip() or None,
        "year_of_study": _leading_int(body.get("year")),
        "first_module": str(body.get("module", "")).strip() or None,
        "daily_goal_minutes": _leading_int(body.get("goal")),
        "reminder_time": str(body.get("time", "")).strip() or None,
    }

    # 1. Create the Auth0 user. user_metadata values must be strings.
    signup, status = _auth0_post(
        "/dbconnections/signup",
        {
            "client_id": _client_id(),
            "connection": _connection(),
            "email": email,
            "password": password,
            "name": name,
            "user_metadata": {k: str(v) for k, v in profile.items() if v is not None},
        },
    )
    if status >= 400:
        return _auth0_error(signup, status, "Sign up failed. Please try again.")

    # dbconnections/signup returns the id without the connection prefix.
    raw_id = str(signup.get("_id") or signup.get("id") or "")
    user_id = raw_id if "|" in raw_id else f"auth0|{raw_id}"

    # 2. Create the app profile row. The secret key bypasses RLS; ownership
    #    is enforced here, not by Supabase Auth. A row left over from the
    #    Supabase Auth era (same email, old uuid id) is re-linked to the new
    #    Auth0 id so its workspaces carry over (the FK cascades on update).
    try:
        users = get_supabase_admin().table("users")
        existing = users.select("user_id").eq("user_email", email).execute().data
        if existing:
            users.update({"user_id": user_id, **profile}).eq("user_email", email).execute()
        else:
            users.insert({"user_id": user_id, "user_email": email, **profile}).execute()
    except Exception:
        current_app.logger.exception("Failed to create users row for %s", user_id)
        return _error("Your account was created but the profile could not be saved. Try logging in.", 502)

    # 3. No session yet: Auth0 has emailed a verification link, and /login
    #    refuses the account until it is clicked.
    return jsonify(
        {
            "confirmation_required": True,
            "message": "Check your inbox for a confirmation link, then log in.",
            "user": {"id": user_id, "email": email, "email_confirmed": False, "metadata": {"full_name": name}},
        }
    ), 201


@auth_bp.post("/login")
def login():
    body = _json_body()
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    if not email or not password:
        return _error("Enter your email and password", 400)

    tokens, status = _password_login(email, password)
    if status >= 400:
        return _auth0_error(tokens, status, "Login failed. Please try again.")
    try:
        return jsonify(_session_payload(tokens))
    except EmailNotVerified:
        return _error(_ERROR_MESSAGES["email_not_confirmed"], 403)


@auth_bp.post("/logout")
def logout():
    """Revoke the caller's refresh token. Always succeeds from the client's
    point of view: an already-invalid token is as logged out as it gets."""
    refresh_token = str(_json_body().get("refresh_token", "")).strip()
    if refresh_token:
        try:
            _auth0_post(
                "/oauth/revoke",
                {"client_id": _client_id(), "client_secret": _client_secret(), "token": refresh_token},
            )
        except requests.RequestException:
            current_app.logger.warning("Auth0 revoke failed", exc_info=True)
    return jsonify({"message": "Logged out"})


@auth_bp.post("/refresh")
def refresh():
    refresh_token = str(_json_body().get("refresh_token", "")).strip()
    if not refresh_token:
        return _error("refresh_token is required", 400)
    tokens, status = _auth0_post(
        "/oauth/token",
        {
            "grant_type": "refresh_token",
            "client_id": _client_id(),
            "client_secret": _client_secret(),
            "refresh_token": refresh_token,
        },
    )
    if status >= 400 or not tokens.get("id_token"):
        # Whatever the reason, the client needs to log in again.
        return _error(_ERROR_MESSAGES["session_expired"], 401)
    tokens.setdefault("refresh_token", refresh_token)  # non-rotating tokens are not echoed back
    try:
        return jsonify(_session_payload(tokens))
    except EmailNotVerified:
        return _error(_ERROR_MESSAGES["email_not_confirmed"], 401)


@auth_bp.post("/forgot-password")
def forgot_password():
    email = str(_json_body().get("email", "")).strip().lower()
    if not email or "@" not in email:
        return _error("Please enter a valid email address", 400)
    body, status = _auth0_post(
        "/dbconnections/change_password",
        {"client_id": _client_id(), "email": email, "connection": _connection()},
    )
    if status == 429:
        return _auth0_error(body, status, "Too many attempts. Please wait a moment and try again.")
    # Anything else must not reveal whether the account exists.
    if status >= 400:
        current_app.logger.warning("Auth0 change_password failed: %s", body)
    return jsonify({"message": "If an account exists for that email, a reset link is on its way."})


@auth_bp.get("/me")
@require_auth
def me():
    """The signed-in user plus their public.users profile row."""
    profile = _profile_row(g.user)
    return jsonify({"user": _user_payload(g.user, profile), "profile": profile})


# The profile fields the Settings dialog may change, and their limits.
PROFILE_TEXT = {"full_name": 120, "school": 120, "first_module": 60}
# The greeting's mascot on Home, stored as "<mascot>:<colour>"
# (src/components/Mascot.tsx draws them); none stored is the orb on lime.
# The blob is the one that can be dressed (shop.py's eyes, mouth, outfit, face).
MASCOTS = {"orb", "lion", "dog", "cat", "owl", "fox", "bear", "blob"}
MASCOT_COLORS = {"lime", "teal", "yellow", "white", "lilac"}


@auth_bp.patch("/me")
@require_auth
def update_me():
    """{full_name?, school?, year_of_study?, first_module?, daily_goal_minutes?, reminder_time?, mascot?}
    -> {user, profile}. Only the fields sent change; the email is Auth0's and
    cannot be edited here."""
    body = _json_body()
    patch: dict = {}
    for field, limit in PROFILE_TEXT.items():
        if field in body:
            value = str(body.get(field) or "").strip()[:limit]
            if field == "full_name" and not value:
                return _error("Your name cannot be empty", 400)
            patch[field] = value or None
    if "year_of_study" in body:
        year = _leading_int(body.get("year_of_study"))
        if year is not None and not 1 <= year <= 6:
            return _error("year_of_study must be between 1 and 6", 400)
        patch["year_of_study"] = year
    if "daily_goal_minutes" in body:
        goal = _leading_int(body.get("daily_goal_minutes"))
        if goal is not None and not 5 <= goal <= 600:
            return _error("daily_goal_minutes must be between 5 and 600", 400)
        patch["daily_goal_minutes"] = goal
    if "reminder_time" in body:
        value = str(body.get("reminder_time") or "").strip()
        if value and not re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", value):
            return _error("reminder_time must look like 19:00", 400)
        patch["reminder_time"] = value or None
    if "mascot" in body:
        value = str(body.get("mascot") or "").strip()
        name, _, colour = value.partition(":")
        if value and (name not in MASCOTS or colour not in MASCOT_COLORS):
            return _error("That is not one of the mascots", 400)
        patch["mascot"] = value or None
    if not patch:
        return _error("Nothing to update", 400)
    try:
        _profile_row(g.user)  # make sure the row exists before patching it
        rows = get_supabase_admin().table("users").update(patch).eq("user_id", g.user_id).execute().data
    except Exception:
        current_app.logger.exception("Could not update the profile for %s", g.user_id)
        return _error("Unable to save your profile. Please try again.", 502)
    profile = rows[0] if rows else _profile_row(g.user)
    response = jsonify({"user": _user_payload(g.user, profile), "profile": profile})
    response.headers["Cache-Control"] = "no-store"
    return response


def _profile_response(profile: dict | None):
    response = jsonify({"user": _user_payload(g.user, profile), "profile": profile})
    response.headers["Cache-Control"] = "no-store"
    return response


def _set_avatar_url(url: str | None) -> dict | None:
    _profile_row(g.user)  # make sure the row exists before patching it
    rows = get_supabase_admin().table("users").update({"avatar_url": url}).eq("user_id", g.user_id).execute().data
    return rows[0] if rows else None


@auth_bp.post("/me/avatar")
@require_auth
def upload_avatar():
    """multipart `file` (JPEG, PNG or WebP, up to 2 MB) -> {user, profile}.
    Each photo gets a new object name; the previous one is deleted after the
    profile points at the new one."""
    upload = request.files.get("file")
    if upload is None:
        return _error("Choose a photo to upload", 400)
    data = upload.read(storage.AVATAR_MAX_BYTES + 1)
    if len(data) > storage.AVATAR_MAX_BYTES:
        return _error("That photo is larger than 2 MB. Please choose a smaller one.", 413)
    mime_type = storage.sniff_image_type(data)
    if mime_type is None:
        return _error("That file is not a JPEG, PNG or WebP image", 400)

    old_url = (_profile_row(g.user) or {}).get("avatar_url")
    try:
        url = storage.upload_avatar(g.user_id, data, mime_type)
    except Exception:
        current_app.logger.exception("Could not store the avatar for %s", g.user_id)
        return _error("Unable to save your photo. Please try again.", 502)
    try:
        profile = _set_avatar_url(url)
    except Exception:
        current_app.logger.exception("Could not save avatar_url for %s", g.user_id)
        try:
            storage.delete_avatar(g.user_id, url)  # leave no orphan behind
        except Exception:
            pass
        return _error("Unable to save your photo. Please try again.", 502)
    if old_url and old_url != url:
        try:
            storage.delete_avatar(g.user_id, old_url)
        except Exception:
            # The new photo is saved; an orphaned old one only costs space.
            current_app.logger.warning("Could not delete the old avatar for %s", g.user_id, exc_info=True)
    return _profile_response(profile or _profile_row(g.user))


@auth_bp.delete("/me/avatar")
@require_auth
def delete_avatar():
    """Remove the profile photo -> {user, profile} with avatar_url null."""
    old_url = (_profile_row(g.user) or {}).get("avatar_url")
    try:
        profile = _set_avatar_url(None)
    except Exception:
        current_app.logger.exception("Could not clear avatar_url for %s", g.user_id)
        return _error("Unable to remove your photo. Please try again.", 502)
    if old_url:
        try:
            storage.delete_avatar(g.user_id, old_url)
        except Exception:
            current_app.logger.warning("Could not delete the avatar for %s", g.user_id, exc_info=True)
    return _profile_response(profile or _profile_row(g.user))
