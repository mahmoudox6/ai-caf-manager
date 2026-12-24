from database.local_db import evaluate_alerts, save_cash_reconciliation
from reports.daily_report import build_financial_report


class FinanceRoutesMixin:
    def _handle_finance_post(self, request_path: str) -> bool:
        if request_path != "/api/cash-reconciliation":
            return False

        db_path = self._database_path()
        try:
            payload = self._read_json()
            location_id = payload.get("location_id", "main")
            save_cash_reconciliation(
                payload.get("business_date"),
                payload.get("opening_cash_cents"),
                payload.get("counted_cash_cents"),
                payload.get("note"),
                db_path,
                location_id=location_id,
            )
            evaluate_alerts(
                db_path,
                location_id,
                payload["business_date"],
            )
            report = build_financial_report(
                payload["business_date"],
                db_path,
                location_id,
            )
        except (TypeError, ValueError) as error:
            self._send(400, {"error": str(error)})
            return True
        self._send(200, {"cash_drawer": report["cash_drawer"]})
        return True
