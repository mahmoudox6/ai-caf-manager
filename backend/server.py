from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import csv
import io
import json
import logging
import os
from pathlib import Path
from threading import Lock
import unicodedata
from urllib.parse import parse_qs, urlsplit

from backend.ai_provider import ModelRequestError, get_model_status, request_model
from backend.ai_usage_routes import AIUsageRoutesMixin
from backend.alerts_routes import AlertRoutesMixin
from backend.auth_routes import AuthRoutesMixin
from backend.camera_routes import CameraRoutesMixin
from backend.finance_routes import FinanceRoutesMixin
from backend.onboarding_routes import OnboardingRoutesMixin
from backend.occupancy_routes import OccupancyRoutesMixin
from backend.report_routes import ReportRoutesMixin
from backend.sales_routes import SalesRoutesMixin
from backend.security import auth_required, request_has_admin_session, request_has_session
from database.ai_usage import (
    BudgetError,
    configure_cafe_budget,
    configure_fx_rate,
    configure_model_pricing,
    configure_platform_budget,
    get_cafe_id_for_location,
    get_cached_response,
    get_platform_usage_summary,
    list_open_usage_requests,
    record_cached_chat_request,
    reconcile_request,
    save_cached_response,
)
from backend.ai_sales import build_ai_sales_report, process_ai_sales_event
from database.local_db import (
    DB_PATH,
    delete_camera_calibration,
    get_recent_events,
    create_cafe,
    create_location,
    get_cafes,
    evaluate_alerts,
    get_camera_source,
    get_ai_sales_config,
    get_locations,
    get_sale_products,
    import_ai_sales_catalog,
    pause_ai_sales_session,
    record_ai_sales_camera_health,
    record_ai_sales_heartbeat,
    record_camera_state,
    review_ai_sales_event,
    save_ai_sales_config,
    save_camera_calibration,
    init_db,
    set_cafe_plan,
    start_ai_sales_session,
    save_camera,
    set_camera_enabled,
    validate_camera_source,
)
from reports.daily_report import (
    build_daily_report,
    build_financial_report,
    build_owner_overview,
    build_operational_report,
    build_sales_report,
    build_zone_report,
)


LOGGER = logging.getLogger("cafe_api")
MAX_BODY_SIZE = 1024
PREVIEW_CACHE: dict[tuple[str, str], dict] = {}
PREVIEW_CACHE_LOCK = Lock()
PREVIEW_TTL_SECONDS = 30.0
MAX_PREVIEW_CACHE_ENTRIES = 64


def _ai_error_response(error: RuntimeError) -> tuple[int, dict]:
    if isinstance(error, BudgetError):
        status = (
            429
            if error.code in {"chat_daily_limit", "optional_ai_paused"}
            else 402
            if error.code in {"cafe_budget_exhausted", "platform_budget_exhausted"}
            else 503
        )
        return status, {"error": str(error), "code": error.code}
    if isinstance(error, ModelRequestError):
        return error.status, {"error": str(error), "code": error.code}
    return 503, {"error": str(error)}


def _preview_status(location_id: str, camera_id: str) -> dict:
    key = (location_id, camera_id)
    with PREVIEW_CACHE_LOCK:
        entry = PREVIEW_CACHE.get(key)
    if entry is None:
        return {
            "location_id": location_id,
            "camera_id": camera_id,
            "status": "offline",
            "connected": False,
            "frame_base64": None,
            "last_frame_at": None,
            "feedback": None,
        }
    captured_at = entry["captured_at"]
    try:
        age = (
            datetime.now().astimezone()
            - datetime.fromisoformat(captured_at)
        ).total_seconds()
    except ValueError:
        age = PREVIEW_TTL_SECONDS + 1
    fresh = age >= 0 and age <= PREVIEW_TTL_SECONDS
    return {
        "location_id": location_id,
        "camera_id": camera_id,
        "status": entry["status"] if fresh else "offline",
        "connected": fresh,
        "frame_base64": entry["frame_base64"] if fresh else None,
        "last_frame_at": captured_at,
        "feedback": entry["feedback"] if fresh else None,
    }


