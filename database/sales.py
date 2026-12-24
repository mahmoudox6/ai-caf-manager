from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

from database.core import (
    _connection,
    _day_bounds,
    _required_text,
    _timestamp,
    _validate_location,
    _validate_roi,
)
from database.pos import _nonnegative_cents


def _is_ai_sales_camera(
    connection: sqlite3.Connection,
    location_id: str,
    camera_id: str,
) -> bool:
    source = connection.execute(
        """
        SELECT purpose, enabled FROM camera_sources
        WHERE location_id = ? AND camera_id = ?
        """,
        (location_id, camera_id),
    ).fetchone()
    if source is not None:
        return source[0] == "ai_sales" and bool(source[1])

    config = connection.execute(
        """
        SELECT camera_1_id, camera_2_id
        FROM ai_sales_camera_config WHERE location_id = ?
        """,
        (location_id,),
    ).fetchone()
    return (
        camera_id in {"camera-1", "camera-2"}
        or config is not None and camera_id in {config[0], config[1]}
    )


def create_sale_product(
    name: str,
    category: str,
    unit_price_cents: int,
    db_path: str | Path | None = None,
    location_id: str = "main",
    *,
    product_id: str | None = None,
    active: bool = True,
    reference_images: list[str] | None = None,
) -> dict:
    name = _required_text(name, "product name", 128)
    category = _required_text(category, "product category", 64)
    unit_price_cents = _nonnegative_cents(
        unit_price_cents, "unit_price_cents"
    )
    product_id = (
        _required_text(product_id, "product_id", 128)
        if product_id is not None
        else f"product-{uuid4().hex}"
    )
    if type(active) is not bool:
        raise ValueError("active must be a boolean")
    if reference_images is not None and (
        not isinstance(reference_images, list)
        or any(not isinstance(item, str) or not item.strip() for item in reference_images)
    ):
        raise ValueError("reference_images must be a list of non-empty strings")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        existing = connection.execute(
            """
            SELECT 1 FROM sale_products
            WHERE location_id = ? AND name = ?
            """,
            (location_id, name),
        ).fetchone()
        if existing is not None:
            raise ValueError("A product with this name already exists for the location")
        connection.execute(
            """
            INSERT INTO sale_products (
                product_id, location_id, name, category, unit_price_cents,
                active, reference_images, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                location_id,
                name,
                category,
                unit_price_cents,
                1 if active else 0,
                json.dumps(reference_images or [], ensure_ascii=False),
                timestamp,
            ),
        )
    return {
        "product_id": product_id,
        "location_id": location_id,
        "name": name,
        "category": category,
        "unit_price_cents": unit_price_cents,
        "active": active,
        "reference_images": reference_images or [],
        "created_at": timestamp,
    }


def get_sale_products(
    db_path: str | Path | None = None,
    location_id: str = "main",
    *,
    include_inactive: bool = False,
) -> list[dict]:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        rows = connection.execute(
            """
            SELECT product_id, location_id, name, category, unit_price_cents,
                   active, reference_images, created_at
            FROM sale_products
            WHERE location_id = ? AND (? = 1 OR active = 1)
            ORDER BY name, product_id
            """,
            (location_id, 1 if include_inactive else 0),
        ).fetchall()
    return [
        {
            "product_id": row[0],
            "location_id": row[1],
            "name": row[2],
            "category": row[3],
            "unit_price_cents": row[4],
            "active": bool(row[5]),
            "reference_images": json.loads(row[6]),
            "created_at": row[7],
        }
        for row in rows
    ]


def import_ai_sales_catalog(
    products: object,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    if not isinstance(products, list) or len(products) > 500:
        raise ValueError("products must be a list with at most 500 items")
    normalized: list[dict] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for item in products:
        if not isinstance(item, dict):
            raise ValueError("Every catalog item must be an object")
        product_id = _required_text(item.get("id"), "catalog product id", 128)
        name = _required_text(item.get("name"), "catalog product name", 128)
        category = _required_text(item.get("category"), "catalog category", 64)
        price_cents = _nonnegative_cents(
            item.get("price_cents"), "catalog price_cents"
        )
        active = item.get("active", True)
        reference_images = item.get("reference_images", [])
        if type(active) is not bool:
            raise ValueError("Catalog active values must be booleans")
        if (
            not isinstance(reference_images, list)
            or any(
                not isinstance(image, str) or not image.strip()
                for image in reference_images
            )
        ):
            raise ValueError(
                "Catalog reference_images must be a list of non-empty strings"
            )
        normalized_name = name.casefold()
        if product_id in seen_ids or normalized_name in seen_names:
            raise ValueError("Catalog product IDs and names must be unique")
        seen_ids.add(product_id)
        seen_names.add(normalized_name)
        normalized.append(
            {
                "product_id": product_id,
                "name": name,
                "category": category,
                "unit_price_cents": price_cents,
                "active": active,
                "reference_images": reference_images,
            }
        )

    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        existing_names = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT product_id, name FROM sale_products WHERE location_id = ?",
                (location_id,),
            )
        }
        for item in normalized:
            conflicting = next(
                (
                    existing_id
                    for existing_id, existing_name in existing_names.items()
                    if existing_name.casefold() == item["name"].casefold()
                    and existing_id != item["product_id"]
                ),
                None,
            )
            if conflicting is not None:
                raise ValueError(
                    f"Catalog name already belongs to a different product: {item['name']}"
                )
            connection.execute(
                """
                INSERT INTO sale_products (
                    product_id, location_id, name, category, unit_price_cents,
                    active, reference_images, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    unit_price_cents = excluded.unit_price_cents,
                    active = excluded.active,
                    reference_images = excluded.reference_images
                """,
                (
                    item["product_id"],
                    location_id,
                    item["name"],
                    item["category"],
                    item["unit_price_cents"],
                    1 if item["active"] else 0,
                    json.dumps(item["reference_images"], ensure_ascii=False),
                    timestamp,
                ),
            )
        provided_ids = {item["product_id"] for item in normalized}
        connection.execute(
            """
            UPDATE sale_products
            SET active = 0
            WHERE location_id = ? AND product_id NOT IN (
                SELECT value FROM json_each(?)
            )
            """,
            (location_id, json.dumps(list(provided_ids))),
        )
    return {
        "location_id": location_id,
        "imported": len(normalized),
        "active": sum(1 for item in normalized if item["active"]),
    }


def save_ai_sales_config(
    camera_1_id: str,
    camera_2_id: str,
    roi_1: object,
    roi_2: object,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    camera_1_id = _required_text(camera_1_id, "camera_1_id", 128)
    camera_2_id = _required_text(camera_2_id, "camera_2_id", 128)
    normalized_roi_1 = _validate_roi(roi_1, "roi_1")
    normalized_roi_2 = _validate_roi(roi_2, "roi_2")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        if not (
            _is_ai_sales_camera(connection, location_id, camera_1_id)
            and _is_ai_sales_camera(connection, location_id, camera_2_id)
        ):
            raise ValueError(
                "Select two enabled cameras assigned to AI sales monitoring"
            )
        connection.execute(
            """
            INSERT INTO ai_sales_camera_config (
                location_id, camera_1_id, camera_2_id, roi_1, roi_2, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(location_id) DO UPDATE SET
                camera_1_id = excluded.camera_1_id,
                camera_2_id = excluded.camera_2_id,
                roi_1 = excluded.roi_1,
                roi_2 = excluded.roi_2,
                updated_at = excluded.updated_at
            """,
            (
                location_id,
                camera_1_id,
                camera_2_id,
                json.dumps(normalized_roi_1),
                json.dumps(normalized_roi_2),
                timestamp,
            ),
        )
    return {
        "location_id": location_id,
        "camera_1_id": camera_1_id,
        "camera_2_id": camera_2_id,
        "roi_1": normalized_roi_1,
        "roi_2": normalized_roi_2,
        "updated_at": timestamp,
    }


def get_ai_sales_config(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict | None:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT camera_1_id, camera_2_id, roi_1, roi_2, updated_at
            FROM ai_sales_camera_config WHERE location_id = ?
            """,
            (location_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "location_id": location_id,
        "camera_1_id": row[0],
        "camera_2_id": row[1],
        "roi_1": json.loads(row[2]),
        "roi_2": json.loads(row[3]),
        "updated_at": row[4],
    }


def start_ai_sales_session(
    business_date: date | str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    selected_date = (
        date.fromisoformat(business_date)
        if isinstance(business_date, str)
        else business_date
    )
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        config = connection.execute(
            """
            SELECT camera_1_id, camera_2_id
            FROM ai_sales_camera_config WHERE location_id = ?
            """,
            (location_id,),
        ).fetchone()
        if config is None:
            configured_cameras = connection.execute(
                """
                SELECT camera_id FROM camera_sources
                WHERE location_id = ? AND enabled = 1 AND purpose = 'ai_sales'
                ORDER BY camera_id LIMIT 2
                """,
                (location_id,),
            ).fetchall()
            if not configured_cameras:
                raise ValueError("Configure AI sales cameras before starting monitoring")
            camera_1_id = configured_cameras[0][0]
            camera_2_id = (
                configured_cameras[1][0]
                if len(configured_cameras) > 1
                else camera_1_id
            )
            config = (camera_1_id, camera_2_id)
        connection.execute(
            """
            UPDATE ai_sales_sessions
            SET status = 'paused', updated_at = ?, ended_at = ?
            WHERE location_id = ? AND status = 'active'
            """,
            (timestamp, timestamp, location_id),
        )
        cursor = connection.execute(
            """
            INSERT INTO ai_sales_sessions (
                location_id, business_date, status, camera_1_id, camera_2_id,
                started_at, updated_at, ended_at
            ) VALUES (?, ?, 'active', ?, ?, ?, ?, NULL)
            """,
            (
                location_id,
                selected_date.isoformat(),
                config[0],
                config[1],
                timestamp,
                timestamp,
            ),
        )
    return {
        "id": cursor.lastrowid,
        "location_id": location_id,
        "business_date": selected_date.isoformat(),
        "status": "active",
        "camera_1_id": config[0],
        "camera_2_id": config[1],
        "started_at": timestamp,
        "updated_at": timestamp,
    }


def pause_ai_sales_session(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT id, business_date, camera_1_id, camera_2_id, started_at
            FROM ai_sales_sessions
            WHERE location_id = ? AND status = 'active'
            ORDER BY updated_at DESC, id DESC LIMIT 1
            """,
            (location_id,),
        ).fetchone()
        if row is None:
            return {
                "location_id": location_id,
                "status": "paused",
                "updated_at": timestamp,
            }
        connection.execute(
            """
            UPDATE ai_sales_sessions
            SET status = 'paused', updated_at = ?, ended_at = ?
            WHERE id = ?
            """,
            (timestamp, timestamp, row[0]),
        )
    return {
        "id": row[0],
        "location_id": location_id,
        "business_date": row[1],
        "status": "paused",
        "camera_1_id": row[2],
        "camera_2_id": row[3],
        "started_at": row[4],
        "updated_at": timestamp,
    }


def record_ai_sales_heartbeat(
    camera_id: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
    seen_at: datetime | str | None = None,
) -> dict:
    camera_id = _required_text(camera_id, "camera_id", 128)
    timestamp = _timestamp(seen_at)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        if not _is_ai_sales_camera(connection, location_id, camera_id):
            raise ValueError("camera_id is not selected for AI Sales Monitor")
        connection.execute(
            """
            INSERT INTO ai_sales_camera_heartbeats (
                location_id, camera_id, seen_at
            ) VALUES (?, ?, ?)
            ON CONFLICT(location_id, camera_id) DO UPDATE SET seen_at = excluded.seen_at
            """,
            (location_id, camera_id, timestamp),
        )
    return {
        "location_id": location_id,
        "camera_id": camera_id,
        "seen_at": timestamp,
    }


def record_ai_sales_camera_health(
    camera_id: str,
    status: str,
    device_index: int | None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    camera_id = _required_text(camera_id, "camera_id", 128)
    if status not in {"healthy", "reconnecting", "offline"}:
        raise ValueError("status must be healthy, reconnecting, or offline")
    if device_index is not None and (
        type(device_index) is not int or device_index < 0
    ):
        raise ValueError("device_index must be a non-negative integer or null")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        if not _is_ai_sales_camera(connection, location_id, camera_id):
            raise ValueError("camera_id is not selected for AI Sales Monitor")
        connection.execute(
            """
            INSERT INTO ai_sales_camera_health (
                location_id, camera_id, status, device_index, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(location_id, camera_id) DO UPDATE SET
                status = excluded.status,
                device_index = excluded.device_index,
                updated_at = excluded.updated_at
            """,
            (location_id, camera_id, status, device_index, timestamp),
        )
        connection.execute(
            """
            UPDATE camera_sources
            SET connection_status = ?,
                last_frame_at = CASE
                    WHEN ? = 'healthy' THEN ?
                    ELSE last_frame_at
                END,
                updated_at = ?
            WHERE location_id = ? AND camera_id = ?
            """,
            (
                status if status != "offline" else "offline",
                status,
                timestamp,
                timestamp,
                location_id,
                camera_id,
            ),
        )
    return {
        "location_id": location_id,
        "camera_id": camera_id,
        "status": status,
        "device_index": device_index,
        "updated_at": timestamp,
    }


def _increment_ai_sales_daily_aggregate(
    connection: sqlite3.Connection,
    location_id: str,
    business_date: str,
    *,
    event_type: str,
    quantity: int,
    unit_price_cents: int,
    needs_review: bool,
    review_status: str,
    review_delta: int | None = None,
) -> None:
    detected_delta = 0
    return_delta = 0
    revenue_delta = 0
    if review_delta is None:
        review_delta = 1 if needs_review or review_status == "rejected" else 0
    if not needs_review and review_status != "rejected":
        if event_type == "counter_exit":
            detected_delta = quantity
            revenue_delta = quantity * unit_price_cents
        else:
            return_delta = quantity
            revenue_delta = -(quantity * unit_price_cents)
    timestamp = _timestamp()
    connection.execute(
        """
        INSERT INTO ai_sales_daily_aggregates (
            location_id, business_date, detected_quantity, return_quantity,
            estimated_revenue_cents, review_count, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(location_id, business_date) DO UPDATE SET
            detected_quantity = detected_quantity + excluded.detected_quantity,
            return_quantity = return_quantity + excluded.return_quantity,
            estimated_revenue_cents = MAX(
                0,
                estimated_revenue_cents + excluded.estimated_revenue_cents
            ),
            review_count = review_count + excluded.review_count,
            updated_at = excluded.updated_at
        """,
        (
            location_id,
            business_date,
            detected_delta,
            return_delta,
            revenue_delta,
            review_delta,
            timestamp,
        ),
    )


def save_ai_sales_event(
    camera_id: str,
    event_type: str,
    observed_at: datetime | str,
    quantity: int,
    confidence: float,
    needs_review: bool,
    raw_observation: object,
    ai_response: object,
    db_path: str | Path | None = None,
    location_id: str = "main",
    product_id: str | None = None,
    session_id: int | None = None,
    transaction_id: str | None = None,
    duplicate_of_transaction_id: str | None = None,
) -> dict:
    camera_id = _required_text(camera_id, "camera_id", 128)
    if event_type not in {"counter_exit", "counter_return"}:
        raise ValueError("event_type must be counter_exit or counter_return")
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity must be a positive integer")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or confidence < 0
        or confidence > 1
    ):
        raise ValueError("confidence must be between 0 and 1")
    if type(needs_review) is not bool:
        raise ValueError("needs_review must be a boolean")
    timestamp = _timestamp(observed_at)
    transaction_id = (
        _required_text(transaction_id, "transaction_id", 128)
        if transaction_id is not None
        else f"sale-{uuid4().hex}"
    )
    if duplicate_of_transaction_id is not None:
        duplicate_of_transaction_id = _required_text(
            duplicate_of_transaction_id,
            "duplicate_of_transaction_id",
            128,
        )
    raw_json = json.dumps(raw_observation, ensure_ascii=False)
    response_json = json.dumps(ai_response, ensure_ascii=False)
    dedupe_key = sha256(
        f"{location_id}:{camera_id}:{transaction_id}:{event_type}:{raw_json}".encode(
            "utf-8"
        )
    ).hexdigest()

    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        if not _is_ai_sales_camera(connection, location_id, camera_id):
            raise ValueError("camera_id is not selected for AI Sales Monitor")

        if session_id is not None:
            session = connection.execute(
                """
                SELECT status FROM ai_sales_sessions
                WHERE id = ? AND location_id = ?
                """,
                (session_id, location_id),
            ).fetchone()
            if session is None or session[0] != "active":
                raise ValueError("The selected monitoring session is not active")

        unit_price_cents = 0
        if product_id is not None:
            product_id = _required_text(product_id, "product_id", 128)
            product = connection.execute(
                """
                SELECT unit_price_cents
                FROM sale_products
                WHERE product_id = ? AND location_id = ? AND active = 1
                """,
                (product_id, location_id),
            ).fetchone()
            if product is None:
                raise ValueError("Unknown active product_id for the selected location")
            unit_price_cents = int(product[0])

        if duplicate_of_transaction_id is not None:
            existing = connection.execute(
                """
                SELECT id, product_id, quantity, confidence, needs_review,
                       review_status, observed_at
                FROM ai_sales_events
                WHERE location_id = ? AND transaction_id = ?
                """,
                (location_id, duplicate_of_transaction_id),
            ).fetchone()
            if existing is not None:
                return {
                    "duplicate": True,
                    "id": existing[0],
                    "product_id": existing[1],
                    "quantity": existing[2],
                    "confidence": existing[3],
                    "needs_review": bool(existing[4]),
                    "review_status": existing[5],
                    "observed_at": existing[6],
                    "transaction_id": duplicate_of_transaction_id,
                }

        existing = connection.execute(
            """
            SELECT id, product_id, quantity, confidence, needs_review,
                   review_status, observed_at
            FROM ai_sales_events
            WHERE location_id = ? AND transaction_id = ?
            """,
            (location_id, transaction_id),
        ).fetchone()
        if existing is not None:
            return {
                "duplicate": True,
                "id": existing[0],
                "product_id": existing[1],
                "quantity": existing[2],
                "confidence": existing[3],
                "needs_review": bool(existing[4]),
                "review_status": existing[5],
                "observed_at": existing[6],
                "transaction_id": transaction_id,
            }

        total_cents = quantity * unit_price_cents
        cursor = connection.execute(
            """
            INSERT INTO ai_sales_events (
                location_id, session_id, camera_id, event_type, observed_at,
                product_id, quantity, unit_price_cents, total_cents, confidence,
                needs_review, review_status, raw_observation, ai_response,
                dedupe_key, transaction_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                location_id,
                session_id,
                camera_id,
                event_type,
                timestamp,
                product_id,
                quantity,
                unit_price_cents,
                total_cents,
                float(confidence),
                1 if needs_review else 0,
                "pending" if needs_review else "confirmed",
                raw_json,
                response_json,
                dedupe_key,
                transaction_id,
                _timestamp(),
            ),
        )
        _increment_ai_sales_daily_aggregate(
            connection,
            location_id,
            timestamp[:10],
            event_type=event_type,
            quantity=quantity,
            unit_price_cents=unit_price_cents,
            needs_review=needs_review,
            review_status="pending" if needs_review else "confirmed",
        )
    return {
        "duplicate": False,
        "id": cursor.lastrowid,
        "product_id": product_id,
        "quantity": quantity,
        "unit_price_cents": unit_price_cents,
        "total_cents": total_cents,
        "confidence": float(confidence),
        "needs_review": needs_review,
        "review_status": "pending" if needs_review else "confirmed",
        "observed_at": timestamp,
        "location_id": location_id,
        "transaction_id": transaction_id,
    }


def review_ai_sales_event(
    event_id: int,
    review_status: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
    product_id: str | None = None,
    quantity: int | None = None,
) -> dict:
    if type(event_id) is not int or event_id <= 0:
        raise ValueError("event_id must be a positive integer")
    if review_status not in {"confirmed", "rejected"}:
        raise ValueError("review_status must be confirmed or rejected")
    if quantity is not None and (type(quantity) is not int or quantity <= 0):
        raise ValueError("quantity must be a positive integer")
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT id, observed_at, product_id, quantity, unit_price_cents,
                   event_type, needs_review, review_status
            FROM ai_sales_events
            WHERE id = ? AND location_id = ?
            """,
            (event_id, location_id),
        ).fetchone()
        if row is None:
            raise ValueError("Unknown AI sales event")
        if not row[6] or row[7] != "pending":
            raise ValueError("AI sales event is not pending review")

        next_quantity = quantity if quantity is not None else row[3]
        next_product_id = product_id if product_id is not None else row[2]
        unit_price_cents = 0
        if review_status == "confirmed":
            if next_product_id is None:
                raise ValueError("A product is required to confirm an event")
            product = connection.execute(
                """
                SELECT unit_price_cents
                FROM sale_products
                WHERE product_id = ? AND location_id = ? AND active = 1
                """,
                (next_product_id, location_id),
            ).fetchone()
            if product is None:
                raise ValueError("Unknown active product_id")
            unit_price_cents = int(product[0])
        cursor = connection.execute(
            """
            UPDATE ai_sales_events
            SET product_id = ?, quantity = ?, unit_price_cents = ?,
                total_cents = ?, needs_review = 0, review_status = ?
            WHERE id = ? AND location_id = ?
              AND needs_review = 1 AND review_status = 'pending'
            """,
            (
                next_product_id if review_status == "confirmed" else None,
                next_quantity,
                unit_price_cents,
                next_quantity * unit_price_cents,
                review_status,
                event_id,
                location_id,
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("AI sales event is not pending review")
        _increment_ai_sales_daily_aggregate(
            connection,
            location_id,
            row[1][:10],
            event_type=row[5],
            quantity=next_quantity,
            unit_price_cents=unit_price_cents,
            needs_review=False,
            review_status=review_status,
            review_delta=-1,
        )
    return {
        "id": event_id,
        "location_id": location_id,
        "product_id": next_product_id if review_status == "confirmed" else None,
        "quantity": next_quantity,
        "review_status": review_status,
        "needs_review": False,
    }


def get_ai_sales_state(
    report_date: date | str,
    db_path: str | Path | None = None,
    location_id: str = "main",
    event_limit: int | None = None,
) -> dict:
    selected_date = (
        date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    date_key = selected_date.isoformat()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        config_row = connection.execute(
            """
            SELECT camera_1_id, camera_2_id, roi_1, roi_2, updated_at
            FROM ai_sales_camera_config WHERE location_id = ?
            """,
            (location_id,),
        ).fetchone()
        if config_row is None:
            configured_cameras = connection.execute(
                """
                SELECT c.camera_id, cc.settings_json, c.updated_at
                FROM camera_sources c
                LEFT JOIN camera_calibrations cc
                  ON cc.location_id = c.location_id
                 AND cc.camera_id = c.camera_id
                WHERE c.location_id = ? AND c.enabled = 1
                  AND c.purpose = 'ai_sales'
                ORDER BY c.camera_id LIMIT 2
                """,
                (location_id,),
            ).fetchall()
            if configured_cameras:
                camera_1 = configured_cameras[0]
                camera_2 = (
                    configured_cameras[1]
                    if len(configured_cameras) > 1
                    else camera_1
                )
                camera_1_settings = json.loads(camera_1[1] or "{}")
                camera_2_settings = json.loads(camera_2[1] or "{}")
                config_row = (
                    camera_1[0],
                    camera_2[0],
                    json.dumps(camera_1_settings.get("counter_region", [])),
                    json.dumps(camera_2_settings.get("counter_region", [])),
                    max(camera_1[2], camera_2[2]),
                )
        session_row = connection.execute(
            """
            SELECT id, business_date, status, camera_1_id, camera_2_id,
                   started_at, updated_at, ended_at
            FROM ai_sales_sessions
            WHERE location_id = ? AND business_date = ?
            ORDER BY updated_at DESC, id DESC LIMIT 1
            """,
            (location_id, date_key),
        ).fetchone()
        heartbeat_rows = connection.execute(
            """
            SELECT camera_id, seen_at
            FROM ai_sales_camera_heartbeats
            WHERE location_id = ?
            """,
            (location_id,),
        ).fetchall()
        health_rows = connection.execute(
            """
            SELECT camera_id,
                   CASE
                       WHEN enabled = 0 THEN 'offline'
                       WHEN connection_status IN ('healthy', 'reconnecting')
                           THEN connection_status
                       ELSE 'offline'
                   END,
                   device_index,
                   updated_at,
                   last_frame_at
            FROM camera_sources
            WHERE location_id = ? AND purpose = 'ai_sales'
            """,
            (location_id,),
        ).fetchall()
        if not health_rows:
            health_rows = [
                (*row, None)
                for row in connection.execute(
                    """
                    SELECT camera_id, status, device_index, updated_at
                    FROM ai_sales_camera_health
                    WHERE location_id = ?
                    """,
                    (location_id,),
                ).fetchall()
            ]
        event_query = """
            SELECT e.id, e.session_id, e.camera_id, e.event_type, e.observed_at,
                   e.product_id, p.name, e.quantity, e.unit_price_cents,
                   e.total_cents, e.confidence, e.needs_review,
                   e.review_status, e.raw_observation, e.ai_response,
                   e.transaction_id, e.created_at
            FROM ai_sales_events e
            LEFT JOIN sale_products p ON p.product_id = e.product_id
            WHERE e.location_id = ? AND substr(e.observed_at, 1, 10) = ?
            ORDER BY e.observed_at DESC, e.id DESC
        """
        event_parameters: tuple[object, ...] = (location_id, date_key)
        if event_limit is not None:
            if type(event_limit) is not int or event_limit <= 0:
                raise ValueError("event_limit must be a positive integer")
            event_query += " LIMIT ?"
            event_parameters = (*event_parameters, event_limit)
        event_rows = connection.execute(
            event_query,
            event_parameters,
        ).fetchall()
        aggregate_row = connection.execute(
            """
            SELECT detected_quantity, return_quantity, estimated_revenue_cents,
                   review_count, updated_at
            FROM ai_sales_daily_aggregates
            WHERE location_id = ? AND business_date = ?
            """,
            (location_id, date_key),
        ).fetchone()
        pos_row = connection.execute(
            """
            SELECT COUNT(*)
            FROM pos_orders
            WHERE location_id = ?
              AND (
                  (completed_at >= ? AND completed_at < ?)
                  OR (opened_at >= ? AND opened_at < ?)
              )
            """,
            (location_id, date_key, _day_bounds(selected_date)[1], date_key, _day_bounds(selected_date)[1]),
        ).fetchone()

    config = (
        {
            "location_id": location_id,
            "camera_1_id": config_row[0],
            "camera_2_id": config_row[1],
            "roi_1": json.loads(config_row[2]),
            "roi_2": json.loads(config_row[3]),
            "updated_at": config_row[4],
        }
        if config_row is not None
        else None
    )
    session = (
        {
            "id": session_row[0],
            "location_id": location_id,
            "business_date": session_row[1],
            "status": session_row[2],
            "camera_1_id": session_row[3],
            "camera_2_id": session_row[4],
            "started_at": session_row[5],
            "updated_at": session_row[6],
            "ended_at": session_row[7],
        }
        if session_row is not None
        else None
    )
    events = [
        {
            "id": row[0],
            "session_id": row[1],
            "camera_id": row[2],
            "event_type": row[3],
            "observed_at": row[4],
            "product_id": row[5],
            "product_name": row[6],
            "quantity": row[7],
            "unit_price_cents": row[8],
            "total_cents": row[9],
            "confidence": row[10],
            "needs_review": bool(row[11]),
            "review_status": row[12],
            "raw_observation": json.loads(row[13]),
            "ai_response": json.loads(row[14]),
            "transaction_id": row[15],
            "created_at": row[16],
        }
        for row in event_rows
    ]
    aggregate = (
        {
            "detected_quantity": aggregate_row[0],
            "return_quantity": aggregate_row[1],
            "estimated_revenue_cents": aggregate_row[2],
            "review_count": aggregate_row[3],
            "updated_at": aggregate_row[4],
        }
        if aggregate_row is not None
        else {
            "detected_quantity": 0,
            "return_quantity": 0,
            "estimated_revenue_cents": 0,
            "review_count": 0,
            "updated_at": None,
        }
    )
    return {
        "date": date_key,
        "location_id": location_id,
        "config": config,
        "session": session,
        "heartbeats": [
            {"camera_id": row[0], "seen_at": row[1]}
            for row in heartbeat_rows
        ],
        "camera_health": [
            {
                "camera_id": row[0],
                "status": row[1],
                "device_index": row[2],
                "updated_at": row[3],
                "last_frame_at": row[4],
            }
            for row in health_rows
        ],
        "events": events,
        "aggregate": aggregate,
        "pos_available": bool(pos_row[0]),
    }


def record_camera_sale(
    product_id: str,
    camera_id: str,
    quantity: int,
    db_path: str | Path | None = None,
    sold_at: datetime | str | None = None,
    location_id: str = "main",
) -> dict:
    product_id = _required_text(product_id, "product_id", 128)
    camera_id = _required_text(camera_id, "camera_id", 128)
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity must be a positive integer")
    timestamp = _timestamp(sold_at)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        if not _is_ai_sales_camera(connection, location_id, camera_id):
            raise ValueError("camera_id must be assigned to AI sales monitoring")
        product = connection.execute(
            """
            SELECT name FROM sale_products
            WHERE product_id = ? AND location_id = ? AND active = 1
            """,
            (product_id, location_id),
        ).fetchone()
        if product is None:
            raise ValueError("Unknown product_id for the selected location")
        cursor = connection.execute(
            """
            INSERT INTO sale_events (
                product_id, camera_id, quantity, sold_at, location_id
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (product_id, camera_id, quantity, timestamp, location_id),
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )
    return {
        "id": cursor.lastrowid,
        "product_id": product_id,
        "product_name": product[0],
        "camera_id": camera_id,
        "quantity": quantity,
        "sold_at": timestamp,
        "location_id": location_id,
    }


def get_sales_report(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    selected_date = (
        date.today()
        if report_date is None
        else date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    date_key = selected_date.isoformat()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        product_rows = connection.execute(
            """
            SELECT
                p.product_id,
                p.name,
                p.category,
                p.unit_price_cents,
                COUNT(e.id),
                COALESCE(SUM(e.quantity), 0),
                MAX(e.sold_at)
            FROM sale_products p
            LEFT JOIN sale_events e
                ON e.product_id = p.product_id
                AND e.sold_at >= ? AND e.sold_at < ?
                AND e.location_id = ?
            WHERE p.location_id = ? AND p.active = 1
            GROUP BY p.product_id, p.name, p.category, p.unit_price_cents
            ORDER BY COALESCE(SUM(e.quantity), 0) DESC, p.name, p.product_id
            """,
            (date_key, _day_bounds(selected_date)[1], location_id, location_id),
        ).fetchall()
        camera_rows = connection.execute(
            """
            SELECT camera_id, SUM(quantity)
            FROM sale_events
            WHERE sold_at >= ? AND sold_at < ? AND location_id = ?
            GROUP BY camera_id
            ORDER BY camera_id
            """,
            (date_key, _day_bounds(selected_date)[1], location_id),
        ).fetchall()
        camera_product_rows = connection.execute(
            """
            SELECT product_id, camera_id
            FROM sale_events
            WHERE sold_at >= ? AND sold_at < ? AND location_id = ?
            GROUP BY product_id, camera_id
            """,
            (date_key, _day_bounds(selected_date)[1], location_id),
        ).fetchall()
        hourly_rows = connection.execute(
            """
            SELECT sold_at, quantity
            FROM sale_events
            WHERE sold_at >= ? AND sold_at < ? AND location_id = ?
            """,
            (date_key, _day_bounds(selected_date)[1], location_id),
        ).fetchall()

    cameras_by_product: dict[str, set[str]] = {}
    for product_id, camera_id in camera_product_rows:
        cameras_by_product.setdefault(product_id, set()).add(camera_id)
    hourly = {
        f"{hour:02d}:00": {"hour": f"{hour:02d}:00", "units": 0}
        for hour in range(24)
    }
    for sold_at, quantity in hourly_rows:
        hour = sold_at[11:13] + ":00"
        if hour in hourly:
            hourly[hour]["units"] += quantity

    products = [
        {
            "product_id": row[0],
            "name": row[1],
            "category": row[2],
            "unit_price_cents": row[3],
            "sale_count": row[4],
            "units_sold": row[5],
            "revenue_cents": row[5] * row[3],
            "last_sold_at": row[6],
            "camera_ids": sorted(cameras_by_product.get(row[0], set())),
        }
        for row in product_rows
    ]
    camera_totals = [
        {"camera_id": camera_id, "units_sold": units}
        for camera_id, units in camera_rows
    ]
    top_product = next(
        (product for product in products if product["units_sold"] > 0),
        None,
    )
    return {
        "date": date_key,
        "location_id": location_id,
        "total_units": sum(product["units_sold"] for product in products),
        "sale_count": sum(product["sale_count"] for product in products),
        "product_count": len(products),
        "camera_count": len(camera_totals),
        "top_product": top_product,
        "products": products,
        "cameras": camera_totals,
        "hourly": list(hourly.values()),
    }

