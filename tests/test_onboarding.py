from pathlib import Path
import tempfile
import unittest

from database.local_db import (
    complete_onboarding,
    create_location,
    get_alert_settings,
    get_cafe_settings,
    get_location_source_readiness,
    get_onboarding_state,
    init_db,
    save_cafe_settings,
    save_alert_settings,
    save_onboarding_step,
)
from reports.daily_report import build_owner_overview


class CafeOnboardingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "onboarding.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_onboarding_resumes_and_preserves_existing_cafe_data(self) -> None:
        initial = get_onboarding_state(self.db_path)
        self.assertEqual(initial["cafe_id"], "default-cafe")
        self.assertFalse(initial["completed"])
        self.assertFalse(initial["google_auth_configured"])
        original_location = initial["locations"][0]["location_id"]

        with self.assertRaisesRegex(ValueError, "Complete step 1"):
            save_onboarding_step(
                "default-cafe",
                2,
                {"cafe_name": "Cafe", "city": "Rabat"},
                3,
                self.db_path,
            )

        save_alert_settings(
            {"occupancy_capacity": 12},
            self.db_path,
            "main",
        )
        state = save_onboarding_step(
            "default-cafe",
            1,
            {
                "owner_name": "Samira",
                "preferred_language": "fr",
                "country": "Morocco",
            },
            2,
            self.db_path,
        )
        self.assertEqual(state["current_step"], 2)

        state = save_onboarding_step(
            "default-cafe",
            2,
            {
                "cafe_name": "Café Atlas",
                "city": "Rabat",
                "address": "Centre",
                "currency": "MAD",
                "time_zone": "Africa/Casablanca",
                "business_hours": {
                    "mon": {
                        "closed": False,
                        "open": "08:00",
                        "close": "20:00",
                    }
                },
            },
            3,
            self.db_path,
        )
        self.assertEqual(state["cafe_name"], "Café Atlas")

        state = save_onboarding_step(
            "default-cafe",
            3,
            {
                "table_count": 8,
                "capacity": 36,
                "location_count": 2,
                "location_names": ["Main location", "Terrace"],
            },
            4,
            self.db_path,
        )
        self.assertEqual(len(state["locations"]), 2)
        self.assertEqual(state["locations"][0]["location_id"], original_location)
        self.assertEqual(state["settings"]["capacity"], 36)
        self.assertEqual(get_alert_settings(self.db_path, "main")["occupancy_capacity"], 12)
        self.assertEqual(
            get_alert_settings(
                self.db_path,
                state["locations"][1]["location_id"],
            )["occupancy_capacity"],
            36,
        )

        state = save_onboarding_step(
            "default-cafe",
            4,
            {"integrations": {"entrance_camera": "deferred"}},
            5,
            self.db_path,
        )
        state = save_onboarding_step(
            "default-cafe",
            5,
            {"integrations": {"pos": "deferred"}},
            6,
            self.db_path,
        )
        state = save_onboarding_step(
            "default-cafe",
            6,
            {
                "integrations": {
                    "ai_sales_monitor": "deferred",
                    "ai_assistant": "deferred",
                    "automatic_alerts": "configured",
                    "ai_accuracy_dashboard": "unavailable",
                }
            },
            7,
            self.db_path,
        )
        self.assertEqual(state["current_step"], 7)

        completed = complete_onboarding("default-cafe", self.db_path)
        self.assertTrue(completed["completed"])
        self.assertEqual(completed["owner_profile"]["preferred_language"], "fr")
        self.assertEqual(len(completed["locations"]), 2)
        self.assertEqual(
            complete_onboarding("default-cafe", self.db_path)["completed_at"],
            completed["completed_at"],
        )

    def test_settings_are_editable_without_deleting_locations(self) -> None:
        state = get_onboarding_state(self.db_path)
        settings = save_cafe_settings(
            "default-cafe",
            {
                "owner_name": "Nadia",
                "preferred_language": "ar",
                "country": "Morocco",
            },
            {
                "cafe_name": "Updated Cafe",
                "city": "Casablanca",
                "address": "",
                "currency": "MAD",
                "time_zone": "Africa/Casablanca",
                "business_hours": {},
                "table_count": 0,
                "capacity": None,
                "location_names": ["Renamed Main"],
            },
            self.db_path,
        )
        self.assertEqual(settings["cafe_name"], "Updated Cafe")
        self.assertEqual(settings["locations"][0]["location_id"], state["locations"][0]["location_id"])
        self.assertEqual(settings["locations"][0]["name"], "Renamed Main")
        self.assertEqual(len(get_cafe_settings(self.db_path)["locations"]), 1)

    def test_seeded_location_is_not_reported_as_connected_without_source_data(self) -> None:
        readiness = get_location_source_readiness(self.db_path, "main")
        self.assertFalse(readiness["occupancy_data"])
        self.assertFalse(readiness["pos"])
        owner = build_owner_overview("2026-03-05", self.db_path)
        default_cafe = next(
            cafe for cafe in owner["cafes"] if cafe["cafe_id"] == "default-cafe"
        )
        main_location = next(
            location
            for location in default_cafe["locations"]
            if location["location_id"] == "main"
        )
        self.assertEqual(main_location["data_status"], "not_connected")
        self.assertIsNone(main_location["metrics"])

    def test_business_hours_and_location_count_are_validated(self) -> None:
        create_location("default-cafe", "Terrace", self.db_path)
        save_onboarding_step(
            "default-cafe",
            1,
            {
                "owner_name": "Youssef",
                "preferred_language": "ar",
                "country": "Morocco",
            },
            2,
            self.db_path,
        )
        with self.assertRaisesRegex(ValueError, "valid time"):
            save_onboarding_step(
                "default-cafe",
                2,
                {
                    "cafe_name": "Cafe",
                    "city": "Fes",
                    "business_hours": {
                        "mon": {
                            "closed": False,
                            "open": "25:00",
                            "close": "18:00",
                        }
                    },
                },
                3,
                self.db_path,
            )

        save_onboarding_step(
            "default-cafe",
            2,
            {"cafe_name": "Cafe", "city": "Fes"},
            3,
            self.db_path,
        )
        with self.assertRaisesRegex(ValueError, "cannot be removed"):
            save_onboarding_step(
                "default-cafe",
                3,
                {
                    "table_count": 4,
                    "capacity": None,
                    "location_count": 1,
                    "location_names": ["Main"],
                },
                4,
                self.db_path,
            )


if __name__ == "__main__":
    unittest.main()