def _retrieve_chat_context(report_date: date, location_id: str) -> dict:
    customers = build_daily_report(report_date, DB_PATH, location_id)
    finance = build_financial_report(report_date, DB_PATH, location_id)
    operations = build_operational_report(report_date, DB_PATH, location_id)
    zones = build_zone_report(DB_PATH, location_id)["zones"]
    sales = build_sales_report(report_date, DB_PATH, location_id)
    events = get_recent_events(15, DB_PATH, location_id)
    sources = [
        "daily_customer_report",
        "daily_financial_report",
        "daily_operations_report",
        "latest_camera_zone_snapshot",
        "recent_anonymous_crossings",
        "daily_sales_report",
    ]
    return {
        "date": report_date.isoformat(),
        "location_id": location_id,
        "customers": customers,
        "finance": finance,
        "operations": operations,
        "camera_zones": zones,
        "sales": sales,
        "recent_events": events,
        "sources": sources,
    }


def _ask_model(
    question: str,
    language: str,
    context: dict,
    *,
    location_id: str = "main",
    feature: str = "chat",
    system_instruction: str | None = None,
    json_only: bool = False,
    db_path: str | Path | None = None,
) -> str:
    language_name = "Arabic" if language == "ar" else "French"
    system_content = (
        system_instruction
        if system_instruction is not None
        else (
            "You are the cafe operations assistant. Answer only from the "
            "provided retrieved data. Do not invent values, events, or causes. "
            "If the data does not contain the answer, say so plainly. "
            f"Reply in {language_name}. Keep the response concise. "
            "Amounts are minor currency units with two decimal places. "
            "Distinguish estimated camera detections from verified POS data."
        )
    )
    messages = [
        {"role": "system", "content": system_content},
        {
            "role": "user",
            "content": (
                f"Retrieved cafe records:\n{json.dumps(context, ensure_ascii=False)}\n\n"
                f"Question: {question}"
            ),
        },
    ]
    cache_material = {"messages": messages, "language": language}
    model_id = get_model_status()["model"]
    cafe_id = get_cafe_id_for_location(location_id, db_path)
    if feature == "chat" and model_id:
        cached = get_cached_response(
            cafe_id=cafe_id,
            location_id=location_id,
            feature=feature,
            model_id=model_id,
            cache_material=cache_material,
            db_path=db_path,
        )
        if cached is not None:
            record_cached_chat_request(location_id, db_path=db_path)
            return cached
    answer = request_model(
        feature=feature,
        location_id=location_id,
        max_output_tokens=128,
        json_only=json_only,
        db_path=db_path,
        messages=messages,
    )
    if feature == "chat" and model_id:
        save_cached_response(
            cafe_id=cafe_id,
            location_id=location_id,
            feature=feature,
            model_id=model_id,
            cache_material=cache_material,
            response=answer,
            db_path=db_path,
        )
    return answer


