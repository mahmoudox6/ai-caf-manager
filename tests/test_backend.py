import json
from http.server import ThreadingHTTPServer
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import tempfile
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import backend.server as backend
from database.local_db import create_cafe, init_db, save_zone_occupancy


class CafeApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = backend.DB_PATH
        backend.DB_PATH = Path(cls.temp_dir.name) / "api.db"
        init_db(backend.DB_PATH)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), backend.CafeRequestHandler)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        backend.DB_PATH = cls.original_db_path
        cls.temp_dir.cleanup()

    def test_dashboard_and_report_endpoints_are_served(self) -> None:
        with urlopen(self.base_url + "/") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(
                json.load(response),
                {
                    "service": "AI Cafe Manager API",
                    "dashboard": "http://127.0.0.1:3000",
                },
            )
        with urlopen(self.base_url + "/api/summary?date=2026-03-05") as response:
            report = json.load(response)
        self.assertEqual(report["date"], "2026-03-05")
        self.assertEqual(len(report["hourly"]), 24)

    def test_alert_settings_listing_and_acknowledgment_endpoints(self) -> None:
        cafe = create_cafe(
            f"Alerts {uuid4().hex[:8]}",
            "Alerts location",
            backend.DB_PATH,
        )
        location_id = cafe["locations"][0]["location_id"]
        with urlopen(
            self.base_url
            + f"/api/alerts/settings?location_id={location_id}"
        ) as response:
            settings = json.load(response)["settings"]
        self.assertEqual(settings["camera_heartbeat_timeout_seconds"], 90)
        self.assertIsNone(settings["occupancy_capacity"])

        settings_request = Request(
            self.base_url + "/api/alerts/settings",
            data=json.dumps(
                {
                    "location_id": location_id,
                    "settings": {
                        "sales_difference_percent": 20,
                        "sales_difference_cents": 5000,
                        "cash_discrepancy_cents": 0,
                        "camera_heartbeat_timeout_seconds": 90,
                        "occupancy_capacity": 2,
                    },
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(settings_request) as response:
            self.assertEqual(
                json.load(response)["settings"]["occupancy_capacity"],
                2,
            )

        occupancy_request = Request(
            self.base_url + "/api/occupancy",
            data=json.dumps(
                {
                    "occupancy": 3,
                    "note": "Capacity check",
                    "location_id": location_id,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(occupancy_request):
            pass
        with urlopen(
            self.base_url + f"/api/alerts?location_id={location_id}"
        ) as response:
            alerts = json.load(response)["alerts"]
        alert = next(item for item in alerts if item["type"] == "over_capacity")
        self.assertEqual(alert["source_page"], "traffic")

        acknowledge_request = Request(
            self.base_url + f"/api/alerts/{alert['id']}/acknowledge",
            data=json.dumps({"location_id": location_id}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(acknowledge_request) as response:
            acknowledged = json.load(response)["alert"]
        self.assertEqual(acknowledged["status"], "acknowledged")

    def test_camera_calibration_and_temporary_preview_endpoints(self) -> None:
        calibration_request = Request(
            self.base_url + "/api/camera-calibration",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_id": "camera-calibration-test",
                    "device_index": 7,
                    "entrance": {
                        "axis": "vertical",
                        "line": [[0.5, 0.1], [0.5, 0.9]],
                        "entry_direction": "left-to-right",
                    },
                    "counter_region": [
                        [0.1, 0.1],
                        [0.4, 0.1],
                        [0.4, 0.4],
                        [0.1, 0.4],
                    ],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(calibration_request) as response:
            self.assertEqual(
                json.load(response)["calibration"]["camera_id"],
                "camera-calibration-test",
            )

        preview_request = Request(
            self.base_url + "/api/camera-calibration/preview",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_id": "camera-calibration-test",
                    "status": "healthy",
                    "frame_base64": "temporary-frame",
                    "feedback": {"entries": 3},
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(preview_request) as response:
            self.assertTrue(json.load(response)["saved"])
        with urlopen(
            self.base_url
            + "/api/camera-calibration/preview"
            + "?location_id=main&camera_id=camera-calibration-test"
        ) as response:
            preview = json.load(response)["preview"]
        self.assertEqual(preview["frame_base64"], "temporary-frame")
        self.assertEqual(preview["feedback"]["entries"], 3)

        delete_request = Request(
            self.base_url
            + "/api/camera-calibration"
            + "?location_id=main&camera_id=camera-calibration-test",
            method="DELETE",
        )
        with urlopen(delete_request) as response:
            self.assertTrue(json.load(response)["deleted"])

    def test_camera_registry_hides_rtsp_credentials_and_rejects_duplicate_channels(self) -> None:
        source_reference = (
            "rtsp://camera-user:private-password@127.0.0.1:8554/"
            "Streaming/Channels/101"
        )
        camera_request = Request(
            self.base_url + "/api/cameras",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_id": "dvr-entry-test",
                    "camera_name": "Main entrance",
                    "source_type": "dvr_nvr",
                    "recorder_name": "Front recorder",
                    "channel_number": 1,
                    "source_reference": source_reference,
                    "purpose": "entrance",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(camera_request) as response:
            camera_response = json.load(response)
        self.assertNotIn("source_reference", camera_response["camera"])
        self.assertNotIn("private-password", json.dumps(camera_response))

        with urlopen(self.base_url + "/api/cameras?location_id=main") as response:
            cameras = json.load(response)["cameras"]
        registered = next(
            camera for camera in cameras if camera["camera_id"] == "dvr-entry-test"
        )
        self.assertEqual(registered["source_type"], "dvr_nvr")
        self.assertIsNone(registered["device_index"])
        self.assertEqual(registered["channel_number"], 1)

        duplicate_request = Request(
            self.base_url + "/api/cameras",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_id": "dvr-entry-duplicate",
                    "camera_name": "Duplicate channel",
                    "source_type": "dvr_nvr",
                    "recorder_name": "Front recorder",
                    "channel_number": 1,
                    "source_reference": source_reference,
                    "purpose": "seating",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as error:
            urlopen(duplicate_request)
        self.assertEqual(error.exception.code, 400)
        self.assertNotIn("private-password", error.exception.read().decode())
        error.exception.close()

        disable_request = Request(
            self.base_url
            + "/api/cameras?location_id=main&camera_id=dvr-entry-test",
            method="DELETE",
        )
        with urlopen(disable_request):
            pass
        enable_request = Request(
            self.base_url + "/api/cameras",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_id": "dvr-entry-test",
                    "camera_name": "Main entrance",
                    "source_type": "dvr_nvr",
                    "recorder_name": "Front recorder",
                    "channel_number": 1,
                    "purpose": "entrance",
                    "enabled": True,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(enable_request) as response:
            enabled = json.load(response)["camera"]
        self.assertTrue(enabled["enabled"])
        self.assertEqual(enabled["connection_status"], "restart_required")

    def test_occupancy_reconciliation_and_input_validation(self) -> None:
        request = Request(
            self.base_url + "/api/occupancy",
            data=json.dumps({"occupancy": 6, "note": "Door count check"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            self.assertEqual(json.load(response), {"occupancy": 6})
        with urlopen(self.base_url + "/api/occupancy") as response:
            self.assertEqual(json.load(response), {"occupancy": 6})
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base_url + "/api/summary?date=not-a-date")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()

    def test_pos_import_finance_and_cash_reconciliation_endpoints(self) -> None:
        day = "2026-03-05"
        request = Request(
            self.base_url + "/api/pos/import",
            data=json.dumps(
                {
                    "source": "generic-pos",
                    "orders": [
                        {
                            "external_id": "order-1",
                            "status": "completed",
                            "opened_at": f"{day}T08:00:00+00:00",
                            "completed_at": f"{day}T08:10:00+00:00",
                            "table_id": "B2",
                            "subtotal_cents": 2000,
                            "discount_cents": 100,
                            "tax_cents": 152,
                            "total_cents": 2052,
                        }
                    ],
                    "payments": [
                        {
                            "external_id": "payment-1",
                            "order_id": "order-1",
                            "method": "cash",
                            "status": "captured",
                            "amount_cents": 2052,
                            "paid_at": f"{day}T08:10:00+00:00",
                        }
                    ],
                    "refunds": [],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            self.assertEqual(
                json.load(response),
                {"imported": {"orders": 1, "payments": 1, "refunds": 0}},
            )
        with urlopen(self.base_url + f"/api/finance?date={day}") as response:
            finance = json.load(response)
        self.assertEqual(finance["net_sales_cents"], 1900)
        self.assertIsNone(finance["cash_drawer"])
        with urlopen(self.base_url + f"/api/operations?date={day}") as response:
            operations = json.load(response)
        self.assertEqual(operations["average_service_seconds"], 600)

        request = Request(
            self.base_url + "/api/cash-reconciliation",
            data=json.dumps(
                {
                    "business_date": day,
                    "opening_cash_cents": 1000,
                    "counted_cash_cents": 3052,
                    "note": "End of day",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            reconciliation = json.load(response)["cash_drawer"]
        self.assertEqual(reconciliation["expected_cash_cents"], 3052)
        self.assertEqual(reconciliation["discrepancy_cents"], 0)

    def test_pos_import_rejects_malformed_records(self) -> None:
        request = Request(
            self.base_url + "/api/pos/import",
            data=json.dumps(
                {"source": "generic-pos", "orders": [{"external_id": "broken"}]}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as error:
            urlopen(request)
        self.assertEqual(error.exception.code, 400)
        error.exception.close()

    def test_zone_occupancy_endpoint_returns_latest_camera_snapshot(self) -> None:
        save_zone_occupancy(
            "camera-0",
            [{"zone_id": "table-1", "name": "Table 1", "occupancy": 3}],
            backend.DB_PATH,
            "2026-03-05T10:00:00+00:00",
        )
        with urlopen(self.base_url + "/api/zones") as response:
            zones = json.load(response)["zones"]
        self.assertEqual(zones[0]["name"], "Table 1")
        self.assertEqual(zones[0]["occupancy"], 3)

    def test_camera_sales_endpoints_persist_products_and_daily_analytics(self) -> None:
        day = "2026-03-05"
        request = Request(
            self.base_url + "/api/sales/products",
            data=json.dumps(
                {
                    "name": "Espresso",
                    "category": "Coffee",
                    "unit_price_cents": 250,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            product = json.load(response)["product"]
        self.assertEqual(product["name"], "Espresso")

        request = Request(
            self.base_url + "/api/sales/camera",
            data=json.dumps(
                {
                    "product_id": product["product_id"],
                    "camera_id": "camera-1",
                    "quantity": 2,
                    "sold_at": f"{day}T09:15:00+00:00",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            sale = json.load(response)["sale"]
        self.assertEqual(sale["quantity"], 2)

        with urlopen(self.base_url + f"/api/sales?date={day}") as response:
            report = json.load(response)
        self.assertEqual(report["total_units"], 2)
        self.assertEqual(report["top_product"]["name"], "Espresso")

        with patch.object(
            backend,
            "_ask_sales_filter",
            return_value=[product["product_id"]],
        ):
            request = Request(
                self.base_url + "/api/sales/filter",
                data=json.dumps(
                    {
                        "question": "Show coffee products",
                        "language": "fr",
                        "date": day,
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request) as response:
                filtered = json.load(response)
        self.assertEqual(filtered["matches"], [product["product_id"]])

    def test_ai_sales_catalog_config_and_report_endpoints(self) -> None:
        catalog_request = Request(
            self.base_url + "/api/ai-sales/catalog/import",
            data=json.dumps(
                {
                    "location_id": "main",
                    "products": [
                        {
                            "id": "espresso",
                            "name": "AI Espresso",
                            "category": "Coffee",
                            "price_cents": 1200,
                            "active": True,
                            "reference_images": [],
                        }
                    ],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(catalog_request) as response:
            self.assertEqual(json.load(response)["imported"]["imported"], 1)

        config_request = Request(
            self.base_url + "/api/ai-sales/config",
            data=json.dumps(
                {
                    "location_id": "main",
                    "camera_1_id": "camera-1",
                    "camera_2_id": "camera-2",
                    "roi_1": [[0, 0], [1, 0], [1, 1], [0, 1]],
                    "roi_2": [[0, 0], [1, 0], [1, 1], [0, 1]],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(config_request) as response:
            self.assertEqual(
                json.load(response)["config"]["camera_1_id"],
                "camera-1",
            )

        start_request = Request(
            self.base_url + "/api/ai-sales/monitor/start",
            data=json.dumps(
                {"location_id": "main", "date": "2026-03-05"}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(start_request) as response:
            self.assertEqual(json.load(response)["session"]["status"], "active")

        with urlopen(
            self.base_url
            + "/api/ai-sales/report?date=2026-03-05&location_id=main"
        ) as response:
            report = json.load(response)
        self.assertTrue(report["configured"])
        self.assertEqual(report["catalog"][0]["product_id"], "espresso")
        self.assertEqual(report["kpis"]["detected_products"], 0)

    def test_owner_overview_and_local_cafe_setup(self) -> None:
        with urlopen(self.base_url + "/api/owner/overview?date=2026-03-05") as response:
            owner = json.load(response)
        self.assertEqual(owner["deployment_mode"], "local_demo")
        self.assertEqual(owner["authentication"], "not_configured")
        for cafe in owner["cafes"]:
            for location in cafe["locations"]:
                if location["data_status"] == "not_connected":
                    self.assertIsNone(location["metrics"])
                else:
                    self.assertIsNotNone(location["metrics"])

        request = Request(
            self.base_url + "/api/cafes",
            data=json.dumps(
                {"name": "North Cafe", "first_location_name": "Central branch"}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            self.assertEqual(response.status, 201)
            cafe = json.load(response)["cafe"]
        self.assertEqual(cafe["subscription"]["status"], "demo")

        request = Request(
            self.base_url + f"/api/cafes/{cafe['cafe_id']}/plan",
            data=json.dumps({"plan": "growth"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            subscription = json.load(response)["subscription"]
        self.assertEqual(subscription["plan"], "growth")
        self.assertEqual(subscription["status"], "demo")

        request = Request(
            self.base_url + "/api/locations",
            data=json.dumps(
                {"cafe_id": cafe["cafe_id"], "name": "Airport branch"}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            location = json.load(response)["location"]
        self.assertEqual(location["status"], "not_connected")

    def test_password_authentication_protects_data_endpoints(self) -> None:
        credentials = {
            "CAFE_AUTH_PASSWORD": "this-is-a-long-test-password",
            "CAFE_SESSION_SECRET": "s" * 48,
            "CAFE_COOKIE_SECURE": "false",
        }
        with patch.dict(os.environ, credentials):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.base_url + "/api/locations")
            self.assertEqual(error.exception.code, 401)
            error.exception.close()

            request = Request(
                self.base_url + "/api/auth/login",
                data=json.dumps({"password": "incorrect"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 401)
            error.exception.close()

            request = Request(
                self.base_url + "/api/auth/login",
                data=json.dumps(
                    {"password": credentials["CAFE_AUTH_PASSWORD"]}
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request) as response:
                cookie = response.headers["Set-Cookie"].split(";", 1)[0]
            request = Request(
                self.base_url + "/api/locations",
                headers={"Cookie": cookie},
            )
            with urlopen(request) as response:
                self.assertIn("locations", json.load(response))

    def test_onboarding_and_settings_api_persist_progress(self) -> None:
        cafe_id = "default-cafe"
        with urlopen(
            self.base_url + f"/api/onboarding?cafe_id={cafe_id}"
        ) as response:
            initial = json.load(response)
        self.assertEqual(initial["current_step"], 1)
        self.assertFalse(initial["completed"])

        request = Request(
            self.base_url + "/api/onboarding/step",
            data=json.dumps(
                {
                    "cafe_id": cafe_id,
                    "step": 1,
                    "next_step": 2,
                    "data": {
                        "owner_name": "Amina",
                        "preferred_language": "ar",
                        "country": "Morocco",
                    },
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            saved = json.load(response)
        self.assertEqual(saved["current_step"], 2)
        self.assertEqual(saved["owner_profile"]["owner_name"], "Amina")

        with urlopen(
            self.base_url + f"/api/settings?cafe_id={cafe_id}"
        ) as response:
            settings = json.load(response)["settings"]
        self.assertEqual(settings["locations"][0]["name"], "Main location")

        with urlopen(
            self.base_url + "/api/source-readiness?location_id=main"
        ) as response:
            readiness = json.load(response)["source_readiness"]
        self.assertIn("pos", readiness)
        self.assertIn("occupancy_data", readiness)

    def test_chat_reports_unconfigured_paid_model_instead_of_faking_answer(self) -> None:
        with patch.dict(
            os.environ,
            {
                "CAFE_LLM_PROVIDER": "deepseek",
                "CAFE_DEEPSEEK_API_KEY": "",
                "CAFE_DEEPSEEK_MODEL": "",
            },
        ):
            request = Request(
                self.base_url + "/api/chat",
                data=json.dumps(
                    {
                        "question": "Combien de clients aujourd’hui ?",
                        "language": "fr",
                        "date": "2026-03-05",
                        "location_id": "main",
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 503)
            self.assertIn(
                "CAFE_DEEPSEEK_API_KEY",
                error.exception.read().decode(),
            )
            error.exception.close()

    def test_platform_admin_controls_are_not_available_to_cafe_password(self) -> None:
        credentials = {
            "CAFE_AUTH_PASSWORD": "this-is-a-long-test-password",
            "CAFE_PLATFORM_ADMIN_PASSWORD": "a-separate-admin-password",
            "CAFE_SESSION_SECRET": "s" * 48,
            "CAFE_COOKIE_SECURE": "false",
        }
        with patch.dict(os.environ, credentials):
            cafe_request = Request(
                self.base_url + "/api/auth/login",
                data=json.dumps(
                    {"password": credentials["CAFE_AUTH_PASSWORD"]}
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(cafe_request) as response:
                cafe_cookie = response.headers["Set-Cookie"].split(";", 1)[0]

            denied_request = Request(
                self.base_url + "/api/ai-usage/admin",
                headers={"Cookie": cafe_cookie},
            )
            with self.assertRaises(HTTPError) as error:
                urlopen(denied_request)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()

            admin_login = Request(
                self.base_url + "/api/auth/admin/login",
                data=json.dumps(
                    {"password": credentials["CAFE_PLATFORM_ADMIN_PASSWORD"]}
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(admin_login) as response:
                admin_cookie = response.headers["Set-Cookie"].split(";", 1)[0]

            platform_budget = Request(
                self.base_url + "/api/ai-usage/admin/platform-budget",
                data=json.dumps(
                    {
                        "monthly_cap_micros": 1_000_000_000,
                        "billing_currency": "MAD",
                    }
                ).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Cookie": admin_cookie,
                },
                method="POST",
            )
            with urlopen(platform_budget) as response:
                self.assertEqual(
                    json.load(response)["result"]["monthly_cap_micros"],
                    1_000_000_000,
                )

            cafe_budget = Request(
                self.base_url + "/api/ai-usage/admin/cafe-budget",
                data=json.dumps(
                    {
                        "cafe_id": "default-cafe",
                        "plan_name": "growth",
                        "retainer_micros": 100_000_000,
                        "monthly_allowance_micros": 50_000_000,
                        "billing_currency": "MAD",
                    }
                ).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Cookie": admin_cookie,
                },
                method="POST",
            )
            with urlopen(cafe_budget) as response:
                self.assertEqual(
                    json.load(response)["result"]["plan_name"],
                    "growth",
                )

            admin_data = Request(
                self.base_url + "/api/ai-usage/admin",
                headers={"Cookie": admin_cookie},
            )
            with urlopen(admin_data) as response:
                state = json.load(response)["admin"]
            self.assertEqual(
                state["platform_budget"]["billing_currency"],
                "MAD",
            )


if __name__ == "__main__":
    unittest.main()
