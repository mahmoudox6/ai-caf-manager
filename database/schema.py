from pathlib import Path

from database.core import _connection, _timestamp
from database.pos import _migrate_pos_identity


def _migrate_sale_event_camera_ids(connection) -> None:
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'sale_events'"
    ).fetchone()
    if row is None or "camera-1" not in (row[0] or ""):
        return

    connection.execute("DROP INDEX IF EXISTS idx_sale_events_date_location")
    connection.execute("DROP INDEX IF EXISTS idx_sale_events_product")
    connection.execute("ALTER TABLE sale_events RENAME TO sale_events_legacy")
    connection.execute(
        """
        CREATE TABLE sale_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL REFERENCES sale_products(product_id),
            camera_id TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            sold_at TEXT NOT NULL,
            location_id TEXT NOT NULL REFERENCES locations(location_id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO sale_events (
            id, product_id, camera_id, quantity, sold_at, location_id
        )
        SELECT id, product_id, camera_id, quantity, sold_at, location_id
        FROM sale_events_legacy
        """
    )
    connection.execute("DROP TABLE sale_events_legacy")


def _migrate_ai_sales_health_device_index(connection) -> None:
    columns = {
        row[1]: row[3]
        for row in connection.execute("PRAGMA table_info(ai_sales_camera_health)")
    }
    if not columns or not columns.get("device_index"):
        return
    connection.execute(
        "ALTER TABLE ai_sales_camera_health RENAME TO ai_sales_camera_health_legacy"
    )
    connection.execute(
        """
        CREATE TABLE ai_sales_camera_health (
            location_id TEXT NOT NULL REFERENCES locations(location_id),
            camera_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('healthy', 'reconnecting', 'offline')
            ),
            device_index INTEGER,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (location_id, camera_id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO ai_sales_camera_health (
            location_id, camera_id, status, device_index, updated_at
        )
        SELECT location_id, camera_id, status, device_index, updated_at
        FROM ai_sales_camera_health_legacy
        """
    )
    connection.execute("DROP TABLE ai_sales_camera_health_legacy")


