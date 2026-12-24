import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


def request(
    api_url: str,
    path: str,
    payload: dict | None = None,
    cookie: str | None = None,
) -> tuple[dict, str | None]:
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    request_object = Request(
        api_url.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=headers,
        method="POST" if payload is not None else "GET",
    )
    try:
        with urlopen(request_object, timeout=15) as response:
            body = json.load(response)
            set_cookie = response.headers.get("Set-Cookie")
    except HTTPError as error:
        error_body = error.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(
            f"API returned HTTP {error.code}: {error_body}"
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not reach the cafe API.") from error
    if not isinstance(body, dict):
        raise RuntimeError("Cafe API returned an unexpected response.")
    return body, set_cookie


def authenticate(api_url: str) -> str | None:
    password = os.environ.get("CAFE_AUTH_PASSWORD", "").strip()
    if not password:
        return None
    _, cookie = request(
        api_url,
        "/api/auth/login",
        {"password": password},
    )
    if not cookie:
        raise RuntimeError("Cafe API login did not return a session cookie.")
    return cookie.split(";", 1)[0]


def get_calibration(
    api_url: str,
    location_id: str,
    camera_id: str,
    cookie: str | None,
) -> dict | None:
    payload, _ = request(
        api_url,
        "/api/camera-calibration"
        f"?location_id={quote(location_id)}"
        f"&camera_id={quote(camera_id)}",
        cookie=cookie,
    )
    calibration = payload.get("calibration")
    return calibration if isinstance(calibration, dict) else None


def post_preview(
    api_url: str,
    location_id: str,
    camera_id: str,
    frame_base64: str | None,
    feedback: dict,
    captured_at: str,
    cookie: str | None,
) -> None:
    request(
        api_url,
        "/api/camera-calibration/preview",
        {
            "location_id": location_id,
            "camera_id": camera_id,
            "status": "healthy",
            "frame_base64": frame_base64,
            "feedback": feedback,
            "captured_at": captured_at,
        },
        cookie,
    )


def post_camera_status(
    api_url: str,
    location_id: str,
    camera_id: str,
    status: str,
    last_frame_at: str | None,
    cookie: str | None,
) -> None:
    request(
        api_url,
        "/api/cameras/status",
        {
            "location_id": location_id,
            "camera_id": camera_id,
            "status": status,
            "last_frame_at": last_frame_at,
        },
        cookie,
    )
