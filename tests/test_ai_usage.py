from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from backend.ai_provider import ModelRequestError, get_model_status, request_model
from database.ai_usage import (
    BudgetError,
    configure_cafe_budget,
    configure_fx_rate,
    configure_model_pricing,
    configure_platform_budget,
    fail_request,
    finish_request,
    get_cafe_usage_summary,
    reconcile_request,
    reserve_request,
)
from database.schema import init_db


class AiUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "usage.db"
        init_db(self.db_path)
        configure_cafe_budget(
            "default-cafe",
            plan_name="test",
            retainer_micros=10_000_000,
            monthly_allowance_micros=5_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            daily_chat_limit=1,
            actor="test",
            db_path=self.db_path,
        )
        configure_platform_budget(
            monthly_cap_micros=50_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            fx_reserve_bps=0,
            actor="test",
            db_path=self.db_path,
        )
        self.add_price(currency="MAD", input_rate="1000000")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def add_price(
        self,
        *,
        provider: str = "deepseek",
        model_id: str = "test-model",
        currency: str,
        input_rate: str,
        image_rate: str | None = None,
        max_image_tokens: int = 0,
    ) -> None:
        configure_model_pricing(
            provider=provider,
            model_id=model_id,
            effective_from="2025-01-01",
            billing_currency=currency,
            input_rate=input_rate,
            output_rate="0",
            image_rate=image_rate,
            max_image_tokens=max_image_tokens,
            max_output_tokens=16,
            actor="test",
            db_path=self.db_path,
        )

    def reserve(
        self,
        *,
        feature: str = "sales_filter",
        tokens: int = 4,
        image_count: int = 0,
    ) -> dict:
        return reserve_request(
            location_id="main",
            feature=feature,
            provider="deepseek",
            model_id="test-model",
            estimated_input_tokens=tokens,
            output_token_limit=1,
            image_count=image_count,
            db_path=self.db_path,
        )

    def test_reservations_are_atomic_across_concurrent_requests(self) -> None:
        def reserve_once() -> str:
            try:
                return self.reserve()["request_id"]
            except BudgetError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: reserve_once(), range(2)))
        self.assertEqual(sum(value != "cafe_budget_exhausted" for value in outcomes), 1)
        self.assertEqual(outcomes.count("cafe_budget_exhausted"), 1)

    def test_success_reconciles_usage_and_releases_the_reservation(self) -> None:
        request = self.reserve()
        result = finish_request(
            request["request_id"],
            input_tokens=2,
            output_tokens=1,
            db_path=self.db_path,
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["usage_cost_micros"], 2_000_000)
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["spent_micros"], 2_000_000)
        self.assertEqual(summary["reserved_micros"], 0)
        self.assertEqual(summary["by_location"][0]["location_name"], "Main location")
        self.assertEqual(summary["requests"][0]["input_tokens"], 2)

    def test_provider_adapter_records_usage_and_caps_the_request(self) -> None:
        provider_response = {
            "id": "provider-request",
            "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            "choices": [{"message": {"content": "Answer"}}],
        }
        with patch.dict(
            os.environ,
            {
                "CAFE_LLM_PROVIDER": "deepseek",
                "CAFE_DEEPSEEK_API_KEY": "test-key",
                "CAFE_DEEPSEEK_MODEL": "test-model",
            },
        ), patch(
            "backend.ai_provider.urlopen",
            return_value=io.BytesIO(json.dumps(provider_response).encode()),
        ) as mocked_urlopen:
            answer = request_model(
                feature="chat",
                location_id="main",
                messages=[{"role": "user", "content": "Hello"}],
                max_output_tokens=8,
                db_path=self.db_path,
            )
        self.assertEqual(answer, "Answer")
        payload = json.loads(mocked_urlopen.call_args.args[0].data)
        self.assertEqual(payload["max_tokens"], 8)
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["requests"][0]["input_tokens"], 2)
        self.assertEqual(summary["requests"][0]["output_tokens"], 3)
        self.assertEqual(summary["requests"][0]["status"], "completed")

    def test_openrouter_model_status_uses_provider_specific_settings(self) -> None:
        with patch.dict(
            os.environ,
            {
                "CAFE_LLM_PROVIDER": "openrouter",
                "CAFE_OPENROUTER_API_KEY": "openrouter-test-key",
                "CAFE_OPENROUTER_MODEL": "openai/gpt-4o-mini",
                "CAFE_OPENROUTER_VISION_MODEL": "google/gemini-2.0-flash",
            },
        ):
            status = get_model_status()

        self.assertEqual(status["provider"], "openrouter")
        self.assertTrue(status["configured"])
        self.assertTrue(status["vision_configured"])
        self.assertEqual(status["model"], "openai/gpt-4o-mini")

    def test_openrouter_provider_uses_its_endpoint_and_usage_pricing(self) -> None:
        model_id = "openai/gpt-4o-mini"
        self.add_price(
            provider="openrouter",
            model_id=model_id,
            currency="MAD",
            input_rate="1000000",
        )
        provider_response = {
            "id": "openrouter-request",
            "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            "choices": [{"message": {"content": "OpenRouter answer"}}],
        }
        with patch.dict(
            os.environ,
            {
                "CAFE_LLM_PROVIDER": "openrouter",
                "CAFE_OPENROUTER_API_KEY": "openrouter-test-key",
                "CAFE_OPENROUTER_MODEL": model_id,
            },
            clear=False,
        ), patch(
            "backend.ai_provider.urlopen",
            return_value=io.BytesIO(json.dumps(provider_response).encode()),
        ) as mocked_urlopen:
            answer = request_model(
                feature="chat",
                location_id="main",
                messages=[{"role": "user", "content": "Hello"}],
                max_output_tokens=8,
                db_path=self.db_path,
            )

        self.assertEqual(answer, "OpenRouter answer")
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://openrouter.ai/api/v1/chat/completions",
        )
        self.assertEqual(
            request.get_header("Authorization"),
            "Bearer openrouter-test-key",
        )
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["requests"][0]["provider"], "openrouter")
        self.assertEqual(summary["requests"][0]["model_id"], model_id)

    def test_provider_timeouts_keep_reservations_for_reconciliation(self) -> None:
        configure_cafe_budget(
            "default-cafe",
            plan_name="test",
            retainer_micros=20_000_000,
            monthly_allowance_micros=20_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            daily_chat_limit=100,
            actor="test",
            db_path=self.db_path,
        )
        timeout_response = HTTPError(
            "https://api.deepseek.com/chat/completions",
            408,
            "Request Timeout",
            None,
            io.BytesIO(b"timeout"),
        )
        try:
            with patch.dict(
                os.environ,
                {
                    "CAFE_LLM_PROVIDER": "deepseek",
                    "CAFE_DEEPSEEK_API_KEY": "test-key",
                    "CAFE_DEEPSEEK_MODEL": "test-model",
                },
            ), patch(
                "backend.ai_provider.urlopen",
                side_effect=[TimeoutError("timeout"), timeout_response],
            ):
                for _ in range(2):
                    with self.assertRaises(ModelRequestError):
                        request_model(
                            feature="sales_filter",
                            location_id="main",
                            messages=[{"role": "user", "content": "Hello"}],
                            max_output_tokens=8,
                            db_path=self.db_path,
                        )
        finally:
            timeout_response.close()
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["reserved_micros"], 10_000_000)
        self.assertEqual(
            {request["status"] for request in summary["requests"]},
            {"reconciliation_required"},
        )

    def test_uncertain_request_keeps_reservation_until_admin_reconciliation(self) -> None:
        configure_cafe_budget(
            "default-cafe",
            plan_name="test",
            retainer_micros=10_000_000,
            monthly_allowance_micros=10_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            daily_chat_limit=1,
            actor="test",
            db_path=self.db_path,
        )
        self.add_price(currency="USD", input_rate="1")
        configure_fx_rate(
            from_currency="USD",
            to_currency="MAD",
            effective_from="2025-01-01",
            rate="10",
            actor="test",
            db_path=self.db_path,
        )
        request = self.reserve()
        fail_request(
            request["request_id"],
            definitive=False,
            error_code="timeout",
            db_path=self.db_path,
        )
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertGreater(summary["reserved_micros"], 0)
        reconciled = reconcile_request(
            request["request_id"],
            actual_cost="0.000002",
            currency="USD",
            actor="admin",
            db_path=self.db_path,
        )
        self.assertEqual(reconciled["request_status"], "reconciled")
        self.assertEqual(reconciled["provider_billed_cost_micros"], 2)
        self.assertEqual(reconciled["cafe_cost_micros"], 20)
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["reserved_micros"], 0)
        self.assertEqual(summary["provider_billed_cost_micros"], 20)

    def test_image_requests_require_explicit_image_pricing(self) -> None:
        with self.assertRaisesRegex(BudgetError, "image pricing"):
            self.reserve(image_count=1)

    def test_chat_limit_counts_requests_not_only_successful_responses(self) -> None:
        self.reserve(feature="chat", tokens=1)
        with self.assertRaisesRegex(BudgetError, "daily AI chat limit"):
            self.reserve(feature="chat", tokens=1)

    def test_usage_warnings_and_optional_ai_pause_use_the_usable_budget(self) -> None:
        configure_cafe_budget(
            "default-cafe",
            plan_name="test",
            retainer_micros=10_000_000,
            monthly_allowance_micros=10_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            daily_chat_limit=100,
            actor="test",
            db_path=self.db_path,
        )
        configure_platform_budget(
            monthly_cap_micros=10_000_000,
            billing_currency="MAD",
            safety_reserve_bps=0,
            fx_reserve_bps=0,
            actor="test",
            db_path=self.db_path,
        )
        request = reserve_request(
            location_id="main",
            feature="sales_filter",
            provider="deepseek",
            model_id="test-model",
            estimated_input_tokens=7,
            output_token_limit=1,
            db_path=self.db_path,
        )
        finish_request(
            request["request_id"],
            input_tokens=7,
            output_tokens=0,
            db_path=self.db_path,
        )
        summary = get_cafe_usage_summary("default-cafe", db_path=self.db_path)
        self.assertEqual(summary["status"], "warning")
        self.assertEqual(summary["platform_status"], "warning")
        with self.assertRaises(BudgetError) as caught:
            reserve_request(
                location_id="main",
                feature="ai_sales",
                provider="deepseek",
                model_id="test-model",
                estimated_input_tokens=2,
                output_token_limit=1,
                db_path=self.db_path,
            )
        self.assertEqual(caught.exception.code, "optional_ai_paused")


if __name__ == "__main__":
    unittest.main()
