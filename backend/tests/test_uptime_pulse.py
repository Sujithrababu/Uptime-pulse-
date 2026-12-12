"""Backend tests for UptimePulse REST API, multi-protocol checks, retries, and alerts."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import yaml

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import checker  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import probe_agent  # noqa: E402
import worker  # noqa: E402


class UptimePulseBackendTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = database.DB_PATH
        database.DB_PATH = os.path.join(self._tmpdir.name, "test_uptime.db")
        self._worker_patch = patch("main.worker_loop", new=AsyncMock(return_value=None))
        self._worker_patch.start()
        self.client_cm = TestClient(main.app)
        self.client = self.client_cm.__enter__()

    def tearDown(self):
        self.client_cm.__exit__(None, None, None)
        self._worker_patch.stop()
        database.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_health_and_monitor_crud_with_edit(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            create_res = self.client.post(
                "/api/monitors",
                json={
                    "name": "Example",
                    "url": "example.com",
                    "interval_seconds": 30,
                    "failure_threshold": 3,
                    "expected_status": "200,201",
                },
            )
            self.assertEqual(create_res.status_code, 201)
            created = create_res.json()
            self.assertEqual(created["url"], "https://example.com")
            self.assertEqual(created["interval_seconds"], 30)
            self.assertEqual(created["failure_threshold"], 3)
            self.assertEqual(created["expected_status"], "200,201")
            monitor_id = created["id"]

            # Invalid headers_json should return 400
            bad_headers = self.client.put(
                f"/api/monitors/{monitor_id}",
                json={"headers_json": "{not-json"},
            )
            self.assertEqual(bad_headers.status_code, 400)

            # Update name and interval without changing URL
            upd_res = self.client.put(
                f"/api/monitors/{monitor_id}",
                json={"name": "Example Updated", "interval_seconds": 120},
            )
            self.assertEqual(upd_res.status_code, 200)
            updated = upd_res.json()
            self.assertEqual(updated["name"], "Example Updated")
            self.assertEqual(updated["interval_seconds"], 120)
            self.assertEqual(updated["url"], "https://example.com")

            # Update URL resets status to PENDING and normalizes scheme
            upd_url_res = self.client.patch(
                f"/api/monitors/{monitor_id}",
                json={"url": "api.example.com"},
            )
            self.assertEqual(upd_url_res.status_code, 200)
            self.assertEqual(upd_url_res.json()["url"], "https://api.example.com")
            self.assertEqual(upd_url_res.json()["status"], "PENDING")

        del_res = self.client.delete(f"/api/monitors/{monitor_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(self.client.get(f"/api/monitors/{monitor_id}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/monitors/{monitor_id}").status_code, 404)

    def test_alert_settings_and_test_endpoint(self):
        get_res = self.client.get("/api/settings/alerts")
        self.assertEqual(get_res.status_code, 200)
        self.assertTrue(get_res.json()["enabled"])
        self.assertTrue(get_res.json()["notify_on_recovery"])

        empty_test = self.client.post("/api/settings/alerts/test")
        self.assertEqual(empty_test.status_code, 400)

        put_res = self.client.put(
            "/api/settings/alerts",
            json={
                "discord_webhook_url": "https://discord.com/api/webhooks/123/abc",
                "telegram_bot_token": "123:token",
                "telegram_chat_id": "-100999",
                "notify_on_recovery": False,
                "enabled": True,
            },
        )
        self.assertEqual(put_res.status_code, 200)
        saved = put_res.json()
        self.assertEqual(saved["discord_webhook_url"], "••••/abc")
        self.assertEqual(saved["telegram_bot_token"], "••••oken")
        self.assertFalse(saved["notify_on_recovery"])

        with (
            patch("notifier.send_discord_alert", new=AsyncMock(return_value={"ok": True})) as mock_discord,
            patch("notifier.send_telegram_alert", new=AsyncMock(return_value={"ok": True})) as mock_tg,
        ):
            test_res = self.client.post("/api/settings/alerts/test")
            self.assertEqual(test_res.status_code, 200)
            body = test_res.json()
            self.assertFalse(body["skipped"])
            self.assertTrue(body["channels"]["discord"]["ok"])
            self.assertTrue(body["channels"]["telegram"]["ok"])
            mock_discord.assert_awaited_once()
            mock_tg.assert_awaited_once()

    def test_retry_threshold_prevents_false_alarms_and_resolves_incidents(self):
        self.client.put(
            "/api/settings/alerts",
            json={
                "discord_webhook_url": "https://discord.com/api/webhooks/123/abc",
                "notify_on_recovery": True,
                "enabled": True,
            },
        )

        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            create_res = self.client.post(
                "/api/monitors",
                json={
                    "name": "Shop API",
                    "url": "https://shop.example.com",
                    "interval_seconds": 60,
                    "failure_threshold": 2,
                },
            )
            monitor_id = create_res.json()["id"]

        down_result = {
            "url": "https://shop.example.com",
            "is_up": False,
            "status_code": 502,
            "latency_ms": 120,
            "error_message": "HTTP 502 Bad Gateway",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }

        # 1. First failure -> DEGRADED, NO incident, NO alert yet
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_result)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            res = self.client.post(f"/api/monitors/{monitor_id}/check")
            self.assertEqual(res.json()["status"], "DEGRADED")
            self.assertEqual(res.json()["consecutive_failures"], 1)
            mock_dispatch.assert_not_awaited()

        self.assertEqual(len(self.client.get(f"/api/monitors/{monitor_id}/incidents").json()), 0)

        # 2. Second consecutive failure -> DOWN, opens incident and sends DOWN alert
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_result)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            res = self.client.post(f"/api/monitors/{monitor_id}/check")
            self.assertEqual(res.json()["status"], "DOWN")
            self.assertEqual(res.json()["consecutive_failures"], 2)
            mock_dispatch.assert_awaited_once()
            self.assertEqual(mock_dispatch.await_args.kwargs["event_type"], "DOWN")

        incidents = self.client.get(f"/api/monitors/{monitor_id}/incidents").json()
        self.assertEqual(len(incidents), 1)
        self.assertIsNone(incidents[0]["resolved_at"])

        # 3. Monitor recovers UP -> resets consecutive_failures, resolves incident, sends RECOVERY
        up_result = {
            "url": "https://shop.example.com",
            "is_up": True,
            "status_code": 200,
            "latency_ms": 45,
            "error_message": None,
            "ssl": {"issuer": "Let's Encrypt", "expires_at": "2027-01-01T00:00:00+00:00", "days_remaining": 40},
        }
        with (
            patch("worker.check_url", new=AsyncMock(return_value=up_result)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            res = self.client.post(f"/api/monitors/{monitor_id}/check")
            self.assertEqual(res.json()["status"], "UP")
            self.assertEqual(res.json()["consecutive_failures"], 0)
            mock_dispatch.assert_awaited_once()
            self.assertEqual(mock_dispatch.await_args.kwargs["event_type"], "RECOVERY")

        incidents = self.client.get(f"/api/monitors/{monitor_id}/incidents").json()
        self.assertEqual(len(incidents), 1)
        self.assertIsNotNone(incidents[0]["resolved_at"])

    def test_ssl_expiry_alert_deduplication(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            create_res = self.client.post(
                "/api/monitors",
                json={
                    "name": "Cert Site",
                    "url": "https://cert.example.com",
                    "ssl_alert_threshold_days": 14,
                },
            )
            monitor_id = create_res.json()["id"]

        def make_ssl_result(days):
            return {
                "url": "https://cert.example.com",
                "is_up": True,
                "status_code": 200,
                "latency_ms": 20,
                "error_message": None,
                "ssl": {"issuer": "Let's Encrypt", "expires_at": "2027-01-01T00:00:00+00:00", "days_remaining": days},
            }

        # 10 days remaining -> fires SSL_EXPIRY for bucket 14
        with (
            patch("worker.check_url", new=AsyncMock(return_value=make_ssl_result(10))),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            self.client.post(f"/api/monitors/{monitor_id}/check")
            mock_dispatch.assert_awaited_once()
            self.assertEqual(mock_dispatch.await_args.kwargs["event_type"], "SSL_EXPIRY")
            self.assertEqual(mock_dispatch.await_args.kwargs["ssl_days_remaining"], 10)

        # Still 9 days remaining (same bucket 14) -> does NOT spam
        with (
            patch("worker.check_url", new=AsyncMock(return_value=make_ssl_result(9))),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            self.client.post(f"/api/monitors/{monitor_id}/check")
            mock_dispatch.assert_not_awaited()

        # Drops to 6 days (bucket 7) -> fires again
        with (
            patch("worker.check_url", new=AsyncMock(return_value=make_ssl_result(6))),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False})) as mock_dispatch,
        ):
            self.client.post(f"/api/monitors/{monitor_id}/check")
            mock_dispatch.assert_awaited_once()
            self.assertEqual(mock_dispatch.await_args.kwargs["event_type"], "SSL_EXPIRY")

    def test_expected_status_keyword_assertions_and_tcp_probe(self):
        self.assertTrue(checker.parse_expected_status("200-299", 204))
        self.assertFalse(checker.parse_expected_status("200-299", 301))
        self.assertTrue(checker.parse_expected_status("200,204,304", 304))

        # Test keyword assertion inside check_url via mocked httpx client
        mock_response = MagicMock(status_code=200, reason_phrase="OK", text="<html>Database Error</html>")
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("checker.httpx.AsyncClient", return_value=mock_client):
            res = asyncio.run(
                checker.check_url(
                    "http://example.com",
                    keyword="Database Error",
                    keyword_invert=True,
                )
            )
            self.assertFalse(res["is_up"])
            self.assertIn("Forbidden keyword", res["error_message"])

        # Test real local TCP server probe
        async def run_tcp_probe():
            server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                ok_res = await checker.check_tcp(f"127.0.0.1:{port}")
                self.assertTrue(ok_res["is_up"])
            finally:
                server.close()
                await server.wait_closed()
            fail_res = await checker.check_tcp(f"127.0.0.1:{port}", timeout=1.0)
            self.assertFalse(fail_res["is_up"])

        asyncio.run(run_tcp_probe())

    def test_legacy_sqlite_table_migration(self):
        # Create an old v1 monitors table without Phase 1 columns, then run init_db()
        legacy_db = os.path.join(self._tmpdir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            """
            CREATE TABLE monitors (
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
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO monitors (name, url, created_at) VALUES ('Legacy', 'https://example.com', '2026-01-01T00:00:00Z')"
        )
        conn.commit()
        conn.close()

        orig = database.DB_PATH
        database.DB_PATH = legacy_db
        try:
            asyncio.run(database.init_db())
            conn = sqlite3.connect(legacy_db)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(monitors)").fetchall()}
            row = conn.execute("SELECT name, monitor_type, failure_threshold FROM monitors").fetchone()
            conn.close()
            self.assertIn("monitor_type", cols)
            self.assertIn("failure_threshold", cols)
            self.assertIn("ssl_alert_threshold_days", cols)
            self.assertEqual(row, ("Legacy", "HTTP", 2))
        finally:
            database.DB_PATH = orig

    def test_slack_webhook_email_channels_and_monitor_routing(self):
        put_res = self.client.put(
            "/api/settings/alerts",
            json={
                "discord_webhook_url": "https://discord.com/api/webhooks/1/a",
                "slack_webhook_url": "https://hooks.slack.com/services/T00/B00/XXX",
                "generic_webhook_url": "https://hooks.example.com/uptime",
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_to_email": "oncall@example.com",
                "enabled": True,
            },
        )
        self.assertEqual(put_res.status_code, 200)

        with (
            patch("notifier.send_discord_alert", new=AsyncMock(return_value={"ok": True})) as m_discord,
            patch("notifier.send_slack_alert", new=AsyncMock(return_value={"ok": True})) as m_slack,
            patch("notifier.send_generic_webhook", new=AsyncMock(return_value={"ok": True})) as m_webhook,
            patch("notifier.send_email_alert", new=AsyncMock(return_value={"ok": True})) as m_email,
        ):
            res = self.client.post("/api/settings/alerts/test")
            self.assertEqual(res.status_code, 200)
            channels = res.json()["channels"]
            self.assertTrue(channels["discord"]["ok"])
            self.assertTrue(channels["slack"]["ok"])
            self.assertTrue(channels["webhook"]["ok"])
            self.assertTrue(channels["email"]["ok"])
            m_discord.assert_awaited_once()
            m_slack.assert_awaited_once()
            m_webhook.assert_awaited_once()
            m_email.assert_awaited_once()

        # Monitor routed ONLY to slack should skip discord/webhook/email
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "Slack Only API",
                    "url": "https://slackonly.example.com",
                    "failure_threshold": 1,
                    "alert_channels": ["slack"],
                },
            ).json()
            self.assertEqual(mon["alert_channels"], ["slack"])

        down_result = {
            "url": "https://slackonly.example.com",
            "is_up": False,
            "status_code": 500,
            "latency_ms": 50,
            "error_message": "HTTP 500 Internal Server Error",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_result)),
            patch("notifier.send_discord_alert", new=AsyncMock(return_value={"ok": True})) as m_discord,
            patch("notifier.send_slack_alert", new=AsyncMock(return_value={"ok": True})) as m_slack,
            patch("notifier.send_generic_webhook", new=AsyncMock(return_value={"ok": True})) as m_webhook,
            patch("notifier.send_email_alert", new=AsyncMock(return_value={"ok": True})) as m_email,
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")
            m_slack.assert_awaited_once()
            m_discord.assert_not_awaited()
            m_webhook.assert_not_awaited()
            m_email.assert_not_awaited()

    def test_alert_cooldown_suppresses_repeat_down_alerts(self):
        self.client.put(
            "/api/settings/alerts",
            json={
                "slack_webhook_url": "https://hooks.slack.com/services/T00/B00/XXX",
                "alert_cooldown_seconds": 300,
                "notify_on_recovery": False,
                "enabled": True,
            },
        )
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Flappy App", "url": "https://flappy.example.com", "failure_threshold": 1},
            ).json()

        down_res = {
            "url": "https://flappy.example.com",
            "is_up": False,
            "status_code": 503,
            "latency_ms": 90,
            "error_message": "HTTP 503",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        up_res = {
            "url": "https://flappy.example.com",
            "is_up": True,
            "status_code": 200,
            "latency_ms": 20,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }

        # First DOWN -> sends Slack alert and records last_alerted_at
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("notifier.send_slack_alert", new=AsyncMock(return_value={"ok": True})) as m_slack,
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")
            m_slack.assert_awaited_once()

        # Recovers UP, then flaps DOWN within 300s cooldown -> alert suppressed
        with patch("worker.check_url", new=AsyncMock(return_value=up_res)):
            self.client.post(f"/api/monitors/{mon['id']}/check")

        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("notifier.send_slack_alert", new=AsyncMock(return_value={"ok": True})) as m_slack,
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")
            m_slack.assert_not_awaited()

    def test_maintenance_mode_suppresses_incidents_and_auto_expires(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Deploy Target", "url": "https://deploy.example.com", "failure_threshold": 1},
            ).json()

        # Enable maintenance
        maint_res = self.client.post(
            f"/api/monitors/{mon['id']}/maintenance",
            json={"enabled": True},
        )
        self.assertEqual(maint_res.status_code, 200)
        self.assertEqual(maint_res.json()["status"], "MAINTENANCE")
        self.assertTrue(maint_res.json()["maintenance_mode"])

        # Summary reports monitors_maintenance
        summary = self.client.get("/api/summary").json()
        self.assertEqual(summary["monitors_maintenance"], 1)

        # Checking while in maintenance should skip probe & create no incidents
        with patch("worker.check_url", new=AsyncMock()) as m_check:
            self.client.post(f"/api/monitors/{mon['id']}/check")
            m_check.assert_not_awaited()
        self.assertEqual(len(self.client.get(f"/api/monitors/{mon['id']}/incidents").json()), 0)

        # Exit maintenance
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            exit_res = self.client.post(
                f"/api/monitors/{mon['id']}/maintenance",
                json={"enabled": False},
            )
            self.assertEqual(exit_res.status_code, 200)
            self.assertEqual(exit_res.json()["status"], "PENDING")
            self.assertFalse(exit_res.json()["maintenance_mode"])

        # Test scheduled expired maintenance_until automatically clears and runs check
        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon2 = self.client.post(
                "/api/monitors",
                json={
                    "name": "Scheduled",
                    "url": "https://sched.example.com",
                    "maintenance_until": past_iso,
                },
            ).json()
        up_res = {
            "url": "https://sched.example.com",
            "is_up": True,
            "status_code": 200,
            "latency_ms": 15,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        with patch("worker.check_url", new=AsyncMock(return_value=up_res)) as m_check:
            res = self.client.post(f"/api/monitors/{mon2['id']}/check")
            m_check.assert_awaited_once()
            self.assertEqual(res.json()["status"], "UP")
            self.assertIsNone(res.json()["maintenance_until"])

    def test_analytics_percentiles_export_pruning_and_public_status(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Analytics API", "url": "https://analytics.example.com", "failure_threshold": 1},
            ).json()

        latencies = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        for idx, lat in enumerate(latencies):
            res_payload = {
                "url": "https://analytics.example.com",
                "is_up": idx != 0,  # 9/10 UP -> 90%
                "status_code": 500 if idx == 0 else 200,
                "latency_ms": lat,
                "error_message": "HTTP 500" if idx == 0 else None,
                "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
            }
            with (
                patch("worker.check_url", new=AsyncMock(return_value=res_payload)),
                patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
            ):
                self.client.post(f"/api/monitors/{mon['id']}/check")

        analytics = self.client.get(f"/api/monitors/{mon['id']}/analytics?days=30").json()
        self.assertEqual(analytics["uptime_24h"], 90.0)
        self.assertEqual(analytics["uptime_30d"], 90.0)
        self.assertEqual(analytics["p50_latency_ms"], 60)
        self.assertEqual(analytics["p95_latency_ms"], 100)
        self.assertEqual(len(analytics["daily_bars"]), 30)

        # Export logs as CSV and incidents as JSON
        csv_res = self.client.get(f"/api/monitors/{mon['id']}/export?dataset=logs&format=csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res.headers["content-type"])
        self.assertIn("latency_ms", csv_res.text)

        json_res = self.client.get(f"/api/monitors/{mon['id']}/export?dataset=incidents&format=json")
        self.assertEqual(json_res.status_code, 200)
        self.assertEqual(len(json.loads(json_res.text)), 1)

        # Public status page endpoint exposes safe fields without secrets
        status_res = self.client.get("/api/status?days=30")
        self.assertEqual(status_res.status_code, 200)
        status_body = status_res.json()
        self.assertEqual(status_body["overall_status"], "OPERATIONAL")
        self.assertEqual(len(status_body["services"]), 1)
        self.assertNotIn("url", status_body["services"][0])
        self.assertEqual(len(status_body["services"][0]["daily_bars"]), 30)

        # Backdate one ping_log to 45 days ago and prune with 30-day retention
        old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
        conn = sqlite3.connect(database.DB_PATH)
        conn.execute(
            "INSERT INTO ping_logs (monitor_id, status_code, latency_ms, is_up, error_message, created_at) VALUES (?, 200, 12, 1, NULL, ?)",
            (mon["id"], old_ts),
        )
        conn.commit()
        conn.close()

        prune_res = self.client.post("/api/logs/prune?days=30")
        self.assertEqual(prune_res.status_code, 200)
        self.assertEqual(prune_res.json()["deleted_logs"], 1)

        # Rollup 30d uptime remains preserved after pruning raw logs
        analytics_after = self.client.get(f"/api/monitors/{mon['id']}/analytics?days=30").json()
        self.assertEqual(analytics_after["uptime_30d"], 90.0)

    def test_latency_anomaly_detection_flags_spike_and_ignores_jitter(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Latency Target", "url": "https://lat.example.com"},
            ).json()

        # 10 stable baseline pings around 30ms
        for lat in [28, 30, 31, 29, 32, 30, 31, 29, 30, 30]:
            with patch(
                "worker.check_url",
                new=AsyncMock(
                    return_value={
                        "url": "https://lat.example.com",
                        "is_up": True,
                        "status_code": 200,
                        "latency_ms": lat,
                        "error_message": None,
                        "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
                    }
                ),
            ):
                self.client.post(f"/api/monitors/{mon['id']}/check")

        monitors_list = self.client.get("/api/monitors").json()
        self.assertFalse(monitors_list[0]["anomaly"]["is_anomaly"])

        # Spike to 350ms -> triggers anomaly
        with patch(
            "worker.check_url",
            new=AsyncMock(
                return_value={
                    "url": "https://lat.example.com",
                    "is_up": True,
                    "status_code": 200,
                    "latency_ms": 350,
                    "error_message": None,
                    "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
                }
            ),
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")

        monitors_list = self.client.get("/api/monitors").json()
        anom = monitors_list[0]["anomaly"]
        self.assertTrue(anom["is_anomaly"])
        self.assertGreaterEqual(anom["z_score"], 2.5)
        self.assertIn("350 ms", anom["message"])

    def test_ai_settings_incident_analysis_and_ops_chat(self):
        ai_cfg = self.client.get("/api/settings/ai").json()
        self.assertEqual(ai_cfg["provider"], "OFFLINE")

        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Gateway API", "url": "https://gw.example.com", "failure_threshold": 1},
            ).json()

        with (
            patch(
                "worker.check_url",
                new=AsyncMock(
                    return_value={
                        "url": "https://gw.example.com",
                        "is_up": False,
                        "status_code": 502,
                        "latency_ms": 180,
                        "error_message": "HTTP 502 Bad Gateway",
                        "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
                    }
                ),
            ),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")

        inc_id = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()[0]["id"]

        # Offline heuristic incident analysis + caching
        an1 = self.client.post(f"/api/incidents/{inc_id}/analyze").json()
        self.assertEqual(an1["provider"], "OFFLINE")
        self.assertIn("502", an1["analysis"])

        an2 = self.client.post(f"/api/incidents/{inc_id}/analyze").json()
        self.assertEqual(an2["provider"], "CACHED")

        # Offline Ops Chat
        chat1 = self.client.post("/api/ai/chat", json={"question": "Summarize recent outages"}).json()
        self.assertEqual(chat1["provider"], "OFFLINE")
        self.assertIn("Gateway API", chat1["answer"])

        # Configure GEMINI provider and verify LLM path with mock
        put_ai = self.client.put(
            "/api/settings/ai",
            json={"provider": "GEMINI", "model": "gemini-2.5-flash", "api_key": "fake-key", "anomaly_z_threshold": 2.0},
        )
        self.assertEqual(put_ai.status_code, 200)
        self.assertEqual(put_ai.json()["provider"], "GEMINI")

        with patch("ai_engine.call_configured_llm", new=AsyncMock(return_value=("AI Summary: Upstream 502", "GEMINI (gemini-2.5-flash)"))):
            an_llm = self.client.post(f"/api/incidents/{inc_id}/analyze?refresh=true").json()
            self.assertEqual(an_llm["provider"], "GEMINI (gemini-2.5-flash)")
            self.assertEqual(an_llm["analysis"], "AI Summary: Upstream 502")

            chat_llm = self.client.post("/api/ai/chat", json={"question": "What is down?"}).json()
            self.assertEqual(chat_llm["provider"], "GEMINI (gemini-2.5-flash)")

    def test_admin_auth_enforcement_secret_masking_and_static_serving(self):
        # 1. Initially auth_required is False
        st0 = self.client.get("/api/auth/status").json()
        self.assertFalse(st0["auth_required"])
        self.assertTrue(st0["authenticated"])

        # 2. Enable admin password
        pw_res = self.client.post(
            "/api/auth/password",
            json={"new_password": "super-secret-password"},
        )
        self.assertEqual(pw_res.status_code, 200)
        self.assertTrue(pw_res.json()["auth_required"])

        # Clear cookies and omit Authorization header -> admin routes return 401
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/monitors").status_code, 401)
        self.assertEqual(self.client.get("/api/settings/alerts").status_code, 401)
        self.assertEqual(self.client.get("/api/settings/ai").status_code, 401)

        # Public endpoints remain accessible
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/api/status").status_code, 200)
        st1 = self.client.get("/api/auth/status").json()
        self.assertTrue(st1["auth_required"])
        self.assertFalse(st1["authenticated"])

        # 3. Wrong password returns 401; correct password returns bearer token
        bad_login = self.client.post("/api/auth/login", json={"password": "wrong"})
        self.assertEqual(bad_login.status_code, 401)

        login_res = self.client.post("/api/auth/login", json={"password": "super-secret-password"})
        self.assertEqual(login_res.status_code, 200)
        token = login_res.json()["token"]
        self.assertTrue(token)
        headers = {"Authorization": f"Bearer {token}"}

        self.assertEqual(self.client.get("/api/monitors", headers=headers).status_code, 200)

        # 4. Secret masking preserves real stored secrets when masked value is re-submitted
        self.client.put(
            "/api/settings/ai",
            headers=headers,
            json={"provider": "OPENAI", "api_key": "sk-real-secret-9876"},
        )
        ai_masked = self.client.get("/api/settings/ai", headers=headers).json()
        self.assertEqual(ai_masked["api_key"], "••••9876")

        # Re-submitting masked value keeps stored sk-real-secret-9876 intact
        self.client.put(
            "/api/settings/ai",
            headers=headers,
            json={"provider": "OPENAI", "model": "gpt-4o-mini", "api_key": ai_masked["api_key"]},
        )
        conn = sqlite3.connect(database.DB_PATH)
        stored_key = conn.execute("SELECT api_key FROM ai_settings WHERE id = 1").fetchone()[0]
        conn.close()
        self.assertEqual(stored_key, "sk-real-secret-9876")

        # Empty string explicitly clears secret
        self.client.put("/api/settings/ai", headers=headers, json={"api_key": ""})
        self.assertEqual(self.client.get("/api/settings/ai", headers=headers).json()["api_key"], "")

        # 5. Disable admin password
        disable_res = self.client.post(
            "/api/auth/password",
            headers=headers,
            json={"current_password": "super-secret-password", "new_password": ""},
        )
        self.assertEqual(disable_res.status_code, 200)
        self.assertFalse(disable_res.json()["auth_required"])
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/monitors").status_code, 200)

        # 6. Single-port static SPA & PWA asset serving
        static_dir = os.path.join(self._tmpdir.name, "dist")
        os.makedirs(static_dir, exist_ok=True)
        with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body>UptimePulse SPA</body></html>")
        with open(os.path.join(static_dir, "manifest.webmanifest"), "w", encoding="utf-8") as fh:
            fh.write('{"name":"UptimePulse"}')
        with open(os.path.join(static_dir, "sw.js"), "w", encoding="utf-8") as fh:
            fh.write("self.addEventListener('fetch', () => {});")

        with patch.object(main, "STATIC_DIR", static_dir):
            root_res = self.client.get("/")
            self.assertEqual(root_res.status_code, 200)
            self.assertIn("UptimePulse SPA", root_res.text)

            status_spa = self.client.get("/status")
            self.assertEqual(status_spa.status_code, 200)
            self.assertIn("UptimePulse SPA", status_spa.text)

            manifest_res = self.client.get("/manifest.webmanifest")
            self.assertEqual(manifest_res.status_code, 200)
            self.assertIn("application/manifest+json", manifest_res.headers["content-type"])

            sw_res = self.client.get("/sw.js")
            self.assertEqual(sw_res.status_code, 200)
            self.assertIn("javascript", sw_res.headers["content-type"])

            self.assertEqual(self.client.get("/api/health").status_code, 200)

    def test_push_heartbeat_monitor_checkin_self_report_and_missed_deadline(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "Nightly DB Backup",
                    "monitor_type": "PUSH",
                    "interval_seconds": 10,
                    "heartbeat_grace_seconds": 5,
                    "failure_threshold": 1,
                },
            ).json()

        push_token = mon["push_token"]
        self.assertTrue(push_token)
        self.assertEqual(mon["status"], "PENDING")

        # 1. Cron pings heartbeat -> UP
        hb_up = self.client.get(f"/api/heartbeat/{push_token}")
        self.assertEqual(hb_up.status_code, 200)
        self.assertEqual(hb_up.json()["status"], "UP")

        # 2. Script explicitly reports failure -> DOWN + incident
        hb_down = self.client.post(
            f"/api/heartbeat/{push_token}",
            json={"status": "down", "msg": "pg_dump exited 1"},
        )
        self.assertEqual(hb_down.status_code, 200)
        self.assertEqual(hb_down.json()["status"], "DOWN")
        incidents = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()
        self.assertEqual(len(incidents), 1)
        self.assertIn("pg_dump exited 1", incidents[0]["cause"])

        # 3. Script recovers -> UP + resolves incident
        hb_rec = self.client.get(f"/api/heartbeat/{push_token}")
        self.assertEqual(hb_rec.json()["status"], "UP")
        incidents = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()
        self.assertIsNotNone(incidents[0]["resolved_at"])

        # 4. Backdate last_heartbeat_at beyond deadline (10 + 5 = 15s) -> worker detects missed heartbeat
        stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
        conn = sqlite3.connect(database.DB_PATH)
        conn.execute("UPDATE monitors SET last_heartbeat_at = ? WHERE id = ?", (stale_ts, mon["id"]))
        conn.commit()
        conn.close()

        asyncio.run(worker.ping_single_monitor(mon["id"]))
        mon_after = self.client.get(f"/api/monitors/{mon['id']}").json()
        self.assertEqual(mon_after["status"], "DOWN")
        incidents_after = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()
        self.assertEqual(len(incidents_after), 2)
        self.assertIn("Missed heartbeat", incidents_after[0]["cause"])

    def test_jsonpath_headers_latency_sla_and_failure_snapshot(self):
        found, val = checker.extract_json_path({"data": {"items": [{"status": "ok"}]}}, "$.data.items[0].status")
        self.assertTrue(found)
        self.assertEqual(val, "ok")
        found_len, len_val = checker.extract_json_path({"items": [1, 2, 3]}, "$.items.length")
        self.assertTrue(found_len)
        self.assertEqual(len_val, 3)

        # Create monitor with JSONPath & expected headers
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "JSON Health API",
                    "url": "https://json.example.com/health",
                    "failure_threshold": 1,
                    "json_path": "$.data.healthy",
                    "json_expected_value": "true",
                    "expected_headers_json": '{"content-type": "application/json"}',
                },
            ).json()

        mock_resp = MagicMock(
            status_code=200,
            reason_phrase="OK",
            headers={"Content-Type": "application/json", "X-Origin": "app-02"},
            text='{"data": {"healthy": false, "reason": "db_pool_exhausted"}}',
        )
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with (
            patch("checker.httpx.AsyncClient", return_value=mock_client),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            res = self.client.post(f"/api/monitors/{mon['id']}/check").json()
            self.assertEqual(res["status"], "DOWN")

        logs = self.client.get(f"/api/monitors/{mon['id']}/logs").json()
        self.assertIn("db_pool_exhausted", logs[-1]["response_snippet"])
        self.assertIn("app-02", logs[-1]["response_headers_json"])

        incidents = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()
        self.assertEqual(len(incidents), 1)
        self.assertIn("JSONPath", incidents[0]["cause"])
        self.assertIn("db_pool_exhausted", incidents[0]["failure_snapshot"])
        self.assertIn("app-02", incidents[0]["failure_snapshot"])

        # Test latency SLA budget enforcement
        sla_res = checker.apply_latency_sla(
            {"is_up": True, "latency_ms": 620, "error_message": None},
            max_latency_ms=300,
        )
        self.assertFalse(sla_res["is_up"])
        self.assertIn("exceeded SLA budget", sla_res["error_message"])

    def test_workflow_monitor_chained_extraction_and_step_failure(self):
        # Empty workflow steps rejected
        bad_res = self.client.post(
            "/api/monitors",
            json={"name": "Empty Flow", "monitor_type": "WORKFLOW", "workflow_steps_json": "[]"},
        )
        self.assertEqual(bad_res.status_code, 400)

        steps = [
            {
                "name": "Login",
                "method": "POST",
                "url": "https://api.example.com/login",
                "body": '{"user":"bot"}',
                "expected_status": "200",
                "extract_var": "token",
                "extract_from": "$.auth.token",
            },
            {
                "name": "Fetch Orders",
                "method": "GET",
                "url": "https://api.example.com/orders",
                "headers": {"Authorization": "Bearer {{token}}"},
                "expected_status": "200",
                "json_path": "$.status",
                "json_expected_value": "ok",
            },
        ]

        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "Checkout Flow",
                    "monitor_type": "WORKFLOW",
                    "failure_threshold": 1,
                    "workflow_steps_json": json.dumps(steps),
                },
            ).json()

        self.assertEqual(mon["monitor_type"], "WORKFLOW")
        self.assertEqual(len(mon["workflow_steps"]), 2)

        captured_headers: list[dict] = []

        async def mock_request_ok(method, url, headers=None, content=None):
            captured_headers.append(dict(headers or {}))
            if url.endswith("/login"):
                return MagicMock(
                    status_code=200,
                    reason_phrase="OK",
                    headers={"Content-Type": "application/json"},
                    text='{"auth": {"token": "jwt-xyz-123"}}',
                )
            return MagicMock(
                status_code=200,
                reason_phrase="OK",
                headers={"Content-Type": "application/json"},
                text='{"status": "ok"}',
            )

        mock_client = AsyncMock()
        mock_client.request = AsyncMock(side_effect=mock_request_ok)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("checker.httpx.AsyncClient", return_value=mock_client):
            check_ok = self.client.post(f"/api/monitors/{mon['id']}/check").json()

        self.assertEqual(check_ok["status"], "UP")
        self.assertEqual(captured_headers[1]["Authorization"], "Bearer jwt-xyz-123")
        logs_ok = self.client.get(f"/api/monitors/{mon['id']}/logs").json()
        self.assertEqual(len(logs_ok[-1]["step_results"]), 2)
        self.assertTrue(all(sr["ok"] for sr in logs_ok[-1]["step_results"]))

        # Fail on step 2 -> pinpoints Step 2 (Fetch Orders)
        async def mock_request_fail_step2(method, url, headers=None, content=None):
            if url.endswith("/login"):
                return MagicMock(
                    status_code=200,
                    reason_phrase="OK",
                    headers={"Content-Type": "application/json"},
                    text='{"auth": {"token": "jwt-xyz-123"}}',
                )
            return MagicMock(
                status_code=503,
                reason_phrase="Service Unavailable",
                headers={"Content-Type": "text/plain"},
                text="orders db down",
            )

        mock_client_fail = AsyncMock()
        mock_client_fail.request = AsyncMock(side_effect=mock_request_fail_step2)
        mock_client_fail.__aenter__ = AsyncMock(return_value=mock_client_fail)
        mock_client_fail.__aexit__ = AsyncMock(return_value=False)

        with (
            patch("checker.httpx.AsyncClient", return_value=mock_client_fail),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            check_fail = self.client.post(f"/api/monitors/{mon['id']}/check").json()

        self.assertEqual(check_fail["status"], "DOWN")
        logs_fail = self.client.get(f"/api/monitors/{mon['id']}/logs").json()
        self.assertTrue(logs_fail[-1]["step_results"][0]["ok"])
        self.assertFalse(logs_fail[-1]["step_results"][1]["ok"])
        incidents = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()
        self.assertEqual(len(incidents), 1)
        self.assertIn("Step 2 (Fetch Orders)", incidents[0]["cause"])

    def test_multi_region_probe_agents_and_consensus(self):
        # 1. Register probe agent and verify token masking on list
        created_probe = self.client.post(
            "/api/probes",
            json={"name": "Frankfurt Probe", "region": "eu-west"},
        )
        self.assertEqual(created_probe.status_code, 201)
        probe_data = created_probe.json()
        probe_token = probe_data["probe_token"]
        self.assertTrue(len(probe_token) > 10)

        listed_probes = self.client.get("/api/probes").json()
        self.assertEqual(len(listed_probes), 1)
        self.assertTrue(listed_probes[0]["probe_token"].startswith("••••"))

        # Unauthorized probe requests return 401
        self.assertEqual(self.client.get("/api/probe/targets").status_code, 401)
        self.assertEqual(
            self.client.get("/api/probe/targets", headers={"X-Probe-Token": "bad-token"}).status_code,
            401,
        )

        # 2. Create monitor requiring 2-region consensus + one PUSH monitor (excluded from targets)
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "Global Edge API",
                    "url": "https://edge.example.com",
                    "failure_threshold": 1,
                    "consensus_regions": 2,
                },
            ).json()
            self.client.post(
                "/api/monitors",
                json={"name": "Cron Push", "monitor_type": "PUSH"},
            )

        targets_res = self.client.get("/api/probe/targets", headers={"X-Probe-Token": probe_token})
        self.assertEqual(targets_res.status_code, 200)
        targets = targets_res.json()["targets"]
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]["id"], mon["id"])

        # 3. Primary fails -> waits in DEGRADED (1/2 regions down), no incident yet
        down_res = {
            "url": "https://edge.example.com",
            "is_up": False,
            "status_code": 502,
            "latency_ms": 110,
            "error_message": "HTTP 502 Bad Gateway",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            after_primary = self.client.post(f"/api/monitors/{mon['id']}/check").json()
        self.assertEqual(after_primary["status"], "DEGRADED")
        self.assertEqual(len(self.client.get(f"/api/monitors/{mon['id']}/incidents").json()), 0)

        # 4. Remote eu-west reports UP -> overrides local blip, recovers monitor to UP
        rep_up = self.client.post(
            "/api/probe/report",
            headers={"X-Probe-Token": probe_token},
            json={
                "monitor_id": mon["id"],
                "is_up": True,
                "status_code": 200,
                "latency_ms": 48,
            },
        )
        self.assertEqual(rep_up.status_code, 200)
        self.assertEqual(rep_up.json()["status"], "UP")

        # 5. Now both primary and eu-west report DOWN -> consensus confirmed -> DOWN + incident
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")

        with patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})) as m_alert:
            rep_down = self.client.post(
                "/api/probe/report",
                headers={"X-Probe-Token": probe_token},
                json={
                    "monitor_id": mon["id"],
                    "is_up": False,
                    "status_code": 502,
                    "latency_ms": 130,
                    "error_message": "HTTP 502 from eu-west",
                },
            )
            self.assertEqual(rep_down.status_code, 200)
            self.assertEqual(rep_down.json()["status"], "DOWN")
            m_alert.assert_awaited_once()

        hydrated = self.client.get(f"/api/monitors/{mon['id']}").json()
        self.assertEqual(hydrated["status"], "DOWN")
        self.assertEqual(len(hydrated["probe_reports"]), 2)
        self.assertEqual(len(self.client.get(f"/api/monitors/{mon['id']}/incidents").json()), 1)

        # 6. Exercise stateless remote probe_agent.run_probe_cycle against TestClient
        mock_http_client = AsyncMock()
        mock_http_client.get = AsyncMock(
            return_value=MagicMock(
                raise_for_status=MagicMock(),
                json=lambda: targets_res.json(),
            )
        )
        posted_reports: list[dict] = []

        async def capture_post(url, headers=None, json=None):
            posted_reports.append(json)
            return MagicMock(raise_for_status=MagicMock())

        mock_http_client.post = AsyncMock(side_effect=capture_post)
        with patch(
            "probe_agent._run_check",
            new=AsyncMock(return_value={"is_up": True, "status_code": 200, "latency_ms": 33, "error_message": None}),
        ):
            ran = asyncio.run(
                probe_agent.run_probe_cycle(
                    mock_http_client,
                    primary_url="http://primary.local",
                    probe_token=probe_token,
                    region="eu-west",
                    last_checked={},
                )
            )
        self.assertEqual(ran, 1)
        self.assertEqual(posted_reports[0]["region"], "eu-west")
        self.assertEqual(posted_reports[0]["latency_ms"], 33)

        # 7. Delete probe agent -> token revoked
        del_res = self.client.delete(f"/api/probes/{probe_data['id']}")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(
            self.client.get("/api/probe/targets", headers={"X-Probe-Token": probe_token}).status_code,
            401,
        )

    def test_monitor_groups_tags_and_svg_badge(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={
                    "name": "Payments Gateway",
                    "url": "https://pay.example.com/health",
                    "group_name": "Payments",
                    "tags": ["critical", "pci", "Critical"],
                },
            ).json()

        self.assertEqual(mon["group_name"], "Payments")
        self.assertEqual(mon["tags"], ["critical", "pci"])

        # Update group/tags
        upd = self.client.put(
            f"/api/monitors/{mon['id']}",
            json={"group_name": "Core API", "tags": ["tier-1"]},
        ).json()
        self.assertEqual(upd["group_name"], "Core API")
        self.assertEqual(upd["tags"], ["tier-1"])

        # Status page exposes group_name and tags
        status_data = self.client.get("/api/status").json()
        self.assertEqual(status_data["services"][0]["group_name"], "Core API")
        self.assertEqual(status_data["services"][0]["tags"], ["tier-1"])

        # Dynamic SVG badge endpoint
        badge_res = self.client.get(f"/api/monitors/{mon['id']}/badge.svg?window=30d")
        self.assertEqual(badge_res.status_code, 200)
        self.assertIn("image/svg+xml", badge_res.headers["content-type"])
        self.assertIn("Payments Gateway", badge_res.text)
        self.assertIn("PENDING", badge_res.text)

    def test_status_branding_subscribers_and_incident_updates(self):
        # 1. Customize status page branding
        brand_res = self.client.put(
            "/api/settings/status",
            json={
                "title": "Acme Cloud Status",
                "description": "Live infrastructure health",
                "accent_color": "#38bdf8",
                "logo_url": "https://acme.example.com/logo.png",
            },
        )
        self.assertEqual(brand_res.status_code, 200)
        status_data = self.client.get("/api/status").json()
        self.assertEqual(status_data["branding"]["title"], "Acme Cloud Status")
        self.assertEqual(status_data["branding"]["accent_color"], "#38bdf8")

        # 2. Subscribe via webhook & email
        sub_wh = self.client.post(
            "/api/status/subscribe",
            json={"channel": "webhook", "target": "https://hooks.example.com/status"},
        )
        self.assertEqual(sub_wh.status_code, 201)
        token_wh = sub_wh.json()["unsubscribe_token"]
        self.assertTrue(token_wh)

        # Duplicate subscribe is idempotent
        dup = self.client.post(
            "/api/status/subscribe",
            json={"channel": "webhook", "target": "https://hooks.example.com/status"},
        )
        self.assertTrue(dup.json()["already_subscribed"])
        self.assertEqual(len(self.client.get("/api/status/subscribers").json()), 1)

        # 3. Create monitor, trigger DOWN incident, then post manual incident updates
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Checkout API", "url": "https://checkout.example.com", "failure_threshold": 1},
            ).json()

        down_res = {
            "url": mon["url"],
            "is_up": False,
            "status_code": 503,
            "latency_ms": 200,
            "error_message": "HTTP 503",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
            patch("worker.notify_status_subscribers", new=AsyncMock(return_value={"notified": 1})) as m_sub_notif,
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")
            m_sub_notif.assert_awaited_once()

        inc = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()[0]
        with patch("main.notify_status_subscribers", new=AsyncMock(return_value={"notified": 1})) as m_upd_notif:
            u1 = self.client.post(
                f"/api/incidents/{inc['id']}/updates",
                json={"status": "Investigating", "message": "Inspecting upstream database pool", "author": "sre"},
            )
            self.assertEqual(u1.status_code, 201)
            m_upd_notif.assert_awaited_once()

            u2 = self.client.post(
                f"/api/incidents/{inc['id']}/updates",
                json={"status": "Resolved", "message": "Connection pool restarted", "author": "sre"},
            )
            self.assertEqual(u2.status_code, 201)

        inc_after = self.client.get(f"/api/monitors/{mon['id']}/incidents").json()[0]
        self.assertEqual(len(inc_after["updates"]), 2)
        self.assertIsNotNone(inc_after["resolved_at"])

        public_inc = self.client.get("/api/status").json()["recent_incidents"][0]
        self.assertEqual(len(public_inc["updates"]), 2)

        # 4. Unsubscribe via token
        unsub = self.client.get(f"/api/status/unsubscribe?token={token_wh}")
        self.assertEqual(unsub.status_code, 200)
        self.assertTrue(unsub.json()["unsubscribed"])
        self.assertEqual(len(self.client.get("/api/status/subscribers").json()), 0)

    def test_incident_acknowledgement_and_escalation_policy(self):
        self.client.put(
            "/api/settings/alerts",
            json={
                "enabled": True,
                "generic_webhook_url": "https://pager.example.com/hook",
                "escalation_enabled": True,
                "escalation_delay_minutes": 5,
                "escalation_channels": ["webhook"],
            },
        )

        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon_a = self.client.post(
                "/api/monitors",
                json={"name": "Service A", "url": "https://a.example.com", "failure_threshold": 1},
            ).json()
            mon_b = self.client.post(
                "/api/monitors",
                json={"name": "Service B", "url": "https://b.example.com", "failure_threshold": 1},
            ).json()

        old_ts = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        conn = sqlite3.connect(database.DB_PATH)
        conn.execute(
            "INSERT INTO incidents (monitor_id, started_at, cause) VALUES (?, ?, ?)",
            (mon_a["id"], old_ts, "Timeout"),
        )
        inc_a_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO incidents (monitor_id, started_at, cause) VALUES (?, ?, ?)",
            (mon_b["id"], old_ts, "Connection refused"),
        )
        inc_b_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()
        conn.close()

        # Acknowledge incident B before escalation check
        ack_res = self.client.post(
            f"/api/incidents/{inc_b_id}/acknowledge",
            json={"acked_by": "alice"},
        )
        self.assertEqual(ack_res.status_code, 200)
        self.assertEqual(ack_res.json()["acked_by"], "alice")
        self.assertIsNotNone(ack_res.json()["acked_at"])

        # Only unacknowledged incident A should escalate
        with patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": False, "channels": {"webhook": {"ok": True}}})) as m_esc:
            esc_count = asyncio.run(worker.process_incident_escalations())
            self.assertEqual(esc_count, 1)
            m_esc.assert_awaited_once()
            self.assertEqual(m_esc.call_args.kwargs["event_type"], "ESCALATION")
            self.assertEqual(m_esc.call_args.kwargs["monitor_name"], "Service A")

            # Second run should not re-escalate already escalated incident A
            esc_count_2 = asyncio.run(worker.process_incident_escalations())
            self.assertEqual(esc_count_2, 0)

        inc_a = self.client.get(f"/api/monitors/{mon_a['id']}/incidents").json()[0]
        self.assertIsNotNone(inc_a["escalated_at"])

    def test_correlated_outage_grouping_and_alert_storm_suppression(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            m1 = self.client.post("/api/monitors", json={"name": "API Edge", "url": "https://api.example.com", "failure_threshold": 1}).json()
            m2 = self.client.post("/api/monitors", json={"name": "Auth Core", "url": "https://auth.example.com", "failure_threshold": 1}).json()
            m3 = self.client.post("/api/monitors", json={"name": "Billing", "url": "https://bill.example.com", "failure_threshold": 1}).json()

        down_res = {
            "url": "https://example.com",
            "is_up": False,
            "status_code": 502,
            "latency_ms": 150,
            "error_message": "HTTP 502 Bad Gateway",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        up_res = {
            "url": "https://example.com",
            "is_up": True,
            "status_code": 200,
            "latency_ms": 40,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }

        dispatched_events: list[str] = []

        async def track_dispatch(**kwargs):
            dispatched_events.append(kwargs["event_type"])
            return {"skipped": False, "channels": {"discord": {"ok": True}}}

        with (
            patch("worker.check_url", new=AsyncMock(return_value=down_res)),
            patch("worker.dispatch_alert", side_effect=track_dispatch),
        ):
            self.client.post(f"/api/monitors/{m1['id']}/check")
            self.client.post(f"/api/monitors/{m2['id']}/check")
            self.client.post(f"/api/monitors/{m3['id']}/check")

        # 1st failure sends DOWN, 2nd triggers CORRELATED_OUTAGE, 3rd joins group without extra alert storm
        self.assertEqual(dispatched_events, ["DOWN", "CORRELATED_OUTAGE"])

        groups = self.client.get("/api/incident-groups").json()
        self.assertEqual(len(groups), 1)
        self.assertIsNone(groups[0]["resolved_at"])
        self.assertEqual(len(groups[0]["incidents"]), 3)
        self.assertIn("3 services impacted", groups[0]["title"])

        # Recover all 3 monitors -> correlation group marks resolved_at
        with (
            patch("worker.check_url", new=AsyncMock(return_value=up_res)),
            patch("worker.dispatch_alert", new=AsyncMock(return_value={"skipped": True})),
        ):
            self.client.post(f"/api/monitors/{m1['id']}/check")
            self.client.post(f"/api/monitors/{m2['id']}/check")
            self.client.post(f"/api/monitors/{m3['id']}/check")

        groups_after = self.client.get("/api/incident-groups").json()
        self.assertIsNotNone(groups_after[0]["resolved_at"])

    def test_proactive_anomaly_alerts_and_weekly_digest(self):
        self.client.put(
            "/api/settings/alerts",
            json={"enabled": True, "slack_webhook_url": "https://hooks.slack.com/services/T/B/X"},
        )
        self.client.put(
            "/api/settings/ai",
            json={
                "provider": "OFFLINE",
                "anomaly_z_threshold": 2.5,
                "proactive_anomaly_alerts": True,
                "anomaly_consecutive_threshold": 3,
                "weekly_digest_enabled": True,
            },
        )
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            mon = self.client.post(
                "/api/monitors",
                json={"name": "Orders API", "url": "https://orders.example.com", "failure_threshold": 2},
            ).json()

        conn = sqlite3.connect(database.DB_PATH)
        now = datetime.now(timezone.utc)
        for i in range(15):
            ts = (now - timedelta(minutes=20 - i)).isoformat()
            conn.execute(
                "INSERT INTO ping_logs (monitor_id, status_code, latency_ms, is_up, created_at) VALUES (?, 200, ?, 1, ?)",
                (mon["id"], 30 + (i % 3), ts),
            )
        conn.execute("UPDATE monitors SET status = 'UP' WHERE id = ?", (mon["id"],))
        conn.commit()
        conn.close()

        spike_res = {
            "url": mon["url"],
            "is_up": True,
            "status_code": 200,
            "latency_ms": 500,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
        anomaly_events: list[str] = []

        async def capture_alert(**kwargs):
            anomaly_events.append(kwargs["event_type"])
            return {"skipped": False, "channels": {"slack": {"ok": True}}}

        with (
            patch("worker.check_url", new=AsyncMock(return_value=spike_res)),
            patch("worker.dispatch_alert", side_effect=capture_alert),
        ):
            self.client.post(f"/api/monitors/{mon['id']}/check")
            self.client.post(f"/api/monitors/{mon['id']}/check")
            self.assertEqual(anomaly_events, [])
            # 3rd consecutive spike triggers proactive LATENCY_ANOMALY alert
            self.client.post(f"/api/monitors/{mon['id']}/check")
            self.assertEqual(anomaly_events, ["LATENCY_ANOMALY"])

        # Preview and send Weekly SLA Digest
        digest_res = self.client.get("/api/ai/digest?days=7")
        self.assertEqual(digest_res.status_code, 200)
        digest_data = digest_res.json()
        self.assertEqual(digest_data["monitor_count"], 1)
        self.assertIn("Weekly Reliability & SLA Digest", digest_data["summary"])

        with patch("worker.dispatch_alert", side_effect=capture_alert):
            send_res = self.client.post("/api/ai/digest/send")
            self.assertEqual(send_res.status_code, 200)
            self.assertIn("WEEKLY_DIGEST", anomaly_events)

    def test_natural_language_monitor_builder(self):
        res = self.client.post(
            "/api/ai/parse-monitor",
            json={
                "prompt": "Monitor https://api.myapp.com every 30s, require JSON status=ok, alert Slack after 3 fails"
            },
        )
        self.assertEqual(res.status_code, 200)
        preview = res.json()["preview"]
        self.assertEqual(preview["monitor_type"], "HTTP")
        self.assertEqual(preview["url"], "https://api.myapp.com")
        self.assertEqual(preview["interval_seconds"], 30)
        self.assertEqual(preview["json_path"], "$.status")
        self.assertEqual(preview["json_expected_value"], "ok")
        self.assertEqual(preview["failure_threshold"], 3)
        self.assertEqual(preview["alert_channels"], ["slack"])

        # 1-click save using preview directly against POST /api/monitors
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            created = self.client.post("/api/monitors", json=preview)
            self.assertEqual(created.status_code, 201)
            self.assertEqual(created.json()["json_path"], "$.status")

    def test_yaml_export_import_upsert_and_sync(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            self.client.post(
                "/api/monitors",
                json={
                    "name": "Core API",
                    "url": "https://core.example.com/health",
                    "interval_seconds": 30,
                    "group_name": "Production",
                    "tags": ["api", "tier1"],
                    "json_path": "$.status",
                    "json_expected_value": "ok",
                    "sla_target_pct": 99.95,
                },
            )
            self.client.post(
                "/api/monitors",
                json={
                    "name": "Redis Cache",
                    "url": "cache.internal:6379",
                    "monitor_type": "TCP",
                    "interval_seconds": 60,
                },
            )

        # 1. Export YAML
        exp_res = self.client.get("/api/monitors/export/yaml?download=true")
        self.assertEqual(exp_res.status_code, 200)
        self.assertIn("monitors.yaml", exp_res.headers.get("content-disposition", ""))
        parsed = yaml.safe_load(exp_res.text)
        self.assertEqual(parsed["version"], 1)
        self.assertEqual(len(parsed["monitors"]), 2)
        self.assertEqual(parsed["monitors"][0]["sla_target_pct"], 99.95)
        self.assertEqual(parsed["monitors"][0]["group_name"], "Production")

        # 2. Invalid YAML rejected
        bad_yaml = self.client.post(
            "/api/monitors/import/yaml",
            json={"yaml_content": "monitors: [unclosed", "mode": "upsert"},
        )
        self.assertEqual(bad_yaml.status_code, 400)

        # 3. Upsert: update Core API interval & add Billing API
        upsert_yaml = """
version: 1
monitors:
  - name: Core API
    url: https://core.example.com/health
    interval_seconds: 15
    sla_target_pct: 99.99
  - name: Billing API
    url: https://billing.example.com/health
    interval_seconds: 45
    group_name: Payments
"""
        up_res = self.client.post(
            "/api/monitors/import/yaml",
            json={"yaml_content": upsert_yaml, "mode": "upsert"},
        )
        self.assertEqual(up_res.status_code, 200)
        up_data = up_res.json()
        self.assertEqual(up_data["created"], 1)
        self.assertEqual(up_data["updated"], 1)
        self.assertEqual(up_data["deleted"], 0)
        all_mons = self.client.get("/api/monitors").json()
        self.assertEqual(len(all_mons), 3)

        # 4. Sync mode prunes monitors omitted from YAML
        sync_yaml = """
version: 1
monitors:
  - name: Core API
    url: https://core.example.com/health
    interval_seconds: 20
"""
        sync_res = self.client.post(
            "/api/monitors/import/yaml",
            json={"yaml_content": sync_yaml, "mode": "sync"},
        )
        self.assertEqual(sync_res.status_code, 200)
        sync_data = sync_res.json()
        self.assertEqual(sync_data["updated"], 1)
        self.assertEqual(sync_data["deleted"], 2)
        remaining = self.client.get("/api/monitors").json()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["interval_seconds"], 20)

    def test_monthly_sla_compliance_report_json_and_csv(self):
        with patch("main.ping_single_monitor", new=AsyncMock(return_value=None)):
            svc_a = self.client.post(
                "/api/monitors",
                json={
                    "name": "Auth Service",
                    "url": "https://auth.example.com",
                    "group_name": "Core",
                    "sla_target_pct": 99.9,
                },
            ).json()
            svc_b = self.client.post(
                "/api/monitors",
                json={
                    "name": "Search Index",
                    "url": "https://search.example.com",
                    "group_name": "Core",
                    "sla_target_pct": 99.0,
                },
            ).json()

        now = datetime.now(timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        conn = sqlite3.connect(database.DB_PATH)
        conn.execute(
            "INSERT INTO daily_rollups (monitor_id, day, total_pings, up_pings, avg_latency_ms) VALUES (?, ?, 100, 100, 42.0)",
            (svc_a["id"], today_str),
        )
        conn.execute(
            "INSERT INTO daily_rollups (monitor_id, day, total_pings, up_pings, avg_latency_ms) VALUES (?, ?, 100, 95, 110.0)",
            (svc_b["id"], today_str),
        )
        for idx, dur in enumerate((60, 120)):
            st = (now - timedelta(hours=idx + 1)).isoformat()
            res_at = (now - timedelta(hours=idx + 1) + timedelta(seconds=dur)).isoformat()
            conn.execute(
                "INSERT INTO incidents (monitor_id, started_at, resolved_at, duration_seconds, cause) VALUES (?, ?, ?, ?, ?)",
                (svc_b["id"], st, res_at, dur, "Timeout"),
            )
        conn.commit()
        conn.close()

        rep_res = self.client.get("/api/reports/sla?days=30")
        self.assertEqual(rep_res.status_code, 200)
        rep = rep_res.json()
        self.assertEqual(rep["summary"]["total_services"], 2)
        self.assertEqual(rep["summary"]["compliant_services"], 1)
        self.assertEqual(rep["summary"]["breached_services"], 1)
        self.assertEqual(rep["summary"]["total_incidents"], 2)
        self.assertEqual(rep["summary"]["fleet_mttr_seconds"], 90)

        by_name = {s["name"]: s for s in rep["services"]}
        self.assertTrue(by_name["Auth Service"]["sla_met"])
        self.assertEqual(by_name["Auth Service"]["actual_uptime_pct"], 100.0)
        self.assertFalse(by_name["Search Index"]["sla_met"])
        self.assertEqual(by_name["Search Index"]["actual_uptime_pct"], 95.0)
        self.assertEqual(by_name["Search Index"]["mttr_seconds"], 90)
        self.assertEqual(by_name["Search Index"]["total_downtime_seconds"], 180)

        # CSV export
        csv_res = self.client.get("/api/reports/sla?days=30&format=csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res.headers["content-type"])
        self.assertIn("Search Index", csv_res.text)
        self.assertIn("95.0", csv_res.text)


if __name__ == "__main__":
    unittest.main()
