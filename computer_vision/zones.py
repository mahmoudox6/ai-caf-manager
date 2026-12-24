import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CameraZone:
    id: str
    name: str
    polygon: tuple[tuple[float, float], ...]


def load_zones(path: str | Path) -> list[CameraZone]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("zones"), list):
        raise ValueError("Zone configuration must contain a 'zones' list")
    if not 1 <= len(data["zones"]) <= 100:
        raise ValueError("Zone configuration must contain between 1 and 100 zones")

    zones = []
    seen_ids = set()
    for zone in data["zones"]:
        if not isinstance(zone, dict):
            raise ValueError("Every zone must be an object")
        zone_id = zone.get("id")
        name = zone.get("name")
        points = zone.get("polygon")
        if not isinstance(zone_id, str) or not zone_id.strip() or len(zone_id) > 64:
            raise ValueError("Each zone needs a non-empty ID of at most 64 characters")
        zone_id = zone_id.strip()
        if zone_id in seen_ids:
            raise ValueError(f"Duplicate zone ID: {zone_id}")
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError(f"Zone {zone_id} needs a non-empty name")
        if not isinstance(points, list) or len(points) < 3 or len(points) > 100:
            raise ValueError(f"Zone {zone_id} polygon needs between 3 and 100 points")
        polygon = []
        for point in points:
            if (
                not isinstance(point, list)
                or len(point) != 2
                or any(type(value) not in {int, float} for value in point)
                or any(not math.isfinite(value) or not 0 <= value <= 1 for value in point)
            ):
                raise ValueError(f"Zone {zone_id} points must be normalized [x, y] pairs")
            polygon.append((float(point[0]), float(point[1])))
        if len(set(polygon)) < 3:
            raise ValueError(f"Zone {zone_id} polygon needs at least 3 distinct points")
        area = sum(
            polygon[index][0] * polygon[(index + 1) % len(polygon)][1]
            - polygon[(index + 1) % len(polygon)][0] * polygon[index][1]
            for index in range(len(polygon))
        )
        if abs(area) < 1e-9:
            raise ValueError(f"Zone {zone_id} polygon must enclose an area")
        seen_ids.add(zone_id)
        zones.append(CameraZone(zone_id, name.strip(), tuple(polygon)))
    return zones


class ZoneCounter:
    def __init__(self, zones: list[CameraZone]) -> None:
        if not zones:
            raise ValueError("At least one camera zone is required")
        ids = [zone.id for zone in zones]
        if len(ids) != len(set(ids)):
            raise ValueError("Camera zone IDs must be unique")
        self.zones = zones

    @staticmethod
    def _contains(point: tuple[float, float], polygon: tuple[tuple[float, float], ...]) -> bool:
        x, y = point
        inside = False
        previous_x, previous_y = polygon[-1]
        for current_x, current_y in polygon:
            if (current_y > y) != (previous_y > y):
                crossing_x = (
                    (previous_x - current_x) * (y - current_y)
                    / (previous_y - current_y)
                    + current_x
                )
                if x < crossing_x:
                    inside = not inside
            previous_x, previous_y = current_x, current_y
        return inside

    def count(self, tracks: list[tuple[int, float, float]]) -> dict[str, int]:
        occupants = {zone.id: set() for zone in self.zones}
        for track_id, x, y in tracks:
            if type(track_id) is not int or track_id < 0:
                raise ValueError("track IDs must be non-negative integers")
            if (
                type(x) not in {int, float}
                or type(y) not in {int, float}
                or not math.isfinite(x)
                or not math.isfinite(y)
                or not 0 <= x <= 1
                or not 0 <= y <= 1
            ):
                raise ValueError("Track centers must be normalized coordinates")
            for zone in self.zones:
                if self._contains((x, y), zone.polygon):
                    occupants[zone.id].add(track_id)
        return {zone_id: len(track_ids) for zone_id, track_ids in occupants.items()}
