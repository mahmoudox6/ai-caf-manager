import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from database.ai_usage import (
    BudgetError,
    fail_request,
    finish_request,
    reserve_request,
)


PROVIDER_CONFIG = {
    "deepseek": {
        "label": "DeepSeek",
        "url": "https://api.deepseek.com/chat/completions",
        "key_env": "CAFE_DEEPSEEK_API_KEY",
        "model_env": "CAFE_DEEPSEEK_MODEL",
        "vision_model_env": "CAFE_DEEPSEEK_VISION_MODEL",
    },
    "openrouter": {
        "label": "OpenRouter",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "key_env": "CAFE_OPENROUTER_API_KEY",
        "model_env": "CAFE_OPENROUTER_MODEL",
        "vision_model_env": "CAFE_OPENROUTER_VISION_MODEL",
    },
}
MAX_IMAGE_DATA_URL_CHARS = 1_000_000
DEFAULT_MAX_PROMPT_TOKENS = 16_000


class ModelRequestError(RuntimeError):
    def __init__(self, code: str, message: str, *, status: int = 503) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _selected_provider() -> tuple[str, dict[str, str]]:
    provider = os.environ.get("CAFE_LLM_PROVIDER", "deepseek").strip().lower()
    configuration = PROVIDER_CONFIG.get(provider)
    if configuration is None:
        raise ModelRequestError(
            "provider_not_supported",
            "CAFE_LLM_PROVIDER must be deepseek or openrouter.",
            status=500,
        )
    return provider, configuration


def _configured_model(
    feature: str,
    has_image: bool,
) -> tuple[str, str, str, str, str]:
    provider, configuration = _selected_provider()
    provider_label = configuration["label"]
    api_key = os.environ.get(configuration["key_env"], "").strip()
    if not api_key:
        raise ModelRequestError(
            "provider_not_configured",
            f"Set {configuration['key_env']} on the API server to enable paid AI.",
        )
    vision_request = feature == "ai_sales" and has_image
    if vision_request:
        model = os.environ.get(configuration["vision_model_env"], "").strip()
        if not model:
            raise ModelRequestError(
                "vision_model_not_configured",
                f"Set a vision-capable {configuration['vision_model_env']} before sending camera images.",
            )
    else:
        model = os.environ.get(configuration["model_env"], "").strip()
    if not model:
        raise ModelRequestError(
            "model_not_configured",
            (
                f"Set {configuration['vision_model_env']} on the API server to enable image requests."
                if vision_request
                else f"Set {configuration['model_env']} on the API server to enable paid AI."
            ),
        )
    return provider, provider_label, configuration["url"], model, api_key


def get_model_status() -> dict:
    try:
        provider, configuration = _selected_provider()
    except ModelRequestError:
        return {
            "provider": os.environ.get("CAFE_LLM_PROVIDER", "").strip().lower(),
            "configured": False,
            "model": None,
            "vision_model": None,
            "vision_configured": False,
        }
    model = os.environ.get(configuration["model_env"], "").strip() or None
    vision_model = (
        os.environ.get(configuration["vision_model_env"], "").strip() or None
    )
    api_configured = bool(os.environ.get(configuration["key_env"], "").strip())
    return {
        "provider": provider,
        "configured": bool(api_configured and model),
        "model": model,
        "vision_model": vision_model,
        "vision_configured": bool(api_configured and vision_model),
    }


def _message_text_and_images(messages: list[dict]) -> tuple[str, int]:
    text_parts: list[str] = []
    image_count = 0
    for message in messages:
        content = message.get("content", "")
        if isinstance(content, str):
            text_parts.append(content)
            continue
        if not isinstance(content, list):
            raise ValueError("message content must be text or a content array")
        for item in content:
            if not isinstance(item, dict):
                raise ValueError("message content items must be objects")
            item_type = item.get("type")
            if item_type == "text":
                text = item.get("text")
                if not isinstance(text, str):
                    raise ValueError("text content must be a string")
                text_parts.append(text)
            elif item_type == "image_url":
                image_url = item.get("image_url")
                url = image_url.get("url") if isinstance(image_url, dict) else None
                if (
                    not isinstance(url, str)
                    or not url.startswith("data:image/jpeg;base64,")
                    or len(url) > MAX_IMAGE_DATA_URL_CHARS
                ):
                    raise ValueError("Camera images must be JPEG data URLs under 1 MB")
                image_count += 1
            else:
                raise ValueError(f"Unsupported message content type: {item_type}")
    return "\n".join(text_parts), image_count


