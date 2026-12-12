"""Outbound alert notifications via Discord, Telegram, Slack, Generic Webhook, and SMTP Email."""

import asyncio
from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
import smtplib
from typing import Any, Optional
import aiosqlite
import httpx

from database import get_db, now_iso

ALL_ALERT_CHANNELS = ("discord", "telegram", "slack", "webhook", "email")


def _parse_channel_list(raw: Any, default: list[str]) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip().lower() in ALL_ALERT_CHANNELS]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip().lower() for x in parsed if str(x).strip().lower() in ALL_ALERT_CHANNELS]
        except Exception:
            pass
    return list(default)


async def get_alert_settings() -> dict[str, Any]:
    """Fetches the global alert settings row from SQLite."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM alert_settings WHERE id = 1")
        row = await cursor.fetchone()
        if not row:
            return {
                "discord_webhook_url": "",
                "telegram_bot_token": "",
                "telegram_chat_id": "",
                "slack_webhook_url": "",
                "generic_webhook_url": "",
                "smtp_host": "",
                "smtp_port": 587,
                "smtp_username": "",
                "smtp_password": "",
                "smtp_from_email": "",
                "smtp_to_email": "",
                "smtp_use_tls": True,
                "alert_cooldown_seconds": 0,
                "escalation_enabled": False,
                "escalation_delay_minutes": 15,
                "escalation_channels": ["email", "webhook"],
                "notify_on_recovery": True,
                "enabled": True,
                "updated_at": None,
            }
        data = dict(row)
        data["notify_on_recovery"] = bool(data.get("notify_on_recovery", 1))
        data["enabled"] = bool(data.get("enabled", 1))
        data["smtp_use_tls"] = bool(data.get("smtp_use_tls", 1))
        data["smtp_port"] = int(data.get("smtp_port") or 587)
        data["alert_cooldown_seconds"] = int(data.get("alert_cooldown_seconds") or 0)
        data["escalation_enabled"] = bool(data.get("escalation_enabled", 0))
        data["escalation_delay_minutes"] = max(1, int(data.get("escalation_delay_minutes") or 15))
        data["escalation_channels"] = _parse_channel_list(
            data.get("escalation_channels_json"),
            ["email", "webhook"],
        )
        return data


def _build_alert_content(
    event_type: str,
    monitor_name: str,
    url: str,
    cause: Optional[str] = None,
    status_code: Optional[int] = None,
    latency_ms: Optional[int] = None,
    duration_seconds: Optional[int] = None,
    ssl_days_remaining: Optional[int] = None,
    ssl_issuer: Optional[str] = None,
) -> tuple[str, int, str, str]:
    """Builds title, Discord color, hex color, and plain-text summary for an alert event."""
    if event_type == "DOWN":
        title = f"DOWN: {monitor_name}"
        color, hex_color = 0xF43F5E, "#F43F5E"
        details = [f"Target: {url}", f"Cause: {cause or 'Unknown error'}"]
        if status_code is not None:
            details.append(f"Status Code: {status_code}")
    elif event_type == "RECOVERY":
        title = f"RECOVERED: {monitor_name}"
        color, hex_color = 0x10B981, "#10B981"
        details = [f"Target: {url}"]
        if duration_seconds is not None:
            details.append(f"Outage Duration: {duration_seconds}s")
        if latency_ms is not None:
            details.append(f"Latency: {latency_ms} ms")
    elif event_type == "ESCALATION":
        title = f"ESCALATED (UNACKNOWLEDGED): {monitor_name}"
        color, hex_color = 0xE11D48, "#E11D48"
        details = [f"Target: {url}", f"Cause: {cause or 'Unacknowledged outage'}"]
        if duration_seconds is not None:
            details.append(f"Unacknowledged For: {max(1, duration_seconds // 60)}m")
        if status_code is not None:
            details.append(f"Status Code: {status_code}")
    elif event_type == "CORRELATED_OUTAGE":
        title = f"CORRELATED OUTAGE: {monitor_name}"
        color, hex_color = 0xE11D48, "#E11D48"
        details = [f"Scope: {url}", f"Summary: {cause or 'Multiple services failed simultaneously'}"]
    elif event_type == "LATENCY_ANOMALY":
        title = f"LATENCY ANOMALY: {monitor_name}"
        color, hex_color = 0xF59E0B, "#F59E0B"
        details = [f"Target: {url}", f"Warning: {cause or 'Sustained latency spike detected'}"]
        if latency_ms is not None:
            details.append(f"Current Latency: {latency_ms} ms")
    elif event_type == "WEEKLY_DIGEST":
        title = f"WEEKLY SLA DIGEST: {monitor_name}"
        color, hex_color = 0x8B5CF6, "#8B5CF6"
        details = [cause or "Weekly reliability summary attached."]
    elif event_type == "SSL_EXPIRY":
        title = f"SSL EXPIRING: {monitor_name}"
        color, hex_color = 0xF59E0B, "#F59E0B"
        days_text = "EXPIRED" if (ssl_days_remaining is not None and ssl_days_remaining <= 0) else f"{ssl_days_remaining} day(s) remaining"
        details = [f"Target: {url}", f"Certificate Status: {days_text}"]
        if ssl_issuer:
            details.append(f"Issuer: {ssl_issuer}")
    else:
        title = f"TEST ALERT: {monitor_name}"
        color, hex_color = 0x38BDF8, "#38BDF8"
        details = [f"Target: {url}", "UptimePulse notifications are configured properly."]

    return title, color, hex_color, "\n".join(details)


async def send_discord_alert(webhook_url: str, title: str, color: int, description: str) -> dict[str, Any]:
    """Posts an embed notification to a Discord webhook URL."""
    payload = {
        "username": "UptimePulse",
        "embeds": [{"title": title, "description": description, "color": color}],
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(webhook_url, json=payload)
            if 200 <= res.status_code < 300:
                return {"ok": True}
            return {"ok": False, "error": f"Discord returned HTTP {res.status_code}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def send_telegram_alert(bot_token: str, chat_id: str, text: str) -> dict[str, Any]:
    """Sends a message via the Telegram Bot API."""
    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(api_url, json={"chat_id": chat_id, "text": text})
            if 200 <= res.status_code < 300:
                return {"ok": True}
            return {"ok": False, "error": f"Telegram returned HTTP {res.status_code}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def send_slack_alert(webhook_url: str, title: str, hex_color: str, description: str) -> dict[str, Any]:
    """Posts a formatted message to a Slack Incoming Webhook URL."""
    payload = {
        "text": title,
        "attachments": [
            {
                "color": hex_color,
                "title": title,
                "text": description,
            }
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(webhook_url, json=payload)
            if 200 <= res.status_code < 300:
                return {"ok": True}
            return {"ok": False, "error": f"Slack returned HTTP {res.status_code}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def send_generic_webhook(webhook_url: str, event_payload: dict[str, Any]) -> dict[str, Any]:
    """Posts a structured JSON alert payload to a custom webhook URL."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(webhook_url, json=event_payload)
            if 200 <= res.status_code < 300:
                return {"ok": True}
            return {"ok": False, "error": f"Webhook returned HTTP {res.status_code}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _send_smtp_sync(settings: dict[str, Any], subject: str, body: str) -> dict[str, Any]:
    """Sends an email notification synchronously via smtplib."""
    host = (settings.get("smtp_host") or "").strip()
    port = int(settings.get("smtp_port") or 587)
    username = (settings.get("smtp_username") or "").strip()
    password = settings.get("smtp_password") or ""
    from_email = (settings.get("smtp_from_email") or username).strip()
    to_email = (settings.get("smtp_to_email") or "").strip()
    use_tls = bool(settings.get("smtp_use_tls", True))

    msg = EmailMessage()
    msg["Subject"] = f"[UptimePulse] {subject}"
    msg["From"] = from_email
    msg["To"] = to_email
    msg.set_content(body)

    try:
        if port == 465 and not use_tls:
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=10)
        else:
            server = smtplib.SMTP(host, port, timeout=10)
        with server:
            if use_tls:
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(msg)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def send_email_alert(settings: dict[str, Any], subject: str, body: str) -> dict[str, Any]:
    """Dispatches an SMTP email notification in a worker thread."""
    return await asyncio.to_thread(_send_smtp_sync, settings, subject, body)


