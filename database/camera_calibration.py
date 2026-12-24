import json
import math
from pathlib import Path

from database.core import (
    _connection,
    _required_text,
    _timestamp,
    _validate_location,
)


def _point(value: object, field: str) -> tuple[float, float]:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(
            isinstance(coordinate, bool)
            or not isinstance(coordinate, (int, float))
            or not math.isfinite(coordinate)
            or coordinate < 0
            or coordinate > 1
            for coordinate in value
        )
    ):
        raise ValueError(f"{field} must be a normalized [x, y] pair")
    return (float(value[0]), float(value[1]))


def _orientation(
    first: tuple[float, float],
    second: tuple[float, float],
    third: tuple[float, float],
) -> float:
    return (
        (second[0] - first[0]) * (third[1] - first[1])
        - (second[1] - first[1]) * (third[0] - first[0])
    )


def _on_segment(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> bool:
    return (
        abs(_orientation(start, end, point)) <= 1e-9
        and min(start[0], end[0]) <= point[0] <= max(start[0], end[0])
        and min(start[1], end[1]) <= point[1] <= max(start[1], end[1])
    )


def _segments_intersect(
    first_start: tuple[float, float],
    first_end: tuple[float, float],
    second_start: tuple[float, float],
    second_end: tuple[float, float],
) -> bool:
    first_orientation = _orientation(first_start, first_end, second_start)
    second_orientation = _orientation(first_start, first_end, second_end)
    third_orientation = _orientation(second_start, second_end, first_start)
    fourth_orientation = _orientation(second_start, second_end, first_end)
    if (
        (first_orientation > 0) != (second_orientation > 0)
        and (third_orientation > 0) != (fourth_orientation > 0)
    ):
        return True
    return (
        abs(first_orientation) <= 1e-9
        and _on_segment(second_start, first_start, first_end)
        or abs(second_orientation) <= 1e-9
        and _on_segment(second_end, first_start, first_end)
        or abs(third_orientation) <= 1e-9
        and _on_segment(first_start, second_start, second_end)
        or abs(fourth_orientation) <= 1e-9
        and _on_segment(first_end, second_start, second_end)
    )


def _polygon(value: object, field: str) -> list[list[float]]:
    if not isinstance(value, list) or len(value) < 3 or len(value) > 100:
        raise ValueError(f"{field} must contain between 3 and 100 points")
    points = [_point(point, field) for point in value]
    if len(set(points)) != len(points):
        raise ValueError(f"{field} must not contain duplicate points")
    area = sum(
        points[index][0] * points[(index + 1) % len(points)][1]
        - points[(index + 1) % len(points)][0] * points[index][1]
        for index in range(len(points))
    )
    if abs(area) < 1e-9:
        raise ValueError(f"{field} must enclose a non-zero area")
    for index in range(len(points)):
        first_start = points[index]
        first_end = points[(index + 1) % len(points)]
        for other in range(index + 1, len(points)):
            second_start = points[other]
            second_end = points[(other + 1) % len(points)]
            if (
                second_start == first_start
                or second_start == first_end
                or second_end == first_start
                or second_end == first_end
            ):
                continue
            if _segments_intersect(
                first_start,
                first_end,
                second_start,
                second_end,
            ):
                raise ValueError(f"{field} must not self-intersect")
    return [[point[0], point[1]] for point in points]


def _line(value: object, field: str) -> tuple[str, list[list[float]], str]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    axis = value.get("axis")
    if axis not in {"vertical", "horizontal"}:
        raise ValueError(f"{field}.axis must be vertical or horizontal")
    line = value.get("line")
    if not isinstance(line, list) or len(line) != 2:
        raise ValueError(f"{field}.line must contain two points")
    points = [_point(point, f"{field}.line") for point in line]
    if points[0] == points[1]:
        raise ValueError(f"{field}.line must have distinct endpoints")
    if axis == "vertical":
        if abs(points[0][0] - points[1][0]) > 0.02:
            raise ValueError(f"{field}.line must be vertical")
        if abs(points[0][1] - points[1][1]) < 0.05:
            raise ValueError(f"{field}.line must span at least 5% of the frame")
    else:
        if abs(points[0][1] - points[1][1]) > 0.02:
            raise ValueError(f"{field}.line must be horizontal")
        if abs(points[0][0] - points[1][0]) < 0.05:
            raise ValueError(f"{field}.line must span at least 5% of the frame")
    directions = (
        {"left-to-right", "right-to-left"}
        if axis == "vertical"
        else {"top-to-bottom", "bottom-to-top"}
    )
    direction = value.get("entry_direction")
    if direction not in directions:
        raise ValueError(f"{field}.entry_direction is invalid for {axis} line")
    return axis, [[point[0], point[1]] for point in points], direction


def normalize_camera_calibration(
    payload: object,
    location_id: str,
) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Calibration settings must be an object")
    camera_id = _required_text(payload.get("camera_id"), "camera_id", 128)
    device_index = payload.get("device_index")
    if (
        device_index is not None
        and (
            type(device_index) is not int
            or device_index < 0
            or device_index > 999
        )
    ):
        raise ValueError("device_index must be a non-negative integer")

    settings: dict = {
        "location_id": location_id,
        "camera_id": camera_id,
        "device_index": device_index,
    }
    entrance = payload.get("entrance")
    if entrance is not None:
        axis, line, direction = _line(entrance, "entrance")
        settings["entrance"] = {
            "axis": axis,
            "line": line,
            "entry_direction": direction,
        }

    seating_zones = payload.get("seating_zones")
    if seating_zones is not None:
        if not isinstance(seating_zones, list) or len(seating_zones) > 100:
            raise ValueError("seating_zones must contain at most 100 zones")
        normalized_zones = []
        seen_ids = set()
        for zone in seating_zones:
            if not isinstance(zone, dict):
                raise ValueError("Every seating zone must be an object")
            zone_id = _required_text(zone.get("id"), "zone id", 64)
            if zone_id in seen_ids:
                raise ValueError(f"Duplicate zone ID: {zone_id}")
            seen_ids.add(zone_id)
            normalized_zones.append(
                {
                    "id": zone_id,
                    "name": _required_text(zone.get("name"), "zone name", 128),
                    "polygon": _polygon(zone.get("polygon"), f"zone {zone_id}"),
                }
            )
        settings["seating_zones"] = normalized_zones

    counter_region = payload.get("counter_region")
    if counter_region is not None:
        settings["counter_region"] = _polygon(counter_region, "counter_region")

    if not any(
        key in settings
        for key in ("entrance", "seating_zones", "counter_region")
    ):
        raise ValueError("At least one calibration section is required")
    return settings


def save_camera_calibration(
    payload: object,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        settings = normalize_camera_calibration(payload, location_id)
        timestamp = _timestamp()
        connection.execute(
            """
            INSERT INTO camera_calibrations (
                location_id, camera_id, device_index, settings_json, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(location_id, camera_id) DO UPDATE SET
                device_index = excluded.device_index,
                settings_json = excluded.settings_json,
                updated_at = excluded.updated_at
            """,
            (
                location_id,
                settings["camera_id"],
                settings["device_index"],
                json.dumps(settings, ensure_ascii=False),
                timestamp,
            ),
        )
    settings["updated_at"] = timestamp
    return settings


def get_camera_calibration(
    camera_id: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict | None:
    camera_id = _required_text(camera_id, "camera_id", 128)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT settings_json, updated_at
            FROM camera_calibrations
            WHERE location_id = ? AND camera_id = ?
            """,
            (location_id, camera_id),
        ).fetchone()
    if row is None:
        return None
    settings = json.loads(row[0])
    settings["updated_at"] = row[1]
    return settings


def list_camera_calibrations(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> list[dict]:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        rows = connection.execute(
            """
            SELECT settings_json, updated_at
            FROM camera_calibrations
            WHERE location_id = ?
            ORDER BY camera_id
            """,
            (location_id,),
        ).fetchall()
    result = []
    for settings_json, updated_at in rows:
        settings = json.loads(settings_json)
        settings["updated_at"] = updated_at
        result.append(settings)
    return result


def delete_camera_calibration(
    camera_id: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> bool:
    camera_id = _required_text(camera_id, "camera_id", 128)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        cursor = connection.execute(
            """
            DELETE FROM camera_calibrations
            WHERE location_id = ? AND camera_id = ?
            """,
            (location_id, camera_id),
        )
    return cursor.rowcount > 0
