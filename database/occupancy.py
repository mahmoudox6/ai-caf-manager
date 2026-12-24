from datetime import date, datetime
from pathlib import Path
import json
import sqlite3

from database.core import (
    _connection,
    _day_bounds,
    _occupancy_key,
    _required_text,
    _timestamp,
    _validate_location,
)


def save_zone_occupancy(
    camera_id: str,
    occupancies: list[dict],
    db_path: str | Path | None = None,
    updated_at: datetime | str | None = None,
    location_id: str = "main",
) -> None:
    camera_id = _required_text(camera_id, "camera_id", 128)
    if not isinstance(occupancies, list) or not occupancies:
        raise ValueError("occupancies must be a non-empty list")
    timestamp = _timestamp(updated_at)
    normalized = []
    seen_zone_ids = set()
    for zone in occupancies:
        if not isinstance(zone, dict):
            raise ValueError("Every zone occupancy must be an object")
        zone_id = _required_text(zone.get("zone_id"), "zone_id", 64)
        if zone_id in seen_zone_ids:
            raise ValueError(f"Duplicate zone ID: {zone_id}")
        seen_zone_ids.add(zone_id)
        occupancy = zone.get("occupancy")
        if type(occupancy) is not int or occupancy < 0:
            raise ValueError("occupancy must be a non-negative integer")
        normalized.append(
            (
                location_id,
                camera_id,
                zone_id,
                _required_text(zone.get("name"), "zone name", 128),
                occupancy,
                timestamp,
            )
        )
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM zone_occupancy WHERE location_id = ? AND camera_id = ? "
            "AND zone_id NOT IN ({})".format(
                ",".join("?" for _ in seen_zone_ids)
            ),
            (location_id, camera_id, *seen_zone_ids),
        )
        connection.executemany(
            """
            INSERT INTO zone_occupancy
                (location_id, camera_id, zone_id, zone_name, occupancy, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(location_id, camera_id, zone_id) DO UPDATE SET
                zone_name = excluded.zone_name,
                occupancy = excluded.occupancy,
                updated_at = excluded.updated_at
            """,
            normalized,
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )


