from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.local_db import (
    create_cafe,
    create_location,
    create_sale_product,
    delete_camera_calibration,
    get_cafes,
    get_ai_sales_state,
    get_camera_calibration,
    get_financial_summary,
    get_daily_summary,
    get_operational_summary,
    get_occupancy,
    get_recent_events,
    get_sales_report,
    get_zone_occupancy,
    import_pos_batch,
    import_ai_sales_catalog,
    init_db,
    list_camera_calibrations,
    record_crossing,
    record_camera_sale,
    review_ai_sales_event,
    save_event,
    save_cash_reconciliation,
    save_zone_occupancy,
    save_ai_sales_config,
    save_camera_calibration,
    save_ai_sales_event,
    set_cafe_plan,
    set_occupancy,
    start_ai_sales_session,
)
from reports.daily_report import build_daily_report


class CafeDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "cafe.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_camera_calibration_round_trip_and_polygon_validation(self) -> None:
        settings = save_camera_calibration(
            {
                "camera_id": "camera-0",
                "device_index": 0,
                "entrance": {
                    "axis": "vertical",
                    "line": [[0.5, 0.1], [0.5, 0.9]],
                    "entry_direction": "left-to-right",
                },
                "seating_zones": [
                    {
                        "id": "table-1",
                        "name": "Table 1",
                        "polygon": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
                    }
                ],
                "counter_region": [[0.6, 0.6], [0.9, 0.6], [0.9, 0.9], [0.6, 0.9]],
            },
            self.db_path,
        )
        self.assertEqual(settings["camera_id"], "camera-0")
        self.assertEqual(
            get_camera_calibration("camera-0", self.db_path)["entrance"]["axis"],
            "vertical",
        )
        self.assertEqual(len(list_camera_calibrations(self.db_path)), 1)
        self.assertTrue(delete_camera_calibration("camera-0", self.db_path))
        self.assertIsNone(get_camera_calibration("camera-0", self.db_path))

        with self.assertRaisesRegex(ValueError, "self-intersect"):
            save_camera_calibration(
                {
                    "camera_id": "camera-1",
                    "counter_region": [
                        [0.1, 0.1],
                        [0.9, 0.9],
                        [0.1, 0.9],
                        [0.9, 0.1],
                        [0.5, 0.2],
                    ],
                },
                self.db_path,
            )

    def test_legacy_database_migrates_and_restores_occupancy(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE crossing_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER,
                    direction TEXT NOT NULL,
                    event_time TEXT NOT NULL,
                    occupancy INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT INTO crossing_events "
                "(track_id, direction, event_time, occupancy) VALUES (?, ?, ?, ?)",
                (7, "ENTER", "2026-03-05T08:00:00+00:00", 3),
            )
            connection.execute(
                """
                CREATE TABLE zone_occupancy (
                    camera_id TEXT NOT NULL,
                    zone_id TEXT NOT NULL,
                    zone_name TEXT NOT NULL,
                    occupancy INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (camera_id, zone_id)
                )
                """
            )
            connection.execute(
                "INSERT INTO zone_occupancy VALUES (?, ?, ?, ?, ?)",
                ("camera-0", "table-1", "Table 1", 2, "2026-03-05T08:00:00+00:00"),
            )
            connection.commit()
        finally:
            connection.close()

        init_db(legacy_path)

        self.assertEqual(get_occupancy(legacy_path), 3)
        event = get_recent_events(1, legacy_path)[0]
        self.assertEqual(event["camera_id"], "camera-0")
        self.assertEqual(event["track_id"], 7)
        self.assertEqual(get_zone_occupancy(legacy_path)[0]["occupancy"], 2)

    def test_legacy_pos_identity_migrates_to_location_scoped_keys(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy-pos.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.executescript(
                """
                CREATE TABLE cafes (
                    cafe_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE locations (
                    location_id TEXT PRIMARY KEY,
                    cafe_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                INSERT INTO cafes VALUES ('cafe-1', 'Cafe', '2026-01-01');
                INSERT INTO locations VALUES (
                    'main', 'cafe-1', 'Main', 'active', '2026-01-01'
                );
                CREATE TABLE pos_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    opened_at TEXT,
                    completed_at TEXT,
                    table_id TEXT,
                    staff_id TEXT,
                    location_id TEXT NOT NULL DEFAULT 'main',
                    subtotal_cents INTEGER NOT NULL,
                    discount_cents INTEGER NOT NULL,
                    tax_cents INTEGER NOT NULL,
                    total_cents INTEGER NOT NULL,
                    UNIQUE (source, external_id)
                );
                CREATE TABLE pos_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    order_id INTEGER NOT NULL,
                    method TEXT NOT NULL,
                    status TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    paid_at TEXT,
                    UNIQUE (source, external_id)
                );
                CREATE TABLE pos_refunds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    payment_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    refunded_at TEXT,
                    UNIQUE (source, external_id)
                );
                INSERT INTO pos_orders (
                    source, external_id, status, location_id,
                    subtotal_cents, discount_cents, tax_cents, total_cents
                ) VALUES (
                    'main:shared-pos', 'order-1', 'completed', 'main',
                    1000, 0, 0, 1000
                );
                INSERT INTO pos_payments (
                    source, external_id, order_id, method, status,
                    amount_cents, paid_at
                ) VALUES (
                    'main:shared-pos', 'payment-1', 1, 'cash',
                    'captured', 1000, '2026-01-01T10:00:00+00:00'
                );
                INSERT INTO pos_refunds (
                    source, external_id, payment_id, status,
                    amount_cents, refunded_at
                ) VALUES (
                    'main:shared-pos', 'refund-1', 1, 'completed',
                    100, '2026-01-01T10:05:00+00:00'
                );
                """
            )
            connection.commit()
        finally:
            connection.close()

        init_db(legacy_path)
        connection = sqlite3.connect(legacy_path)
        try:
            order = connection.execute(
                "SELECT source, location_id FROM pos_orders"
            ).fetchone()
            payment = connection.execute(
                "SELECT source, location_id FROM pos_payments"
            ).fetchone()
            refund = connection.execute(
                "SELECT source, location_id FROM pos_refunds"
            ).fetchone()
            self.assertEqual(order, ("shared-pos", "main"))
            self.assertEqual(payment, ("shared-pos", "main"))
            self.assertEqual(refund, ("shared-pos", "main"))
        finally:
            connection.close()

    def test_crossings_and_manual_reconciliation_share_persisted_state(self) -> None:
        self.assertEqual(record_crossing(1, "EXIT", db_path=self.db_path), 0)
        self.assertEqual(record_crossing(2, "ENTER", db_path=self.db_path), 1)
        set_occupancy(5, "Opening headcount correction", self.db_path)
        self.assertEqual(record_crossing(3, "EXIT", db_path=self.db_path), 4)
        self.assertEqual(get_occupancy(self.db_path), 4)

    def test_daily_report_groups_events_and_finds_peak_arrival_hour(self) -> None:
        day = "2026-03-05"
        save_event(1, "ENTER", 1, event_time=f"{day}T08:15:00+00:00", db_path=self.db_path)
        save_event(2, "ENTER", 2, event_time=f"{day}T08:45:00+00:00", db_path=self.db_path)
        save_event(1, "EXIT", 1, event_time=f"{day}T10:05:00+00:00", db_path=self.db_path)
        save_event(3, "ENTER", 2, event_time="2026-03-06T08:01:00+00:00", db_path=self.db_path)

        report = build_daily_report(day, self.db_path)

        self.assertEqual((report["entries"], report["exits"]), (2, 1))
        self.assertEqual(report["opening_occupancy"], 0)
        self.assertEqual(report["closing_occupancy"], 1)
        self.assertEqual(report["peak_occupancy"], 2)
        self.assertEqual(report["hourly"][8]["entries"], 2)
        self.assertEqual(report["hourly"][8]["exits"], 0)
        self.assertEqual(report["peak_hours"], [
            {"hour": "08:00", "entries": 2, "exits": 0}
        ])
        self.assertEqual(len(report["hourly"]), 24)

    def test_rejects_invalid_events_and_reconciliation_values(self) -> None:
        with self.assertRaises(ValueError):
            save_event(1, "ARRIVE", 1, db_path=self.db_path)
        with self.assertRaises(ValueError):
            record_crossing(-1, "ENTER", db_path=self.db_path)
        with self.assertRaises(ValueError):
            save_event(1, "ENTER", -1, db_path=self.db_path)
        with self.assertRaises(ValueError):
            set_occupancy(-1, "invalid", self.db_path)

    def test_event_timestamp_accepts_datetime(self) -> None:
        timestamp = datetime(2026, 3, 5, 8, 0, tzinfo=timezone.utc)
        save_event(1, "ENTER", 1, event_time=timestamp, db_path=self.db_path)
        self.assertEqual(get_daily_summary("2026-03-05", self.db_path)["entries"], 1)

    def test_daily_peak_and_close_include_manual_occupancy_adjustments(self) -> None:
        day = "2026-03-05"
        set_occupancy(
            5,
            "Opening headcount",
            self.db_path,
            adjusted_at=f"{day}T07:00:00+00:00",
        )
        save_event(
            1,
            "EXIT",
            4,
            event_time=f"{day}T08:00:00+00:00",
            db_path=self.db_path,
        )

        report = get_daily_summary(day, self.db_path)

        self.assertEqual(report["opening_occupancy"], 0)
        self.assertEqual(report["peak_occupancy"], 5)
        self.assertEqual(report["closing_occupancy"], 4)

    def test_pos_import_is_idempotent_and_reports_finance_and_operations(self) -> None:
        day = "2026-03-05"
        batch = {
            "source": "generic-pos",
            "orders": [
                {
                    "external_id": "order-1",
                    "status": "completed",
                    "opened_at": f"{day}T08:00:00+00:00",
                    "completed_at": f"{day}T08:30:00+00:00",
                    "table_id": "A1",
                    "staff_id": "staff-1",
                    "subtotal_cents": 10000,
                    "discount_cents": 1000,
                    "tax_cents": 800,
                    "total_cents": 9800,
                }
            ],
            "payments": [
                {
                    "external_id": "payment-1",
                    "order_id": "order-1",
                    "method": "cash",
                    "status": "captured",
                    "amount_cents": 9800,
                    "paid_at": f"{day}T08:30:00+00:00",
                }
            ],
            "refunds": [
                {
                    "external_id": "refund-1",
                    "payment_id": "payment-1",
                    "status": "completed",
                    "amount_cents": 1000,
                    "refunded_at": f"{day}T09:00:00+00:00",
                }
            ],
        }

        self.assertEqual(
            import_pos_batch(
                batch["source"],
                batch["orders"],
                batch["payments"],
                batch["refunds"],
                self.db_path,
            ),
            {"orders": 1, "payments": 1, "refunds": 1},
        )
        import_pos_batch(
            batch["source"],
            batch["orders"],
            batch["payments"],
            batch["refunds"],
            self.db_path,
        )
        save_cash_reconciliation(day, 2000, 10850, "Closing count", self.db_path)

        finances = get_financial_summary(day, self.db_path)
        operations = get_operational_summary(day, self.db_path)
        self.assertEqual(finances["completed_orders"], 1)
        self.assertEqual(finances["gross_sales_cents"], 10000)
        self.assertEqual(finances["discounts_cents"], 1000)
        self.assertEqual(finances["refunds_cents"], 1000)
        self.assertEqual(finances["net_sales_cents"], 8000)
        self.assertEqual(finances["payment_breakdown"][0]["captured_cents"], 9800)
        self.assertEqual(finances["cash_drawer"]["expected_cash_cents"], 10800)
        self.assertEqual(finances["cash_drawer"]["discrepancy_cents"], 50)
        self.assertTrue(finances["cash_drawer"]["discrepancy_flag"])
        self.assertEqual(operations["average_service_seconds"], 1800)
        self.assertEqual(operations["peak_order_hour"], "08:00")
        self.assertEqual(
            operations["table_turnover"],
            [{"table_id": "A1", "completed_orders": 1}],
        )
        self.assertEqual(
            operations["staff_performance"],
            [
                {
                    "staff_id": "staff-1",
                    "completed_orders": 1,
                    "timed_orders": 1,
                    "average_service_seconds": 1800,
                }
            ],
        )

    def test_camera_sales_are_persisted_and_rank_products(self) -> None:
        coffee = create_sale_product(
            "Espresso",
            "Coffee",
            250,
            self.db_path,
        )
        cake = create_sale_product(
            "Chocolate Cake",
            "Dessert",
            450,
            self.db_path,
        )
        record_camera_sale(
            coffee["product_id"],
            "camera-1",
            2,
            self.db_path,
            sold_at="2026-03-05T09:15:00+00:00",
        )
        record_camera_sale(
            coffee["product_id"],
            "camera-2",
            1,
            self.db_path,
            sold_at="2026-03-05T10:15:00+00:00",
        )
        record_camera_sale(
            cake["product_id"],
            "camera-1",
            1,
            self.db_path,
            sold_at="2026-03-05T11:15:00+00:00",
        )

        report = get_sales_report("2026-03-05", self.db_path)

        self.assertEqual(report["total_units"], 4)
        self.assertEqual(report["sale_count"], 3)
        self.assertEqual(report["camera_count"], 2)
        self.assertEqual(report["top_product"]["name"], "Espresso")
        self.assertEqual(report["top_product"]["units_sold"], 3)
        self.assertEqual(report["products"][0]["revenue_cents"], 750)
        self.assertEqual(report["hourly"][9]["units"], 2)
        with self.assertRaises(ValueError):
            record_camera_sale(
                coffee["product_id"],
                "camera-3",
                1,
                self.db_path,
            )

    def test_ai_sales_catalog_config_events_and_deduplication(self) -> None:
        imported = import_ai_sales_catalog(
            [
                {
                    "id": "espresso",
                    "name": "Espresso",
                    "category": "Coffee",
                    "price_cents": 1200,
                    "active": True,
                    "reference_images": [],
                }
            ],
            self.db_path,
        )
        self.assertEqual(imported["imported"], 1)
        config = save_ai_sales_config(
            "camera-1",
            "camera-2",
            [[0, 0], [1, 0], [1, 1], [0, 1]],
            [[0, 0], [1, 0], [1, 1], [0, 1]],
            self.db_path,
        )
        self.assertEqual(config["camera_1_id"], "camera-1")
        session = start_ai_sales_session(
            "2026-03-05",
            self.db_path,
        )
        first = save_ai_sales_event(
            "camera-1",
            "counter_exit",
            "2026-03-05T09:15:00+00:00",
            2,
            0.96,
            False,
            {"source": "counter_frame"},
            {"events": []},
            self.db_path,
            product_id="espresso",
            session_id=session["id"],
            transaction_id="sale-espresso-1",
        )
        separate_sale = save_ai_sales_event(
            "camera-2",
            "counter_exit",
            "2026-03-05T09:15:05+00:00",
            2,
            0.96,
            False,
            {"source": "counter_frame"},
            {"events": []},
            self.db_path,
            product_id="espresso",
            session_id=session["id"],
            transaction_id="sale-espresso-2",
        )
        duplicate = save_ai_sales_event(
            "camera-1",
            "counter_exit",
            "2026-03-05T09:15:06+00:00",
            2,
            0.96,
            False,
            {"source": "counter_frame"},
            {"events": []},
            self.db_path,
            product_id="espresso",
            session_id=session["id"],
            transaction_id="sale-espresso-1",
        )
        self.assertFalse(first["duplicate"])
        self.assertFalse(separate_sale["duplicate"])
        self.assertTrue(duplicate["duplicate"])
        state = get_ai_sales_state("2026-03-05", self.db_path)
        self.assertEqual(len(state["events"]), 2)
        recent = get_ai_sales_state(
            "2026-03-05",
            self.db_path,
            event_limit=1,
        )
        self.assertEqual(len(recent["events"]), 1)
        self.assertEqual(state["aggregate"]["detected_quantity"], 4)
        self.assertEqual(state["aggregate"]["estimated_revenue_cents"], 4800)

        pending = save_ai_sales_event(
            "camera-1",
            "counter_exit",
            "2026-03-05T09:16:00+00:00",
            1,
            0.0,
            True,
            {"source": "counter_frame"},
            {"events": []},
            self.db_path,
            session_id=session["id"],
            transaction_id="sale-review-1",
        )
        state = get_ai_sales_state("2026-03-05", self.db_path)
        self.assertEqual(state["aggregate"]["review_count"], 1)
        review_ai_sales_event(
            pending["id"],
            "confirmed",
            self.db_path,
            product_id="espresso",
            quantity=1,
        )
        state = get_ai_sales_state("2026-03-05", self.db_path)
        self.assertEqual(state["aggregate"]["review_count"], 0)
        self.assertEqual(state["aggregate"]["detected_quantity"], 5)
        self.assertEqual(state["aggregate"]["estimated_revenue_cents"], 6000)

    def test_counter_return_subtracts_from_daily_ai_sales_revenue(self) -> None:
        create_sale_product(
            "Espresso",
            "Coffee",
            1200,
            self.db_path,
            product_id="espresso",
        )
        for transaction_id, event_type, quantity in (
            ("sale-1", "counter_exit", 2),
            ("return-1", "counter_return", 1),
        ):
            save_ai_sales_event(
                "camera-1",
                event_type,
                "2026-03-05T09:15:00+00:00",
                quantity,
                0.96,
                False,
                {"source": "counter_frame"},
                {"events": []},
                self.db_path,
                product_id="espresso",
                transaction_id=transaction_id,
            )

        aggregate = get_ai_sales_state("2026-03-05", self.db_path)["aggregate"]
        self.assertEqual(aggregate["detected_quantity"], 2)
        self.assertEqual(aggregate["return_quantity"], 1)
        self.assertEqual(aggregate["estimated_revenue_cents"], 1200)

    def test_ai_sales_event_cannot_be_reviewed_more_than_once(self) -> None:
        create_sale_product(
            "Espresso",
            "Coffee",
            1200,
            self.db_path,
            product_id="espresso",
        )
        pending = save_ai_sales_event(
            "camera-1",
            "counter_exit",
            "2026-03-05T09:15:00+00:00",
            1,
            0.0,
            True,
            {"source": "counter_frame"},
            {"events": []},
            self.db_path,
            transaction_id="sale-review-once",
        )
        review_ai_sales_event(
            pending["id"],
            "confirmed",
            self.db_path,
            product_id="espresso",
        )

        with self.assertRaisesRegex(ValueError, "not pending review"):
            review_ai_sales_event(
                pending["id"],
                "confirmed",
                self.db_path,
                product_id="espresso",
            )

        aggregate = get_ai_sales_state("2026-03-05", self.db_path)["aggregate"]
        self.assertEqual(aggregate["detected_quantity"], 1)
        self.assertEqual(aggregate["estimated_revenue_cents"], 1200)
        self.assertEqual(aggregate["review_count"], 0)

    def test_over_refund_rolls_back_entire_pos_import(self) -> None:
        with self.assertRaisesRegex(ValueError, "refunds exceed payment amount"):
            import_pos_batch(
                "generic-pos",
                [
                    {
                        "external_id": "order-1",
                        "status": "completed",
                        "subtotal_cents": 1000,
                        "discount_cents": 0,
                        "tax_cents": 0,
                        "total_cents": 1000,
                    }
                ],
                [
                    {
                        "external_id": "payment-1",
                        "order_id": "order-1",
                        "method": "card",
                        "status": "captured",
                        "amount_cents": 1000,
                        "paid_at": "2026-03-05T08:00:00+00:00",
                    }
                ],
                [
                    {
                        "external_id": "refund-1",
                        "payment_id": "payment-1",
                        "status": "completed",
                        "amount_cents": 1001,
                        "refunded_at": "2026-03-05T09:00:00+00:00",
                    }
                ],
                self.db_path,
            )
        self.assertEqual(get_financial_summary("2026-03-05", self.db_path)["completed_orders"], 0)

    def test_zone_snapshots_replace_removed_zones(self) -> None:
        save_zone_occupancy(
            "camera-0",
            [
                {"zone_id": "table-1", "name": "Table 1", "occupancy": 2},
                {"zone_id": "table-2", "name": "Table 2", "occupancy": 0},
            ],
            self.db_path,
            "2026-03-05T10:00:00+00:00",
        )
        save_zone_occupancy(
            "camera-0",
            [{"zone_id": "table-1", "name": "Table 1", "occupancy": 1}],
            self.db_path,
            "2026-03-05T10:01:00+00:00",
        )
        self.assertEqual(
            get_zone_occupancy(self.db_path),
            [
                {
                    "location_id": "main",
                    "camera_id": "camera-0",
                    "zone_id": "table-1",
                    "name": "Table 1",
                    "occupancy": 1,
                    "updated_at": "2026-03-05T10:01:00+00:00",
                }
            ],
        )

    def test_owner_registry_creates_cafes_and_locations(self) -> None:
        cafe = create_cafe("North Cafe", "Central branch", self.db_path)
        location = create_location(cafe["cafe_id"], "Airport branch", self.db_path)
        subscription = set_cafe_plan(cafe["cafe_id"], "growth", self.db_path)

        cafes = get_cafes(self.db_path)
        registered = next(row for row in cafes if row["cafe_id"] == cafe["cafe_id"])
        self.assertEqual(registered["subscription"]["status"], "demo")
        self.assertEqual(registered["subscription"]["plan"], "growth")
        self.assertIsNone(subscription["billing_provider"])
        self.assertCountEqual(
            [row["name"] for row in registered["locations"]],
            ["Central branch", "Airport branch"],
        )
        self.assertEqual(location["status"], "not_connected")
        with self.assertRaisesRegex(ValueError, "Unknown cafe_id"):
            create_location("missing-cafe", "Invalid branch", self.db_path)

    def test_demo_pos_batch_is_importable_and_contains_synthetic_data(self) -> None:
        sample_path = (
            Path(__file__).resolve().parents[1]
            / "samples"
            / "demo_pos_batch.json"
        )
        batch = json.loads(sample_path.read_text(encoding="utf-8"))
        result = import_pos_batch(
            batch["source"],
            batch["orders"],
            batch["payments"],
            batch["refunds"],
            self.db_path,
        )
        report = get_financial_summary("2026-12-21", self.db_path)
        self.assertEqual(result, {"orders": 4, "payments": 3, "refunds": 1})
        self.assertEqual(report["completed_orders"], 3)
        self.assertEqual(report["canceled_orders"], 1)
        self.assertEqual(report["net_sales_cents"], 4750)

    def test_customer_and_financial_data_are_scoped_by_location(self) -> None:
        cafe = create_cafe("West Cafe", "Harbor branch", self.db_path)
        location_id = cafe["locations"][0]["location_id"]
        record_crossing(
            10,
            "ENTER",
            event_time="2026-03-05T07:00:00+00:00",
            db_path=self.db_path,
            location_id=location_id,
        )
        import_pos_batch(
            "shared-pos",
            [
                {
                    "external_id": "shared-order",
                    "status": "completed",
                    "opened_at": "2026-03-05T08:00:00+00:00",
                    "completed_at": "2026-03-05T08:20:00+00:00",
                    "subtotal_cents": 4000,
                    "discount_cents": 0,
                    "tax_cents": 300,
                    "total_cents": 4300,
                }
            ],
            [],
            [],
            self.db_path,
            location_id,
        )
        import_pos_batch(
            "shared-pos",
            [
                {
                    "external_id": "shared-order",
                    "status": "completed",
                    "opened_at": "2026-03-05T08:00:00+00:00",
                    "completed_at": "2026-03-05T08:20:00+00:00",
                    "subtotal_cents": 1000,
                    "discount_cents": 0,
                    "tax_cents": 75,
                    "total_cents": 1075,
                }
            ],
            [],
            [],
            self.db_path,
        )

        self.assertEqual(get_occupancy(self.db_path), 0)
        self.assertEqual(get_occupancy(self.db_path, location_id), 1)
        self.assertEqual(get_daily_summary("2026-03-05", self.db_path)["entries"], 0)
        self.assertEqual(
            get_daily_summary("2026-03-05", self.db_path, location_id)["entries"],
            1,
        )
        default_report = get_financial_summary("2026-03-05", self.db_path)
        branch_report = get_financial_summary(
            "2026-03-05", self.db_path, location_id
        )
        self.assertEqual(default_report["completed_orders"], 1)
        self.assertEqual(default_report["gross_sales_cents"], 1000)
        self.assertEqual(branch_report["completed_orders"], 1)
        self.assertEqual(branch_report["gross_sales_cents"], 4000)

    def test_pos_payment_and_refund_ids_are_scoped_by_location(self) -> None:
        cafe = create_cafe("Two Cafe", "Branch", self.db_path)
        branch_id = cafe["locations"][0]["location_id"]
        order = {
            "external_id": "order-1",
            "status": "completed",
            "opened_at": "2026-03-05T08:00:00+00:00",
            "completed_at": "2026-03-05T08:20:00+00:00",
            "subtotal_cents": 1000,
            "discount_cents": 0,
            "tax_cents": 0,
            "total_cents": 1000,
        }
        payment = {
            "external_id": "payment-1",
            "order_id": "order-1",
            "method": "cash",
            "status": "captured",
            "amount_cents": 1000,
            "paid_at": "2026-03-05T08:20:00+00:00",
        }
        refund = {
            "external_id": "refund-1",
            "payment_id": "payment-1",
            "status": "completed",
            "amount_cents": 100,
            "refunded_at": "2026-03-05T08:30:00+00:00",
        }

        import_pos_batch(
            "shared-pos",
            [order],
            [payment],
            [refund],
            self.db_path,
            "main",
        )
        import_pos_batch(
            "shared-pos",
            [order],
            [payment],
            [refund],
            self.db_path,
            branch_id,
        )

        connection = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM pos_orders
                    WHERE source = 'shared-pos' AND external_id = 'order-1'
                    """
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM pos_payments
                    WHERE source = 'shared-pos' AND external_id = 'payment-1'
                    """
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM pos_refunds
                    WHERE source = 'shared-pos' AND external_id = 'refund-1'
                    """
                ).fetchone()[0],
                2,
            )
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
