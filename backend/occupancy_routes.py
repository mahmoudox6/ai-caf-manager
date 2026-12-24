from database.local_db import evaluate_alerts, set_occupancy


class OccupancyRoutesMixin:
    def _handle_occupancy_post(self, request_path: str) -> bool:
        if request_path != "/api/occupancy":
            return False

        db_path = self._database_path()
        try:
            payload = self._read_json()
            occupancy = payload.get("occupancy")
            note = payload.get("note")
            if type(occupancy) is not int or occupancy < 0:
                raise ValueError("occupancy must be a non-negative integer")
            if not isinstance(note, str) or not note.strip():
                raise ValueError("note is required")
            location_id = payload.get("location_id", "main")
            set_occupancy(
                occupancy,
                note,
                db_path,
                location_id=location_id,
            )
            evaluate_alerts(db_path, location_id)
        except ValueError as error:
            self._send(400, {"error": str(error)})
            return True
        self._send(200, {"occupancy": occupancy})
        return True