def get_zone_occupancy(
    db_path: str | Path | None = None,
    location_id: str | None = None,
) -> list[dict]:
    with _connection(db_path) as connection:
        if location_id is not None:
            location_id = _validate_location(connection, location_id)
            rows = connection.execute(
                """
                SELECT location_id, camera_id, zone_id, zone_name, occupancy, updated_at
                FROM zone_occupancy
                WHERE location_id = ?
                ORDER BY camera_id, zone_name
                """,
                (location_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT location_id, camera_id, zone_id, zone_name, occupancy, updated_at
                FROM zone_occupancy
                ORDER BY location_id, camera_id, zone_name
                """
            ).fetchall()
    return [
        {
            "location_id": row[0],
            "camera_id": row[1],
            "zone_id": row[2],
            "name": row[3],
            "occupancy": row[4],
            "updated_at": row[5],
        }
        for row in rows
    ]


def get_occupancy(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> int:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            "SELECT value FROM cafe_state WHERE key = ?",
            (_occupancy_key(location_id),),
        ).fetchone()
        if row is None:
            raise RuntimeError("Database is not initialized; call init_db() first")
        try:
            occupancy = int(row[0])
        except ValueError as error:
            raise RuntimeError("Persisted occupancy is invalid") from error
        if occupancy < 0:
            raise RuntimeError("Persisted occupancy cannot be negative")
        return occupancy


def save_event(
    track_id: int | None,
    direction: str,
    occupancy: int,
    camera_id: str = "camera-0",
    event_time: datetime | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> None:
    if direction not in {"ENTER", "EXIT"}:
        raise ValueError("direction must be 'ENTER' or 'EXIT'")
    if type(occupancy) is not int or occupancy < 0:
        raise ValueError("occupancy must be a non-negative integer")
    if not isinstance(camera_id, str) or not camera_id.strip():
        raise ValueError("camera_id cannot be empty")
    timestamp = _timestamp(event_time)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        connection.execute(
            """
            INSERT INTO crossing_events
                (track_id, direction, event_time, occupancy, camera_id, location_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (track_id, direction, timestamp, occupancy, camera_id, location_id),
        )
        connection.execute(
            """
            INSERT INTO cafe_state (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (_occupancy_key(location_id), str(occupancy), timestamp),
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )


def record_crossing(
    track_id: int,
    direction: str,
    camera_id: str = "camera-0",
    event_time: datetime | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> int:
    if type(track_id) is not int or track_id < 0:
        raise ValueError("track_id must be a non-negative integer")
    if direction not in {"ENTER", "EXIT"}:
        raise ValueError("direction must be 'ENTER' or 'EXIT'")
    if not isinstance(camera_id, str) or not camera_id.strip():
        raise ValueError("camera_id cannot be empty")
    timestamp = _timestamp(event_time)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        state_key = _occupancy_key(location_id)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT value FROM cafe_state WHERE key = ?", (state_key,)
        ).fetchone()
        if row is None:
            raise RuntimeError("Database is not initialized; call init_db() first")
        current = int(row[0])
        occupancy = current + 1 if direction == "ENTER" else max(0, current - 1)
        connection.execute(
            """
            INSERT INTO crossing_events
                (track_id, direction, event_time, occupancy, camera_id, location_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (track_id, direction, timestamp, occupancy, camera_id, location_id),
        )
        connection.execute(
            """
            UPDATE cafe_state SET value = ?, updated_at = ?
            WHERE key = ?
            """,
            (str(occupancy), timestamp, state_key),
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )
    return occupancy


def set_occupancy(
    occupancy: int,
    note: str,
    db_path: str | Path | None = None,
    adjusted_at: datetime | str | None = None,
    location_id: str = "main",
) -> None:
    if type(occupancy) is not int or occupancy < 0:
        raise ValueError("occupancy must be a non-negative integer")
    if not isinstance(note, str) or not note.strip():
        raise ValueError("note cannot be empty")
    timestamp = _timestamp(adjusted_at)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        state_key = _occupancy_key(location_id)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT value FROM cafe_state WHERE key = ?", (state_key,)
        ).fetchone()
        if row is None:
            raise RuntimeError("Database is not initialized; call init_db() first")
        previous = int(row[0])
        connection.execute(
            """
            INSERT INTO occupancy_adjustments
                (previous_occupancy, new_occupancy, note, adjusted_at, location_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (previous, occupancy, note.strip(), timestamp, location_id),
        )
        connection.execute(
            """
            UPDATE cafe_state SET value = ?, updated_at = ?
            WHERE key = ?
            """,
            (str(occupancy), timestamp, state_key),
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )


def get_daily_summary(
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
    day_start, day_end = _day_bounds(selected_date)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        events = connection.execute(
            """
            SELECT id, direction, event_time, occupancy
            FROM crossing_events
            WHERE event_time >= ? AND event_time < ? AND location_id = ?
            ORDER BY event_time, id
            """,
            (day_start, day_end, location_id),
        ).fetchall()
        adjustments = connection.execute(
            """
            SELECT id, adjusted_at, new_occupancy
            FROM occupancy_adjustments
            WHERE adjusted_at >= ? AND adjusted_at < ? AND location_id = ?
            ORDER BY adjusted_at, id
            """,
            (day_start, day_end, location_id),
        ).fetchall()
        hourly = {
            f"{hour:02d}:00": {"hour": f"{hour:02d}:00", "entries": 0, "exits": 0}
            for hour in range(24)
        }
        for _, direction, event_time, _ in events:
            hour = event_time[11:13] + ":00"
            if hour in hourly:
                field = "entries" if direction == "ENTER" else "exits"
                hourly[hour][field] += 1
        live_occupancy = connection.execute(
            "SELECT value FROM cafe_state WHERE key = ?",
            (_occupancy_key(location_id),),
        ).fetchone()
        if live_occupancy is None:
            raise RuntimeError("Database is not initialized; call init_db() first")
        opening = connection.execute(
            """
            SELECT occupancy FROM (
                SELECT occupancy, event_time, id, 0 AS priority
                FROM crossing_events
                WHERE substr(event_time, 1, 10) < ? AND location_id = ?
                UNION ALL
                SELECT new_occupancy AS occupancy, adjusted_at AS event_time,
                    id, 1 AS priority
                FROM occupancy_adjustments
                WHERE substr(adjusted_at, 1, 10) < ? AND location_id = ?
            )
            ORDER BY event_time DESC, priority DESC, id DESC
            LIMIT 1
            """,
            (date_key, location_id, date_key, location_id),
        ).fetchone()
    entries = sum(1 for _, direction, _, _ in events if direction == "ENTER")
    exits = sum(1 for _, direction, _, _ in events if direction == "EXIT")
    transitions = sorted(
        [(event_time, 0, event_id, int(occupancy)) for event_id, _, event_time, occupancy in events]
        + [(adjusted_at, 1, adjustment_id, int(occupancy))
           for adjustment_id, adjusted_at, occupancy in adjustments]
    )
    opening_occupancy = int(opening[0]) if opening else 0
    closing_occupancy = transitions[-1][3] if transitions else opening_occupancy
    return {
        "date": date_key,
        "entries": entries,
        "exits": exits,
        "opening_occupancy": opening_occupancy,
        "closing_occupancy": closing_occupancy,
        "live_occupancy": int(live_occupancy[0]),
        "peak_occupancy": max(
            [opening_occupancy] + [transition[3] for transition in transitions]
        ),
        "hourly": list(hourly.values()),
    }


def get_recent_events(
    limit: int = 20,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        rows = connection.execute(
            """
            SELECT id, track_id, direction, event_time, occupancy, camera_id
            FROM crossing_events WHERE location_id = ? ORDER BY id DESC LIMIT ?
            """,
            (location_id, limit),
        ).fetchall()
    return [
        {
            "id": row[0],
            "track_id": row[1],
            "direction": row[2],
            "event_time": row[3],
            "occupancy": row[4],
            "camera_id": row[5],
        }
        for row in rows
    ]

