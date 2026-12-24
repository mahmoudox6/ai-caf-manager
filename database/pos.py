from datetime import datetime
from pathlib import Path
import sqlite3

from database.core import (
    _connection,
    _required_text,
    _timestamp,
    _validate_location,
)


def _migrate_pos_identity(connection: sqlite3.Connection) -> None:
    payment_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(pos_payments)")
    }
    if "location_id" in payment_columns:
        return

    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("ALTER TABLE pos_refunds RENAME TO pos_refunds_legacy")
    connection.execute("ALTER TABLE pos_payments RENAME TO pos_payments_legacy")
    connection.execute("ALTER TABLE pos_orders RENAME TO pos_orders_legacy")
    connection.execute(
        """
        CREATE TABLE pos_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('open', 'completed', 'canceled', 'voided')
            ),
            opened_at TEXT,
            completed_at TEXT,
            table_id TEXT,
            staff_id TEXT,
            location_id TEXT NOT NULL DEFAULT 'main',
            subtotal_cents INTEGER NOT NULL CHECK (subtotal_cents >= 0),
            discount_cents INTEGER NOT NULL CHECK (discount_cents >= 0),
            tax_cents INTEGER NOT NULL CHECK (tax_cents >= 0),
            total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
            UNIQUE (location_id, source, external_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE pos_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            order_id INTEGER NOT NULL REFERENCES pos_orders(id),
            location_id TEXT NOT NULL REFERENCES locations(location_id),
            method TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'captured', 'voided')
            ),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            paid_at TEXT,
            UNIQUE (location_id, source, external_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE pos_refunds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            payment_id INTEGER NOT NULL REFERENCES pos_payments(id),
            location_id TEXT NOT NULL REFERENCES locations(location_id),
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'completed', 'voided')
            ),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            refunded_at TEXT,
            UNIQUE (location_id, source, external_id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO pos_orders (
            id, source, external_id, status, opened_at, completed_at, table_id,
            staff_id, location_id, subtotal_cents, discount_cents, tax_cents,
            total_cents
        )
        SELECT
            id,
            CASE
                WHEN substr(source, 1, length(location_id) + 1)
                    = location_id || ':'
                THEN substr(source, length(location_id) + 2)
                ELSE source
            END,
            external_id, status, opened_at, completed_at, table_id, staff_id,
            location_id, subtotal_cents, discount_cents, tax_cents, total_cents
        FROM pos_orders_legacy
        """
    )
    connection.execute(
        """
        INSERT INTO pos_payments (
            id, source, external_id, order_id, location_id, method, status,
            amount_cents, paid_at
        )
        SELECT
            p.id,
            CASE
                WHEN substr(p.source, 1, length(o.location_id) + 1)
                    = o.location_id || ':'
                THEN substr(p.source, length(o.location_id) + 2)
                ELSE p.source
            END,
            p.external_id, p.order_id, o.location_id, p.method, p.status,
            p.amount_cents, p.paid_at
        FROM pos_payments_legacy p
        JOIN pos_orders_legacy o ON o.id = p.order_id
        """
    )
    connection.execute(
        """
        INSERT INTO pos_refunds (
            id, source, external_id, payment_id, location_id, status,
            amount_cents, refunded_at
        )
        SELECT
            r.id,
            CASE
                WHEN substr(r.source, 1, length(o.location_id) + 1)
                    = o.location_id || ':'
                THEN substr(r.source, length(o.location_id) + 2)
                ELSE r.source
            END,
            r.external_id, r.payment_id, o.location_id, r.status,
            r.amount_cents, r.refunded_at
        FROM pos_refunds_legacy r
        JOIN pos_payments_legacy p ON p.id = r.payment_id
        JOIN pos_orders_legacy o ON o.id = p.order_id
        """
    )
    connection.execute("DROP TABLE pos_refunds_legacy")
    connection.execute("DROP TABLE pos_payments_legacy")
    connection.execute("DROP TABLE pos_orders_legacy")
    connection.execute("PRAGMA foreign_keys = ON")


