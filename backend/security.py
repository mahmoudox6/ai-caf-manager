from hashlib import sha256
import hmac
import os
import secrets
import time
from http.cookies import CookieError, SimpleCookie


SESSION_COOKIE = "cafe_session"
ADMIN_SESSION_COOKIE = "cafe_admin_session"
SESSION_MAX_AGE_SECONDS = 12 * 60 * 60


def auth_configuration() -> tuple[str | None, str | None]:
    password = os.environ.get("CAFE_AUTH_PASSWORD")
    secret = os.environ.get("CAFE_SESSION_SECRET")
    admin_password = os.environ.get("CAFE_PLATFORM_ADMIN_PASSWORD")
    if password is not None and secret is None:
        raise RuntimeError(
            "Set both CAFE_AUTH_PASSWORD and CAFE_SESSION_SECRET, or neither."
        )
    if secret is not None and password is None and admin_password is None:
        raise RuntimeError(
            "Set CAFE_AUTH_PASSWORD with CAFE_SESSION_SECRET, or configure "
            "CAFE_PLATFORM_ADMIN_PASSWORD to use the session secret."
        )
    if admin_password is not None and secret is None:
        raise RuntimeError(
            "Set CAFE_SESSION_SECRET when CAFE_PLATFORM_ADMIN_PASSWORD is configured."
        )
    if password is not None and len(password) < 12:
        raise RuntimeError("CAFE_AUTH_PASSWORD must be at least 12 characters.")
    if admin_password is not None and len(admin_password) < 12:
        raise RuntimeError("CAFE_PLATFORM_ADMIN_PASSWORD must be at least 12 characters.")
    if secret is not None and len(secret) < 32:
        raise RuntimeError("CAFE_SESSION_SECRET must be at least 32 characters.")
    return password, secret


def admin_auth_required() -> bool:
    auth_configuration()
    return os.environ.get("CAFE_PLATFORM_ADMIN_PASSWORD") is not None


def verify_admin_password(candidate: object) -> bool:
    expected = os.environ.get("CAFE_PLATFORM_ADMIN_PASSWORD")
    return (
        expected is not None
        and isinstance(candidate, str)
        and hmac.compare_digest(candidate.encode(), expected.encode())
    )


def auth_required() -> bool:
    password, _ = auth_configuration()
    return password is not None


def verify_password(candidate: object) -> bool:
    password, _ = auth_configuration()
    return (
        password is not None
        and isinstance(candidate, str)
        and hmac.compare_digest(candidate.encode(), password.encode())
    )


def create_session_token(now: int | None = None) -> str:
    _, secret = auth_configuration()
    if secret is None:
        raise RuntimeError("Authentication is not configured.")
    issued_at = int(time.time()) if now is None else now
    payload = f"{issued_at}.{secrets.token_urlsafe(24)}"
    signature = hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()
    return f"{payload}.{signature}"


def create_admin_session_token(now: int | None = None) -> str:
    _, secret = auth_configuration()
    if secret is None or not admin_auth_required():
        raise RuntimeError("Platform administrator authentication is not configured.")
    issued_at = int(time.time()) if now is None else now
    payload = f"platform-admin.{issued_at}.{secrets.token_urlsafe(24)}"
    signature = hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()
    return f"{payload}.{signature}"


def validate_session_token(token: str | None, now: int | None = None) -> bool:
    if not token:
        return False
    _, secret = auth_configuration()
    if secret is None:
        return False
    try:
        issued_text, nonce, signature = token.split(".", 2)
        issued_at = int(issued_text)
    except (ValueError, TypeError):
        return False
    current_time = int(time.time()) if now is None else now
    if issued_at > current_time or current_time - issued_at > SESSION_MAX_AGE_SECONDS:
        return False
    payload = f"{issued_text}.{nonce}"
    expected = hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def validate_admin_session_token(token: str | None, now: int | None = None) -> bool:
    if not token or not admin_auth_required():
        return False
    _, secret = auth_configuration()
    if secret is None:
        return False
    try:
        scope, issued_text, nonce, signature = token.split(".", 3)
        issued_at = int(issued_text)
    except (ValueError, TypeError):
        return False
    current_time = int(time.time()) if now is None else now
    if (
        scope != "platform-admin"
        or issued_at > current_time
        or current_time - issued_at > SESSION_MAX_AGE_SECONDS
    ):
        return False
    payload = f"{scope}.{issued_text}.{nonce}"
    expected = hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def request_has_session(cookie_header: str | None) -> bool:
    if not cookie_header:
        return False
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
    except CookieError:
        return False
    cookie = cookies.get(SESSION_COOKIE)
    return validate_session_token(cookie.value if cookie else None)


def request_has_admin_session(cookie_header: str | None) -> bool:
    if not cookie_header:
        return False
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
    except CookieError:
        return False
    cookie = cookies.get(ADMIN_SESSION_COOKIE)
    return validate_admin_session_token(cookie.value if cookie else None)


def session_cookie_header(token: str) -> str:
    secure = os.environ.get("CAFE_COOKIE_SECURE", "true").lower() not in {
        "0",
        "false",
        "no",
    }
    cookie = (
        f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; "
        f"Max-Age={SESSION_MAX_AGE_SECONDS}"
    )
    return f"{cookie}; Secure" if secure else cookie


def admin_session_cookie_header(token: str) -> str:
    secure = os.environ.get("CAFE_COOKIE_SECURE", "true").lower() not in {
        "0",
        "false",
        "no",
    }
    cookie = (
        f"{ADMIN_SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; "
        f"Max-Age={SESSION_MAX_AGE_SECONDS}"
    )
    return f"{cookie}; Secure" if secure else cookie


def clear_admin_session_cookie_header() -> str:
    secure = os.environ.get("CAFE_COOKIE_SECURE", "true").lower() not in {
        "0",
        "false",
        "no",
    }
    cookie = f"{ADMIN_SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
    return f"{cookie}; Secure" if secure else cookie


def clear_session_cookie_header() -> str:
    secure = os.environ.get("CAFE_COOKIE_SECURE", "true").lower() not in {
        "0",
        "false",
        "no",
    }
    cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
    return f"{cookie}; Secure" if secure else cookie


def validate_chat_url(url: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.path not in {"", "/"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError(
            "The local AI endpoint must be an HTTP URL on localhost or a loopback address."
        )
    return url.rstrip("/")
