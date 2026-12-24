from datetime import date, datetime
from pathlib import Path
import sqlite3

from database.core import (
    _connection,
    _day_bounds,
    _required_text,
    _timestamp,
    _validate_location,
)
from database.pos import _nonnegative_cents


def save_cash_reconciliation(
    business_date: date | str,
    opening_cash_cents: int,
    counted_cash_cents: int,
    note: str,
    db_path: str | Path | None = None,
    reconciled_at: datetime | str | None = None,
    location_id: str = "main",
) -> None:
    date_value = date.fromisoformat(business_date) if isinstance(business_date, str) else business_date
    if not isinstance(date_value, date):
        raise ValueError("business_date must be a date or YYYY-MM-DD string")
    opening_cash_cents = _nonnegative_cents(opening_cash_cents, "opening_cash_cents")
    counted_cash_cents = _nonnegative_cents(counted_cash_cents, "counted_cash_cents")
    note = _required_text(note, "note", 500)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        connection.execute(
            """
            INSERT INTO cash_drawer_reconciliations (
                business_date, opening_cash_cents, counted_cash_cents, note,
                reconciled_at, location_id
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                date_value.isoformat(),
                opening_cash_cents,
                counted_cash_cents,
                note,
                _timestamp(reconciled_at),
                location_id,
            ),
        )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )


def get_financial_summary(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    selected_date = (
        date.today()
        if report_date is None
        else date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    date_key = selected_date.isoformat()
    day_start, day_end = _day_bounds(selected_date)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        order_rows = connection.execute(
            """
            SELECT status, subtotal_cents, discount_cents, tax_cents, total_cents
            FROM pos_orders
            WHERE COALESCE(completed_at, opened_at) >= ?
                AND COALESCE(completed_at, opened_at) < ?
                AND location_id = ?
            """,
            (day_start, day_end, location_id),
        ).fetchall()
        payment_rows = connection.execute(
            """
            SELECT p.method, SUM(p.amount_cents)
            FROM pos_payments p
            JOIN pos_orders o ON o.id = p.order_id
            WHERE p.paid_at >= ? AND p.paid_at < ?
                AND p.status = 'captured' AND o.status = 'completed'
                AND o.location_id = ?
            GROUP BY p.method
            """,
            (day_start, day_end, location_id),
        ).fetchall()
        refund_rows = connection.execute(
            """
            SELECT p.method, SUM(r.amount_cents)
            FROM pos_refunds r
            JOIN pos_payments p ON p.id = r.payment_id
            JOIN pos_orders o ON o.id = p.order_id
            WHERE r.refunded_at >= ? AND r.refunded_at < ?
                AND r.status = 'completed'
                AND o.location_id = ?
            GROUP BY p.method
            """,
            (day_start, day_end, location_id),
        ).fetchall()
        reconciliation = connection.execute(
            """
            SELECT opening_cash_cents, counted_cash_cents, note, reconciled_at
            FROM cash_drawer_reconciliations
            WHERE business_date = ? AND location_id = ?
            ORDER BY reconciled_at DESC, id DESC
            LIMIT 1
            """,
            (date_key, location_id),
        ).fetchone()

    completed = [row for row in order_rows if row[0] == "completed"]
    canceled = [row for row in order_rows if row[0] in {"canceled", "voided"}]
    captured_by_method = {method: int(amount) for method, amount in payment_rows}
    refunded_by_method = {method: int(amount) for method, amount in refund_rows}
    payment_methods = sorted(captured_by_method.keys() | refunded_by_method.keys())
    payment_breakdown = [
        {
            "method": method,
            "captured_cents": captured_by_method.get(method, 0),
            "refunded_cents": refunded_by_method.get(method, 0),
            "net_cents": captured_by_method.get(method, 0) - refunded_by_method.get(method, 0),
        }
        for method in payment_methods
    ]
    gross_sales_cents = sum(row[1] for row in completed)
    discounts_cents = sum(row[2] for row in completed)
    refunds_cents = sum(refunded_by_method.values())
    cash_drawer = None
    if reconciliation is not None:
        cash_captured = captured_by_method.get("cash", 0)
        cash_refunded = refunded_by_method.get("cash", 0)
        expected = reconciliation[0] + cash_captured - cash_refunded
        discrepancy = reconciliation[1] - expected
        cash_drawer = {
            "opening_cash_cents": reconciliation[0],
            "expected_cash_cents": expected,
            "counted_cash_cents": reconciliation[1],
            "discrepancy_cents": discrepancy,
            "discrepancy_flag": discrepancy != 0,
            "note": reconciliation[2],
            "reconciled_at": reconciliation[3],
        }
    return {
        "date": date_key,
        "completed_orders": len(completed),
        "canceled_orders": len(canceled),
        "canceled_order_total_cents": sum(row[4] for row in canceled),
        "gross_sales_cents": gross_sales_cents,
        "discounts_cents": discounts_cents,
        "tax_cents": sum(row[3] for row in completed),
        "refunds_cents": refunds_cents,
        "net_sales_cents": gross_sales_cents - discounts_cents - refunds_cents,
        "captured_payments_cents": sum(captured_by_method.values()),
        "payment_breakdown": payment_breakdown,
        "cash_drawer": cash_drawer,
    }


def get_operational_summary(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    selected_date = (
        date.today()
        if report_date is None
        else date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    date_key = selected_date.isoformat()
    day_start, day_end = _day_bounds(selected_date)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        rows = connection.execute(
            """
            SELECT opened_at, completed_at, table_id, staff_id
            FROM pos_orders
            WHERE status = 'completed'
                AND completed_at >= ? AND completed_at < ?
                AND location_id = ?
            """,
            (day_start, day_end, location_id),
        ).fetchall()
    service_durations = []
    table_turnover: dict[str, int] = {}
    staff_orders: dict[str, list[int | None]] = {}
    hourly_orders: dict[str, int] = {}
    for opened_at, completed_at, table_id, staff_id in rows:
        if completed_at is not None:
            hour = completed_at[11:13] + ":00"
            hourly_orders[hour] = hourly_orders.get(hour, 0) + 1
        duration_seconds = None
        if opened_at is not None and completed_at is not None:
            opened = datetime.fromisoformat(opened_at)
            completed = datetime.fromisoformat(completed_at)
            duration_seconds = int((completed - opened).total_seconds())
            if duration_seconds >= 0:
                service_durations.append(duration_seconds)
            else:
                duration_seconds = None
        if table_id is not None:
            table_turnover[table_id] = table_turnover.get(table_id, 0) + 1
        if staff_id is not None:
            staff_metrics = staff_orders.setdefault(staff_id, [])
            staff_metrics.append(duration_seconds)
    return {
        "date": date_key,
        "completed_orders": len(rows),
        "timed_orders": len(service_durations),
        "average_service_seconds": (
            round(sum(service_durations) / len(service_durations))
            if service_durations
            else None
        ),
        "peak_order_hour": (
            min(hourly_orders, key=lambda hour: (-hourly_orders[hour], hour))
            if hourly_orders
            else None
        ),
        "table_turnover": [
            {"table_id": table_id, "completed_orders": count}
            for table_id, count in sorted(table_turnover.items())
        ],
        "staff_performance": [
            {
                "staff_id": staff_id,
                "completed_orders": len(durations),
                "timed_orders": sum(duration is not None for duration in durations),
                "average_service_seconds": (
                    round(sum(duration for duration in durations if duration is not None)
                          / sum(duration is not None for duration in durations))
                    if any(duration is not None for duration in durations)
                    else None
                ),
            }
            for staff_id, durations in sorted(staff_orders.items())
        ],
    }

