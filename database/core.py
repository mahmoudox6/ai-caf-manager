from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
import os
import sqlite3
from typing import Iterator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("CAFE_DB_PATH", str(PROJECT_ROOT / "database" / "cafe.db")))


@contextmanager
def _connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    path = Path(db_path) if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _day_bounds(day: date) -> tuple[str, str]:
    return day.isoformat(), (day + timedelta(days=1)).isoformat()


def _timestamp(value: datetime | str | None = None) -> str:
    if value is None:
        return datetime.now().astimezone().isoformat(timespec="seconds")
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat(timespec="seconds")


def _required_text(value: object, field: str, max_length: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{field} must be a non-empty string of at most {max_length} characters")
    return value.strip()


def _validate_location(connection: sqlite3.Connection, location_id: str) -> str:
    location_id = _required_text(location_id, "location_id", 128)
    if connection.execute(
        "SELECT 1 FROM locations WHERE location_id = ?", (location_id,)
    ).fetchone() is None:
        raise ValueError(f"Unknown location_id: {location_id}")
    return location_id


def _validate_roi(value: object, field: str) -> list[list[float]]:
    if not isinstance(value, list) or len(value) < 3 or len(value) > 100:
        raise ValueError(f"{field} must contain between 3 and 100 points")
    points: list[list[float]] = []
    for point in value:
        if (
            not isinstance(point, list)
            or len(point) != 2
            or any(
                isinstance(coordinate, bool)
                or not isinstance(coordinate, (int, float))
                or coordinate < 0
                or coordinate > 1
                for coordinate in point
            )
        ):
            raise ValueError(
                f"{field} points must be normalized [x, y] coordinate pairs"
            )
        points.append([float(point[0]), float(point[1])])
    return points


def _occupancy_key(location_id: str) -> str:
    return f"occupancy:{location_id}"