def _optional_timestamp(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO timestamp or null")
    try:
        return _timestamp(value)
    except ValueError as error:
        raise ValueError(f"{field} must be a valid ISO timestamp") from error


def _nonnegative_cents(value: object, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a non-negative integer number of cents")
    return value


def _records(value: object, field: str, limit: int = 1000) -> list[dict]:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{field} must be a list with at most {limit} records")
    if any(not isinstance(record, dict) for record in value):
        raise ValueError(f"Every {field} record must be an object")
    return value


def import_pos_batch(
    source: str,
    orders: list[dict],
    payments: list[dict],
    refunds: list[dict],
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict[str, int]:
    source = _required_text(source, "source")
    location_id = _required_text(location_id, "location_id", 128)
    if not orders and not payments and not refunds:
        raise ValueError("The POS import must contain at least one record")
    if len(orders) + len(payments) + len(refunds) > 1000:
        raise ValueError("A POS import cannot exceed 1000 total records")

    normalized_orders = []
    for order in orders:
        status = _required_text(order.get("status"), "order status").lower()
        if status == "cancelled":
            status = "canceled"
        if status not in {"open", "completed", "canceled", "voided"}:
            raise ValueError("order status must be open, completed, canceled, or voided")
        subtotal = _nonnegative_cents(order.get("subtotal_cents"), "subtotal_cents")
        discount = _nonnegative_cents(order.get("discount_cents"), "discount_cents")
        if discount > subtotal:
            raise ValueError("discount_cents cannot exceed subtotal_cents")
        normalized_orders.append(
            (
                source,
                _required_text(order.get("external_id"), "order external_id", 256),
                status,
                _optional_timestamp(order.get("opened_at"), "opened_at"),
                _optional_timestamp(order.get("completed_at"), "completed_at"),
                (
                    _required_text(order.get("table_id"), "table_id", 128)
                    if order.get("table_id") is not None
                    else None
                ),
                (
                    _required_text(order.get("staff_id"), "staff_id", 128)
                    if order.get("staff_id") is not None
                    else None
                ),
                location_id,
                subtotal,
                discount,
                _nonnegative_cents(order.get("tax_cents"), "tax_cents"),
                _nonnegative_cents(order.get("total_cents"), "total_cents"),
            )
        )

    normalized_payments = []
    for payment in payments:
        status = _required_text(payment.get("status"), "payment status").lower()
        if status not in {"pending", "captured", "voided"}:
            raise ValueError("payment status must be pending, captured, or voided")
        paid_at = _optional_timestamp(payment.get("paid_at"), "paid_at")
        if status == "captured" and paid_at is None:
            raise ValueError("captured payments require paid_at")
        normalized_payments.append(
            (
                source,
                _required_text(payment.get("external_id"), "payment external_id", 256),
                _required_text(payment.get("order_id"), "payment order_id", 256),
                _required_text(payment.get("method"), "payment method", 64).lower(),
                status,
                _nonnegative_cents(payment.get("amount_cents"), "amount_cents"),
                paid_at,
            )
        )

    normalized_refunds = []
    for refund in refunds:
        status = _required_text(refund.get("status"), "refund status").lower()
        if status not in {"pending", "completed", "voided"}:
            raise ValueError("refund status must be pending, completed, or voided")
        refunded_at = _optional_timestamp(refund.get("refunded_at"), "refunded_at")
        if status == "completed" and refunded_at is None:
            raise ValueError("completed refunds require refunded_at")
        normalized_refunds.append(
            (
                source,
                _required_text(refund.get("external_id"), "refund external_id", 256),
                _required_text(refund.get("payment_id"), "refund payment_id", 256),
                status,
                _nonnegative_cents(refund.get("amount_cents"), "refund amount_cents"),
                refunded_at,
            )
        )

    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany(
            """
            INSERT INTO pos_orders (
                source, external_id, status, opened_at, completed_at, table_id, staff_id,
                location_id, subtotal_cents, discount_cents, tax_cents, total_cents
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(location_id, source, external_id) DO UPDATE SET
                status = excluded.status,
                opened_at = excluded.opened_at,
                completed_at = excluded.completed_at,
                table_id = excluded.table_id,
                staff_id = excluded.staff_id,
                location_id = excluded.location_id,
                subtotal_cents = excluded.subtotal_cents,
                discount_cents = excluded.discount_cents,
                tax_cents = excluded.tax_cents,
                total_cents = excluded.total_cents
            """,
            normalized_orders,
        )
        for payment in normalized_payments:
            order = connection.execute(
                """
                SELECT id FROM pos_orders
                WHERE location_id = ? AND source = ? AND external_id = ?
                """,
                (location_id, source, payment[2]),
            ).fetchone()
            if order is None:
                raise ValueError(f"Unknown order_id in payment: {payment[2]}")
            connection.execute(
                """
                INSERT INTO pos_payments (
                    source, external_id, order_id, location_id, method, status,
                    amount_cents, paid_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(location_id, source, external_id) DO UPDATE SET
                    order_id = excluded.order_id,
                    method = excluded.method,
                    status = excluded.status,
                    amount_cents = excluded.amount_cents,
                    paid_at = excluded.paid_at
                """,
                (
                    payment[0],
                    payment[1],
                    order[0],
                    location_id,
                    *payment[3:],
                ),
            )
        for refund in normalized_refunds:
            payment = connection.execute(
                """
                SELECT p.id
                FROM pos_payments p
                JOIN pos_orders o ON o.id = p.order_id
                WHERE o.location_id = ? AND p.source = ? AND p.external_id = ?
                """,
                (location_id, source, refund[2]),
            ).fetchone()
            if payment is None:
                raise ValueError(f"Unknown payment_id in refund: {refund[2]}")
            connection.execute(
                """
                INSERT INTO pos_refunds (
                    source, external_id, payment_id, location_id, status,
                    amount_cents, refunded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(location_id, source, external_id) DO UPDATE SET
                    payment_id = excluded.payment_id,
                    status = excluded.status,
                    amount_cents = excluded.amount_cents,
                    refunded_at = excluded.refunded_at
                """,
                (
                    refund[0],
                    refund[1],
                    payment[0],
                    location_id,
                    *refund[3:],
                ),
            )
        over_refunded = connection.execute(
            """
            SELECT p.external_id
            FROM pos_payments p
            JOIN pos_orders o ON o.id = p.order_id
            JOIN pos_refunds r ON r.payment_id = p.id AND r.status = 'completed'
            WHERE o.location_id = ? AND p.source = ?
            GROUP BY p.id
            HAVING SUM(r.amount_cents) > p.amount_cents
            LIMIT 1
            """,
            (location_id, source),
        ).fetchone()
        if over_refunded is not None:
            raise ValueError(
                f"Completed refunds exceed payment amount for {over_refunded[0]}"
            )
        connection.execute(
            "UPDATE locations SET status = 'active' WHERE location_id = ?",
            (location_id,),
        )
    return {
        "orders": len(normalized_orders),
        "payments": len(normalized_payments),
        "refunds": len(normalized_refunds),
    }

