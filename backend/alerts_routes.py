from datetime import date

from database.local_db import (
    acknowledge_alert,
    evaluate_alerts,
    get_alert_settings,
    get_alerts,
    save_alert_settings,
)


class AlertRoutesMixin:
    def _handle_alert_get(self, request_path: str, query: dict[str, list[str]]) -> bool:
        db_path = self._database_path()
        if request_path == "/api/alerts":
            location_id = query.get("location_id", ["main"])[0]
            date_value = query.get("date", [date.today().isoformat()])[0]
            try:
                report_date = date.fromisoformat(date_value)
                evaluate_alerts(db_path, location_id, report_date)
                alerts = get_alerts(
                    db_path,
                    location_id,
                    query.get("status", [None])[0],
                    query.get("severity", [None])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"alerts": alerts})
            return True

        if request_path == "/api/alerts/settings":
            try:
                settings = get_alert_settings(
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"settings": settings})
            return True

        return False

    def _handle_alert_post(self, request_path: str) -> bool:
        db_path = self._database_path()
        if request_path == "/api/alerts/settings":
            try:
                payload = self._read_json()
                location_id = payload.get("location_id", "main")
                settings = save_alert_settings(
                    payload.get("settings"),
                    db_path,
                    location_id,
                )
                evaluate_alerts(db_path, location_id)
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"settings": settings})
            return True

        alert_path = request_path.strip("/").split("/")
        if (
            len(alert_path) == 4
            and alert_path[:2] == ["api", "alerts"]
            and alert_path[3] == "acknowledge"
        ):
            try:
                payload = self._read_json()
                alert = acknowledge_alert(
                    int(alert_path[2]),
                    db_path,
                    payload.get("location_id", "main"),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"alert": alert})
            return True

        return False
