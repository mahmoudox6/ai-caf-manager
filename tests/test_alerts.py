from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from database.alerts import (
    acknowledge_alert,
    evaluate_alerts,
    get_alert_settings,
    get_alerts,
    save_alert_settings,
)
from database.local_db import (
    create_sale_product,
    import_pos_batch,
    init_db,
    record_ai_sales_heartbeat,
    review_ai_sales_event,
    save_ai_sales_config,
    save_ai_sales_event,
    save_cash_reconciliation,
    set_occupancy,
    start_ai_sales_session,
)


class AutomaticAlertsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "alerts.db"
        init_db(self.db_path)
        self.now = datetime.fromisoformat("2026-03-05T12:00:00+00:00")
        self.now_text = self.now.isoformat()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _monitor(self) -> dict:
        roi = [[0, 0], [1, 0], [1, 1]]
        save_ai_sales_config(
            "camera-1",
            "camera-2",
            roi,
            roi,
            self.db_path,
        )
        return start_ai_sales_session(self.now.date(), self.db_path)

    def test_missing_data_does_not_create_sales_or_occupancy_alerts(self) -> None:
        save_alert_settings(
            {"occupancy_capacity": 5},
            self.db_path,
        )
        save_cash_reconciliation(
            "2026-03-05",
            1000,
            900,
            "Count without POS data",
            self.db_path,
        )

        alerts = evaluate_alerts(
            self.db_path,
            now=self.now,
        )

        self.assertEqual(alerts, [])
        self.assertEqual(get_alert_settings(self.db_path)["occupancy_capacity"], 5)

    def test_cash_discrepancy_is_acknowledged_and_auto_resolves(self) -> None:
        import_pos_batch(
            "generic-pos",
            [
                {
                    "external_id": "cash-order",
                    "status": "completed",
                    "completed_at": self.now_text,
                    "subtotal_cents": 5000,
                    "discount_cents": 0,
                    "tax_cents": 0,
                    "total_cents": 5000,
                }
            ],
            [
                {
                    "external_id": "card-payment",
                    "order_id": "cash-order",
                    "method": "card",
                    "status": "captured",
                    "amount_cents": 5000,
                    "paid_at": self.now_text,
                }
            ],
            [],
            self.db_path,
        )
        save_cash_reconciliation(
            "2026-03-05",
            1000,
            900,
            "Closing count",
            self.db_path,
        )
        evaluate_alerts(self.db_path, now=self.now)
        alerts = get_alerts(self.db_path, status="active")
        self.assertEqual([alert["type"] for alert in alerts], ["cash_discrepancy"])
        alert_id = alerts[0]["id"]

        acknowledged = acknowledge_alert(alert_id, self.db_path)
        self.assertEqual(acknowledged["status"], "acknowledged")

        save_cash_reconciliation(
            "2026-03-05",
            1000,
            1000,
            "Corrected count",
            self.db_path,
        )
        evaluate_alerts(self.db_path, now=self.now)
        resolved = next(
            alert for alert in get_alerts(self.db_path) if alert["id"] == alert_id
        )
        self.assertEqual(resolved["status"], "resolved")
        self.assertIsNotNone(resolved["resolved_at"])

    def test_occupancy_alert_deduplicates_and_resolves_after_recount(self) -> None:
        save_alert_settings({"occupancy_capacity": 5}, self.db_path)
        set_occupancy(6, "Door count", self.db_path, self.now_text)

        evaluate_alerts(self.db_path, now=self.now)
        first = get_alerts(self.db_path, status="active")
        evaluate_alerts(self.db_path, now=self.now)
        second = get_alerts(self.db_path, status="active")
        self.assertEqual(len(first), 1)
        self.assertEqual([alert["id"] for alert in first], [alert["id"] for alert in second])
        self.assertEqual(first[0]["severity"], "critical")

        acknowledge_alert(first[0]["id"], self.db_path)
        set_occupancy(5, "Corrected count", self.db_path, self.now_text)
        evaluate_alerts(self.db_path, now=self.now)
        resolved = next(
            alert
            for alert in get_alerts(self.db_path)
            if alert["id"] == first[0]["id"]
        )
        self.assertEqual(resolved["status"], "resolved")

    def test_camera_offline_alerts_resolve_when_heartbeats_resume(self) -> None:
        self._monitor()

        evaluate_alerts(self.db_path, now=self.now)
        first = get_alerts(self.db_path, status="active")
        evaluate_alerts(self.db_path, now=self.now)
        second = get_alerts(self.db_path, status="active")
        self.assertEqual(len(first), 2)
        self.assertEqual(
            {alert["type"] for alert in first},
            {"camera_offline"},
        )
        self.assertEqual(
            {alert["id"] for alert in first},
            {alert["id"] for alert in second},
        )

        for camera_id in ("camera-1", "camera-2"):
            record_ai_sales_heartbeat(
                camera_id,
                self.db_path,
                seen_at=self.now_text,
            )
        evaluate_alerts(self.db_path, now=self.now)
        self.assertEqual(get_alerts(self.db_path, status="active"), [])

    def test_unknown_product_review_alert_resolves_after_rejection(self) -> None:
        session = self._monitor()
        event = save_ai_sales_event(
            "camera-1",
            "counter_exit",
            self.now_text,
            1,
            0.8,
            True,
            {"observed": "unlisted item"},
            {"product_id": None},
            self.db_path,
            session_id=session["id"],
        )

        evaluate_alerts(self.db_path, now=self.now)
        alert = get_alerts(self.db_path, status="active")[0]
        self.assertEqual(alert["type"], "unknown_product")
        self.assertEqual(alert["details"]["event_id"], event["id"])

        review_ai_sales_event(
            event["id"],
            "rejected",
            self.db_path,
        )
        evaluate_alerts(self.db_path, now=self.now)
        resolved = next(
            item for item in get_alerts(self.db_path) if item["id"] == alert["id"]
        )
        self.assertEqual(resolved["status"], "resolved")

    def test_sales_alert_requires_both_pos_and_confirmed_ai_data(self) -> None:
        session = self._monitor()
        day = self.now.date().isoformat()
        import_pos_batch(
            "generic-pos",
            [
                {
                    "external_id": "order-1",
                    "status": "completed",
                    "completed_at": self.now_text,
                    "subtotal_cents": 40000,
                    "discount_cents": 0,
                    "tax_cents": 0,
                    "total_cents": 40000,
                }
            ],
            [],
            [],
            self.db_path,
        )
        self.assertFalse(
            any(
                alert["type"] == "sales_mismatch"
                for alert in evaluate_alerts(
                    self.db_path,
                    business_date=day,
                    now=self.now,
                )
            )
        )

        product = create_sale_product("Latte", "Coffee", 1000, self.db_path)
        save_ai_sales_event(
            "camera-1",
            "counter_exit",
            self.now_text,
            20,
            0.9,
            False,
            {"observed": "latte"},
            {"product_id": product["product_id"]},
            self.db_path,
            product_id=product["product_id"],
            session_id=session["id"],
        )
        evaluate_alerts(self.db_path, business_date=day, now=self.now)
        sales_alerts = [
            alert
            for alert in get_alerts(self.db_path, status="active")
            if alert["type"] == "sales_mismatch"
        ]
        self.assertEqual(len(sales_alerts), 1)
        self.assertEqual(sales_alerts[0]["details"]["difference_cents"], 20000)


if __name__ == "__main__":
    unittest.main()
