from threading import Lock
from time import monotonic

from backend.security import (
    admin_auth_required,
    admin_session_cookie_header,
    auth_configuration,
    auth_required,
    clear_admin_session_cookie_header,
    clear_session_cookie_header,
    create_admin_session_token,
    create_session_token,
    request_has_admin_session,
    request_has_session,
    session_cookie_header,
    verify_admin_password,
    verify_password,
)


_LOGIN_ATTEMPTS: dict[str, list[float]] = {}
_LOGIN_ATTEMPTS_LOCK = Lock()


def _allow_login_attempt(key: str) -> bool:
    now = monotonic()
    with _LOGIN_ATTEMPTS_LOCK:
        for existing_key in list(_LOGIN_ATTEMPTS):
            recent = [attempt for attempt in _LOGIN_ATTEMPTS[existing_key] if now - attempt < 60]
            if recent:
                _LOGIN_ATTEMPTS[existing_key] = recent
            else:
                _LOGIN_ATTEMPTS.pop(existing_key, None)
        attempts = _LOGIN_ATTEMPTS.get(key, [])
        if len(attempts) >= 10:
            return False
        attempts.append(now)
        _LOGIN_ATTEMPTS[key] = attempts
        return True


def _clear_login_attempts(key: str) -> None:
    with _LOGIN_ATTEMPTS_LOCK:
        _LOGIN_ATTEMPTS.pop(key, None)


class AuthRoutesMixin:
    def _handle_auth_get(self, request_path: str) -> bool:
        if request_path == "/api/auth/session":
            configured = auth_required()
            authenticated = not configured or request_has_session(
                self.headers.get("Cookie")
            )
            self._send(
                200,
                {
                    "authentication_required": configured,
                    "authenticated": authenticated,
                },
            )
            return True
        if request_path == "/api/auth/admin/session":
            try:
                configured = admin_auth_required()
                authenticated = request_has_admin_session(
                    self.headers.get("Cookie")
                )
            except RuntimeError as error:
                self._send(503, {"configured": False, "error": str(error)})
                return True
            self._send(200, {"configured": configured, "authenticated": authenticated})
            return True
        if request_path == "/":
            self._send(
                200,
                {
                    "service": "AI Cafe Manager API",
                    "dashboard": "http://127.0.0.1:3000",
                },
            )
            return True
        if request_path == "/api/health":
            self._send(
                200,
                {"status": "ok", "authentication_required": auth_required()},
            )
            return True
        return False

    def _handle_auth_post(self, request_path: str) -> bool:
        if request_path == "/api/auth/admin/logout":
            self._send(
                200,
                {"authenticated": False},
                headers={"Set-Cookie": clear_admin_session_cookie_header()},
            )
            return True
        if request_path == "/api/auth/admin/login":
            try:
                configured = admin_auth_required()
            except RuntimeError as error:
                self._send(
                    503,
                    {"error": str(error), "code": "admin_auth_invalid_configuration"},
                )
                return True
            if not configured:
                self._send(
                    503,
                    {
                        "error": (
                            "Platform admin access is not configured. Set "
                            "CAFE_PLATFORM_ADMIN_PASSWORD and CAFE_SESSION_SECRET."
                        ),
                        "code": "admin_auth_not_configured",
                    },
                )
                return True
            address = f"{self.client_address[0]}:admin"
            if not _allow_login_attempt(address):
                self._send(429, {"error": "Too many sign-in attempts. Try again shortly."})
                return True
            try:
                payload = self._read_json(max_size=4096)
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            if not verify_admin_password(payload.get("password")):
                self._send(401, {"error": "Incorrect platform administrator password."})
                return True
            _clear_login_attempts(address)
            self._send(
                200,
                {"authenticated": True},
                headers={
                    "Set-Cookie": admin_session_cookie_header(
                        create_admin_session_token()
                    )
                },
            )
            return True
        if request_path == "/api/auth/logout":
            try:
                required = auth_required()
            except RuntimeError:
                required = True
            self._send(
                200,
                {"authenticated": not required},
                headers={"Set-Cookie": clear_session_cookie_header()},
            )
            return True
        if request_path == "/api/auth/login":
            try:
                password, _ = auth_configuration()
            except RuntimeError as error:
                self._send(
                    503,
                    {"error": str(error), "code": "auth_invalid_configuration"},
                )
                return True
            if password is None:
                self._send(200, {"authenticated": True})
                return True
            address = self.client_address[0]
            if not _allow_login_attempt(address):
                self._send(429, {"error": "Too many sign-in attempts. Try again shortly."})
                return True
            try:
                payload = self._read_json(max_size=4096)
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            if not verify_password(payload.get("password")):
                self._send(401, {"error": "Incorrect password."})
                return True
            _clear_login_attempts(address)
            self._send(
                200,
                {"authenticated": True},
                headers={"Set-Cookie": session_cookie_header(create_session_token())},
            )
            return True
        return False
