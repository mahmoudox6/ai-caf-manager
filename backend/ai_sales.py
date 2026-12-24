from datetime import date, datetime
import json
from pathlib import Path

from backend.ai_provider import get_model_status, request_model
from database.cameras import camera_has_purpose
from database.local_db import (
    DB_PATH,
    get_ai_sales_state,
    get_sale_products,
    save_ai_sales_event,
)
from reports.daily_report import build_financial_report


def _validate_ai_events(
    payload: object,
    catalog_ids: set[str],
    valid_transaction_ids: set[str],
) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise RuntimeError("The AI Sales LLM returned invalid JSON.")
    events: list[dict] = []
    for item in payload["events"]:
        if not isinstance(item, dict):
            raise RuntimeError("The AI Sales LLM returned an invalid event.")
        product_id = item.get("product_id")
        if product_id is not None and (
            not isinstance(product_id, str) or product_id not in catalog_ids
        ):
            product_id = None
        quantity = item.get("quantity")
        confidence = item.get("confidence")
        event_type = item.get("event_type")
        needs_review = item.get("needs_review")
        duplicate_of_transaction_id = item.get(
            "duplicate_of_transaction_id"
        )
        if (
            type(quantity) is not int
            or quantity <= 0
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or confidence < 0
            or confidence > 1
            or event_type not in {"counter_exit", "counter_return"}
            or type(needs_review) is not bool
        ):
            raise RuntimeError("The AI Sales LLM returned an invalid event.")
        if duplicate_of_transaction_id is not None and (
            not isinstance(duplicate_of_transaction_id, str)
            or duplicate_of_transaction_id not in valid_transaction_ids
        ):
            duplicate_of_transaction_id = None
        events.append(
            {
                "product_id": product_id,
                "quantity": quantity,
                "confidence": float(confidence),
                "event_type": event_type,
                "needs_review": needs_review or product_id is None,
                "duplicate_of_transaction_id": duplicate_of_transaction_id,
            }
        )
    return events


def ask_ai_sales_llm(
    *,
    catalog: list[dict],
    camera_id: str,
    observed_at: str,
    observations: list[dict],
    recent_observations: list[dict],
    valid_transaction_ids: set[str],
    frame_base64: str | None = None,
    location_id: str = "main",
    transaction_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict]:
    catalog_ids = {product["product_id"] for product in catalog}
    system_content = (
        "You analyze cafe counter observations. Use only the provided active "
        "product catalog. Never invent a product or price. Return only JSON "
        "with an events array. Each event has product_id, quantity, confidence, "
        "event_type, and needs_review. event_type is counter_exit or "
        "counter_return. If evidence is insufficient or a product is unknown, "
        "use product_id null and needs_review true. Use recent observations "
        "to remove duplicates. When an event repeats a recent transaction, "
        "return duplicate_of_transaction_id from that recent observation. "
        "Never perform arithmetic."
    )
    user_content = {
        "active_catalog": [
            {
                "product_id": product["product_id"],
                "name": product["name"],
                "category": product["category"],
                "price_cents": product["unit_price_cents"],
            }
            for product in catalog
        ],
        "camera_id": camera_id,
        "observed_at": observed_at,
        "observations": observations,
        "recent_observations": recent_observations,
        "valid_transaction_ids": sorted(valid_transaction_ids),
    }
    content: list[dict] = [
        {
            "type": "text",
            "text": json.dumps(user_content, ensure_ascii=False),
        }
    ]
    if frame_base64:
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{frame_base64}",
                },
            }
        )
    message = request_model(
        feature="ai_sales",
        location_id=location_id,
        max_output_tokens=256,
        json_only=True,
        idempotency_key=transaction_id,
        db_path=db_path,
        messages=[
            {"role": "system", "content": system_content},
            {"role": "user", "content": content},
        ],
    )
    try:
        parsed = json.loads(message)
    except json.JSONDecodeError as error:
        raise RuntimeError("DeepSeek returned invalid AI Sales JSON.") from error
    return _validate_ai_events(
        parsed,
        catalog_ids,
        valid_transaction_ids,
    )


