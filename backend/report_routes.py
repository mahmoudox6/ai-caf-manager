from datetime import date

from database.local_db import (
    get_occupancy,
    get_recent_events,
)
from reports.daily_report import (
    build_daily_report,
    build_financial_report,
    build_owner_overview,
    build_operational_report,
    build_sales_report,
    build_zone_report,
)


class ReportRoutesMixin:
    def _handle_report_get(self, request_path: str, query: dict[str, list[str]]) -> bool:
        db_path = self._database_path()
        if request_path == "/api/zones":
            try:
                self._send(
                    200,
                    build_zone_report(
                        db_path,
                        query.get("location_id", ["main"])[0],
                    ),
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
            return True

        if request_path == "/api/owner/overview":
            date_value = query.get("date", [date.today().isoformat()])[0]
            try:
                report_date = date.fromisoformat(date_value)
            except ValueError:
                self._send(400, {"error": "date must use YYYY-MM-DD format"})
                return True
            self._send(200, build_owner_overview(report_date, db_path))
            return True

        if request_path == "/api/occupancy":
            try:
                occupancy = get_occupancy(
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"occupancy": occupancy})
            return True

        if request_path == "/api/summary":
            date_value = query.get("date", [date.today().isoformat()])[0]
            try:
                report_date = date.fromisoformat(date_value)
            except ValueError:
                self._send(400, {"error": "date must use YYYY-MM-DD format"})
                return True
            try:
                report = build_daily_report(
                    report_date,
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, report)
            return True

        if request_path in {"/api/finance", "/api/operations"}:
            date_value = query.get("date", [date.today().isoformat()])[0]
            try:
                report_date = date.fromisoformat(date_value)
            except ValueError:
                self._send(400, {"error": "date must use YYYY-MM-DD format"})
                return True
            location_id = query.get("location_id", ["main"])[0]
            try:
                report = (
                    build_financial_report(report_date, db_path, location_id)
                    if request_path == "/api/finance"
                    else build_operational_report(report_date, db_path, location_id)
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, report)
            return True

        if request_path == "/api/sales":
            date_value = query.get("date", [date.today().isoformat()])[0]
            try:
                report_date = date.fromisoformat(date_value)
                report = build_sales_report(
                    report_date,
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, report)
            return True

        if request_path == "/api/events":
            try:
                limit = int(query.get("limit", ["20"])[0])
                events = get_recent_events(
                    limit,
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
                self._send(200, {"events": events})
            except ValueError as error:
                self._send(400, {"error": str(error)})
            return True

        return False
