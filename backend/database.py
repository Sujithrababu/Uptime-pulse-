"""SQLite database engine using aiosqlite for UptimePulse."""

import os
from datetime import datetime, timezone
import aiosqlite

DB_PATH = os.environ.get("UPTIME_DB_PATH", os.path.join(os.path.dirname(__file__), "uptime.db"))


def get_db():
    """Returns an aiosqlite connection context manager."""
    return aiosqlite.connect(DB_PATH)


MONITOR_EXTRA_COLUMNS = [
    ("monitor_type", "TEXT NOT NULL DEFAULT 'HTTP'"),
    ("http_method", "TEXT NOT NULL DEFAULT 'GET'"),
    ("headers_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("expected_status", "TEXT NOT NULL DEFAULT '200-399'"),
    ("keyword", "TEXT NOT NULL DEFAULT ''"),
    ("keyword_invert", "INTEGER NOT NULL DEFAULT 0"),
    ("verify_ssl", "INTEGER NOT NULL DEFAULT 0"),
    ("failure_threshold", "INTEGER NOT NULL DEFAULT 2"),
    ("consecutive_failures", "INTEGER NOT NULL DEFAULT 0"),
    ("ssl_alert_threshold_days", "INTEGER NOT NULL DEFAULT 14"),
    ("last_ssl_alert_days", "INTEGER"),
    ("maintenance_mode", "INTEGER NOT NULL DEFAULT 0"),
    ("maintenance_until", "TEXT"),
    ("alert_channels_json", "TEXT NOT NULL DEFAULT '[\"discord\",\"telegram\",\"slack\",\"webhook\",\"email\"]'"),
    ("last_alerted_at", "TEXT"),
    ("push_token", "TEXT"),
    ("heartbeat_grace_seconds", "INTEGER NOT NULL DEFAULT 60"),
    ("last_heartbeat_at", "TEXT"),
    ("json_path", "TEXT NOT NULL DEFAULT ''"),
    ("json_expected_value", "TEXT NOT NULL DEFAULT ''"),
    ("expected_headers_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("max_latency_ms", "INTEGER"),
    ("workflow_steps_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("consensus_regions", "INTEGER NOT NULL DEFAULT 1"),
    ("group_name", "TEXT NOT NULL DEFAULT ''"),
    ("tags_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("consecutive_anomalies", "INTEGER NOT NULL DEFAULT 0"),
    ("last_anomaly_alerted_at", "TEXT"),
    ("sla_target_pct", "REAL NOT NULL DEFAULT 99.9"),
]

ALERT_SETTINGS_EXTRA_COLUMNS = [
    ("slack_webhook_url", "TEXT NOT NULL DEFAULT ''"),
    ("generic_webhook_url", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_host", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_port", "INTEGER NOT NULL DEFAULT 587"),
    ("smtp_username", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_password", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_from_email", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_to_email", "TEXT NOT NULL DEFAULT ''"),
    ("smtp_use_tls", "INTEGER NOT NULL DEFAULT 1"),
    ("alert_cooldown_seconds", "INTEGER NOT NULL DEFAULT 0"),
    ("escalation_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("escalation_delay_minutes", "INTEGER NOT NULL DEFAULT 15"),
    ("escalation_channels_json", "TEXT NOT NULL DEFAULT '[\"email\",\"webhook\"]'"),
]

INCIDENT_EXTRA_COLUMNS = [
    ("ai_analysis", "TEXT"),
    ("failure_snapshot", "TEXT"),
    ("acked_by", "TEXT"),
    ("acked_at", "TEXT"),
    ("escalated_at", "TEXT"),
    ("correlation_group_id", "INTEGER"),
]

AI_SETTINGS_EXTRA_COLUMNS = [
    ("proactive_anomaly_alerts", "INTEGER NOT NULL DEFAULT 0"),
    ("anomaly_consecutive_threshold", "INTEGER NOT NULL DEFAULT 3"),
    ("weekly_digest_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("last_weekly_digest_at", "TEXT"),
]

PING_LOG_EXTRA_COLUMNS = [
    ("response_headers_json", "TEXT"),
    ("response_snippet", "TEXT"),
    ("step_results_json", "TEXT"),
]


async def _ensure_columns(db: aiosqlite.Connection, table: str, columns: list[tuple[str, str]]) -> None:
    """Safely adds any missing columns to an existing SQLite table."""
    cursor = await db.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in await cursor.fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            await db.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


async def init_db():
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA foreign_keys=ON;")
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS monitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            interval_seconds INTEGER NOT NULL DEFAULT 60,
            status TEXT NOT NULL DEFAULT 'PENDING',
            last_checked_at TEXT,
            last_status_code INTEGER,
            last_latency_ms INTEGER,
            ssl_issuer TEXT,
            ssl_expires_at TEXT,
            ssl_days_remaining INTEGER,
            created_at TEXT NOT NULL,
            monitor_type TEXT NOT NULL DEFAULT 'HTTP',
            http_method TEXT NOT NULL DEFAULT 'GET',
            headers_json TEXT NOT NULL DEFAULT '{}',
            expected_status TEXT NOT NULL DEFAULT '200-399',
            keyword TEXT NOT NULL DEFAULT '',
            keyword_invert INTEGER NOT NULL DEFAULT 0,
            verify_ssl INTEGER NOT NULL DEFAULT 0,
            failure_threshold INTEGER NOT NULL DEFAULT 2,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            ssl_alert_threshold_days INTEGER NOT NULL DEFAULT 14,
            last_ssl_alert_days INTEGER,
            maintenance_mode INTEGER NOT NULL DEFAULT 0,
            maintenance_until TEXT,
            alert_channels_json TEXT NOT NULL DEFAULT '["discord","telegram","slack","webhook","email"]',
            last_alerted_at TEXT,
            push_token TEXT,
            heartbeat_grace_seconds INTEGER NOT NULL DEFAULT 60,
            last_heartbeat_at TEXT,
            json_path TEXT NOT NULL DEFAULT '',
            json_expected_value TEXT NOT NULL DEFAULT '',
            expected_headers_json TEXT NOT NULL DEFAULT '{}',
            max_latency_ms INTEGER,
            workflow_steps_json TEXT NOT NULL DEFAULT '[]',
            consensus_regions INTEGER NOT NULL DEFAULT 1,
            group_name TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            consecutive_anomalies INTEGER NOT NULL DEFAULT 0,
            last_anomaly_alerted_at TEXT,
            sla_target_pct REAL NOT NULL DEFAULT 99.9
        );

        CREATE TABLE IF NOT EXISTS ping_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            monitor_id INTEGER NOT NULL,
            status_code INTEGER NOT NULL,
            latency_ms INTEGER NOT NULL,
            is_up INTEGER NOT NULL,
            error_message TEXT,
            created_at TEXT NOT NULL,
            response_headers_json TEXT,
            response_snippet TEXT,
            step_results_json TEXT,
            FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_ping_logs_monitor ON ping_logs(monitor_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            monitor_id INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            resolved_at TEXT,
            duration_seconds INTEGER,
            cause TEXT,
            ai_analysis TEXT,
            failure_snapshot TEXT,
            acked_by TEXT,
            acked_at TEXT,
            escalated_at TEXT,
            correlation_group_id INTEGER,
            FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_incidents_monitor ON incidents(monitor_id, started_at DESC);

        CREATE TABLE IF NOT EXISTS incident_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            root_cause_summary TEXT NOT NULL DEFAULT '',
            window_seconds INTEGER NOT NULL DEFAULT 60,
            started_at TEXT NOT NULL,
            resolved_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS incident_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            message TEXT NOT NULL,
            author TEXT NOT NULL DEFAULT 'admin',
            created_at TEXT NOT NULL,
            FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_incident_updates_inc ON incident_updates(incident_id, id DESC);

        CREATE TABLE IF NOT EXISTS status_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            title TEXT NOT NULL DEFAULT 'UptimePulse Status',
            description TEXT NOT NULL DEFAULT 'Real-Time Public Service Health',
            accent_color TEXT NOT NULL DEFAULT '#10b981',
            logo_url TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS status_subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel TEXT NOT NULL,
            target TEXT NOT NULL,
            unsubscribe_token TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            UNIQUE(channel, target)
        );

        CREATE TABLE IF NOT EXISTS daily_rollups (
            monitor_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            total_pings INTEGER NOT NULL DEFAULT 0,
            up_pings INTEGER NOT NULL DEFAULT 0,
            avg_latency_ms REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (monitor_id, day),
            FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_daily_rollups_day ON daily_rollups(monitor_id, day DESC);

        CREATE TABLE IF NOT EXISTS ai_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            provider TEXT NOT NULL DEFAULT 'OFFLINE',
            model TEXT NOT NULL DEFAULT '',
            api_key TEXT NOT NULL DEFAULT '',
            base_url TEXT NOT NULL DEFAULT '',
            anomaly_z_threshold REAL NOT NULL DEFAULT 2.5,
            proactive_anomaly_alerts INTEGER NOT NULL DEFAULT 0,
            anomaly_consecutive_threshold INTEGER NOT NULL DEFAULT 3,
            weekly_digest_enabled INTEGER NOT NULL DEFAULT 0,
            last_weekly_digest_at TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auth_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL DEFAULT 'admin',
            password_hash TEXT NOT NULL DEFAULT '',
            password_salt TEXT NOT NULL DEFAULT '',
            token_secret TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS probe_agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            region TEXT NOT NULL,
            probe_token TEXT NOT NULL UNIQUE,
            last_seen_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS probe_reports (
            monitor_id INTEGER NOT NULL,
            region TEXT NOT NULL,
            is_up INTEGER NOT NULL,
            status_code INTEGER NOT NULL,
            latency_ms INTEGER NOT NULL,
            error_message TEXT,
            reported_at TEXT NOT NULL,
            PRIMARY KEY (monitor_id, region),
            FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS alert_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            discord_webhook_url TEXT NOT NULL DEFAULT '',
            telegram_bot_token TEXT NOT NULL DEFAULT '',
            telegram_chat_id TEXT NOT NULL DEFAULT '',
            notify_on_recovery INTEGER NOT NULL DEFAULT 1,
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL,
            slack_webhook_url TEXT NOT NULL DEFAULT '',
            generic_webhook_url TEXT NOT NULL DEFAULT '',
            smtp_host TEXT NOT NULL DEFAULT '',
            smtp_port INTEGER NOT NULL DEFAULT 587,
            smtp_username TEXT NOT NULL DEFAULT '',
            smtp_password TEXT NOT NULL DEFAULT '',
            smtp_from_email TEXT NOT NULL DEFAULT '',
            smtp_to_email TEXT NOT NULL DEFAULT '',
            smtp_use_tls INTEGER NOT NULL DEFAULT 1,
            alert_cooldown_seconds INTEGER NOT NULL DEFAULT 0,
            escalation_enabled INTEGER NOT NULL DEFAULT 0,
            escalation_delay_minutes INTEGER NOT NULL DEFAULT 15,
            escalation_channels_json TEXT NOT NULL DEFAULT '["email","webhook"]'
        );
        """)
        await db.execute(
            """
            INSERT OR IGNORE INTO alert_settings (
                id, discord_webhook_url, telegram_bot_token, telegram_chat_id,
                notify_on_recovery, enabled, updated_at
            ) VALUES (1, '', '', '', 1, 1, ?)
            """,
            (now_iso(),),
        )
        await db.execute(
            """
            INSERT OR IGNORE INTO status_settings (
                id, title, description, accent_color, logo_url, updated_at
            ) VALUES (1, 'UptimePulse Status', 'Real-Time Public Service Health', '#10b981', '', ?)
            """,
            (now_iso(),),
        )
        await db.execute(
            """
            INSERT OR IGNORE INTO ai_settings (
                id, provider, model, api_key, base_url, anomaly_z_threshold, updated_at
            ) VALUES (1, 'OFFLINE', '', '', '', 2.5, ?)
            """,
            (now_iso(),),
        )
        await db.execute(
            """
            INSERT OR IGNORE INTO auth_config (
                id, username, password_hash, password_salt, token_secret, updated_at
            ) VALUES (1, 'admin', '', '', '', ?)
            """,
            (now_iso(),),
        )
        await _ensure_columns(db, "monitors", MONITOR_EXTRA_COLUMNS)
        await _ensure_columns(db, "alert_settings", ALERT_SETTINGS_EXTRA_COLUMNS)
        await _ensure_columns(db, "incidents", INCIDENT_EXTRA_COLUMNS)
        await _ensure_columns(db, "ping_logs", PING_LOG_EXTRA_COLUMNS)
        await _ensure_columns(db, "ai_settings", AI_SETTINGS_EXTRA_COLUMNS)
        await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_monitors_push_token ON monitors(push_token) WHERE push_token IS NOT NULL")

        # Backfill daily_rollups from existing ping_logs once if rollups table is empty
        rollup_count = (await (await db.execute("SELECT COUNT(*) FROM daily_rollups")).fetchone())[0]
        if rollup_count == 0:
            await db.execute(
                """
                INSERT INTO daily_rollups (monitor_id, day, total_pings, up_pings, avg_latency_ms)
                SELECT
                    monitor_id,
                    substr(created_at, 1, 10) AS day,
                    COUNT(*) AS total_pings,
                    SUM(is_up) AS up_pings,
                    AVG(CASE WHEN is_up = 1 THEN latency_ms ELSE NULL END) AS avg_latency_ms
                FROM ping_logs
                GROUP BY monitor_id, substr(created_at, 1, 10)
                """
            )
            await db.execute("UPDATE daily_rollups SET avg_latency_ms = 0 WHERE avg_latency_ms IS NULL")

        await db.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