def process_ai_sales_event(
    *,
    camera_id: str,
    observed_at: datetime | str,
    observations: list[dict],
    frame_base64: str | None,
    location_id: str,
    db_path: str | Path | None = None,
    transaction_id: str | None = None,
) -> dict:
    selected_at = (
        observed_at.isoformat(timespec="seconds")
        if isinstance(observed_at, datetime)
        else observed_at
    )
    state = get_ai_sales_state(
        selected_at[:10],
        db_path,
        location_id,
        event_limit=10,
    )
    session = state["session"]
    if session is None or session["status"] != "active":
        raise ValueError("Start AI Sales Monitor before processing camera events")
    config = state["config"]
    if config is None or (
        camera_id not in {config["camera_1_id"], config["camera_2_id"]}
        and not camera_has_purpose(
            camera_id,
            "ai_sales",
            db_path,
            location_id,
        )
    ):
        raise ValueError("camera_id is not selected for AI Sales Monitor")
    catalog = get_sale_products(db_path, location_id)
    if not catalog:
        raise ValueError("The active product catalog is empty")

    recent_observations = [
        {
            "camera_id": event["camera_id"],
            "event_type": event["event_type"],
            "product_id": event["product_id"],
            "quantity": event["quantity"],
            "observed_at": event["observed_at"],
            "needs_review": event["needs_review"],
            "transaction_id": event["transaction_id"],
        }
        for event in state["events"][:10]
    ]
    raw_observation = {
        "camera_id": camera_id,
        "observed_at": selected_at,
        "observations": observations,
    }
    detected_event_type = next(
        (
            observation.get("detected_event_type")
            for observation in observations
            if isinstance(observation, dict)
            and observation.get("detected_event_type")
            in {"counter_exit", "counter_return"}
        ),
        "counter_exit",
    )
    try:
        ai_events = ask_ai_sales_llm(
            catalog=catalog,
            camera_id=camera_id,
            observed_at=selected_at,
            observations=observations,
            recent_observations=recent_observations,
            valid_transaction_ids={
                event["transaction_id"]
                for event in state["events"]
                if event["transaction_id"]
            },
            frame_base64=frame_base64,
            location_id=location_id,
            transaction_id=transaction_id,
            db_path=db_path,
        )
    except RuntimeError as error:
        saved = save_ai_sales_event(
            camera_id,
            detected_event_type,
            selected_at,
            1,
            0.0,
            True,
            raw_observation,
            {"error": str(error)},
            db_path,
            location_id,
            session_id=session["id"],
            transaction_id=transaction_id,
        )
        return {
            "events": [saved],
            "error": str(error),
            "error_code": getattr(error, "code", "ai_sales_processing_error"),
            "saved_for_review": True,
        }

    saved_events = []
    for event_index, event in enumerate(ai_events):
        event_transaction_id = (
            transaction_id
            if transaction_id is not None and event_index == 0
            else (
                f"{transaction_id}-{event_index}"
                if transaction_id is not None
                else None
            )
        )
        saved_events.append(
            save_ai_sales_event(
                camera_id,
                event["event_type"],
                selected_at,
                event["quantity"],
                event["confidence"],
                event["needs_review"],
                raw_observation,
                event,
                db_path,
                location_id,
                product_id=event["product_id"],
                session_id=session["id"],
                transaction_id=event_transaction_id,
                duplicate_of_transaction_id=event[
                    "duplicate_of_transaction_id"
                ],
            )
        )
    return {
        "events": saved_events,
        "error": None,
        "saved_for_review": any(
            event["needs_review"] for event in saved_events
        ),
    }


