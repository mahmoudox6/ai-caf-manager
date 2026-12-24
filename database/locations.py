from datetime import date, datetime
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

from database.core import (
    DB_PATH,
    _connection,
    _required_text,
    _timestamp,
    _validate_location,
)


def create_cafe(
    name: str,
    first_location_name: str,
    db_path: str | Path | None = None,
) -> dict:
    name = _required_text(name, "cafe name", 128)
    first_location_name = _required_text(first_location_name, "location name", 128)
    cafe_id = f"cafe-{uuid4().hex}"
    location_id = f"location-{uuid4().hex}"
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute(
            "INSERT INTO cafes (cafe_id, name, created_at) VALUES (?, ?, ?)",
            (cafe_id, name, timestamp),
        )
        connection.execute(
            """
            INSERT INTO locations
                (location_id, cafe_id, name, status, created_at)
            VALUES (?, ?, ?, 'not_connected', ?)
            """,
            (location_id, cafe_id, first_location_name, timestamp),
        )
        connection.execute(
            """
            INSERT INTO cafe_subscriptions
                (cafe_id, plan, status, billing_provider, updated_at)
            VALUES (?, 'starter', 'demo', NULL, ?)
            """,
            (cafe_id, timestamp),
        )
        connection.execute(
            """
            INSERT INTO cafe_state (key, value, updated_at)
            VALUES (?, '0', ?)
            """,
            (f"occupancy:{location_id}", timestamp),
        )
    return {
        "cafe_id": cafe_id,
        "name": name,
        "locations": [
            {
                "location_id": location_id,
                "name": first_location_name,
                "status": "not_connected",
            }
        ],
        "subscription": {
            "plan": "starter",
            "status": "demo",
            "billing_provider": None,
        },
    }


def create_location(
    cafe_id: str,
    name: str,
    db_path: str | Path | None = None,
) -> dict:
    cafe_id = _required_text(cafe_id, "cafe_id", 128)
    name = _required_text(name, "location name", 128)
    location_id = f"location-{uuid4().hex}"
    with _connection(db_path) as connection:
        cafe = connection.execute(
            "SELECT 1 FROM cafes WHERE cafe_id = ?", (cafe_id,)
        ).fetchone()
        if cafe is None:
            raise ValueError(f"Unknown cafe_id: {cafe_id}")
        connection.execute(
            """
            INSERT INTO locations
                (location_id, cafe_id, name, status, created_at)
            VALUES (?, ?, ?, 'not_connected', ?)
            """,
            (location_id, cafe_id, name, _timestamp()),
        )
        connection.execute(
            """
            INSERT INTO cafe_state (key, value, updated_at)
            VALUES (?, '0', ?)
            """,
            (f"occupancy:{location_id}", _timestamp()),
        )
    return {
        "location_id": location_id,
        "cafe_id": cafe_id,
        "name": name,
        "status": "not_connected",
    }


def get_cafes(db_path: str | Path | None = None) -> list[dict]:
    with _connection(db_path) as connection:
        cafes = connection.execute(
            """
            SELECT c.cafe_id, c.name, c.created_at, s.plan, s.status,
                s.billing_provider
            FROM cafes c
            JOIN cafe_subscriptions s ON s.cafe_id = c.cafe_id
            ORDER BY c.created_at, c.cafe_id
            """
        ).fetchall()
        locations = connection.execute(
            """
            SELECT location_id, cafe_id, name, status, created_at
            FROM locations
            ORDER BY cafe_id, created_at, location_id
            """
        ).fetchall()
    locations_by_cafe: dict[str, list[dict]] = {}
    for location_id, cafe_id, name, status, created_at in locations:
        locations_by_cafe.setdefault(cafe_id, []).append(
            {
                "location_id": location_id,
                "name": name,
                "status": status,
                "created_at": created_at,
            }
        )
    return [
        {
            "cafe_id": row[0],
            "name": row[1],
            "created_at": row[2],
            "subscription": {
                "plan": row[3],
                "status": row[4],
                "billing_provider": row[5],
            },
            "locations": locations_by_cafe.get(row[0], []),
        }
        for row in cafes
    ]


def set_cafe_plan(
    cafe_id: str,
    plan: str,
    db_path: str | Path | None = None,
) -> dict:
    cafe_id = _required_text(cafe_id, "cafe_id", 128)
    plan = _required_text(plan, "plan", 32).lower()
    if plan not in {"starter", "growth", "enterprise"}:
        raise ValueError("plan must be starter, growth, or enterprise")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        cursor = connection.execute(
            """
            UPDATE cafe_subscriptions
            SET plan = ?, status = 'demo', billing_provider = NULL,
                external_subscription_id = NULL, updated_at = ?
            WHERE cafe_id = ?
            """,
            (plan, timestamp, cafe_id),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Unknown cafe_id: {cafe_id}")
    return {
        "cafe_id": cafe_id,
        "plan": plan,
        "status": "demo",
        "billing_provider": None,
    }


def get_locations(
    db_path: str | Path | None = None,
    cafe_id: str | None = None,
) -> list[dict]:
    with _connection(db_path) as connection:
        if cafe_id is None:
            rows = connection.execute(
                """
                SELECT location_id, cafe_id, name, status
                FROM locations
                ORDER BY cafe_id, name, location_id
                """
            ).fetchall()
        else:
            cafe_id = _required_text(cafe_id, "cafe_id", 128)
            rows = connection.execute(
                """
                SELECT location_id, cafe_id, name, status
                FROM locations
                WHERE cafe_id = ?
                ORDER BY name, location_id
                """,
                (cafe_id,),
            ).fetchall()
    return [
        {
            "location_id": row[0],
            "cafe_id": row[1],
            "name": row[2],
            "status": row[3],
        }
        for row in rows
    ]

