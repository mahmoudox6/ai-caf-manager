from datetime import date, datetime
from pathlib import Path
import json

from database.core import _connection, _day_bounds, _timestamp, _validate_location


_DEFAULT_SETTINGS = {
    "sales_difference_percent": 20.0,
    "sales_difference_cents": 5000,
    "cash_discrepancy_cents": 0,
    "camera_heartbeat_timeout_seconds": 90,
    "occupancy_capacity": None,
}
_SEVERITIES = {"info", "warning", "critical"}
_STATUSES = {"active", "acknowledged", "resolved"}
_SOURCE_PAGES = {
    "sales": "sales",
    "finance": "finance",
    "camera": "ai-sales",
    "occupancy": "traffic",
    "review": "ai-sales",
}


def _settings_from_row(location_id: str, row: tuple | None) -> dict:
    if row is None:
        return {
            "location_id": location_id,
            **_DEFAULT_SETTINGS,
            "updated_at": None,
        }
    return {
        "location_id": location_id,
        "sales_difference_percent": row[0],
        "sales_difference_cents": row[1],
        "cash_discrepancy_cents": row[2],
        "camera_heartbeat_timeout_seconds": row[3],
        "occupancy_capacity": row[4],
        "updated_at": row[5],
    }


def get_alert_settings(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT sales_difference_percent, sales_difference_cents,
                   cash_discrepancy_cents, camera_heartbeat_timeout_seconds,
                   occupancy_capacity, updated_at
            FROM alert_settings WHERE location_id = ?
            """,
            (location_id,),
        ).fetchone()
    return _settings_from_row(location_id, row)


def save_alert_settings(
    settings: dict,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    if not isinstance(settings, dict):
        raise ValueError("settings must be an object")
    allowed = set(_DEFAULT_SETTINGS)
    if set(settings) - allowed:
        raise ValueError("settings contains unsupported fields")

    current = get_alert_settings(db_path, location_id)
    updated = {key: current[key] for key in allowed}
    updated.update(settings)
    percent = updated["sales_difference_percent"]
    if (
        isinstance(percent, bool)
        or not isinstance(percent, (int, float))
        or not 0 < percent <= 1000
    ):
        raise ValueError("sales_difference_percent must be greater than 0 and at most 1000")
    for field in (
        "sales_difference_cents",
        "cash_discrepancy_cents",
        "camera_heartbeat_timeout_seconds",
    ):
        value = updated[field]
        if type(value) is not int or value < 0:
            raise ValueError(f"{field} must be a non-negative integer")
    if not 10 <= updated["camera_heartbeat_timeout_seconds"] <= 86400:
        raise ValueError("camera_heartbeat_timeout_seconds must be between 10 and 86400")
    capacity = updated["occupancy_capacity"]
    if capacity is not None and (type(capacity) is not int or capacity <= 0):
        raise ValueError("occupancy_capacity must be a positive integer or null")

    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        connection.execute(
            """
            INSERT INTO alert_settings (
                location_id, sales_difference_percent, sales_difference_cents,
                cash_discrepancy_cents, camera_heartbeat_timeout_seconds,
                occupancy_capacity, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(location_id) DO UPDATE SET
                sales_difference_percent = excluded.sales_difference_percent,
                sales_difference_cents = excluded.sales_difference_cents,
                cash_discrepancy_cents = excluded.cash_discrepancy_cents,
                camera_heartbeat_timeout_seconds =
                    excluded.camera_heartbeat_timeout_seconds,
                occupancy_capacity = excluded.occupancy_capacity,
                updated_at = excluded.updated_at
            """,
            (
                location_id,
                float(percent),
                updated["sales_difference_cents"],
                updated["cash_discrepancy_cents"],
                updated["camera_heartbeat_timeout_seconds"],
                capacity,
                timestamp,
            ),
        )
    return get_alert_settings(db_path, location_id)


def _normal_datetime(value: datetime | str | None = None) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed is None:
        return datetime.now().astimezone()
    if parsed.tzinfo is None:
        return parsed.astimezone()
    return parsed.astimezone()


def _serialize_alert(row: tuple) -> dict:
    return {
        "id": row[0],
        "location_id": row[1],
        "type": row[2],
        "severity": row[3],
        "status": row[4],
        "title": row[5],
        "explanation": row[6],
        "suggested_action": row[7],
        "source_page": row[8],
        "source_id": row[9],
        "details": json.loads(row[10]),
        "created_at": row[11],
        "updated_at": row[12],
        "acknowledged_at": row[13],
        "resolved_at": row[14],
    }


def _upsert_alert(
    connection,
    location_id: str,
    alert_key: str,
    alert_type: str,
    severity: str,
    title: str,
    explanation: str,
    suggested_action: str,
    source_kind: str,
    source_id: str | None,
    details: dict,
    timestamp: str,
) -> None:
    values = (
        alert_type,
        severity,
        title,
        explanation,
        suggested_action,
        _SOURCE_PAGES[source_kind],
        source_id,
        json.dumps(details, ensure_ascii=False),
        timestamp,
    )
    existing = connection.execute(
        """
        SELECT id FROM alerts
        WHERE location_id = ? AND alert_key = ?
            AND status IN ('active', 'acknowledged')
        """,
        (location_id, alert_key),
    ).fetchone()
    if existing is not None:
        connection.execute(
            """
            UPDATE alerts SET type = ?, severity = ?, title = ?, explanation = ?,
                suggested_action = ?, source_page = ?, source_id = ?,
                details_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (*values, existing[0]),
        )
        return
    connection.execute(
        """
        INSERT INTO alerts (
            location_id, alert_key, type, severity, status, title, explanation,
            suggested_action, source_page, source_id, details_json, created_at,
            updated_at
        ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (location_id, alert_key, *values[:-1], timestamp, timestamp),
    )


def _resolve_alerts(
    connection,
    location_id: str,
    alert_type: str,
    timestamp: str,
    alert_key: str | None = None,
) -> None:
    query = """
        UPDATE alerts SET status = 'resolved', resolved_at = ?, updated_at = ?
        WHERE location_id = ? AND type = ?
            AND status IN ('active', 'acknowledged')
    """
    parameters: tuple = (timestamp, timestamp, location_id, alert_type)
    if alert_key is not None:
        query += " AND alert_key = ?"
        parameters = (*parameters, alert_key)
    connection.execute(query, parameters)


def evaluate_alerts(
    db_path: str | Path | None = None,
    location_id: str = "main",
    business_date: date | str | None = None,
    now: datetime | str | None = None,
) -> list[dict]:
    clock = _normal_datetime(now)
    timestamp = clock.isoformat(timespec="seconds")
    date_value = (
        date.fromisoformat(business_date)
        if isinstance(business_date, str)
        else business_date
        if isinstance(business_date, date)
        else clock.date()
    )
    date_key = date_value.isoformat()

    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        settings_row = connection.execute(
            """
            SELECT sales_difference_percent, sales_difference_cents,
                   cash_discrepancy_cents, camera_heartbeat_timeout_seconds,
                   occupancy_capacity, updated_at
            FROM alert_settings WHERE location_id = ?
            """,
            (location_id,),
        ).fetchone()
        settings = _settings_from_row(location_id, settings_row)
        connection.execute("BEGIN IMMEDIATE")
        camera_alert_keys: set[str] = set()

        day_start, day_end = _day_bounds(date_value)
        pos = connection.execute(
            """
            SELECT COUNT(*),
                COALESCE(SUM(subtotal_cents - discount_cents), 0)
            FROM pos_orders
            WHERE location_id = ? AND status = 'completed'
                AND COALESCE(completed_at, opened_at) >= ?
                AND COALESCE(completed_at, opened_at) < ?
            """,
            (location_id, day_start, day_end),
        ).fetchone()
        refunds = connection.execute(
            """
            SELECT COALESCE(SUM(r.amount_cents), 0)
            FROM pos_refunds r
            JOIN pos_payments p ON p.id = r.payment_id
            JOIN pos_orders o ON o.id = p.order_id
            WHERE o.location_id = ? AND o.status = 'completed'
                AND r.status = 'completed'
                AND r.refunded_at >= ? AND r.refunded_at < ?
            """,
            (location_id, day_start, day_end),
        ).fetchone()[0]
        ai_events = connection.execute(
            """
            SELECT COUNT(*)
            FROM ai_sales_events
            WHERE location_id = ? AND substr(observed_at, 1, 10) = ?
                AND needs_review = 0 AND review_status = 'confirmed'
            """,
            (location_id, date_key),
        ).fetchone()[0]
        ai_aggregate = connection.execute(
            """
            SELECT estimated_revenue_cents
            FROM ai_sales_daily_aggregates
            WHERE location_id = ? AND business_date = ?
            """,
            (location_id, date_key),
        ).fetchone()
        comparable_sales = pos[0] > 0 and ai_events > 0 and ai_aggregate is not None
        if comparable_sales:
            pos_net_cents = int(pos[1]) - int(refunds)
            ai_cents = int(ai_aggregate[0])
            difference_cents = abs(pos_net_cents - ai_cents)
            denominator = max(abs(pos_net_cents), abs(ai_cents))
            difference_percent = (
                100.0 * difference_cents / denominator if denominator else 0.0
            )
            sales_key = f"sales-mismatch:{date_key}"
            if (
                difference_cents >= settings["sales_difference_cents"]
                and difference_percent >= settings["sales_difference_percent"]
            ):
                severity = (
                    "critical"
                    if difference_percent >= settings["sales_difference_percent"] * 2
                    and difference_cents >= settings["sales_difference_cents"] * 2
                    else "warning"
                )
                _upsert_alert(
                    connection,
                    location_id,
                    sales_key,
                    "sales_mismatch",
                    severity,
                    "POS and AI sales differ",
                    (
                        f"POS net sales were {pos_net_cents} cents and AI estimated "
                        f"sales were {ai_cents} cents for {date_key}."
                    ),
                    "Review POS imports and AI sales events for this business date.",
                    "sales",
                    date_key,
                    {
                        "business_date": date_key,
                        "pos_net_sales_cents": pos_net_cents,
                        "ai_estimated_sales_cents": ai_cents,
                        "difference_cents": difference_cents,
                        "difference_percent": round(difference_percent, 2),
                    },
                    timestamp,
                )
            else:
                _resolve_alerts(
                    connection, location_id, "sales_mismatch", timestamp, sales_key
                )

        reconciliation = connection.execute(
            """
            SELECT r.opening_cash_cents, r.counted_cash_cents, r.reconciled_at,
                   COALESCE((
                       SELECT SUM(p.amount_cents)
                       FROM pos_payments p
                       JOIN pos_orders o ON o.id = p.order_id
                       WHERE o.location_id = r.location_id AND o.status = 'completed'
                           AND p.method = 'cash' AND p.status = 'captured'
                           AND substr(p.paid_at, 1, 10) = r.business_date
                   ), 0),
                   COALESCE((
                       SELECT SUM(ref.amount_cents)
                       FROM pos_refunds ref
                       JOIN pos_payments p ON p.id = ref.payment_id
                       JOIN pos_orders o ON o.id = p.order_id
                       WHERE o.location_id = r.location_id AND o.status = 'completed'
                           AND p.method = 'cash' AND ref.status = 'completed'
                           AND substr(ref.refunded_at, 1, 10) = r.business_date
                   ), 0)
            FROM cash_drawer_reconciliations r
            WHERE r.location_id = ? AND r.business_date = ?
            ORDER BY r.reconciled_at DESC, r.id DESC LIMIT 1
            """,
            (location_id, date_key),
        ).fetchone()
        payment_coverage = connection.execute(
            """
            SELECT COUNT(DISTINCT o.id), COUNT(DISTINCT p.order_id)
            FROM pos_orders o
            LEFT JOIN pos_payments p
                ON p.order_id = o.id AND p.status = 'captured'
                    AND substr(p.paid_at, 1, 10) = ?
            WHERE o.location_id = ? AND o.status = 'completed'
                AND substr(COALESCE(o.completed_at, o.opened_at), 1, 10) = ?
            """,
            (date_key, location_id, date_key),
        ).fetchone()
        has_complete_payment_data = (
            payment_coverage[0] > 0
            and payment_coverage[0] == payment_coverage[1]
        )
        if reconciliation is not None and has_complete_payment_data:
            expected_cash = reconciliation[0] + reconciliation[3] - reconciliation[4]
            cash_difference = reconciliation[1] - expected_cash
            cash_key = f"cash-discrepancy:{date_key}"
            if abs(cash_difference) > settings["cash_discrepancy_cents"]:
                _upsert_alert(
                    connection,
                    location_id,
                    cash_key,
                    "cash_discrepancy",
                    "warning",
                    "Cash reconciliation discrepancy",
                    (
                        f"Counted cash differs from expected cash by "
                        f"{cash_difference} cents for {date_key}."
                    ),
                    "Recount the drawer and verify captured cash payments and refunds.",
                    "finance",
                    date_key,
                    {
                        "business_date": date_key,
                        "expected_cash_cents": expected_cash,
                        "counted_cash_cents": reconciliation[1],
                        "discrepancy_cents": cash_difference,
                    },
                    timestamp,
                )
            else:
                _resolve_alerts(
                    connection, location_id, "cash_discrepancy", timestamp, cash_key
                )

        session = connection.execute(
            """
            SELECT status, camera_1_id, camera_2_id
            FROM ai_sales_sessions
            WHERE location_id = ? AND business_date = ?
            ORDER BY updated_at DESC, id DESC LIMIT 1
            """,
            (location_id, clock.date().isoformat()),
        ).fetchone()
        monitoring_active = session is not None and session[0] == "active"
        if monitoring_active:
            camera_ids = {session[1], session[2]}
            heartbeat_rows = connection.execute(
                """
                SELECT camera_id, seen_at FROM ai_sales_camera_heartbeats
                WHERE location_id = ?
                """,
                (location_id,),
            ).fetchall()
            heartbeats = {camera_id: seen_at for camera_id, seen_at in heartbeat_rows}
            health_rows = connection.execute(
                """
                SELECT camera_id, status, updated_at FROM ai_sales_camera_health
                WHERE location_id = ?
                """,
                (location_id,),
            ).fetchall()
            health = {
                camera_id: (status, updated_at)
                for camera_id, status, updated_at in health_rows
            }
            for camera_id in camera_ids:
                seen_at = heartbeats.get(camera_id)
                camera_status, health_updated_at = health.get(
                    camera_id,
                    (None, None),
                )
                try:
                    heartbeat_age = (
                        None
                        if seen_at is None
                        else (clock - _normal_datetime(seen_at)).total_seconds()
                    )
                    offline_reported = (
                        camera_status == "offline"
                        and (
                            seen_at is None
                            or health_updated_at is None
                            or _normal_datetime(health_updated_at)
                            >= _normal_datetime(seen_at)
                        )
                    )
                    stale = (
                        seen_at is None
                        or heartbeat_age > settings["camera_heartbeat_timeout_seconds"]
                        or offline_reported
                    )
                except ValueError:
                    stale = True
                if stale:
                    camera_key = f"camera-offline:{camera_id}"
                    camera_alert_keys.add(camera_key)
                    _upsert_alert(
                        connection,
                        location_id,
                        camera_key,
                        "camera_offline",
                        "critical" if camera_status == "offline" else "warning",
                        "AI sales camera is offline",
                        (
                            f"Camera {camera_id} has not sent a heartbeat within "
                            f"{settings['camera_heartbeat_timeout_seconds']} seconds."
                        ),
                        "Check the camera connection and restart the AI sales monitor if needed.",
                        "camera",
                        camera_id,
                        {
                            "camera_id": camera_id,
                            "last_heartbeat_at": seen_at,
                            "camera_status": camera_status,
                            "timeout_seconds": settings["camera_heartbeat_timeout_seconds"],
                        },
                        timestamp,
                    )
        occupancy_data = connection.execute(
            """
            SELECT value FROM cafe_state WHERE key = ?
            """,
            (f"occupancy:{location_id}",),
        ).fetchone()
        has_occupancy_source = connection.execute(
            """
            SELECT EXISTS(
                SELECT 1 FROM crossing_events WHERE location_id = ?
                UNION ALL
                SELECT 1 FROM occupancy_adjustments WHERE location_id = ?
            )
            """,
            (location_id, location_id),
        ).fetchone()[0]
        capacity = settings["occupancy_capacity"]
        if capacity is not None and occupancy_data is not None and has_occupancy_source:
            try:
                current_occupancy = int(occupancy_data[0])
            except ValueError as error:
                raise RuntimeError("Persisted occupancy is invalid") from error
            occupancy_key = "over-capacity"
            if current_occupancy > capacity:
                _upsert_alert(
                    connection,
                    location_id,
                    occupancy_key,
                    "over_capacity",
                    "critical",
                    "Cafe capacity exceeded",
                    (
                        f"Current occupancy is {current_occupancy}, above the "
                        f"configured capacity of {capacity}."
                    ),
                    "Verify the current headcount and manage entry until occupancy is within capacity.",
                    "occupancy",
                    None,
                    {
                        "occupancy": current_occupancy,
                        "capacity": capacity,
                    },
                    timestamp,
                )
            else:
                _resolve_alerts(
                    connection, location_id, "over_capacity", timestamp, occupancy_key
                )
        elif capacity is None:
            _resolve_alerts(connection, location_id, "over_capacity", timestamp)

        pending_unknown = connection.execute(
            """
            SELECT e.id, e.camera_id, e.observed_at, e.quantity, e.ai_response
            FROM ai_sales_events e
            WHERE e.location_id = ? AND e.product_id IS NULL
                AND e.needs_review = 1 AND e.review_status = 'pending'
            ORDER BY e.observed_at DESC, e.id DESC
            """,
            (location_id,),
        ).fetchall()
        pending_ids = set()
        for event_id, camera_id, observed_at, quantity, response_json in pending_unknown:
            event_key = f"unknown-product:{event_id}"
            try:
                response = json.loads(response_json)
            except (TypeError, json.JSONDecodeError):
                response = {}
            if isinstance(response, dict) and response.get("error"):
                continue
            pending_ids.add(event_key)
            product_label = (
                response.get("product_name") or response.get("name")
                if isinstance(response, dict)
                else None
            )
            _upsert_alert(
                connection,
                location_id,
                event_key,
                "unknown_product",
                "info",
                "Unknown product needs review",
                (
                    f"AI detected an unrecognized product in {quantity} item(s) "
                    f"at {observed_at}."
                ),
                "Review this AI sales event and match it to a catalog product or reject it.",
                "review",
                str(event_id),
                {
                    "event_id": event_id,
                    "camera_id": camera_id,
                    "observed_at": observed_at,
                    "quantity": quantity,
                    "product_label": product_label,
                },
                timestamp,
            )
        old_unknown = connection.execute(
            """
            SELECT alert_key FROM alerts
            WHERE location_id = ? AND type = 'unknown_product'
                AND status IN ('active', 'acknowledged')
            """,
            (location_id,),
        ).fetchall()
        for (alert_key,) in old_unknown:
            if alert_key not in pending_ids:
                _resolve_alerts(
                    connection, location_id, "unknown_product", timestamp, alert_key
                )

        if not monitoring_active:
            _resolve_alerts(connection, location_id, "camera_offline", timestamp)
        else:
            for camera_id in {session[1], session[2]}:
                if f"camera-offline:{camera_id}" not in camera_alert_keys:
                    _resolve_alerts(
                        connection,
                        location_id,
                        "camera_offline",
                        timestamp,
                        f"camera-offline:{camera_id}",
                    )

    return get_alerts(db_path, location_id)


def get_alerts(
    db_path: str | Path | None = None,
    location_id: str = "main",
    status: str | None = None,
    severity: str | None = None,
) -> list[dict]:
    if status is not None and status not in _STATUSES:
        raise ValueError("status must be active, acknowledged, or resolved")
    if severity is not None and severity not in _SEVERITIES:
        raise ValueError("severity must be info, warning, or critical")
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        query = """
            SELECT id, location_id, type, severity, status, title, explanation,
                   suggested_action, source_page, source_id, details_json,
                   created_at, updated_at, acknowledged_at, resolved_at
            FROM alerts WHERE location_id = ?
        """
        parameters: tuple = (location_id,)
        if status is not None:
            query += " AND status = ?"
            parameters = (*parameters, status)
        if severity is not None:
            query += " AND severity = ?"
            parameters = (*parameters, severity)
        query += " ORDER BY CASE status WHEN 'active' THEN 0 "
        query += "WHEN 'acknowledged' THEN 1 ELSE 2 END, created_at DESC, id DESC"
        rows = connection.execute(query, parameters).fetchall()
    return [_serialize_alert(row) for row in rows]


def acknowledge_alert(
    alert_id: int,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    if type(alert_id) is not int or alert_id <= 0:
        raise ValueError("alert_id must be a positive integer")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        cursor = connection.execute(
            """
            UPDATE alerts SET status = 'acknowledged', acknowledged_at = ?,
                updated_at = ?
            WHERE id = ? AND location_id = ? AND status = 'active'
            """,
            (timestamp, timestamp, alert_id, location_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Alert not found or no longer active")
    return next(
        alert for alert in get_alerts(db_path, location_id) if alert["id"] == alert_id
    )