def build_ai_sales_report(
    report_date: date | str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    selected_date = (
        date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    state = get_ai_sales_state(selected_date, db_path, location_id)
    catalog = get_sale_products(db_path, location_id)
    finance = build_financial_report(selected_date, db_path, location_id)

    now = datetime.now().astimezone()
    heartbeat_map = {
        heartbeat["camera_id"]: heartbeat["seen_at"]
        for heartbeat in state["heartbeats"]
    }
    health_map = {
        health["camera_id"]: health
        for health in state["camera_health"]
    }
    session = state["session"]
    config = state["config"]
    configured_camera_ids = {
        health["camera_id"] for health in state["camera_health"]
    }
    if not configured_camera_ids and config is not None:
        configured_camera_ids = {
            config["camera_1_id"],
            config["camera_2_id"],
        }
    camera_health: list[dict] = []
    if config is None:
        monitoring_status = "offline"
    elif session is None or session["status"] == "paused":
        monitoring_status = "paused"
        camera_health = [
            {
                "camera_id": camera_id,
                "status": "offline",
                "updated_at": None,
            }
            for camera_id in configured_camera_ids
        ]
    elif session["status"] == "active":
        camera_live = []
        for camera_id in configured_camera_ids:
            seen_at = heartbeat_map.get(camera_id)
            if seen_at is None:
                camera_live.append(False)
                health = health_map.get(camera_id)
                camera_health.append(
                    {
                        "camera_id": camera_id,
                        "status": health["status"] if health is not None else "offline",
                        "updated_at": (
                            health["updated_at"] if health is not None else None
                        ),
                    }
                )
                continue
            try:
                live = (
                    (now - datetime.fromisoformat(seen_at)).total_seconds() <= 90
                )
                camera_live.append(live)
                health = health_map.get(camera_id)
                health_status = (
                    health["status"]
                    if health is not None
                    else "healthy" if live else "offline"
                )
                camera_health.append(
                    {
                        "camera_id": camera_id,
                        "status": (
                            "offline"
                            if not live and health_status == "healthy"
                            else health_status
                        ),
                        "updated_at": (
                            health["updated_at"] if health is not None else seen_at
                        ),
                    }
                )
            except ValueError:
                camera_live.append(False)
                camera_health.append(
                    {
                        "camera_id": camera_id,
                        "status": "offline",
                        "updated_at": None,
                    }
                )
        monitoring_status = "active" if all(camera_live) else "offline"
    else:
        monitoring_status = "offline"

    product_totals: dict[str, dict] = {}
    hourly = [
        {
            "hour": f"{hour:02d}:00",
            "detected": 0,
            "returned": 0,
        }
        for hour in range(24)
    ]
    for event in state["events"]:
        if event["needs_review"] or event["review_status"] == "rejected":
            continue
        product_id = event["product_id"]
        key = product_id or "unknown"
        if key not in product_totals:
            product_totals[key] = {
                "product_id": product_id,
                "product_name": event["product_name"] or "Produit non reconnu",
                "category": "",
                "quantity_detected": 0,
                "quantity_returned": 0,
                "net_quantity": 0,
                "unit_price_cents": event["unit_price_cents"],
                "total_cents": 0,
                "confidence": event["confidence"],
                "needs_review": False,
            }
        item = product_totals[key]
        if event["event_type"] == "counter_exit":
            item["quantity_detected"] += event["quantity"]
            item["net_quantity"] += event["quantity"]
            hourly[datetime.fromisoformat(event["observed_at"]).hour]["detected"] += (
                event["quantity"]
            )
        else:
            item["quantity_returned"] += event["quantity"]
            item["net_quantity"] -= event["quantity"]
            hourly[datetime.fromisoformat(event["observed_at"]).hour]["returned"] += (
                event["quantity"]
            )
        item["confidence"] = max(item["confidence"], event["confidence"])
        item["total_cents"] = max(0, item["net_quantity"]) * item[
            "unit_price_cents"
        ]

    for product in catalog:
        if product["product_id"] not in product_totals:
            continue
        product_totals[product["product_id"]]["category"] = product["category"]

    product_breakdown = sorted(
        product_totals.values(),
        key=lambda item: (
            -item["net_quantity"],
            item["product_name"].casefold(),
        ),
    )
    most_sold = product_breakdown[0] if product_breakdown else None
    return {
        "date": selected_date.isoformat(),
        "location_id": location_id,
        "monitoring_status": monitoring_status,
        "configured": config is not None,
        "llm_configured": bool(get_model_status()["vision_configured"]),
        "camera_1": config["camera_1_id"] if config else None,
        "camera_2": config["camera_2_id"] if config else None,
        "roi_1": config["roi_1"] if config else [],
        "roi_2": config["roi_2"] if config else [],
        "session": session,
        "camera_health": camera_health,
        "catalog": catalog,
        "kpis": {
            "detected_products": state["aggregate"]["detected_quantity"],
            "confirmed_sales": (
                finance["completed_orders"] if state["pos_available"] else None
            ),
            "estimated_revenue_cents": state["aggregate"][
                "estimated_revenue_cents"
            ],
            "most_sold_product": most_sold["product_name"] if most_sold else None,
            "review_items": state["aggregate"]["review_count"],
        },
        "hourly": hourly,
        "product_breakdown": product_breakdown,
        "events": state["events"],
        "pos_available": state["pos_available"],
    }