async def dispatch_alert(
    event_type: str,
    monitor_name: str,
    url: str,
    cause: Optional[str] = None,
    status_code: Optional[int] = None,
    latency_ms: Optional[int] = None,
    duration_seconds: Optional[int] = None,
    ssl_days_remaining: Optional[int] = None,
    ssl_issuer: Optional[str] = None,
    allowed_channels: Optional[list[str]] = None,
    last_alerted_at: Optional[str] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Dispatches alerts to enabled, configured, and monitor-routed notification channels."""
    settings = await get_alert_settings()
    if not force and not settings["enabled"]:
        return {"skipped": True, "reason": "Alerts disabled"}

    if not force and event_type == "RECOVERY" and not settings["notify_on_recovery"]:
        return {"skipped": True, "reason": "Recovery alerts disabled"}

    cooldown = int(settings.get("alert_cooldown_seconds") or 0)
    if not force and cooldown > 0 and event_type == "DOWN" and last_alerted_at:
        try:
            last_dt = datetime.fromisoformat(last_alerted_at)
            elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed < cooldown:
                return {"skipped": True, "reason": f"Cooldown active ({int(cooldown - elapsed)}s remaining)"}
        except Exception:
            pass

    title, color, hex_color, body = _build_alert_content(
        event_type=event_type,
        monitor_name=monitor_name,
        url=url,
        cause=cause,
        status_code=status_code,
        latency_ms=latency_ms,
        duration_seconds=duration_seconds,
        ssl_days_remaining=ssl_days_remaining,
        ssl_issuer=ssl_issuer,
    )

    channel_set = set(allowed_channels) if allowed_channels is not None else set(ALL_ALERT_CHANNELS)
    tasks: dict[str, Any] = {}

    discord_url = (settings.get("discord_webhook_url") or "").strip()
    if "discord" in channel_set and discord_url:
        tasks["discord"] = send_discord_alert(discord_url, title, color, body)

    tg_token = (settings.get("telegram_bot_token") or "").strip()
    tg_chat_id = (settings.get("telegram_chat_id") or "").strip()
    if "telegram" in channel_set and tg_token and tg_chat_id:
        tasks["telegram"] = send_telegram_alert(tg_token, tg_chat_id, f"{title}\n{body}")

    slack_url = (settings.get("slack_webhook_url") or "").strip()
    if "slack" in channel_set and slack_url:
        tasks["slack"] = send_slack_alert(slack_url, title, hex_color, body)

    generic_url = (settings.get("generic_webhook_url") or "").strip()
    if "webhook" in channel_set and generic_url:
        tasks["webhook"] = send_generic_webhook(
            generic_url,
            {
                "event": event_type,
                "title": title,
                "monitor_name": monitor_name,
                "url": url,
                "cause": cause,
                "status_code": status_code,
                "latency_ms": latency_ms,
                "duration_seconds": duration_seconds,
                "ssl_days_remaining": ssl_days_remaining,
                "ssl_issuer": ssl_issuer,
                "timestamp": now_iso(),
            },
        )

    smtp_host = (settings.get("smtp_host") or "").strip()
    smtp_to = (settings.get("smtp_to_email") or "").strip()
    if "email" in channel_set and smtp_host and smtp_to:
        tasks["email"] = send_email_alert(settings, title, body)

    if not tasks:
        return {"skipped": True, "reason": "No matching channels configured", "channels": {}}

    channel_names = list(tasks.keys())
    outcomes = await asyncio.gather(*tasks.values(), return_exceptions=True)
    results: dict[str, Any] = {}
    for ch, outcome in zip(channel_names, outcomes):
        if isinstance(outcome, Exception):
            results[ch] = {"ok": False, "error": str(outcome)}
        else:
            results[ch] = outcome

    return {"skipped": False, "channels": results}


async def notify_status_subscribers(
    event_type: str,
    monitor_name: str,
    status_label: str,
    message: str,
) -> dict[str, Any]:
    """Dispatches status page updates to registered webhook and email subscribers."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, channel, target, unsubscribe_token FROM status_subscribers")
        subscribers = [dict(r) for r in await c.fetchall()]

    if not subscribers:
        return {"notified": 0, "skipped": True}

    alert_cfg = await get_alert_settings()
    smtp_host = (alert_cfg.get("smtp_host") or "").strip()
    base_url = os.environ.get("UPTIME_PUBLIC_BASE_URL", "").strip().rstrip("/")

    tasks = []
    for sub in subscribers:
        token = sub["unsubscribe_token"]
        unsub_path = f"/api/status/unsubscribe?token={token}"
        unsub_url = f"{base_url}{unsub_path}" if base_url else unsub_path
        if sub["channel"] == "webhook":
            tasks.append(
                send_generic_webhook(
                    sub["target"],
                    {
                        "event": event_type,
                        "service": monitor_name,
                        "status": status_label,
                        "message": message,
                        "unsubscribe_url": unsub_url,
                        "timestamp": now_iso(),
                    },
                )
            )
        elif sub["channel"] == "email" and smtp_host:
            email_cfg = dict(alert_cfg)
            email_cfg["smtp_to_email"] = sub["target"]
            subject = f"Status Update: {monitor_name} ({status_label})"
            body = f"Service: {monitor_name}\nStatus: {status_label}\nDetails: {message}\n\nUnsubscribe: {unsub_url}"
            tasks.append(send_email_alert(email_cfg, subject, body))

    if not tasks:
        return {"notified": 0, "skipped": True}

    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    sent = sum(1 for o in outcomes if isinstance(o, dict) and o.get("ok"))
    return {"notified": sent, "total_attempted": len(tasks), "skipped": False}
