from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from database.core import DB_PATH, _connection, _timestamp


MICROS_PER_UNIT = 1_000_000
MICROS_PER_MILLION = 1_000_000
DEFAULT_CURRENCY = "MAD"
OPEN_STATUSES = ("reserved", "reconciliation_required")


class BudgetError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _currency(value: object, field: str = "currency") -> str:
    if not isinstance(value, str) or len(value.strip()) != 3:
        raise ValueError(f"{field} must be a three-letter currency code")
    result = value.strip().upper()
    if not result.isalpha():
        raise ValueError(f"{field} must be a three-letter currency code")
    return result


def _positive_int(value: object, field: str, *, allow_zero: bool = True) -> int:
    if type(value) is not int or value < (0 if allow_zero else 1):
        requirement = "a non-negative" if allow_zero else "a positive"
        raise ValueError(f"{field} must be {requirement} integer")
    return value


def _decimal_micros(value: object, field: str, *, allow_zero: bool = True) -> int:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{field} must be a decimal amount") from error
    if not amount.is_finite() or amount < 0 or (not allow_zero and amount == 0):
        requirement = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be a {requirement} decimal amount")
    return int(
        (amount * MICROS_PER_UNIT).to_integral_value(rounding=ROUND_CEILING)
    )


def _ceil_div(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def _now_utc(value: datetime | None = None) -> datetime:
    current = datetime.now(timezone.utc) if value is None else value
    return current.replace(tzinfo=timezone.utc) if current.tzinfo is None else current.astimezone(timezone.utc)


def _period_start(selected: date, start_day: int) -> date:
    this_month = selected.replace(day=min(start_day, monthrange(selected.year, selected.month)[1]))
    if selected >= this_month:
        return this_month
    year = selected.year - (1 if selected.month == 1 else 0)
    month = 12 if selected.month == 1 else selected.month - 1
    return date(year, month, min(start_day, monthrange(year, month)[1]))


def _next_period_start(start: date, start_day: int) -> date:
    year = start.year + (1 if start.month == 12 else 0)
    month = 1 if start.month == 12 else start.month + 1
    return date(year, month, min(start_day, monthrange(year, month)[1]))


def _local_date(now: datetime, time_zone: str) -> date:
    try:
        return now.astimezone(ZoneInfo(time_zone)).date()
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"Unknown cafe time zone: {time_zone}") from error


def _find_fx_rate(
    connection: sqlite3.Connection,
    from_currency: str,
    to_currency: str,
    effective_on: date,
) -> int:
    if from_currency == to_currency:
        return MICROS_PER_UNIT
    row = connection.execute(
        """
        SELECT rate_micros FROM ai_fx_rates
        WHERE from_currency = ? AND to_currency = ? AND effective_from <= ?
        ORDER BY effective_from DESC LIMIT 1
        """,
        (from_currency, to_currency, effective_on.isoformat()),
    ).fetchone()
    if row:
        return int(row[0])
    inverse = connection.execute(
        """
        SELECT rate_micros FROM ai_fx_rates
        WHERE from_currency = ? AND to_currency = ? AND effective_from <= ?
        ORDER BY effective_from DESC LIMIT 1
        """,
        (to_currency, from_currency, effective_on.isoformat()),
    ).fetchone()
    if inverse:
        return _ceil_div(MICROS_PER_UNIT * MICROS_PER_UNIT, int(inverse[0]))
    raise BudgetError(
        "fx_rate_missing",
        f"No effective FX rate is configured for {from_currency}/{to_currency}.",
    )


def _convert(amount_micros: int, rate_micros: int) -> int:
    return _ceil_div(amount_micros * rate_micros, MICROS_PER_UNIT)


def _increment_chat_counter(
    connection: sqlite3.Connection,
    cafe_id: str,
    billing_day: date,
    daily_limit: int,
    timestamp: str,
) -> None:
    key = billing_day.isoformat()
    row = connection.execute(
        """
        SELECT request_count FROM ai_chat_daily_requests
        WHERE cafe_id=? AND billing_day=?
        """,
        (cafe_id, key),
    ).fetchone()
    current_count = int(row[0]) if row else 0
    if current_count >= daily_limit:
        raise BudgetError("chat_daily_limit", "The cafe's daily AI chat limit has been reached.")
    connection.execute(
        """
        INSERT INTO ai_chat_daily_requests (cafe_id, billing_day, request_count, updated_at)
        VALUES (?, ?, 1, ?)
        ON CONFLICT(cafe_id, billing_day) DO UPDATE SET
            request_count=ai_chat_daily_requests.request_count + 1,
            updated_at=excluded.updated_at
        """,
        (cafe_id, key, timestamp),
    )