def _max_prompt_tokens(text: str) -> int:
    configured = (
        os.environ.get("CAFE_LLM_MAX_INPUT_TOKENS", "").strip()
        or os.environ.get("CAFE_DEEPSEEK_MAX_INPUT_TOKENS", "").strip()
    )
    try:
        maximum = int(configured) if configured else DEFAULT_MAX_PROMPT_TOKENS
    except ValueError as error:
        raise ModelRequestError(
            "invalid_input_limit",
            "CAFE_LLM_MAX_INPUT_TOKENS must be a positive integer.",
            status=500,
        ) from error
    if maximum < 1:
        raise ModelRequestError(
            "invalid_input_limit",
            "CAFE_LLM_MAX_INPUT_TOKENS must be a positive integer.",
            status=500,
        )
    estimate = max(1, len(text.encode("utf-8")))
    if estimate > maximum:
        raise ModelRequestError(
            "input_too_large",
            "The request exceeds the configured maximum input-token reservation.",
            status=413,
        )
    return estimate


def _usage_count(usage: object, key: str) -> int | None:
    if not isinstance(usage, dict):
        return None
    value = usage.get(key)
    if type(value) is int and value >= 0:
        return value
    return None


def request_model(
    *,
    feature: str,
    location_id: str,
    messages: list[dict],
    max_output_tokens: int,
    json_only: bool = False,
    idempotency_key: str | None = None,
    db_path: str | Path | None = None,
) -> str:
    text, image_count = _message_text_and_images(messages)
    provider, provider_label, endpoint, model, api_key = _configured_model(
        feature,
        image_count > 0,
    )
    estimated_input_tokens = _max_prompt_tokens(text)
    reservation = reserve_request(
        location_id=location_id,
        feature=feature,
        provider=provider,
        model_id=model,
        estimated_input_tokens=estimated_input_tokens,
        output_token_limit=max_output_tokens,
        image_count=image_count,
        idempotency_key=idempotency_key,
        db_path=db_path,
    )
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_output_tokens,
        "temperature": 0.1,
        "stream": False,
    }
    if json_only:
        payload["response_format"] = {"type": "json_object"}
    request = Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=90) as response:
            provider_response = json.load(response)
    except HTTPError as error:
        error_body = error.read(2048).decode("utf-8", errors="replace")
        fail_request(
            reservation["request_id"],
            definitive=400 <= error.code < 500 and error.code != 408,
            error_code=f"http_{error.code}",
            db_path=db_path,
        )
        raise ModelRequestError(
            "provider_http_error",
            f"{provider_label} returned HTTP {error.code}: {error_body}",
            status=503,
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        fail_request(
            reservation["request_id"],
            definitive=False,
            error_code="provider_timeout_or_network_error",
            db_path=db_path,
        )
        raise ModelRequestError(
            "provider_unreachable",
            f"Could not reach {provider_label}. The reserved amount remains held until reconciliation.",
        ) from error
    except json.JSONDecodeError as error:
        fail_request(
            reservation["request_id"],
            definitive=False,
            error_code="invalid_provider_json",
            db_path=db_path,
        )
        raise ModelRequestError(
            "invalid_provider_response",
            f"{provider_label} returned invalid JSON; the reservation remains held for reconciliation.",
        ) from error

    try:
        content = provider_response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        fail_request(
            reservation["request_id"],
            definitive=False,
            error_code="unexpected_provider_response",
            db_path=db_path,
        )
        raise ModelRequestError(
            "unexpected_provider_response",
            f"{provider_label} returned an unexpected response.",
        ) from error
    if not isinstance(content, str) or not content.strip():
        fail_request(
            reservation["request_id"],
            definitive=False,
            error_code="empty_provider_response",
            db_path=db_path,
        )
        raise ModelRequestError(
            "empty_provider_response",
            f"{provider_label} returned an empty response.",
        )

    usage = provider_response.get("usage") if isinstance(provider_response, dict) else None
    request_id = (
        provider_response.get("id")
        if isinstance(provider_response, dict)
        and isinstance(provider_response.get("id"), str)
        else None
    )
    try:
        finish_request(
            reservation["request_id"],
            input_tokens=_usage_count(usage, "prompt_tokens"),
            output_tokens=_usage_count(usage, "completion_tokens"),
            provider_request_id=request_id,
            db_path=db_path,
        )
    except (BudgetError, ValueError):
        fail_request(
            reservation["request_id"],
            definitive=False,
            error_code="usage_reconciliation_error",
            db_path=db_path,
        )
        raise

    return content.strip()