def init_db(db_path: str | Path | None = None) -> None:
    with _connection(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS crossing_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                track_id INTEGER,
                direction TEXT NOT NULL CHECK (direction IN ('ENTER', 'EXIT')),
                event_time TEXT NOT NULL,
                occupancy INTEGER NOT NULL CHECK (occupancy >= 0),
                location_id TEXT NOT NULL DEFAULT 'main'
            )
            """
        )
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(crossing_events)")
        }
        if "camera_id" not in columns:
            connection.execute(
                "ALTER TABLE crossing_events ADD COLUMN camera_id TEXT NOT NULL "
                "DEFAULT 'camera-0'"
            )
        if "location_id" not in columns:
            connection.execute(
                "ALTER TABLE crossing_events ADD COLUMN location_id TEXT NOT NULL "
                "DEFAULT 'main'"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_crossing_events_time "
            "ON crossing_events(event_time)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_crossing_events_location_time "
            "ON crossing_events(location_id, event_time)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafe_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        state = connection.execute(
            "SELECT value FROM cafe_state WHERE key = 'occupancy'"
        ).fetchone()
        if state is None:
            latest = connection.execute(
                "SELECT occupancy, event_time FROM crossing_events "
                "ORDER BY event_time DESC, id DESC LIMIT 1"
            ).fetchone()
            occupancy = int(latest[0]) if latest else 0
            updated_at = latest[1] if latest else _timestamp()
            connection.execute(
                "INSERT INTO cafe_state (key, value, updated_at) "
                "VALUES ('occupancy', ?, ?)",
                (str(occupancy), updated_at),
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS occupancy_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                previous_occupancy INTEGER NOT NULL,
                new_occupancy INTEGER NOT NULL CHECK (new_occupancy >= 0),
                note TEXT NOT NULL,
                adjusted_at TEXT NOT NULL,
                location_id TEXT NOT NULL DEFAULT 'main'
            )
            """
        )
        adjustment_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(occupancy_adjustments)"
            )
        }
        if "location_id" not in adjustment_columns:
            connection.execute(
                "ALTER TABLE occupancy_adjustments ADD COLUMN location_id TEXT NOT NULL "
                "DEFAULT 'main'"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pos_orders (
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
        pos_order_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(pos_orders)")
        }
        if "staff_id" not in pos_order_columns:
            connection.execute("ALTER TABLE pos_orders ADD COLUMN staff_id TEXT")
        if "location_id" not in pos_order_columns:
            connection.execute(
                "ALTER TABLE pos_orders ADD COLUMN location_id TEXT NOT NULL DEFAULT 'main'"
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_pos_orders_completed_at
            ON pos_orders(completed_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pos_payments (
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
            CREATE INDEX IF NOT EXISTS idx_pos_payments_paid_at
            ON pos_payments(paid_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pos_refunds (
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
        _migrate_pos_identity(connection)
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_pos_refunds_refunded_at
            ON pos_refunds(refunded_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sale_products (
                product_id TEXT PRIMARY KEY,
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
                created_at TEXT NOT NULL,
                UNIQUE (location_id, name)
            )
            """
        )
        sale_product_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(sale_products)")
        }
        if "active" not in sale_product_columns:
            connection.execute(
                "ALTER TABLE sale_products ADD COLUMN active INTEGER NOT NULL DEFAULT 1"
            )
        if "reference_images" not in sale_product_columns:
            connection.execute(
                "ALTER TABLE sale_products ADD COLUMN reference_images TEXT NOT "
                "NULL DEFAULT '[]'"
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_sale_products_location
            ON sale_products(location_id, name)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sale_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id TEXT NOT NULL REFERENCES sale_products(product_id),
                camera_id TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                sold_at TEXT NOT NULL,
                location_id TEXT NOT NULL REFERENCES locations(location_id)
            )
            """
        )
        _migrate_sale_event_camera_ids(connection)
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_sale_events_date_location
            ON sale_events(location_id, sold_at)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_sale_events_product
            ON sale_events(product_id, sold_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_camera_config (
                location_id TEXT PRIMARY KEY REFERENCES locations(location_id),
                camera_1_id TEXT NOT NULL,
                camera_2_id TEXT NOT NULL,
                roi_1 TEXT NOT NULL,
                roi_2 TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                business_date TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'offline')),
                camera_1_id TEXT NOT NULL,
                camera_2_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                ended_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_sales_sessions_location_date
            ON ai_sales_sessions(location_id, business_date, updated_at DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_camera_heartbeats (
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                camera_id TEXT NOT NULL,
                seen_at TEXT NOT NULL,
                PRIMARY KEY (location_id, camera_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_camera_health (
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                camera_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('healthy', 'reconnecting', 'offline')
                ),
                device_index INTEGER,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (location_id, camera_id)
            )
            """
        )
        _migrate_ai_sales_health_device_index(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                session_id INTEGER REFERENCES ai_sales_sessions(id),
                camera_id TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK (
                    event_type IN ('counter_exit', 'counter_return')
                ),
                observed_at TEXT NOT NULL,
                product_id TEXT REFERENCES sale_products(product_id),
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
                total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
                confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
                needs_review INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
                review_status TEXT NOT NULL CHECK (
                    review_status IN ('pending', 'confirmed', 'rejected')
                ),
                raw_observation TEXT NOT NULL,
                ai_response TEXT NOT NULL,
                dedupe_key TEXT NOT NULL,
                transaction_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_sales_events_location_date
            ON ai_sales_events(location_id, observed_at)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_sales_events_product_date
            ON ai_sales_events(product_id, observed_at)
            """
        )
        ai_sales_event_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(ai_sales_events)"
            )
        }
        if "transaction_id" not in ai_sales_event_columns:
            connection.execute(
                "ALTER TABLE ai_sales_events ADD COLUMN transaction_id TEXT"
            )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_sales_events_transaction
            ON ai_sales_events(location_id, transaction_id)
            WHERE transaction_id IS NOT NULL
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_sales_daily_aggregates (
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                business_date TEXT NOT NULL,
                detected_quantity INTEGER NOT NULL DEFAULT 0,
                return_quantity INTEGER NOT NULL DEFAULT 0,
                estimated_revenue_cents INTEGER NOT NULL DEFAULT 0,
                review_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (location_id, business_date)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cash_drawer_reconciliations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_date TEXT NOT NULL,
                opening_cash_cents INTEGER NOT NULL CHECK (opening_cash_cents >= 0),
                counted_cash_cents INTEGER NOT NULL CHECK (counted_cash_cents >= 0),
                note TEXT NOT NULL,
                reconciled_at TEXT NOT NULL,
                location_id TEXT NOT NULL DEFAULT 'main'
            )
            """
        )
        reconciliation_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(cash_drawer_reconciliations)"
            )
        }
        if "location_id" not in reconciliation_columns:
            connection.execute(
                "ALTER TABLE cash_drawer_reconciliations ADD COLUMN location_id TEXT NOT NULL "
                "DEFAULT 'main'"
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_cash_reconciliations_date
            ON cash_drawer_reconciliations(business_date, reconciled_at DESC)
            """
        )
        zone_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(zone_occupancy)")
        }
        if zone_columns and "location_id" not in zone_columns:
            connection.execute("ALTER TABLE zone_occupancy RENAME TO zone_occupancy_legacy")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS zone_occupancy (
                location_id TEXT NOT NULL DEFAULT 'main',
                camera_id TEXT NOT NULL,
                zone_id TEXT NOT NULL,
                zone_name TEXT NOT NULL,
                occupancy INTEGER NOT NULL CHECK (occupancy >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (location_id, camera_id, zone_id)
            )
            """
        )
        if zone_columns and "location_id" not in zone_columns:
            connection.execute(
                """
                INSERT INTO zone_occupancy
                    (location_id, camera_id, zone_id, zone_name, occupancy, updated_at)
                SELECT 'main', camera_id, zone_id, zone_name, occupancy, updated_at
                FROM zone_occupancy_legacy
                """
            )
            connection.execute("DROP TABLE zone_occupancy_legacy")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafes (
                cafe_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS locations (
                location_id TEXT PRIMARY KEY,
                cafe_id TEXT NOT NULL REFERENCES cafes(cafe_id),
                name TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('active', 'not_connected', 'paused')
                ),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafe_subscriptions (
                cafe_id TEXT PRIMARY KEY REFERENCES cafes(cafe_id),
                plan TEXT NOT NULL CHECK (
                    plan IN ('starter', 'growth', 'enterprise')
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('demo', 'active', 'past_due', 'canceled', 'unconfigured')
                ),
                billing_provider TEXT,
                external_subscription_id TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS camera_calibrations (
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                camera_id TEXT NOT NULL,
                device_index INTEGER,
                settings_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (location_id, camera_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS camera_sources (
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                camera_id TEXT NOT NULL,
                camera_name TEXT NOT NULL,
                source_type TEXT NOT NULL CHECK (
                    source_type IN ('usb', 'dvr_nvr')
                ),
                device_index INTEGER,
                recorder_name TEXT,
                channel_number INTEGER,
                source_reference TEXT,
                purpose TEXT NOT NULL CHECK (
                    purpose IN ('entrance', 'seating', 'ai_sales')
                ),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                processing_settings TEXT NOT NULL DEFAULT '{}',
                connection_status TEXT NOT NULL DEFAULT 'offline' CHECK (
                    connection_status IN (
                        'healthy', 'reconnecting', 'offline', 'disabled',
                        'restart_required'
                    )
                ),
                last_frame_at TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (location_id, camera_id),
                CHECK (
                    (source_type = 'usb' AND device_index IS NOT NULL
                        AND device_index >= 0 AND recorder_name IS NULL
                        AND channel_number IS NULL AND source_reference IS NULL)
                    OR
                    (source_type = 'dvr_nvr' AND device_index IS NULL
                        AND recorder_name IS NOT NULL AND channel_number IS NOT NULL
                        AND channel_number > 0 AND source_reference IS NOT NULL)
                )
            )
            """
        )
        now = _timestamp()
        connection.execute(
            "INSERT OR IGNORE INTO cafes (cafe_id, name, created_at) VALUES (?, ?, ?)",
            ("default-cafe", "My Cafe", now),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO locations
                (location_id, cafe_id, name, status, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("main", "default-cafe", "Main location", "active", now),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO cafe_subscriptions
                (cafe_id, plan, status, billing_provider, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("default-cafe", "starter", "demo", None, now),
        )
        legacy_occupancy = connection.execute(
            "SELECT value FROM cafe_state WHERE key = 'occupancy'"
        ).fetchone()
        connection.execute(
            """
            INSERT OR IGNORE INTO cafe_state (key, value, updated_at)
            VALUES (?, ?, ?)
            """,
            (
                "occupancy:main",
                legacy_occupancy[0] if legacy_occupancy else "0",
                now,
            ),
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_settings (
                location_id TEXT PRIMARY KEY REFERENCES locations(location_id),
                sales_difference_percent REAL NOT NULL DEFAULT 20
                    CHECK (sales_difference_percent > 0 AND sales_difference_percent <= 1000),
                sales_difference_cents INTEGER NOT NULL DEFAULT 5000
                    CHECK (sales_difference_cents >= 0),
                cash_discrepancy_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (cash_discrepancy_cents >= 0),
                camera_heartbeat_timeout_seconds INTEGER NOT NULL DEFAULT 90
                    CHECK (camera_heartbeat_timeout_seconds >= 10
                        AND camera_heartbeat_timeout_seconds <= 86400),
                occupancy_capacity INTEGER
                    CHECK (occupancy_capacity IS NULL OR occupancy_capacity > 0),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                alert_key TEXT NOT NULL,
                type TEXT NOT NULL CHECK (
                    type IN (
                        'sales_mismatch', 'cash_discrepancy', 'camera_offline',
                        'over_capacity', 'unknown_product'
                    )
                ),
                severity TEXT NOT NULL CHECK (
                    severity IN ('info', 'warning', 'critical')
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('active', 'acknowledged', 'resolved')
                ),
                title TEXT NOT NULL,
                explanation TEXT NOT NULL,
                suggested_action TEXT NOT NULL,
                source_page TEXT NOT NULL,
                source_id TEXT,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                acknowledged_at TEXT,
                resolved_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_open_dedupe
            ON alerts(location_id, alert_key)
            WHERE status IN ('active', 'acknowledged')
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_alerts_location_status_created
            ON alerts(location_id, status, created_at DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS local_owner_profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                owner_name TEXT NOT NULL DEFAULT '',
                preferred_language TEXT NOT NULL DEFAULT 'ar'
                    CHECK (preferred_language IN ('ar', 'fr')),
                country TEXT NOT NULL DEFAULT '',
                selected_cafe_id TEXT REFERENCES cafes(cafe_id),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafe_preferences (
                cafe_id TEXT PRIMARY KEY REFERENCES cafes(cafe_id),
                city TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                currency TEXT NOT NULL DEFAULT 'MAD',
                time_zone TEXT NOT NULL DEFAULT 'Africa/Casablanca',
                business_hours_json TEXT NOT NULL DEFAULT '{}',
                table_count INTEGER NOT NULL DEFAULT 0
                    CHECK (table_count >= 0),
                capacity INTEGER
                    CHECK (capacity IS NULL OR capacity > 0),
                location_count INTEGER NOT NULL DEFAULT 1
                    CHECK (location_count > 0),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafe_onboarding (
                cafe_id TEXT PRIMARY KEY REFERENCES cafes(cafe_id),
                current_step INTEGER NOT NULL DEFAULT 1
                    CHECK (current_step BETWEEN 1 AND 7),
                completed_at TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cafe_integration_setup (
                cafe_id TEXT NOT NULL REFERENCES cafes(cafe_id),
                integration_key TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN (
                        'not_configured', 'configured', 'deferred', 'unavailable'
                    )
                ),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (cafe_id, integration_key)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_cafe_budgets (
                cafe_id TEXT PRIMARY KEY REFERENCES cafes(cafe_id),
                plan_name TEXT NOT NULL,
                retainer_micros INTEGER NOT NULL DEFAULT 0
                    CHECK (retainer_micros >= 0),
                monthly_allowance_micros INTEGER NOT NULL
                    CHECK (monthly_allowance_micros >= 0),
                billing_currency TEXT NOT NULL,
                period_start_day INTEGER NOT NULL DEFAULT 1
                    CHECK (period_start_day BETWEEN 1 AND 28),
                safety_reserve_bps INTEGER NOT NULL DEFAULT 1000
                    CHECK (safety_reserve_bps BETWEEN 0 AND 5000),
                daily_chat_limit INTEGER NOT NULL DEFAULT 100
                    CHECK (daily_chat_limit > 0),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_platform_budget (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                monthly_cap_micros INTEGER NOT NULL
                    CHECK (monthly_cap_micros >= 0),
                billing_currency TEXT NOT NULL,
                period_start_day INTEGER NOT NULL DEFAULT 1
                    CHECK (period_start_day BETWEEN 1 AND 28),
                safety_reserve_bps INTEGER NOT NULL DEFAULT 1000
                    CHECK (safety_reserve_bps BETWEEN 0 AND 5000),
                fx_reserve_bps INTEGER NOT NULL DEFAULT 1000
                    CHECK (fx_reserve_bps BETWEEN 0 AND 5000),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_model_pricing (
                provider TEXT NOT NULL,
                model_id TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_to TEXT,
                billing_currency TEXT NOT NULL,
                input_micros_per_million INTEGER NOT NULL
                    CHECK (input_micros_per_million >= 0),
                output_micros_per_million INTEGER NOT NULL
                    CHECK (output_micros_per_million >= 0),
                image_micros_per_request INTEGER,
                max_image_tokens INTEGER NOT NULL DEFAULT 0
                    CHECK (max_image_tokens >= 0),
                max_output_tokens INTEGER NOT NULL DEFAULT 512
                    CHECK (max_output_tokens > 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (provider, model_id, effective_from),
                CHECK (effective_to IS NULL OR effective_to >= effective_from),
                CHECK (
                    image_micros_per_request IS NULL
                    OR image_micros_per_request >= 0
                )
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_model_pricing_active
            ON ai_model_pricing(provider, model_id, effective_from, effective_to)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_fx_rates (
                from_currency TEXT NOT NULL,
                to_currency TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                rate_micros INTEGER NOT NULL CHECK (rate_micros > 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (from_currency, to_currency, effective_from)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_usage_ledger (
                request_id TEXT PRIMARY KEY,
                idempotency_key TEXT,
                cafe_id TEXT NOT NULL REFERENCES cafes(cafe_id),
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                feature TEXT NOT NULL,
                provider TEXT NOT NULL,
                model_id TEXT NOT NULL,
                request_status TEXT NOT NULL CHECK (
                    request_status IN (
                        'reserved', 'completed', 'failed',
                        'reconciliation_required', 'reconciled'
                    )
                ),
                billing_day TEXT NOT NULL,
                cafe_period_start TEXT NOT NULL,
                platform_period_start TEXT NOT NULL,
                input_tokens INTEGER,
                output_tokens INTEGER,
                estimated_input_tokens INTEGER NOT NULL,
                output_token_limit INTEGER NOT NULL,
                image_count INTEGER NOT NULL DEFAULT 0,
                estimated_cost_micros INTEGER NOT NULL
                    CHECK (estimated_cost_micros >= 0),
                estimated_cafe_cost_micros INTEGER NOT NULL DEFAULT 0,
                estimated_platform_cost_micros INTEGER NOT NULL DEFAULT 0,
                usage_cost_micros INTEGER,
                usage_cafe_cost_micros INTEGER,
                usage_platform_cost_micros INTEGER,
                provider_billed_cost_micros INTEGER,
                provider_billed_currency TEXT,
                provider_billed_cafe_cost_micros INTEGER,
                provider_billed_platform_cost_micros INTEGER,
                billing_currency TEXT NOT NULL,
                cafe_cost_micros INTEGER,
                platform_cost_micros INTEGER,
                reserved_cafe_micros INTEGER NOT NULL DEFAULT 0
                    CHECK (reserved_cafe_micros >= 0),
                reserved_platform_micros INTEGER NOT NULL DEFAULT 0
                    CHECK (reserved_platform_micros >= 0),
                provider_request_id TEXT,
                error_code TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (cafe_id, idempotency_key)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_usage_cafe_period
            ON ai_usage_ledger(cafe_id, cafe_period_start, request_status)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_usage_platform_period
            ON ai_usage_ledger(platform_period_start, request_status)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ai_usage_location_created
            ON ai_usage_ledger(location_id, created_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_budget_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                cafe_id TEXT REFERENCES cafes(cafe_id),
                before_json TEXT,
                after_json TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_usage_cache (
                cache_key TEXT PRIMARY KEY,
                cafe_id TEXT NOT NULL REFERENCES cafes(cafe_id),
                location_id TEXT NOT NULL REFERENCES locations(location_id),
                feature TEXT NOT NULL,
                model_id TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                response_json TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_chat_daily_requests (
                cafe_id TEXT NOT NULL REFERENCES cafes(cafe_id),
                billing_day TEXT NOT NULL,
                request_count INTEGER NOT NULL CHECK (request_count >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (cafe_id, billing_day)
            )
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                purpose, enabled, processing_settings, connection_status,
                updated_at
            )
            SELECT location_id, camera_id, camera_id, 'usb',
                COALESCE(
                    device_index,
                    CASE camera_id
                        WHEN 'camera-1' THEN 0
                        WHEN 'camera-2' THEN 1
                        WHEN 'camera-0' THEN 0
                        ELSE 0
                    END
                ),
                CASE
                    WHEN camera_id IN ('camera-1', 'camera-2')
                        THEN 'ai_sales'
                    ELSE 'entrance'
                END,
                1, '{}', 'offline', updated_at
            FROM camera_calibrations
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                purpose, enabled, processing_settings, connection_status,
                updated_at
            )
            SELECT location_id, camera_1_id, camera_1_id, 'usb', 0,
                'ai_sales', 1, '{}', 'offline', updated_at
            FROM ai_sales_camera_config
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                purpose, enabled, processing_settings, connection_status,
                updated_at
            )
            SELECT location_id, camera_id, camera_id, 'usb',
                CASE camera_id WHEN 'camera-1' THEN 0 ELSE 1 END,
                'ai_sales', 1, '{}', 'offline', MAX(sold_at)
            FROM sale_events
            WHERE camera_id IN ('camera-1', 'camera-2')
            GROUP BY location_id, camera_id
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                purpose, enabled, processing_settings, connection_status,
                updated_at
            )
            SELECT location_id, camera_id, camera_id, 'usb', 0,
                'entrance', 1, '{}', 'offline', event_time
            FROM crossing_events
            GROUP BY location_id, camera_id
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_camera_sources_location_enabled "
            "ON camera_sources(location_id, enabled)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_pos_orders_location_status_time "
            "ON pos_orders(location_id, status, completed_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_pos_payments_order_status "
            "ON pos_payments(order_id, status)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_pos_refunds_payment_status "
            "ON pos_refunds(payment_id, status)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_ai_usage_cache_expires_at "
            "ON ai_usage_cache(expires_at)"
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                purpose, enabled, processing_settings, connection_status,
                updated_at
            )
            SELECT location_id, camera_2_id, camera_2_id, 'usb', 1,
                'ai_sales', 1, '{}', 'offline', updated_at
            FROM ai_sales_camera_config
            """
        )