def _audit(
    connection: sqlite3.Connection,
    actor: str,
    action: str,
    cafe_id: str | None,
    before: dict | None,
    after: dict | None,
    timestamp: str,
) -> None:
    connection.execute(
        """
        INSERT INTO ai_budget_audit
            (actor, action, cafe_id, before_json, after_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            actor,
            action,
            cafe_id,
            json.dumps(before, ensure_ascii=False, sort_keys=True) if before else None,
            json.dumps(after, ensure_ascii=False, sort_keys=True) if after else None,
            timestamp,
        ),
    )


def configure_cafe_budget(
    cafe_id: str,
    *,
    plan_name: str,
    retainer_micros: int,
    monthly_allowance_micros: int,
    billing_currency: str,
    period_start_day: int = 1,
    safety_reserve_bps: int = 1000,
    daily_chat_limit: int = 100,
    actor: str,
    db_path: str | Path | None = None,
) -> dict:
    if not isinstance(cafe_id, str) or not cafe_id.strip():
        raise ValueError("cafe_id is required")
    if not isinstance(plan_name, str) or not plan_name.strip() or len(plan_name) > 64:
        raise ValueError("plan_name must contain 1 to 64 characters")
    _positive_int(retainer_micros, "retainer_micros")
    _positive_int(monthly_allowance_micros, "monthly_allowance_micros")
    _positive_int(period_start_day, "period_start_day", allow_zero=False)
    _positive_int(safety_reserve_bps, "safety_reserve_bps")
    _positive_int(daily_chat_limit, "daily_chat_limit", allow_zero=False)
    if period_start_day > 28 or safety_reserve_bps > 5000:
        raise ValueError("period_start_day must be <= 28 and reserve <= 50%")
    currency = _currency(billing_currency, "billing_currency")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM cafes WHERE cafe_id = ?", (cafe_id.strip(),)
        ).fetchone()
        if exists is None:
            raise ValueError(f"Unknown cafe_id: {cafe_id}")
        old = connection.execute(
            "SELECT plan_name, retainer_micros, monthly_allowance_micros, "
            "billing_currency, period_start_day, safety_reserve_bps, "
            "daily_chat_limit FROM ai_cafe_budgets WHERE cafe_id = ?",
            (cafe_id.strip(),),
        ).fetchone()
        before = dict(zip(
            (
                "plan_name", "retainer_micros", "monthly_allowance_micros",
                "billing_currency", "period_start_day", "safety_reserve_bps",
                "daily_chat_limit",
            ),
            old,
        )) if old else None
        after = {
            "plan_name": plan_name.strip(),
            "retainer_micros": retainer_micros,
            "monthly_allowance_micros": monthly_allowance_micros,
            "billing_currency": currency,
            "period_start_day": period_start_day,
            "safety_reserve_bps": safety_reserve_bps,
            "daily_chat_limit": daily_chat_limit,
        }
        connection.execute(
            """
            INSERT INTO ai_cafe_budgets (
                cafe_id, plan_name, retainer_micros, monthly_allowance_micros,
                billing_currency, period_start_day, safety_reserve_bps,
                daily_chat_limit, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cafe_id) DO UPDATE SET
                plan_name=excluded.plan_name,
                retainer_micros=excluded.retainer_micros,
                monthly_allowance_micros=excluded.monthly_allowance_micros,
                billing_currency=excluded.billing_currency,
                period_start_day=excluded.period_start_day,
                safety_reserve_bps=excluded.safety_reserve_bps,
                daily_chat_limit=excluded.daily_chat_limit,
                updated_at=excluded.updated_at
            """,
            (
                cafe_id.strip(), plan_name.strip(), retainer_micros,
                monthly_allowance_micros, currency, period_start_day,
                safety_reserve_bps, daily_chat_limit, timestamp,
            ),
        )
        _audit(connection, actor, "cafe_budget_changed", cafe_id.strip(), before, after, timestamp)
    return {"cafe_id": cafe_id.strip(), **after, "updated_at": timestamp}


def configure_platform_budget(
    *,
    monthly_cap_micros: int,
    billing_currency: str,
    period_start_day: int = 1,
    safety_reserve_bps: int = 1000,
    fx_reserve_bps: int = 1000,
    actor: str,
    db_path: str | Path | None = None,
) -> dict:
    _positive_int(monthly_cap_micros, "monthly_cap_micros")
    _positive_int(period_start_day, "period_start_day", allow_zero=False)
    _positive_int(safety_reserve_bps, "safety_reserve_bps")
    _positive_int(fx_reserve_bps, "fx_reserve_bps")
    if period_start_day > 28 or safety_reserve_bps > 5000 or fx_reserve_bps > 5000:
        raise ValueError("period_start_day must be <= 28 and reserves <= 50%")
    currency = _currency(billing_currency, "billing_currency")
    timestamp = _timestamp()
    after = {
        "monthly_cap_micros": monthly_cap_micros,
        "billing_currency": currency,
        "period_start_day": period_start_day,
        "safety_reserve_bps": safety_reserve_bps,
        "fx_reserve_bps": fx_reserve_bps,
    }
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT monthly_cap_micros, billing_currency, period_start_day, "
            "safety_reserve_bps, fx_reserve_bps FROM ai_platform_budget WHERE id = 1"
        ).fetchone()
        before = dict(zip(
            (
                "monthly_cap_micros", "billing_currency", "period_start_day",
                "safety_reserve_bps", "fx_reserve_bps",
            ),
            row,
        )) if row else None
        connection.execute(
            """
            INSERT INTO ai_platform_budget (
                id, monthly_cap_micros, billing_currency, period_start_day,
                safety_reserve_bps, fx_reserve_bps, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                monthly_cap_micros=excluded.monthly_cap_micros,
                billing_currency=excluded.billing_currency,
                period_start_day=excluded.period_start_day,
                safety_reserve_bps=excluded.safety_reserve_bps,
                fx_reserve_bps=excluded.fx_reserve_bps,
                updated_at=excluded.updated_at
            """,
            (
                monthly_cap_micros, currency, period_start_day,
                safety_reserve_bps, fx_reserve_bps, timestamp,
            ),
        )
        _audit(connection, actor, "platform_budget_changed", None, before, after, timestamp)
    return {**after, "updated_at": timestamp}


def configure_model_pricing(
    *,
    provider: str,
    model_id: str,
    effective_from: str,
    billing_currency: str,
    input_rate: object,
    output_rate: object,
    image_rate: object | None,
    max_image_tokens: int,
    max_output_tokens: int,
    actor: str,
    db_path: str | Path | None = None,
) -> dict:
    if not isinstance(provider, str) or not provider.strip() or len(provider) > 48:
        raise ValueError("provider must contain 1 to 48 characters")
    if not isinstance(model_id, str) or not model_id.strip() or len(model_id) > 128:
        raise ValueError("model_id must contain 1 to 128 characters")
    try:
        effective = date.fromisoformat(effective_from)
    except (TypeError, ValueError) as error:
        raise ValueError("effective_from must use YYYY-MM-DD format") from error
    input_micros = _decimal_micros(input_rate, "input_rate")
    output_micros = _decimal_micros(output_rate, "output_rate")
    image_micros = (
        None if image_rate is None or str(image_rate).strip() == ""
        else _decimal_micros(image_rate, "image_rate")
    )
    _positive_int(max_image_tokens, "max_image_tokens")
    _positive_int(max_output_tokens, "max_output_tokens", allow_zero=False)
    currency = _currency(billing_currency, "billing_currency")
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        next_rate = connection.execute(
            """
            SELECT effective_from FROM ai_model_pricing
            WHERE provider=? AND model_id=? AND effective_from>?
            ORDER BY effective_from LIMIT 1
            """,
            (provider.strip(), model_id.strip(), effective.isoformat()),
        ).fetchone()
        effective_to = (
            (date.fromisoformat(next_rate[0]) - date.resolution).isoformat()
            if next_rate
            else None
        )
        previous_rate = connection.execute(
            """
            SELECT effective_from, effective_to FROM ai_model_pricing
            WHERE provider=? AND model_id=? AND effective_from<?
            ORDER BY effective_from DESC LIMIT 1
            """,
            (provider.strip(), model_id.strip(), effective.isoformat()),
        ).fetchone()
        if previous_rate and (
            previous_rate[1] is None
            or date.fromisoformat(previous_rate[1]) >= effective
        ):
            connection.execute(
                """
                UPDATE ai_model_pricing SET effective_to=?, updated_at=?
                WHERE provider=? AND model_id=? AND effective_from=?
                """,
                (
                    (effective - date.resolution).isoformat(), timestamp,
                    provider.strip(), model_id.strip(), previous_rate[0],
                ),
            )
        previous = connection.execute(
            """
            SELECT effective_to, billing_currency, input_micros_per_million,
                output_micros_per_million, image_micros_per_request,
                max_image_tokens, max_output_tokens
            FROM ai_model_pricing
            WHERE provider = ? AND model_id = ? AND effective_from = ?
            """,
            (provider.strip(), model_id.strip(), effective.isoformat()),
        ).fetchone()
        before = dict(zip(
            ("effective_to", "billing_currency", "input_rate_micros",
             "output_rate_micros", "image_rate_micros", "max_image_tokens",
             "max_output_tokens"),
            previous,
        )) if previous else None
        connection.execute(
            """
            INSERT INTO ai_model_pricing (
                provider, model_id, effective_from, effective_to, billing_currency,
                input_micros_per_million, output_micros_per_million,
                image_micros_per_request, max_image_tokens, max_output_tokens,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider, model_id, effective_from) DO UPDATE SET
                effective_to=excluded.effective_to,
                billing_currency=excluded.billing_currency,
                input_micros_per_million=excluded.input_micros_per_million,
                output_micros_per_million=excluded.output_micros_per_million,
                image_micros_per_request=excluded.image_micros_per_request,
                max_image_tokens=excluded.max_image_tokens,
                max_output_tokens=excluded.max_output_tokens,
                updated_at=excluded.updated_at
            """,
            (
                provider.strip(), model_id.strip(), effective.isoformat(), effective_to,
                currency,
                input_micros, output_micros, image_micros, max_image_tokens,
                max_output_tokens, timestamp,
            ),
        )
        after = {
            "effective_from": effective.isoformat(),
            "billing_currency": currency,
            "input_rate_micros": input_micros,
            "output_rate_micros": output_micros,
            "image_rate_micros": image_micros,
            "max_image_tokens": max_image_tokens,
            "max_output_tokens": max_output_tokens,
        }
        _audit(connection, actor, "model_pricing_changed", None, before, after, timestamp)
    return {
        "provider": provider.strip(),
        "model_id": model_id.strip(),
        **after,
        "updated_at": timestamp,
    }


def configure_fx_rate(
    *,
    from_currency: str,
    to_currency: str,
    effective_from: str,
    rate: object,
    actor: str,
    db_path: str | Path | None = None,
) -> dict:
    source = _currency(from_currency, "from_currency")
    target = _currency(to_currency, "to_currency")
    if source == target:
        raise ValueError("FX currencies must be different")
    try:
        effective = date.fromisoformat(effective_from)
    except (TypeError, ValueError) as error:
        raise ValueError("effective_from must use YYYY-MM-DD format") from error
    rate_micros = _decimal_micros(rate, "rate", allow_zero=False)
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT rate_micros FROM ai_fx_rates
            WHERE from_currency=? AND to_currency=? AND effective_from=?
            """,
            (source, target, effective.isoformat()),
        ).fetchone()
        before = {"rate_micros": row[0]} if row else None
        connection.execute(
            """
            INSERT INTO ai_fx_rates (
                from_currency, to_currency, effective_from, rate_micros, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(from_currency, to_currency, effective_from)
            DO UPDATE SET rate_micros=excluded.rate_micros, updated_at=excluded.updated_at
            """,
            (source, target, effective.isoformat(), rate_micros, timestamp),
        )
        after = {
            "from_currency": source,
            "to_currency": target,
            "effective_from": effective.isoformat(),
            "rate_micros": rate_micros,
        }
        _audit(connection, actor, "fx_rate_changed", None, before, after, timestamp)
    return {**after, "updated_at": timestamp}


def reserve_request(
    *,
    location_id: str,
    feature: str,
    provider: str,
    model_id: str,
    estimated_input_tokens: int,
    output_token_limit: int,
    image_count: int = 0,
    idempotency_key: str | None = None,
    db_path: str | Path | None = None,
    now: datetime | None = None,
) -> dict:
    if not isinstance(location_id, str) or not location_id.strip():
        raise ValueError("location_id is required")
    if not isinstance(feature, str) or not feature.strip():
        raise ValueError("feature is required")
    _positive_int(estimated_input_tokens, "estimated_input_tokens")
    _positive_int(output_token_limit, "output_token_limit", allow_zero=False)
    _positive_int(image_count, "image_count")
    current_utc = _now_utc(now)
    timestamp = current_utc.isoformat(timespec="seconds")
    request_id = str(uuid4())
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        location = connection.execute(
            """
            SELECT l.cafe_id, COALESCE(cp.currency, ?), COALESCE(cp.time_zone, ?)
            FROM locations l
            LEFT JOIN cafe_preferences cp ON cp.cafe_id = l.cafe_id
            WHERE l.location_id = ?
            """,
            (DEFAULT_CURRENCY, "Africa/Casablanca", location_id.strip()),
        ).fetchone()
        if location is None:
            raise ValueError(f"Unknown location_id: {location_id}")
        cafe_id, configured_currency, time_zone = location
        cafe_budget = connection.execute(
            """
            SELECT plan_name, monthly_allowance_micros, billing_currency,
                period_start_day, safety_reserve_bps, daily_chat_limit
            FROM ai_cafe_budgets WHERE cafe_id = ?
            """,
            (cafe_id,),
        ).fetchone()
        if cafe_budget is None:
            raise BudgetError("cafe_budget_missing", "No AI budget is configured for this cafe.")
        plan_name, allowance, cafe_currency, cafe_start_day, cafe_reserve, daily_limit = cafe_budget
        if _currency(configured_currency) != cafe_currency:
            raise BudgetError(
                "cafe_currency_mismatch",
                "The cafe currency changed; an administrator must update its AI budget.",
            )
        platform = connection.execute(
            """
            SELECT monthly_cap_micros, billing_currency, period_start_day,
                safety_reserve_bps, fx_reserve_bps
            FROM ai_platform_budget WHERE id = 1
            """
        ).fetchone()
        if platform is None:
            raise BudgetError("platform_budget_missing", "The platform AI spending cap is not configured.")
        (
            platform_cap, platform_currency, platform_start_day,
            platform_reserve, fx_reserve,
        ) = platform
        try:
            local_day = _local_date(current_utc, time_zone)
        except ValueError as error:
            raise BudgetError("timezone_invalid", str(error)) from error
        cafe_period = _period_start(local_day, int(cafe_start_day))
        platform_day = current_utc.date()
        platform_period = _period_start(platform_day, int(platform_start_day))
        pricing = connection.execute(
            """
            SELECT billing_currency, input_micros_per_million,
                output_micros_per_million, image_micros_per_request,
                max_image_tokens, max_output_tokens
            FROM ai_model_pricing
            WHERE provider = ? AND model_id = ? AND effective_from <= ?
                AND (effective_to IS NULL OR effective_to >= ?)
            ORDER BY effective_from DESC LIMIT 1
            """,
            (provider, model_id, local_day.isoformat(), local_day.isoformat()),
        ).fetchone()
        if pricing is None:
            raise BudgetError("model_pricing_missing", f"No effective price is configured for {provider}/{model_id}.")
        (
            provider_currency, input_rate, output_rate, image_rate,
            max_image_tokens, max_output_tokens,
        ) = pricing
        if image_count and (image_rate is None or int(max_image_tokens) <= 0):
            raise BudgetError(
                "image_pricing_missing",
                "Image requests are blocked until image pricing and a maximum image token count are configured.",
            )
        if output_token_limit > int(max_output_tokens):
            raise BudgetError(
                "output_limit_exceeded",
                "The requested output token limit exceeds the configured model limit.",
            )
        estimated_total_input = estimated_input_tokens + (
            int(max_image_tokens) * image_count if image_count else 0
        )
        estimated_cost = (
            _ceil_div(estimated_total_input * int(input_rate), MICROS_PER_MILLION)
            + _ceil_div(output_token_limit * int(output_rate), MICROS_PER_MILLION)
            + image_count * int(image_rate or 0)
        )
        provider_currency = _currency(provider_currency)
        cafe_currency = _currency(cafe_currency)
        platform_currency = _currency(platform_currency)
        try:
            cafe_fx = _find_fx_rate(connection, provider_currency, cafe_currency, local_day)
            platform_fx = _find_fx_rate(connection, provider_currency, platform_currency, local_day)
        except BudgetError as error:
            raise BudgetError(error.code, str(error)) from error
        estimated_cafe = _convert(estimated_cost, cafe_fx)
        estimated_platform = _convert(estimated_cost, platform_fx)
        reserve_cafe = estimated_cafe
        reserve_platform = estimated_platform
        reserve_cafe = _ceil_div(reserve_cafe * (10_000 + int(fx_reserve)), 10_000)
        reserve_platform = _ceil_div(
            reserve_platform * (10_000 + int(fx_reserve)), 10_000
        )
        usable_cafe = int(allowance) - int(allowance) * int(cafe_reserve) // 10_000
        usable_platform = int(platform_cap) - int(platform_cap) * int(platform_reserve) // 10_000
        if idempotency_key:
            prior = connection.execute(
                """
                SELECT request_id, request_status FROM ai_usage_ledger
                WHERE cafe_id=? AND idempotency_key=?
                """,
                (cafe_id, idempotency_key),
            ).fetchone()
            if prior:
                raise BudgetError(
                    "duplicate_request",
                    f"This event was already submitted (request {prior[0]}, status {prior[1]}).",
                )
        cafe_period_text = cafe_period.isoformat()
        platform_period_text = platform_period.isoformat()
        cafe_used = connection.execute(
            """
            SELECT COALESCE(SUM(cafe_cost_micros), 0),
                COALESCE(SUM(reserved_cafe_micros), 0)
            FROM ai_usage_ledger
            WHERE cafe_id=? AND cafe_period_start=?
                AND request_status IN ('completed','reconciled','reserved','reconciliation_required')
            """,
            (cafe_id, cafe_period_text),
        ).fetchone()
        platform_used = connection.execute(
            """
            SELECT COALESCE(SUM(platform_cost_micros), 0),
                COALESCE(SUM(reserved_platform_micros), 0)
            FROM ai_usage_ledger
            WHERE platform_period_start=?
                AND request_status IN ('completed','reconciled','reserved','reconciliation_required')
            """,
            (platform_period_text,),
        ).fetchone()
        cafe_total = int(cafe_used[0]) + int(cafe_used[1])
        platform_total = int(platform_used[0]) + int(platform_used[1])
        if feature == "chat":
            _increment_chat_counter(
                connection, cafe_id, local_day, int(daily_limit), timestamp
            )
        cafe_near_limit = (
            usable_cafe > 0
            and (cafe_total + reserve_cafe) * 100 >= usable_cafe * 90
        )
        platform_near_limit = (
            usable_platform > 0
            and (platform_total + reserve_platform) * 100 >= usable_platform * 90
        )
        if feature == "ai_sales" and (cafe_near_limit or platform_near_limit):
            raise BudgetError(
                "optional_ai_paused",
                "Optional AI Sales processing is paused near the 90% usage threshold; the event should be sent for manual review.",
            )
        if cafe_total + reserve_cafe > usable_cafe:
            raise BudgetError("cafe_budget_exhausted", "Insufficient usable cafe AI budget remains for this request.")
        if platform_total + reserve_platform > usable_platform:
            raise BudgetError("platform_budget_exhausted", "The platform AI spending cap has been reached.")
        connection.execute(
            """
            INSERT INTO ai_usage_ledger (
                request_id, idempotency_key, cafe_id, location_id, feature,
                provider, model_id, request_status, billing_day,
                cafe_period_start, platform_period_start, estimated_input_tokens,
                output_token_limit, image_count, estimated_cost_micros,
                estimated_cafe_cost_micros, estimated_platform_cost_micros,
                billing_currency, reserved_cafe_micros, reserved_platform_micros,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id, idempotency_key, cafe_id, location_id.strip(),
                feature.strip(), provider, model_id, local_day.isoformat(),
                cafe_period_text, platform_period_text, estimated_total_input,
                output_token_limit, image_count, estimated_cost, estimated_cafe,
                estimated_platform, provider_currency,
                reserve_cafe, reserve_platform, timestamp, timestamp,
            ),
        )
    return {
        "request_id": request_id,
        "cafe_id": cafe_id,
        "location_id": location_id.strip(),
        "feature": feature,
        "provider": provider,
        "model_id": model_id,
        "estimated_input_tokens": estimated_total_input,
        "output_token_limit": output_token_limit,
        "estimated_cost_micros": estimated_cost,
        "billing_currency": provider_currency,
        "reserved_cafe_micros": reserve_cafe,
        "cafe_currency": cafe_currency,
        "reserved_platform_micros": reserve_platform,
        "platform_currency": platform_currency,
        "cafe_period_start": cafe_period_text,
        "platform_period_start": platform_period_text,
    }


def finish_request(
    request_id: str,
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    provider_request_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict:
    timestamp = _now_utc().isoformat(timespec="seconds")
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT cafe_id, location_id, provider, model_id, image_count,
                estimated_cost_micros, billing_currency, cafe_period_start,
                platform_period_start, request_status, billing_day
            FROM ai_usage_ledger WHERE request_id=?
            """,
            (request_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown AI request: {request_id}")
        if row[9] != "reserved":
            return {"request_id": request_id, "status": row[9]}
        if (
            type(input_tokens) is not int or input_tokens < 0
            or type(output_tokens) is not int or output_tokens < 0
        ):
            connection.execute(
                """
                UPDATE ai_usage_ledger SET request_status='reconciliation_required',
                    updated_at=?, provider_request_id=?
                WHERE request_id=?
                """,
                (timestamp, provider_request_id, request_id),
            )
            return {"request_id": request_id, "status": "reconciliation_required"}
        cafe_id, location_id, provider, model_id, image_count, estimate, currency, cafe_period, platform_period, _, billing_day = row
        pricing = connection.execute(
            """
            SELECT input_micros_per_million, output_micros_per_million,
                image_micros_per_request
            FROM ai_model_pricing
            WHERE provider=? AND model_id=? AND effective_from<=?
                AND (effective_to IS NULL OR effective_to>=?)
            ORDER BY effective_from DESC LIMIT 1
            """,
            (provider, model_id, billing_day, billing_day),
        ).fetchone()
        if pricing is None:
            connection.execute(
                """
                UPDATE ai_usage_ledger SET request_status='reconciliation_required',
                    updated_at=?, input_tokens=?, output_tokens=?,
                    provider_request_id=?
                WHERE request_id=?
                """,
                (timestamp, input_tokens, output_tokens, provider_request_id, request_id),
            )
            return {"request_id": request_id, "status": "reconciliation_required"}
        cost = (
            _ceil_div(input_tokens * int(pricing[0]), MICROS_PER_MILLION)
            + _ceil_div(output_tokens * int(pricing[1]), MICROS_PER_MILLION)
            + int(image_count) * int(pricing[2] or 0)
        )
        cafe_row = connection.execute(
            """
            SELECT billing_currency FROM ai_cafe_budgets WHERE cafe_id=?
            """,
            (cafe_id,),
        ).fetchone()
        platform_row = connection.execute(
            "SELECT billing_currency FROM ai_platform_budget WHERE id=1"
        ).fetchone()
        if cafe_row is None or platform_row is None:
            raise BudgetError("budget_missing", "Budgets are not configured for reconciliation.")
        billing_day = connection.execute(
            "SELECT billing_day FROM ai_usage_ledger WHERE request_id=?",
            (request_id,),
        ).fetchone()[0]
        try:
            cafe_fx = _find_fx_rate(
                connection, currency, cafe_row[0], date.fromisoformat(billing_day)
            )
            platform_fx = _find_fx_rate(
                connection, currency, platform_row[0], date.fromisoformat(billing_day)
            )
        except BudgetError:
            connection.execute(
                """
                UPDATE ai_usage_ledger SET request_status='reconciliation_required',
                    updated_at=?, input_tokens=?, output_tokens=?,
                    provider_request_id=?
                WHERE request_id=?
                """,
                (timestamp, input_tokens, output_tokens, provider_request_id, request_id),
            )
            return {"request_id": request_id, "status": "reconciliation_required"}
        cafe_cost = _convert(cost, cafe_fx)
        platform_cost = _convert(cost, platform_fx)
        connection.execute(
            """
            UPDATE ai_usage_ledger SET request_status='completed',
                input_tokens=?, output_tokens=?, usage_cost_micros=?,
                usage_cafe_cost_micros=?, usage_platform_cost_micros=?,
                cafe_cost_micros=?, platform_cost_micros=?,
                reserved_cafe_micros=0, reserved_platform_micros=0,
                provider_request_id=?, updated_at=?
            WHERE request_id=?
            """,
            (
                input_tokens, output_tokens, cost, cafe_cost, platform_cost,
                cafe_cost, platform_cost,
                provider_request_id, timestamp, request_id,
            ),
        )
    return {
        "request_id": request_id,
        "status": "completed",
        "usage_cost_micros": cost,
        "billing_currency": currency,
        "cafe_cost_micros": cafe_cost,
        "platform_cost_micros": platform_cost,
    }


def fail_request(
    request_id: str,
    *,
    definitive: bool,
    error_code: str,
    db_path: str | Path | None = None,
) -> None:
    status = "failed" if definitive else "reconciliation_required"
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute(
            """
            UPDATE ai_usage_ledger SET request_status=?,
                reserved_cafe_micros=CASE WHEN ? THEN 0 ELSE reserved_cafe_micros END,
                reserved_platform_micros=CASE WHEN ? THEN 0 ELSE reserved_platform_micros END,
                error_code=?, updated_at=?
            WHERE request_id=? AND request_status='reserved'
            """,
            (status, int(definitive), int(definitive), error_code[:128], timestamp, request_id),
        )


def reconcile_request(
    request_id: str,
    *,
    actual_cost: object,
    currency: str,
    actor: str,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    provider_request_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict:
    actual_micros = _decimal_micros(actual_cost, "actual_cost")
    actual_currency = _currency(currency)
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT cafe_id, billing_day, request_status, billing_currency,
                reserved_cafe_micros, reserved_platform_micros,
                cafe_cost_micros, platform_cost_micros
            FROM ai_usage_ledger WHERE request_id=?
            """,
            (request_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown AI request: {request_id}")
        cafe_id, billing_day, status, _, reserved_cafe, reserved_platform, _, _ = row
        if status not in OPEN_STATUSES:
            raise ValueError("Only reserved or unreconciled requests can be reconciled")
        cafe_currency = connection.execute(
            "SELECT billing_currency FROM ai_cafe_budgets WHERE cafe_id=?",
            (cafe_id,),
        ).fetchone()
        platform_currency = connection.execute(
            "SELECT billing_currency FROM ai_platform_budget WHERE id=1"
        ).fetchone()
        if cafe_currency is None or platform_currency is None:
            raise BudgetError("budget_missing", "Budgets are not configured for reconciliation.")
        effective_on = date.fromisoformat(billing_day)
        cafe_fx = _find_fx_rate(connection, actual_currency, cafe_currency[0], effective_on)
        platform_fx = _find_fx_rate(connection, actual_currency, platform_currency[0], effective_on)
        cafe_cost = _convert(actual_micros, cafe_fx)
        platform_cost = _convert(actual_micros, platform_fx)
        before = {
            "request_status": status,
            "reserved_cafe_micros": reserved_cafe,
            "reserved_platform_micros": reserved_platform,
        }
        after = {
            "request_status": "reconciled",
            "provider_billed_cost_micros": actual_micros,
            "provider_billed_currency": actual_currency,
            "cafe_cost_micros": cafe_cost,
            "platform_cost_micros": platform_cost,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "provider_request_id": provider_request_id,
        }
        connection.execute(
            """
            UPDATE ai_usage_ledger SET request_status='reconciled',
                provider_billed_cost_micros=?, provider_billed_currency=?,
                provider_billed_cafe_cost_micros=?,
                provider_billed_platform_cost_micros=?,
                cafe_cost_micros=?, platform_cost_micros=?,
                reserved_cafe_micros=0, reserved_platform_micros=0,
                input_tokens=COALESCE(?, input_tokens),
                output_tokens=COALESCE(?, output_tokens),
                provider_request_id=COALESCE(?, provider_request_id),
                updated_at=?
            WHERE request_id=?
            """,
            (
                actual_micros, actual_currency, cafe_cost, platform_cost,
                cafe_cost, platform_cost,
                input_tokens, output_tokens, provider_request_id, timestamp,
                request_id,
            ),
        )
        _audit(connection, actor, "usage_request_reconciled", cafe_id, before, after, timestamp)
    return {"request_id": request_id, **after, "updated_at": timestamp}


def _summarize_rows(rows: list[tuple]) -> tuple[int, int, int, int, int]:
    spent = reserved = estimated = usage_cost = provider_billed = 0
    for (
        status, estimated_cost, usage_cost_value, provider_billed_value,
        cafe_cost, reserved_cost,
    ) in rows:
        if status in {"completed", "reconciled"}:
            spent += int(cafe_cost or 0)
        if status != "failed":
            estimated += int(estimated_cost or 0)
        if usage_cost_value is not None:
            usage_cost += int(usage_cost_value)
        if provider_billed_value is not None:
            provider_billed += int(provider_billed_value)
        if status in OPEN_STATUSES:
            reserved += int(reserved_cost or 0)
    return spent, reserved, estimated, usage_cost, provider_billed


def get_cafe_usage_summary(
    cafe_id: str,
    *,
    location_id: str | None = None,
    db_path: str | Path | None = None,
    now: datetime | None = None,
) -> dict:
    current_utc = _now_utc(now)
    with _connection(db_path) as connection:
        budget = connection.execute(
            """
            SELECT plan_name, retainer_micros, monthly_allowance_micros,
                billing_currency, period_start_day, safety_reserve_bps,
                daily_chat_limit, updated_at
            FROM ai_cafe_budgets WHERE cafe_id=?
            """,
            (cafe_id,),
        ).fetchone()
        if budget is None:
            return {"configured": False, "cafe_id": cafe_id}
        time_zone = connection.execute(
            "SELECT time_zone FROM cafe_preferences WHERE cafe_id=?", (cafe_id,)
        ).fetchone()
        zone = time_zone[0] if time_zone else "Africa/Casablanca"
        local_day = _local_date(current_utc, zone)
        start = _period_start(local_day, int(budget[4]))
        end = _next_period_start(start, int(budget[4]))
        where_location = " AND location_id=?" if location_id else ""
        params: list[Any] = [cafe_id, start.isoformat()]
        if location_id:
            params.append(location_id)
        rows = connection.execute(
            """
            SELECT request_status, estimated_cafe_cost_micros,
                usage_cafe_cost_micros, provider_billed_cafe_cost_micros,
                cafe_cost_micros, reserved_cafe_micros
            FROM ai_usage_ledger
            WHERE cafe_id=? AND cafe_period_start=?
            """ + where_location,
            params,
        ).fetchall()
        spent, reserved, estimated_usage, usage_cost, provider_billed = _summarize_rows(rows)
        allowance = int(budget[2])
        usable = allowance - allowance * int(budget[5]) // 10_000
        consumed = spent + reserved
        remaining = max(0, usable - consumed)
        ratio_bps = 0 if usable == 0 else min(10_000, consumed * 10_000 // usable)
        status = "paused" if remaining == 0 else (
            "critical" if ratio_bps >= 9000 else (
                "warning" if ratio_bps >= 7000 else "normal"
            )
        )
        group_params: list[Any] = [cafe_id, start.isoformat()]
        group_where = ""
        if location_id:
            group_where = " AND location_id=?"
            group_params.append(location_id)
        feature_rows = connection.execute(
            """
            SELECT feature, SUM(CASE WHEN request_status IN ('completed','reconciled')
                THEN COALESCE(cafe_cost_micros, 0) ELSE 0 END) AS spent,
                SUM(reserved_cafe_micros) AS reserved
            FROM ai_usage_ledger
            WHERE cafe_id=? AND cafe_period_start=?
            """ + group_where + " GROUP BY feature ORDER BY feature",
            group_params,
        ).fetchall()
        location_where = ""
        location_params: list[Any] = [cafe_id, start.isoformat()]
        if location_id:
            location_where = " AND u.location_id=?"
            location_params.append(location_id)
        location_rows = connection.execute(
            """
            SELECT u.location_id, l.name,
                SUM(CASE WHEN u.request_status IN ('completed','reconciled')
                    THEN COALESCE(u.cafe_cost_micros, 0) ELSE 0 END) AS spent,
                SUM(u.reserved_cafe_micros) AS reserved
            FROM ai_usage_ledger u
            JOIN locations l ON l.location_id=u.location_id AND l.cafe_id=u.cafe_id
            WHERE u.cafe_id=? AND u.cafe_period_start=?
            """ + location_where + " GROUP BY u.location_id, l.name ORDER BY l.name",
            location_params,
        ).fetchall()
        daily_rows = connection.execute(
            """
            SELECT billing_day,
                SUM(CASE WHEN request_status IN ('completed','reconciled')
                    THEN COALESCE(cafe_cost_micros, 0) ELSE 0 END) AS spent,
                SUM(reserved_cafe_micros) AS reserved
            FROM ai_usage_ledger
            WHERE cafe_id=? AND cafe_period_start=?
            GROUP BY billing_day ORDER BY billing_day
            """,
            (cafe_id, start.isoformat()),
        ).fetchall()
        entries = connection.execute(
            """
            SELECT request_id, location_id, feature, provider, model_id,
                request_status, input_tokens, output_tokens,
                estimated_cost_micros, provider_billed_cost_micros,
                provider_billed_currency, usage_cost_micros, billing_currency,
                reserved_cafe_micros, created_at, updated_at, error_code
            FROM ai_usage_ledger
            WHERE cafe_id=? AND cafe_period_start=?
            """ + (" AND location_id=?" if location_id else "")
            + " ORDER BY created_at DESC LIMIT 100",
            params,
        ).fetchall()
    elapsed_days = max(1, (local_day - start).days + 1)
    total_days = max(1, (end - start).days)
    projected = (spent * total_days + elapsed_days - 1) // elapsed_days
    platform_summary = get_platform_usage_summary(db_path, now=current_utc)
    return {
        "configured": True,
        "cafe_id": cafe_id,
        "location_id": location_id,
        "plan_name": budget[0],
        "retainer_micros": int(budget[1]),
        "allowance_micros": allowance,
        "spent_micros": spent,
        "estimated_spend_micros": estimated_usage,
        "usage_cost_micros": usage_cost,
        "provider_billed_cost_micros": provider_billed,
        "reserved_micros": reserved,
        "usable_limit_micros": usable,
        "remaining_usable_micros": remaining,
        "currency": budget[3],
        "safety_reserve_bps": int(budget[5]),
        "usage_bps": ratio_bps,
        "status": status,
        "platform_status": platform_summary.get("status"),
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "time_zone": zone,
        "daily_chat_limit": int(budget[6]),
        "projected_end_spend_micros": projected,
        "by_feature": [
            {"feature": row[0], "spent_micros": int(row[1] or 0), "reserved_micros": int(row[2] or 0)}
            for row in feature_rows
        ],
        "by_location": [
            {
                "location_id": row[0],
                "location_name": row[1],
                "spent_micros": int(row[2] or 0),
                "reserved_micros": int(row[3] or 0),
            }
            for row in location_rows
        ],
        "daily_spend": [
            {"date": row[0], "spent_micros": int(row[1] or 0), "reserved_micros": int(row[2] or 0)}
            for row in daily_rows
        ],
        "requests": [
            {
                "request_id": row[0], "location_id": row[1], "feature": row[2],
                "provider": row[3], "model_id": row[4], "status": row[5],
                "input_tokens": row[6], "output_tokens": row[7],
                "estimated_cost_micros": int(row[8]),
                "provider_billed_cost_micros": row[9],
                "provider_billed_currency": row[10],
                "usage_cost_micros": row[11], "billing_currency": row[12],
                "reserved_micros": int(row[13]), "created_at": row[14],
                "updated_at": row[15], "error_code": row[16],
            }
            for row in entries
        ],
    }


def get_platform_usage_summary(
    db_path: str | Path | None = None,
    *,
    now: datetime | None = None,
) -> dict:
    current_utc = _now_utc(now)
    with _connection(db_path) as connection:
        budget = connection.execute(
            """
            SELECT monthly_cap_micros, billing_currency, period_start_day,
                safety_reserve_bps, fx_reserve_bps, updated_at
            FROM ai_platform_budget WHERE id=1
            """
        ).fetchone()
        if budget is None:
            return {"configured": False}
        start = _period_start(current_utc.date(), int(budget[2]))
        rows = connection.execute(
            """
            SELECT request_status, COALESCE(platform_cost_micros, 0),
                COALESCE(reserved_platform_micros, 0)
            FROM ai_usage_ledger WHERE platform_period_start=?
            """,
            (start.isoformat(),),
        ).fetchall()
        spent = sum(int(row[1]) for row in rows if row[0] in {"completed", "reconciled"})
        reserved = sum(int(row[2]) for row in rows)
        cafe_rows = connection.execute(
            """
            SELECT c.cafe_id, c.name,
                COALESCE(SUM(CASE WHEN u.request_status IN ('completed','reconciled')
                    THEN u.platform_cost_micros ELSE 0 END), 0) AS spent,
                COALESCE(SUM(u.reserved_platform_micros), 0) AS reserved
            FROM cafes c LEFT JOIN ai_usage_ledger u
                ON u.cafe_id=c.cafe_id AND u.platform_period_start=?
            GROUP BY c.cafe_id ORDER BY spent DESC, c.name
            """,
            (start.isoformat(),),
        ).fetchall()
    cap = int(budget[0])
    usable = cap - cap * int(budget[3]) // 10_000
    consumed = spent + reserved
    remaining = max(0, usable - consumed)
    ratio_bps = 0 if usable == 0 else min(10_000, consumed * 10_000 // usable)
    status = "paused" if remaining == 0 else (
        "critical" if ratio_bps >= 9000 else (
            "warning" if ratio_bps >= 7000 else "normal"
        )
    )
    return {
        "configured": True,
        "monthly_cap_micros": cap,
        "currency": budget[1],
        "spent_micros": spent,
        "reserved_micros": reserved,
        "usable_limit_micros": usable,
        "remaining_usable_micros": remaining,
        "usage_bps": ratio_bps,
        "status": status,
        "period_start": start.isoformat(),
        "period_end": _next_period_start(start, int(budget[2])).isoformat(),
        "by_cafe": [
            {
                "cafe_id": row[0], "cafe_name": row[1],
                "spent_micros": int(row[2]), "reserved_micros": int(row[3]),
            }
            for row in cafe_rows
        ],
    }


def list_open_usage_requests(
    db_path: str | Path | None = None,
) -> list[dict]:
    with _connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT u.request_id, u.cafe_id, c.name, u.location_id, u.feature,
                u.provider, u.model_id, u.request_status, u.estimated_cost_micros,
                u.billing_currency, u.reserved_cafe_micros, u.created_at, u.error_code
            FROM ai_usage_ledger u JOIN cafes c ON c.cafe_id=u.cafe_id
            WHERE u.request_status IN ('reserved','reconciliation_required')
            ORDER BY u.created_at
            """
        ).fetchall()
    return [
        {
            "request_id": row[0], "cafe_id": row[1], "cafe_name": row[2],
            "location_id": row[3], "feature": row[4], "provider": row[5],
            "model_id": row[6], "status": row[7],
            "estimated_cost_micros": int(row[8]), "billing_currency": row[9],
            "reserved_cafe_micros": int(row[10]), "created_at": row[11],
            "error_code": row[12],
        }
        for row in rows
    ]


def list_ai_budget_audit(
    db_path: str | Path | None = None,
    *,
    limit: int = 100,
) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    with _connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT actor, action, cafe_id, before_json, after_json, created_at
            FROM ai_budget_audit ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            "actor": row[0], "action": row[1], "cafe_id": row[2],
            "before": json.loads(row[3]) if row[3] else None,
            "after": json.loads(row[4]) if row[4] else None,
            "created_at": row[5],
        }
        for row in rows
    ]


def get_model_pricing(
    db_path: str | Path | None = None,
    *,
    on_date: date | None = None,
) -> list[dict]:
    selected = (on_date or date.today()).isoformat()
    with _connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT provider, model_id, effective_from, effective_to,
                billing_currency, input_micros_per_million,
                output_micros_per_million, image_micros_per_request,
                max_image_tokens, max_output_tokens
            FROM ai_model_pricing
            WHERE effective_from <= ? AND (effective_to IS NULL OR effective_to >= ?)
            ORDER BY provider, model_id
            """,
            (selected, selected),
        ).fetchall()
    return [
        {
            "provider": row[0], "model_id": row[1], "effective_from": row[2],
            "effective_to": row[3], "billing_currency": row[4],
            "input_micros_per_million": row[5],
            "output_micros_per_million": row[6],
            "image_micros_per_request": row[7],
            "max_image_tokens": row[8], "max_output_tokens": row[9],
        }
        for row in rows
    ]


def get_cafe_id_for_location(
    location_id: str,
    db_path: str | Path | None = None,
) -> str:
    with _connection(db_path) as connection:
        row = connection.execute(
            "SELECT cafe_id FROM locations WHERE location_id=?",
            (location_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"Unknown location_id: {location_id}")
    return str(row[0])


def get_ai_usage_admin_state(
    db_path: str | Path | None = None,
) -> dict:
    with _connection(db_path) as connection:
        cafes = connection.execute(
            """
            SELECT c.cafe_id, c.name, COALESCE(cp.currency, ?),
                b.plan_name, b.retainer_micros, b.monthly_allowance_micros,
                b.billing_currency, b.period_start_day, b.safety_reserve_bps,
                b.daily_chat_limit, b.updated_at
            FROM cafes c
            LEFT JOIN cafe_preferences cp ON cp.cafe_id=c.cafe_id
            LEFT JOIN ai_cafe_budgets b ON b.cafe_id=c.cafe_id
            ORDER BY c.name
            """,
            (DEFAULT_CURRENCY,),
        ).fetchall()
        platform = connection.execute(
            """
            SELECT monthly_cap_micros, billing_currency, period_start_day,
                safety_reserve_bps, fx_reserve_bps, updated_at
            FROM ai_platform_budget WHERE id=1
            """
        ).fetchone()
        fx_rates = connection.execute(
            """
            SELECT from_currency, to_currency, effective_from, rate_micros
            FROM ai_fx_rates ORDER BY effective_from DESC, from_currency, to_currency
            """
        ).fetchall()
    return {
        "cafes": [
            {
                "cafe_id": row[0],
                "name": row[1],
                "configured_currency": row[2],
                "budget": (
                    {
                        "plan_name": row[3],
                        "retainer_micros": row[4],
                        "monthly_allowance_micros": row[5],
                        "billing_currency": row[6],
                        "period_start_day": row[7],
                        "safety_reserve_bps": row[8],
                        "daily_chat_limit": row[9],
                        "updated_at": row[10],
                    }
                    if row[3] is not None
                    else None
                ),
            }
            for row in cafes
        ],
        "platform_budget": (
            {
                "monthly_cap_micros": platform[0],
                "billing_currency": platform[1],
                "period_start_day": platform[2],
                "safety_reserve_bps": platform[3],
                "fx_reserve_bps": platform[4],
                "updated_at": platform[5],
            }
            if platform
            else None
        ),
        "model_pricing": get_model_pricing(db_path),
        "fx_rates": [
            {
                "from_currency": row[0],
                "to_currency": row[1],
                "effective_from": row[2],
                "rate_micros": row[3],
            }
            for row in fx_rates
        ],
        "platform_usage": get_platform_usage_summary(db_path),
        "open_requests": list_open_usage_requests(db_path),
        "audit": list_ai_budget_audit(db_path),
    }


def get_cached_response(
    *,
    cafe_id: str,
    location_id: str,
    feature: str,
    model_id: str,
    cache_material: object,
    db_path: str | Path | None = None,
) -> Any | None:
    source_hash = _cache_hash(cache_material)
    timestamp = _now_utc().isoformat(timespec="seconds")
    with _connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT response_json FROM ai_usage_cache
            WHERE cafe_id=? AND location_id=? AND feature=? AND model_id=?
                AND source_hash=? AND expires_at > ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (cafe_id, location_id, feature, model_id, source_hash, timestamp),
        ).fetchone()
    return json.loads(row[0]) if row else None


def _cache_hash(cache_material: object) -> str:
    material = json.dumps(
        cache_material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(material).hexdigest()


def save_cached_response(
    *,
    cafe_id: str,
    location_id: str,
    feature: str,
    model_id: str,
    cache_material: object,
    response: Any,
    db_path: str | Path | None = None,
    ttl_seconds: int = 3600,
) -> str:
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86_400:
        raise ValueError("ttl_seconds must be between 1 and 86400")
    now = datetime.now(timezone.utc)
    source_hash = _cache_hash(cache_material)
    timestamp = now.isoformat(timespec="seconds")
    expires = datetime.fromtimestamp(
        now.timestamp() + ttl_seconds, timezone.utc
    ).isoformat(timespec="seconds")
    with _connection(db_path) as connection:
        connection.execute(
            """
            INSERT INTO ai_usage_cache (
                cache_key, cafe_id, location_id, feature, model_id,
                source_hash, response_json, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                response_json=excluded.response_json,
                expires_at=excluded.expires_at,
                created_at=excluded.created_at
            """,
            (
                sha256(
                    f"{cafe_id}|{location_id}|{feature}|{model_id}|{source_hash}".encode()
                ).hexdigest(),
                cafe_id, location_id, feature, model_id, source_hash,
                json.dumps(response, ensure_ascii=False, separators=(",", ":")),
                expires, timestamp,
            ),
        )
    return source_hash


def record_cached_chat_request(
    location_id: str,
    *,
    db_path: str | Path | None = None,
    now: datetime | None = None,
) -> None:
    current_utc = _now_utc(now)
    timestamp = current_utc.isoformat(timespec="seconds")
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT l.cafe_id, COALESCE(cp.time_zone, ?), b.daily_chat_limit
            FROM locations l
            LEFT JOIN cafe_preferences cp ON cp.cafe_id=l.cafe_id
            LEFT JOIN ai_cafe_budgets b ON b.cafe_id=l.cafe_id
            WHERE l.location_id=?
            """,
            ("Africa/Casablanca", location_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown location_id: {location_id}")
        cafe_id, time_zone, daily_limit = row
        if daily_limit is None:
            raise BudgetError("cafe_budget_missing", "No AI budget is configured for this cafe.")
        billing_day = _local_date(current_utc, time_zone)
        _increment_chat_counter(
            connection, cafe_id, billing_day, int(daily_limit), timestamp
        )
