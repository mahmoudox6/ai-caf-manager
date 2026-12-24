from pathlib import Path
import json
import os
import re
from uuid import uuid4

from database.core import _connection, _required_text, _timestamp


_LANGUAGES = {"ar", "fr"}
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_INTEGRATION_KEYS = {
    "entrance_camera",
    "seating_zones",
    "ai_sales_cameras",
    "pos",
    "product_catalog",
    "ai_sales_monitor",
    "ai_assistant",
    "automatic_alerts",
    "ai_accuracy_dashboard",
}
_INTEGRATION_STATUSES = {
    "not_configured",
    "configured",
    "deferred",
    "unavailable",
}


def _validate_cafe(connection, cafe_id: str) -> str:
    cafe_id = _required_text(cafe_id, "cafe_id", 128)
    if connection.execute(
        "SELECT 1 FROM cafes WHERE cafe_id = ?", (cafe_id,)
    ).fetchone() is None:
        raise ValueError(f"Unknown cafe_id: {cafe_id}")
    return cafe_id


def _optional_text(value: object, field: str, max_length: int) -> str:
    if not isinstance(value, str) or len(value) > max_length:
        raise ValueError(f"{field} must be a string of at most {max_length} characters")
    return value.strip()


def _positive_int(value: object, field: str, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
    if type(value) is not int or value < minimum:
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be a {qualifier} integer")
    return value


def _time_value(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value):
        raise ValueError(f"{field} must use HH:MM format")
    hour, minute = (int(part) for part in value.split(":"))
    if hour > 23 or minute > 59:
        raise ValueError(f"{field} must be a valid time")
    return value


def _normalize_business_hours(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("business_hours must be an object")
    if set(value) - set(_WEEKDAYS):
        raise ValueError("business_hours contains an unknown weekday")
    normalized = {}
    for day, hours in value.items():
        if not isinstance(hours, dict) or type(hours.get("closed")) is not bool:
            raise ValueError(f"business_hours.{day} must include a closed boolean")
        if hours["closed"]:
            normalized[day] = {"closed": True}
            continue
        opening = _time_value(hours.get("open"), f"business_hours.{day}.open")
        closing = _time_value(hours.get("close"), f"business_hours.{day}.close")
        if opening == closing:
            raise ValueError(f"business_hours.{day} opening and closing times must differ")
        normalized[day] = {
            "closed": False,
            "open": opening,
            "close": closing,
        }
    return normalized


def _default_preferences(cafe_id: str) -> dict:
    return {
        "cafe_id": cafe_id,
        "city": "",
        "address": "",
        "currency": "MAD",
        "time_zone": "Africa/Casablanca",
        "business_hours": {},
        "table_count": 0,
        "capacity": None,
        "location_count": 1,
        "updated_at": None,
    }


def _preferences_from_row(cafe_id: str, row: tuple | None) -> dict:
    if row is None:
        return _default_preferences(cafe_id)
    return {
        "cafe_id": cafe_id,
        "city": row[0],
        "address": row[1],
        "currency": row[2],
        "time_zone": row[3],
        "business_hours": json.loads(row[4]),
        "table_count": row[5],
        "capacity": row[6],
        "location_count": row[7],
        "updated_at": row[8],
    }


def _get_preferences(connection, cafe_id: str) -> dict:
    row = connection.execute(
        """
        SELECT city, address, currency, time_zone, business_hours_json,
               table_count, capacity, location_count, updated_at
        FROM cafe_preferences WHERE cafe_id = ?
        """,
        (cafe_id,),
    ).fetchone()
    return _preferences_from_row(cafe_id, row)


def _save_preferences(connection, settings: dict, timestamp: str) -> None:
    connection.execute(
        """
        INSERT INTO cafe_preferences (
            cafe_id, city, address, currency, time_zone, business_hours_json,
            table_count, capacity, location_count, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(cafe_id) DO UPDATE SET
            city = excluded.city,
            address = excluded.address,
            currency = excluded.currency,
            time_zone = excluded.time_zone,
            business_hours_json = excluded.business_hours_json,
            table_count = excluded.table_count,
            capacity = excluded.capacity,
            location_count = excluded.location_count,
            updated_at = excluded.updated_at
        """,
        (
            settings["cafe_id"],
            settings["city"],
            settings["address"],
            settings["currency"],
            settings["time_zone"],
            json.dumps(settings["business_hours"], ensure_ascii=False),
            settings["table_count"],
            settings["capacity"],
            settings["location_count"],
            timestamp,
        ),
    )


def _get_owner_profile(connection) -> dict:
    row = connection.execute(
        """
        SELECT owner_name, preferred_language, country, selected_cafe_id, updated_at
        FROM local_owner_profile WHERE id = 1
        """
    ).fetchone()
    if row is None:
        return {
            "owner_name": "",
            "preferred_language": "ar",
            "country": "",
            "selected_cafe_id": None,
            "updated_at": None,
        }
    return {
        "owner_name": row[0],
        "preferred_language": row[1],
        "country": row[2],
        "selected_cafe_id": row[3],
        "updated_at": row[4],
    }


def _save_owner_profile(
    connection,
    owner_name: str,
    preferred_language: str,
    country: str,
    selected_cafe_id: str | None,
    timestamp: str,
) -> None:
    connection.execute(
        """
        INSERT INTO local_owner_profile (
            id, owner_name, preferred_language, country, selected_cafe_id, updated_at
        ) VALUES (1, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            owner_name = excluded.owner_name,
            preferred_language = excluded.preferred_language,
            country = excluded.country,
            selected_cafe_id = excluded.selected_cafe_id,
            updated_at = excluded.updated_at
        """,
        (
            owner_name,
            preferred_language,
            country,
            selected_cafe_id,
            timestamp,
        ),
    )


def _cafe_rows(connection) -> list[dict]:
    return [
        {"cafe_id": row[0], "name": row[1]}
        for row in connection.execute(
            "SELECT cafe_id, name FROM cafes ORDER BY created_at, cafe_id"
        ).fetchall()
    ]


def _locations(connection, cafe_id: str) -> list[dict]:
    rows = connection.execute(
        """
        SELECT location_id, name, status
        FROM locations WHERE cafe_id = ?
        ORDER BY rowid
        """,
        (cafe_id,),
    ).fetchall()
    return [
        {"location_id": row[0], "name": row[1], "status": row[2]}
        for row in rows
    ]


def _source_readiness(connection, cafe_id: str, locations: list[dict]) -> dict:
    provider = os.environ.get("CAFE_LLM_PROVIDER", "deepseek").strip().lower()
    if provider == "openrouter":
        paid_ai_configured = bool(
            os.environ.get("CAFE_OPENROUTER_API_KEY", "").strip()
            and os.environ.get("CAFE_OPENROUTER_MODEL", "").strip()
        )
    else:
        paid_ai_configured = bool(
            os.environ.get("CAFE_DEEPSEEK_API_KEY", "").strip()
            and os.environ.get("CAFE_DEEPSEEK_MODEL", "").strip()
        )
    location_ids = [location["location_id"] for location in locations]
    if not location_ids:
        return {
            "entrance_camera": False,
            "seating_zones": False,
            "ai_sales_cameras": False,
            "pos": False,
            "product_catalog": False,
            "ai_sales_monitor": False,
            "ai_assistant": paid_ai_configured,
            "automatic_alerts": True,
            "ai_accuracy_dashboard": False,
            "occupancy_data": False,
            "traffic_data": False,
            "ai_sales_data": False,
        }

    placeholders = ",".join("?" for _ in location_ids)
    calibration_rows = connection.execute(
        f"""
        SELECT settings_json FROM camera_calibrations
        WHERE location_id IN ({placeholders})
        """,
        tuple(location_ids),
    ).fetchall()
    calibrations = [json.loads(row[0]) for row in calibration_rows]
    entrance_ready = any(bool(settings.get("entrance")) for settings in calibrations)
    seating_ready = any(bool(settings.get("seating_zones")) for settings in calibrations)
    ai_config_count = connection.execute(
        f"""
        SELECT COUNT(*) FROM ai_sales_camera_config
        WHERE location_id IN ({placeholders})
        """,
        tuple(location_ids),
    ).fetchone()[0]
    order_count = connection.execute(
        f"""
        SELECT COUNT(*) FROM pos_orders
        WHERE location_id IN ({placeholders})
        """,
        tuple(location_ids),
    ).fetchone()[0]
    product_count = connection.execute(
        f"""
        SELECT COUNT(*) FROM sale_products
        WHERE location_id IN ({placeholders}) AND active = 1
        """,
        tuple(location_ids),
    ).fetchone()[0]
    ai_event_count = connection.execute(
        f"""
        SELECT COUNT(*) FROM ai_sales_events
        WHERE location_id IN ({placeholders})
        """,
        tuple(location_ids),
    ).fetchone()[0]
    traffic_data = connection.execute(
        f"""
        SELECT EXISTS(
            SELECT 1 FROM crossing_events WHERE location_id IN ({placeholders})
        )
        """,
        tuple(location_ids),
    ).fetchone()[0]
    occupancy_data = connection.execute(
        f"""
        SELECT EXISTS(
            SELECT 1 FROM crossing_events WHERE location_id IN ({placeholders})
            UNION ALL
            SELECT 1 FROM occupancy_adjustments
            WHERE location_id IN ({placeholders})
            UNION ALL
            SELECT 1 FROM zone_occupancy WHERE location_id IN ({placeholders})
        )
        """,
        (*location_ids, *location_ids, *location_ids),
    ).fetchone()[0]
    return {
        "entrance_camera": entrance_ready,
        "seating_zones": seating_ready,
        "ai_sales_cameras": ai_config_count > 0,
        "pos": order_count > 0,
        "product_catalog": product_count > 0,
        "ai_sales_monitor": ai_config_count > 0 and product_count > 0,
        "ai_assistant": paid_ai_configured,
        "automatic_alerts": True,
        "ai_accuracy_dashboard": False,
        "occupancy_data": bool(occupancy_data),
        "traffic_data": bool(traffic_data),
        "ai_sales_data": ai_event_count > 0,
    }


def _integration_statuses(connection, cafe_id: str, readiness: dict) -> dict:
    saved = {
        row[0]: row[1]
        for row in connection.execute(
            """
            SELECT integration_key, status FROM cafe_integration_setup
            WHERE cafe_id = ?
            """,
            (cafe_id,),
        ).fetchall()
    }
    statuses = {}
    for key in _INTEGRATION_KEYS:
        if key == "ai_accuracy_dashboard":
            statuses[key] = "unavailable"
        elif readiness.get(key):
            statuses[key] = "configured"
        else:
            statuses[key] = saved.get(key, "not_configured")
    return statuses


def get_cafe_settings(
    db_path: str | Path | None = None,
    cafe_id: str = "default-cafe",
) -> dict:
    with _connection(db_path) as connection:
        cafe_id = _validate_cafe(connection, cafe_id)
        cafe = connection.execute(
            "SELECT cafe_id, name FROM cafes WHERE cafe_id = ?", (cafe_id,)
        ).fetchone()
        owner_profile = _get_owner_profile(connection)
        settings = _get_preferences(connection, cafe_id)
        locations = _locations(connection, cafe_id)
    return {
        **settings,
        "cafe_name": cafe[1],
        "owner_profile": owner_profile,
        "locations": locations,
        "location_count": len(locations),
    }


def get_location_source_readiness(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    location_id = _required_text(location_id, "location_id", 128)
    with _connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT l.cafe_id FROM locations l
            WHERE l.location_id = ?
            """,
            (location_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown location_id: {location_id}")
        return _source_readiness(
            connection,
            row[0],
            [{"location_id": location_id}],
        )


def get_onboarding_state(
    db_path: str | Path | None = None,
    cafe_id: str | None = None,
) -> dict:
    with _connection(db_path) as connection:
        cafes = _cafe_rows(connection)
        owner_profile = _get_owner_profile(connection)
        selected_cafe_id = cafe_id or owner_profile["selected_cafe_id"]
        if selected_cafe_id is None and len(cafes) == 1:
            selected_cafe_id = cafes[0]["cafe_id"]
        if selected_cafe_id is None:
            return {
                "cafes": cafes,
                "cafe_id": None,
                "cafe_name": None,
                "cafe_selection_required": len(cafes) > 1,
                "owner_profile": owner_profile,
                "settings": None,
                "locations": [],
                "current_step": 1,
                "completed": False,
                "completed_at": None,
                "integrations": {},
                "source_readiness": {},
                "google_auth_configured": False,
            }
        selected_cafe_id = _validate_cafe(connection, selected_cafe_id)
        cafe = connection.execute(
            "SELECT name FROM cafes WHERE cafe_id = ?", (selected_cafe_id,)
        ).fetchone()
        settings = _get_preferences(connection, selected_cafe_id)
        locations = _locations(connection, selected_cafe_id)
        onboarding = connection.execute(
            """
            SELECT current_step, completed_at FROM cafe_onboarding
            WHERE cafe_id = ?
            """,
            (selected_cafe_id,),
        ).fetchone()
        readiness = _source_readiness(connection, selected_cafe_id, locations)
        integrations = _integration_statuses(
            connection,
            selected_cafe_id,
            readiness,
        )
    return {
        "cafes": cafes,
        "cafe_id": selected_cafe_id,
        "cafe_name": cafe[0],
        "cafe_selection_required": False,
        "owner_profile": owner_profile,
        "settings": settings,
        "locations": locations,
        "current_step": onboarding[0] if onboarding else 1,
        "completed": bool(onboarding and onboarding[1]),
        "completed_at": onboarding[1] if onboarding else None,
        "integrations": integrations,
        "source_readiness": readiness,
        "google_auth_configured": False,
    }


def select_onboarding_cafe(
    cafe_id: str,
    db_path: str | Path | None = None,
) -> dict:
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        cafe_id = _validate_cafe(connection, cafe_id)
        profile = _get_owner_profile(connection)
        _save_owner_profile(
            connection,
            profile["owner_name"],
            profile["preferred_language"],
            profile["country"],
            cafe_id,
            timestamp,
        )
    return get_onboarding_state(db_path, cafe_id)


def _ensure_location_names(
    connection,
    cafe_id: str,
    location_names: list[str],
    timestamp: str,
) -> list[dict]:
    if not location_names or len(location_names) > 100:
        raise ValueError("A cafe must have between 1 and 100 locations")
    existing = _locations(connection, cafe_id)
    if len(location_names) < len(existing):
        raise ValueError(
            "Existing locations cannot be removed during onboarding; keep at least "
            f"{len(existing)} location names."
        )
    for index, location in enumerate(existing):
        connection.execute(
            "UPDATE locations SET name = ? WHERE location_id = ?",
            (location_names[index], location["location_id"]),
        )
    for name in location_names[len(existing):]:
        location_id = f"location-{uuid4().hex}"
        connection.execute(
            """
            INSERT INTO locations (
                location_id, cafe_id, name, status, created_at
            ) VALUES (?, ?, ?, 'not_connected', ?)
            """,
            (location_id, cafe_id, name, timestamp),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO cafe_state (key, value, updated_at)
            VALUES (?, '0', ?)
            """,
            (f"occupancy:{location_id}", timestamp),
        )
    return _locations(connection, cafe_id)


def _sync_alert_capacities(
    connection,
    locations: list[dict],
    previous_capacity: int | None,
    capacity: int | None,
    timestamp: str,
) -> None:
    for location in locations:
        row = connection.execute(
            "SELECT occupancy_capacity FROM alert_settings WHERE location_id = ?",
            (location["location_id"],),
        ).fetchone()
        if row is None:
            if capacity is not None:
                connection.execute(
                    """
                    INSERT INTO alert_settings (
                        location_id, occupancy_capacity, updated_at
                    ) VALUES (?, ?, ?)
                    """,
                    (location["location_id"], capacity, timestamp),
                )
            continue
        if row[0] is None or row[0] == previous_capacity:
            connection.execute(
                """
                UPDATE alert_settings
                SET occupancy_capacity = ?, updated_at = ?
                WHERE location_id = ?
                """,
                (capacity, timestamp, location["location_id"]),
            )


def _validate_business_settings(data: dict, current: dict) -> dict:
    city = _required_text(data.get("city"), "city", 128)
    address = _optional_text(data.get("address", ""), "address", 256)
    currency = _required_text(data.get("currency", "MAD"), "currency", 3).upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a three-letter currency code")
    time_zone = _required_text(
        data.get("time_zone", "Africa/Casablanca"),
        "time_zone",
        64,
    )
    if not re.fullmatch(r"(?:UTC|[A-Za-z_+-]+/[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*)", time_zone):
        raise ValueError("time_zone must be UTC or an IANA-style region/city")
    hours_value = data.get("business_hours", current["business_hours"])
    business_hours = _normalize_business_hours(hours_value)
    return {
        **current,
        "city": city,
        "address": address,
        "currency": currency,
        "time_zone": time_zone,
        "business_hours": business_hours,
    }


def _validate_owner_profile(data: dict, current: dict) -> dict:
    owner_name = _required_text(data.get("owner_name"), "owner_name", 128)
    preferred_language = data.get(
        "preferred_language",
        current["preferred_language"],
    )
    if preferred_language not in _LANGUAGES:
        raise ValueError("preferred_language must be ar or fr")
    country = _required_text(data.get("country"), "country", 80)
    return {
        "owner_name": owner_name,
        "preferred_language": preferred_language,
        "country": country,
    }


def _save_integration_statuses(
    connection,
    cafe_id: str,
    statuses: object,
    timestamp: str,
) -> None:
    if not isinstance(statuses, dict):
        raise ValueError("integrations must be an object")
    if set(statuses) - _INTEGRATION_KEYS:
        raise ValueError("integrations contains an unsupported key")
    for key, status in statuses.items():
        if status not in _INTEGRATION_STATUSES:
            raise ValueError(
                f"integrations.{key} must be not_configured, configured, deferred, "
                "or unavailable"
            )
        if key == "ai_accuracy_dashboard" and status != "unavailable":
            raise ValueError("The dedicated AI accuracy dashboard is unavailable")
        connection.execute(
            """
            INSERT INTO cafe_integration_setup (
                cafe_id, integration_key, status, updated_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(cafe_id, integration_key) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (cafe_id, key, status, timestamp),
        )


def save_onboarding_step(
    cafe_id: str,
    step: int,
    data: dict,
    next_step: int,
    db_path: str | Path | None = None,
) -> dict:
    if type(step) is not int or step not in {1, 2, 3, 4, 5, 6}:
        raise ValueError("step must be an integer from 1 to 6")
    if type(next_step) is not int or not 1 <= next_step <= 7:
        raise ValueError("next_step must be an integer from 1 to 7")
    if not isinstance(data, dict):
        raise ValueError("step data must be an object")

    timestamp = _timestamp()
    with _connection(db_path) as connection:
        cafe_id = _validate_cafe(connection, cafe_id)
        current_step_row = connection.execute(
            "SELECT current_step FROM cafe_onboarding WHERE cafe_id = ?",
            (cafe_id,),
        ).fetchone()
        current_step = current_step_row[0] if current_step_row else 1
        if step > current_step:
            raise ValueError(f"Complete step {current_step} before continuing")
        if next_step not in {step, step + 1} and not (
            current_step == 7 and next_step == 7
        ):
            raise ValueError("next_step must stay on this step or advance by one")

        if step == 1:
            owner = _validate_owner_profile(data, _get_owner_profile(connection))
            _save_owner_profile(
                connection,
                owner["owner_name"],
                owner["preferred_language"],
                owner["country"],
                cafe_id,
                timestamp,
            )
        elif step == 2:
            if not _get_owner_profile(connection)["owner_name"]:
                raise ValueError("Complete the owner profile before cafe information")
            cafe_name = _required_text(data.get("cafe_name"), "cafe_name", 128)
            current = _get_preferences(connection, cafe_id)
            settings = _validate_business_settings(data, current)
            connection.execute(
                "UPDATE cafes SET name = ? WHERE cafe_id = ?",
                (cafe_name, cafe_id),
            )
            _save_preferences(connection, settings, timestamp)
        elif step == 3:
            count = _positive_int(data.get("location_count"), "location_count")
            if count > 100:
                raise ValueError("location_count cannot exceed 100")
            table_count = _positive_int(
                data.get("table_count"),
                "table_count",
                allow_zero=True,
            )
            capacity = data.get("capacity")
            if capacity is not None:
                capacity = _positive_int(capacity, "capacity")
            location_names = data.get("location_names")
            if (
                not isinstance(location_names, list)
                or len(location_names) != count
                or any(not isinstance(name, str) for name in location_names)
            ):
                raise ValueError(
                    "location_names must contain one name for every location"
                )
            normalized_names = [
                _required_text(name, f"location_names[{index}]", 128)
                for index, name in enumerate(location_names)
            ]
            existing_location_ids = {
                location["location_id"] for location in _locations(connection, cafe_id)
            }
            locations = _ensure_location_names(
                connection,
                cafe_id,
                normalized_names,
                timestamp,
            )
            current = _get_preferences(connection, cafe_id)
            previous_capacity = current["capacity"]
            current["table_count"] = table_count
            current["capacity"] = capacity
            current["location_count"] = len(locations)
            _save_preferences(connection, current, timestamp)
            if previous_capacity != capacity or any(
                location["location_id"] not in existing_location_ids
                for location in locations
            ):
                _sync_alert_capacities(
                    connection,
                    locations,
                    previous_capacity,
                    capacity,
                    timestamp,
                )
        elif step in {4, 5, 6} and "integrations" in data:
            _save_integration_statuses(
                connection,
                cafe_id,
                data["integrations"],
                timestamp,
            )

        connection.execute(
            """
            INSERT INTO cafe_onboarding (cafe_id, current_step, completed_at, updated_at)
            VALUES (?, ?, NULL, ?)
            ON CONFLICT(cafe_id) DO UPDATE SET
                current_step = excluded.current_step,
                updated_at = excluded.updated_at
            """,
            (cafe_id, next_step, timestamp),
        )
    return get_onboarding_state(db_path, cafe_id)


def complete_onboarding(
    cafe_id: str,
    db_path: str | Path | None = None,
) -> dict:
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        cafe_id = _validate_cafe(connection, cafe_id)
        owner = _get_owner_profile(connection)
        if not owner["owner_name"] or not owner["country"]:
            raise ValueError("Complete the owner profile before finishing setup")
        row = connection.execute(
            """
            SELECT c.name, p.city, p.currency, p.time_zone, p.location_count,
                   o.current_step
            FROM cafes c
            LEFT JOIN cafe_preferences p ON p.cafe_id = c.cafe_id
            LEFT JOIN cafe_onboarding o ON o.cafe_id = c.cafe_id
            WHERE c.cafe_id = ?
            """,
            (cafe_id,),
        ).fetchone()
        if row is None or not row[0] or not row[1] or not row[2] or not row[3]:
            raise ValueError("Complete cafe information before finishing setup")
        if row[5] != 7:
            raise ValueError("Review the setup summary before finishing")
        if not _locations(connection, cafe_id):
            raise ValueError("At least one cafe location is required")
        connection.execute(
            """
            UPDATE cafe_onboarding
            SET completed_at = COALESCE(completed_at, ?), updated_at = ?
            WHERE cafe_id = ?
            """,
            (timestamp, timestamp, cafe_id),
        )
        _save_integration_statuses(
            connection,
            cafe_id,
            {"ai_accuracy_dashboard": "unavailable"},
            timestamp,
        )
        _save_owner_profile(
            connection,
            owner["owner_name"],
            owner["preferred_language"],
            owner["country"],
            cafe_id,
            timestamp,
        )
    return get_onboarding_state(db_path, cafe_id)


def save_cafe_settings(
    cafe_id: str,
    owner_profile: dict,
    settings: dict,
    db_path: str | Path | None = None,
) -> dict:
    if not isinstance(owner_profile, dict) or not isinstance(settings, dict):
        raise ValueError("owner_profile and settings must be objects")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        cafe_id = _validate_cafe(connection, cafe_id)
        owner = _validate_owner_profile(owner_profile, _get_owner_profile(connection))
        current = _get_preferences(connection, cafe_id)
        business = _validate_business_settings(settings, current)
        table_count = _positive_int(
            settings.get("table_count", current["table_count"]),
            "table_count",
            allow_zero=True,
        )
        capacity = settings.get("capacity", current["capacity"])
        if capacity is not None:
            capacity = _positive_int(capacity, "capacity")
        locations_value = settings.get(
            "location_names",
            [location["name"] for location in _locations(connection, cafe_id)],
        )
        if not isinstance(locations_value, list) or not locations_value:
            raise ValueError("At least one location name is required")
        location_names = [
            _required_text(name, f"location_names[{index}]", 128)
            for index, name in enumerate(locations_value)
        ]
        existing_location_ids = {
            location["location_id"]
            for location in _locations(connection, cafe_id)
        }
        locations = _ensure_location_names(
            connection,
            cafe_id,
            location_names,
            timestamp,
        )
        business["table_count"] = table_count
        business["capacity"] = capacity
        business["location_count"] = len(locations)
        _save_preferences(connection, business, timestamp)
        if current["capacity"] != capacity or any(
            location["location_id"] not in existing_location_ids
            for location in locations
        ):
            _sync_alert_capacities(
                connection,
                locations,
                current["capacity"],
                capacity,
                timestamp,
            )
        connection.execute(
            "UPDATE cafes SET name = ? WHERE cafe_id = ?",
            (_required_text(settings.get("cafe_name"), "cafe_name", 128), cafe_id),
        )
        _save_owner_profile(
            connection,
            owner["owner_name"],
            owner["preferred_language"],
            owner["country"],
            cafe_id,
            timestamp,
        )
    return get_cafe_settings(db_path, cafe_id)