def _ask_sales_filter(
    question: str,
    language: str,
    context: dict,
    *,
    location_id: str,
    db_path: str | Path | None = None,
) -> list[str]:
    language_name = "Arabic" if language == "ar" else "French"
    answer = _ask_model(
        question,
        language,
        context,
        location_id=location_id,
        feature="sales_filter",
        db_path=db_path,
        system_instruction=(
            "You filter cafe sales products using only the provided sales records. "
            "Return only a JSON object with a matches array of product_id strings. "
            "Include only products that satisfy the request. "
            "If none match, return {\"matches\": []}. "
            f"Reply in {language_name} is not needed; JSON only."
        ),
        json_only=True,
    )
    try:
        payload = json.loads(answer)
    except json.JSONDecodeError as error:
        raise RuntimeError("The local AI returned invalid sales-filter JSON.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
        raise RuntimeError("The local AI returned an invalid sales-filter response.")
    valid_ids = {
        product["product_id"]
        for product in context["sales"]["products"]
        if isinstance(product, dict)
        and isinstance(product.get("product_id"), str)
    }
    matches = [
        product_id
        for product_id in payload["matches"]
        if isinstance(product_id, str) and product_id in valid_ids
    ]
    matches = list(dict.fromkeys(matches))
    if matches:
        return matches

    normalized_question = "".join(
        character
        for character in unicodedata.normalize("NFD", question.casefold())
        if unicodedata.category(character) != "Mn"
    )
    category_aliases = {
        "cafe": "coffee",
        "coffee": "coffee",
        "boisson": "drink",
        "drink": "drink",
        "dessert": "dessert",
        "patisserie": "dessert",
    }
    requested_categories = {
        alias
        for alias in category_aliases
        if alias in normalized_question
    }
    requested_categories = {
        category_aliases[alias] for alias in requested_categories
    }
    products = context["sales"]["products"]
    if any(
        word in normalized_question
        for word in {"top", "best", "meilleur", "meilleure", "plus vendu"}
    ):
        return [
            product["product_id"]
            for product in sorted(
                products,
                key=lambda product: (
                    -product["units_sold"],
                    product["name"].casefold(),
                ),
            )
            if product["units_sold"] > 0
        ][0:3]
    fallback_matches = []
    for product in products:
        normalized_name = "".join(
            character
            for character in unicodedata.normalize(
                "NFD", product["name"].casefold()
            )
            if unicodedata.category(character) != "Mn"
        )
        normalized_category = "".join(
            character
            for character in unicodedata.normalize(
                "NFD", product["category"].casefold()
            )
            if unicodedata.category(character) != "Mn"
        )
        if (
            normalized_name in normalized_question
            or normalized_category in normalized_question
            or normalized_category in requested_categories
        ):
            fallback_matches.append(product["product_id"])
    return fallback_matches


class CafeRequestHandler(
    AIUsageRoutesMixin,
    AlertRoutesMixin,
    AuthRoutesMixin,
    CameraRoutesMixin,
    FinanceRoutesMixin,
    OnboardingRoutesMixin,
    OccupancyRoutesMixin,
    ReportRoutesMixin,
    SalesRoutesMixin,
    BaseHTTPRequestHandler,
):
    def _database_path(self) -> Path:
        return DB_PATH

    def _send(
        self,
        status: int,
        payload: dict | list,
        content_type: str = "application/json",
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self, max_size: int = MAX_BODY_SIZE) -> dict:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Invalid Content-Length") from error
        if size <= 0 or size > max_size:
            raise ValueError(f"Request body must be between 1 and {max_size} bytes")
        try:
            payload = json.loads(self.rfile.read(size))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError("Request body must be valid JSON") from error
        if not isinstance(payload, dict):
            raise ValueError("JSON request body must be an object")
        return payload

    def _read_text(self, max_size: int = 1_000_000) -> str:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Invalid Content-Length") from error
        if size <= 0 or size > max_size:
            raise ValueError(f"Request body must be between 1 and {max_size} bytes")
        try:
            return self.rfile.read(size).decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Request body must be valid UTF-8") from error

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if self._handle_auth_get(request.path):
            return
        admin_route = request.path.startswith("/api/ai-usage/admin")
        admin_session = request_has_admin_session(self.headers.get("Cookie"))
        if auth_required() and not (
            request_has_session(self.headers.get("Cookie"))
            or (admin_route and admin_session)
        ):
            self._send(401, {"error": "Sign in to access cafe data."})
            return
        if admin_route and not admin_session:
            self._send(403, {"error": "Platform administrator access is required."})
            return
        if self._handle_ai_usage_get(request.path, parse_qs(request.query)):
            return
        if request.path == "/api/chat/status":
            status = get_model_status()
            self._send(
                200,
                status,
            )
            return
        if self._handle_onboarding_get(request.path, parse_qs(request.query)):
            return
        if self._handle_alert_get(request.path, parse_qs(request.query)):
            return
        if self._handle_report_get(request.path, parse_qs(request.query)):
            return
        if self._handle_camera_get(
            request.path,
            parse_qs(request.query),
            _preview_status,
        ):
            return
        if request.path == "/api/cafes":
            self._send(200, {"cafes": get_cafes(DB_PATH)})
            return
        if request.path == "/api/locations":
            query = parse_qs(request.query)
            try:
                self._send(
                    200,
                    {
                        "locations": get_locations(
                            DB_PATH,
                            query.get("cafe_id", [None])[0],
                        )
                    },
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
            return
        if request.path == "/api/sales/products":
            query = parse_qs(request.query)
            try:
                products = get_sale_products(
                    DB_PATH,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"products": products})
            return
        if request.path == "/api/ai-sales/report":
            query = parse_qs(request.query)
            date_value = query.get("date", [date.today().isoformat()])[0]
            location_id = query.get("location_id", ["main"])[0]
            try:
                report = build_ai_sales_report(
                    date.fromisoformat(date_value),
                    DB_PATH,
                    location_id,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, report)
            return
        if request.path == "/api/ai-sales/catalog":
            query = parse_qs(request.query)
            try:
                products = get_sale_products(
                    DB_PATH,
                    query.get("location_id", ["main"])[0],
                    include_inactive=True,
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"products": products})
            return
        if request.path == "/api/ai-sales/config":
            query = parse_qs(request.query)
            try:
                config = get_ai_sales_config(
                    DB_PATH,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"config": config})
            return
        self._send(404, {"error": "Not found"})

    def do_POST(self) -> None:
        request_path = urlsplit(self.path).path
        if self._handle_auth_post(request_path):
            return
        admin_route = request_path.startswith("/api/ai-usage/admin")
        admin_session = request_has_admin_session(self.headers.get("Cookie"))
        if auth_required() and not (
            request_has_session(self.headers.get("Cookie"))
            or (admin_route and admin_session)
        ):
            self._send(401, {"error": "Sign in to access cafe data."})
            return
        if admin_route and not admin_session:
            self._send(403, {"error": "Platform administrator access is required."})
            return
        if admin_route:
            try:
                if request_path == "/api/ai-usage/admin/cafe-budget":
                    payload = self._read_json(max_size=16_000)
                    result = configure_cafe_budget(
                        payload.get("cafe_id"),
                        plan_name=payload.get("plan_name"),
                        retainer_micros=payload.get("retainer_micros"),
                        monthly_allowance_micros=payload.get(
                            "monthly_allowance_micros"
                        ),
                        billing_currency=payload.get("billing_currency"),
                        period_start_day=payload.get("period_start_day", 1),
                        safety_reserve_bps=payload.get("safety_reserve_bps", 1000),
                        daily_chat_limit=payload.get("daily_chat_limit", 100),
                        actor="platform_admin",
                        db_path=DB_PATH,
                    )
                elif request_path == "/api/ai-usage/admin/platform-budget":
                    payload = self._read_json(max_size=16_000)
                    result = configure_platform_budget(
                        monthly_cap_micros=payload.get("monthly_cap_micros"),
                        billing_currency=payload.get("billing_currency"),
                        period_start_day=payload.get("period_start_day", 1),
                        safety_reserve_bps=payload.get("safety_reserve_bps", 1000),
                        fx_reserve_bps=payload.get("fx_reserve_bps", 1000),
                        actor="platform_admin",
                        db_path=DB_PATH,
                    )
                elif request_path == "/api/ai-usage/admin/model-pricing":
                    payload = self._read_json(max_size=16_000)
                    result = configure_model_pricing(
                        provider=payload.get("provider"),
                        model_id=payload.get("model_id"),
                        effective_from=payload.get("effective_from"),
                        billing_currency=payload.get("billing_currency"),
                        input_rate=payload.get("input_rate"),
                        output_rate=payload.get("output_rate"),
                        image_rate=payload.get("image_rate"),
                        max_image_tokens=payload.get("max_image_tokens", 0),
                        max_output_tokens=payload.get("max_output_tokens", 512),
                        actor="platform_admin",
                        db_path=DB_PATH,
                    )
                elif request_path == "/api/ai-usage/admin/fx-rate":
                    payload = self._read_json(max_size=16_000)
                    result = configure_fx_rate(
                        from_currency=payload.get("from_currency"),
                        to_currency=payload.get("to_currency"),
                        effective_from=payload.get("effective_from"),
                        rate=payload.get("rate"),
                        actor="platform_admin",
                        db_path=DB_PATH,
                    )
                elif request_path == "/api/ai-usage/admin/reconcile":
                    payload = self._read_json(max_size=16_000)
                    result = reconcile_request(
                        payload.get("request_id"),
                        actual_cost=payload.get("actual_cost"),
                        currency=payload.get("currency"),
                        actor="platform_admin",
                        input_tokens=payload.get("input_tokens"),
                        output_tokens=payload.get("output_tokens"),
                        provider_request_id=payload.get("provider_request_id"),
                        db_path=DB_PATH,
                    )
                elif request_path == "/api/ai-usage/admin/reconcile/import":
                    content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    if content_type != "text/csv":
                        raise ValueError("Upload a UTF-8 CSV using Content-Type: text/csv")
                    text = self._read_text()
                    reader = csv.DictReader(io.StringIO(text))
                    required = {"request_id", "actual_cost", "currency"}
                    if not reader.fieldnames or not required.issubset(reader.fieldnames):
                        raise ValueError(
                            "CSV columns must include request_id, actual_cost, and currency"
                        )
                    results = []
                    errors = []
                    for line_number, row in enumerate(reader, start=2):
                        if line_number > 2001:
                            raise ValueError("CSV may contain at most 2000 rows")
                        try:
                            results.append(
                                reconcile_request(
                                    row.get("request_id", ""),
                                    actual_cost=row.get("actual_cost", ""),
                                    currency=row.get("currency", ""),
                                    actor="platform_admin_csv",
                                    input_tokens=(
                                        int(row["input_tokens"])
                                        if (row.get("input_tokens") or "").strip()
                                        else None
                                    ),
                                    output_tokens=(
                                        int(row["output_tokens"])
                                        if (row.get("output_tokens") or "").strip()
                                        else None
                                    ),
                                    provider_request_id=row.get("provider_request_id") or None,
                                    db_path=DB_PATH,
                                )
                            )
                        except (TypeError, ValueError, BudgetError) as error:
                            errors.append({"line": line_number, "error": str(error)})
                    self._send(
                        200 if not errors else 207,
                        {"reconciled": results, "errors": errors},
                    )
                    return
                else:
                    self._send(404, {"error": "Not found"})
                    return
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            except BudgetError as error:
                self._send(409, {"error": str(error), "code": error.code})
                return
            self._send(200, {"result": result})
            return
        if self._handle_onboarding_post(request_path):
            return
        if self._handle_alert_post(request_path):
            return
        if request_path == "/api/chat":
            try:
                payload = self._read_json(max_size=4096)
                question = payload.get("question")
                if not isinstance(question, str) or not question.strip() or len(question) > 1000:
                    raise ValueError("question must contain 1 to 1000 characters")
                language = payload.get("language")
                if language not in {"ar", "fr"}:
                    raise ValueError("language must be ar or fr")
                report_date = date.fromisoformat(payload.get("date", date.today().isoformat()))
                location_id = payload.get("location_id", "main")
                context = _retrieve_chat_context(report_date, location_id)
                answer = _ask_model(
                    question.strip(),
                    language,
                    context,
                    location_id=location_id,
                    db_path=DB_PATH,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            except RuntimeError as error:
                status, payload = _ai_error_response(error)
                self._send(status, payload)
                return
            self._send(
                200,
                {
                    "answer": answer,
                    "sources": context["sources"],
                    "date": report_date.isoformat(),
                    "location_id": location_id,
                },
            )
            return
        if request_path == "/api/ai-sales/config":
            try:
                payload = self._read_json(max_size=64_000)
                config = save_ai_sales_config(
                    payload.get("camera_1_id"),
                    payload.get("camera_2_id"),
                    payload.get("roi_1"),
                    payload.get("roi_2"),
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"config": config})
            return
        if request_path == "/api/camera-calibration":
            try:
                payload = self._read_json(max_size=64_000)
                settings = save_camera_calibration(
                    payload,
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"calibration": settings})
            return
        if request_path == "/api/cameras":
            try:
                payload = self._read_json(max_size=16_384)
                camera = save_camera(payload, DB_PATH)
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"camera": camera})
            return
        if request_path == "/api/cameras/status":
            try:
                payload = self._read_json(max_size=4096)
                status = payload.get("status")
                if status not in {"healthy", "reconnecting", "offline"}:
                    raise ValueError(
                        "status must be healthy, reconnecting, or offline"
                    )
                camera = record_camera_state(
                    payload.get("camera_id"),
                    status,
                    DB_PATH,
                    payload.get("location_id", "main"),
                    payload.get("last_frame_at"),
                )
                evaluate_alerts(DB_PATH, payload.get("location_id", "main"))
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"camera": camera})
            return
        if request_path == "/api/cameras/preview-test":
            try:
                payload = self._read_json(max_size=16_384)
                if (
                    payload.get("source_type") == "dvr_nvr"
                    and not str(payload.get("source_reference") or "").strip()
                    and payload.get("camera_id")
                ):
                    existing = get_camera_source(
                        payload.get("camera_id"),
                        DB_PATH,
                        payload.get("location_id", "main"),
                    )
                    if existing is not None:
                        payload = {
                            **payload,
                            "source_reference": existing.get("source_reference"),
                        }
                source_settings = validate_camera_source(payload)
                from computer_vision.video_source import SharedVideoSource

                source = SharedVideoSource(
                    source_settings["source_type"],
                    source_settings["source"],
                    reconnect_delay=0.25,
                    max_reconnect_delay=0.5,
                )
                try:
                    deadline = monotonic() + 8
                    sequence = 0
                    frame = None
                    while monotonic() < deadline and frame is None:
                        sequence, frame, _, _ = source.read_after(
                            sequence,
                            timeout=min(1.0, max(0.0, deadline - monotonic())),
                        )
                    if frame is None:
                        self._send(
                            422,
                            {
                                "error": (
                                    "No video frame received. Check the stream URL, "
                                    "channel, credentials, codec, and network access."
                                ),
                                "status": source.status,
                                "preview_available": False,
                            },
                        )
                        return
                    import cv2

                    height, width = frame.shape[:2]
                    scale = min(1.0, 960 / max(height, width))
                    if scale < 1:
                        frame = cv2.resize(
                            frame,
                            (max(1, int(width * scale)), max(1, int(height * scale))),
                            interpolation=cv2.INTER_AREA,
                        )
                    ok, encoded = cv2.imencode(
                        ".jpg",
                        frame,
                        [cv2.IMWRITE_JPEG_QUALITY, 65],
                    )
                    if not ok:
                        self._send(422, {
                            "error": "The received frame could not be encoded.",
                            "status": "offline",
                            "preview_available": False,
                        })
                        return
                    self._send(
                        200,
                        {
                            "status": "healthy",
                            "preview_available": True,
                            "frame_base64": base64.b64encode(
                                encoded.tobytes()
                            ).decode("ascii"),
                        },
                    )
                finally:
                    source.close()
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
            except (ImportError, OSError) as error:
                LOGGER.warning("Camera preview test failed: %s", type(error).__name__)
                self._send(
                    503,
                    {
                        "error": "The video backend is unavailable on this computer.",
                        "status": "offline",
                        "preview_available": False,
                    },
                )
            return
        if request_path == "/api/camera-calibration/preview":
            try:
                payload = self._read_json(max_size=5_000_000)
                location_id = payload.get("location_id", "main")
                camera_id = payload.get("camera_id")
                if not isinstance(location_id, str) or not location_id.strip():
                    raise ValueError("location_id is required")
                if not isinstance(camera_id, str) or not camera_id.strip():
                    raise ValueError("camera_id is required")
                status = payload.get("status")
                if status not in {"healthy", "reconnecting"}:
                    raise ValueError("status must be healthy or reconnecting")
                frame_base64 = payload.get("frame_base64")
                if frame_base64 is not None and (
                    not isinstance(frame_base64, str)
                    or len(frame_base64) > 4_000_000
                ):
                    raise ValueError(
                        "frame_base64 must be a string of at most 4 MB"
                    )
                feedback = payload.get("feedback")
                if feedback is not None and not isinstance(feedback, dict):
                    raise ValueError("feedback must be an object")
                captured_at = payload.get("captured_at")
                if captured_at is not None:
                    datetime.fromisoformat(captured_at)
                else:
                    captured_at = datetime.now().astimezone().isoformat(
                        timespec="seconds"
                    )
                with PREVIEW_CACHE_LOCK:
                    now_ts = datetime.now().astimezone().timestamp()
                    for cache_key in list(PREVIEW_CACHE):
                        entry_ts = PREVIEW_CACHE[cache_key].get("captured_ts")
                        if isinstance(entry_ts, (int, float)) and now_ts - entry_ts > PREVIEW_TTL_SECONDS:
                            PREVIEW_CACHE.pop(cache_key, None)
                    if len(PREVIEW_CACHE) >= MAX_PREVIEW_CACHE_ENTRIES and (location_id, camera_id) not in PREVIEW_CACHE:
                        oldest_key = next(iter(PREVIEW_CACHE))
                        PREVIEW_CACHE.pop(oldest_key, None)
                    PREVIEW_CACHE[(location_id, camera_id)] = {
                        "status": status,
                        "captured_at": captured_at,
                        "captured_ts": now_ts,
                        "frame_base64": frame_base64,
                        "feedback": feedback,
                    }
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"saved": True})
            return
        if request_path == "/api/ai-sales/catalog/import":
            try:
                payload = self._read_json(max_size=1_000_000)
                result = import_ai_sales_catalog(
                    payload.get("products"),
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"imported": result})
            return
        if request_path == "/api/ai-sales/monitor/start":
            try:
                payload = self._read_json()
                session = start_ai_sales_session(
                    payload.get("date", date.today().isoformat()),
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"session": session})
            return
        if request_path == "/api/ai-sales/monitor/pause":
            try:
                payload = self._read_json()
                session = pause_ai_sales_session(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"session": session})
            return
        if request_path == "/api/ai-sales/heartbeat":
            try:
                payload = self._read_json()
                heartbeat = record_ai_sales_heartbeat(
                    payload.get("camera_id"),
                    DB_PATH,
                    payload.get("location_id", "main"),
                    payload.get("seen_at"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"heartbeat": heartbeat})
            return
        if request_path == "/api/ai-sales/camera-health":
            try:
                payload = self._read_json()
                health = record_ai_sales_camera_health(
                    payload.get("camera_id"),
                    payload.get("status"),
                    payload.get("device_index"),
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"health": health})
            return
        if request_path == "/api/ai-sales/events":
            try:
                payload = self._read_json(max_size=5_000_000)
                observations = payload.get("observations", [])
                if not isinstance(observations, list):
                    raise ValueError("observations must be a list")
                frame_base64 = payload.get("frame_base64")
                if frame_base64 is not None and (
                    not isinstance(frame_base64, str)
                    or len(frame_base64) > 4_000_000
                ):
                    raise ValueError("frame_base64 must be a string of at most 4 MB")
                result = process_ai_sales_event(
                    camera_id=payload.get("camera_id"),
                    observed_at=payload.get("observed_at", date.today().isoformat()),
                    observations=observations,
                    frame_base64=frame_base64,
                    location_id=payload.get("location_id", "main"),
                    db_path=DB_PATH,
                    transaction_id=payload.get("transaction_id"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            if result.get("error"):
                error_code = result.get("error_code")
                error_status = (
                    429
                    if error_code == "optional_ai_paused"
                    else 402
                    if error_code in {
                        "cafe_budget_exhausted",
                        "platform_budget_exhausted",
                    }
                    else 503
                )
                self._send(error_status, result)
                return
            self._send(200, result)
            return
        if request_path == "/api/ai-sales/review":
            try:
                payload = self._read_json()
                result = review_ai_sales_event(
                    payload.get("event_id"),
                    payload.get("review_status"),
                    DB_PATH,
                    payload.get("location_id", "main"),
                    product_id=payload.get("product_id"),
                    quantity=payload.get("quantity"),
                )
                evaluate_alerts(
                    DB_PATH,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"event": result})
            return
        if request_path == "/api/sales/filter":
            try:
                payload = self._read_json(max_size=4096)
                question = payload.get("question")
                if (
                    not isinstance(question, str)
                    or not question.strip()
                    or len(question) > 1000
                ):
                    raise ValueError("question must contain 1 to 1000 characters")
                language = payload.get("language")
                if language not in {"ar", "fr"}:
                    raise ValueError("language must be ar or fr")
                report_date = date.fromisoformat(
                    payload.get("date", date.today().isoformat())
                )
                location_id = payload.get("location_id", "main")
                context = {
                    "sales": build_sales_report(
                        report_date,
                        DB_PATH,
                        location_id,
                    )
                }
                matches = _ask_sales_filter(
                    question.strip(),
                    language,
                    context,
                    location_id=location_id,
                    db_path=DB_PATH,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            except RuntimeError as error:
                status, response_payload = _ai_error_response(error)
                self._send(status, response_payload)
                return
            self._send(
                200,
                {
                    "matches": matches,
                    "date": report_date.isoformat(),
                    "location_id": location_id,
                },
            )
            return
        if self._handle_sales_post(request_path):
            return
        if request_path == "/api/cafes":
            try:
                payload = self._read_json()
                cafe = create_cafe(
                    payload.get("name"),
                    payload.get("first_location_name"),
                    DB_PATH,
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(201, {"cafe": cafe})
            return
        path_parts = request_path.strip("/").split("/")
        if (
            len(path_parts) == 4
            and path_parts[0] == "api"
            and path_parts[1] == "cafes"
            and path_parts[3] == "plan"
        ):
            try:
                payload = self._read_json()
                subscription = set_cafe_plan(
                    path_parts[2],
                    payload.get("plan"),
                    DB_PATH,
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"subscription": subscription})
            return
        if request_path == "/api/locations":
            try:
                payload = self._read_json()
                location = create_location(
                    payload.get("cafe_id"),
                    payload.get("name"),
                    DB_PATH,
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(201, {"location": location})
            return
        if self._handle_finance_post(request_path):
            return
        if self._handle_occupancy_post(request_path):
            return
        self._send(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        request = urlsplit(self.path)
        if auth_required() and not request_has_session(
            self.headers.get("Cookie")
        ):
            self._send(401, {"error": "Sign in to access cafe data."})
            return
        if request.path == "/api/cameras":
            query = parse_qs(request.query)
            location_id = query.get("location_id", ["main"])[0]
            camera_id = query.get("camera_id", [None])[0]
            if not camera_id:
                self._send(400, {"error": "camera_id is required"})
                return
            try:
                camera = set_camera_enabled(
                    camera_id,
                    False,
                    DB_PATH,
                    location_id,
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return
            self._send(200, {"camera": camera})
            return
        if request.path != "/api/camera-calibration":
            self._send(404, {"error": "Not found"})
            return
        query = parse_qs(request.query)
        location_id = query.get("location_id", ["main"])[0]
        camera_id = query.get("camera_id", [None])[0]
        if not camera_id:
            self._send(400, {"error": "camera_id is required"})
            return
        try:
            deleted = delete_camera_calibration(
                camera_id,
                DB_PATH,
                location_id,
            )
        except ValueError as error:
            self._send(400, {"error": str(error)})
            return
        self._send(200, {"deleted": deleted})

    def log_message(self, format: str, *args: object) -> None:
        LOGGER.info("%s - %s", self.address_string(), format % args)


def serve(port: int = 8000) -> None:
    init_db(DB_PATH)
    host = "0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1"
    server = ThreadingHTTPServer((host, port), CafeRequestHandler)
    LOGGER.info("Dashboard and API available at http://127.0.0.1:%s", port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("Stopping dashboard server")
    finally:
        server.server_close()


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Run the local cafe dashboard.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve(args.port)


if __name__ == "__main__":
    main()
