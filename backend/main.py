"""FastAPI REST API Server for UptimePulse."""

import asyncio
from contextlib import asynccontextmanager
import csv
from datetime import datetime, timedelta, timezone
import hmac
import html
import io
import json
import os
import re
import secrets
from typing import Optional
import aiosqlite
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
import yaml

from ai_engine import (
    VALID_AI_PROVIDERS,
    analyze_incident,
    answer_ops_question,
    detect_latency_anomaly,
    generate_weekly_digest,
    get_ai_settings,
    parse_natural_language_monitor,
)
from analytics import generate_sla_report, get_daily_bars, get_monitor_metrics, prune_old_ping_logs
from database import get_db, init_db, now_iso
from notifier import ALL_ALERT_CHANNELS, dispatch_alert, get_alert_settings, notify_status_subscribers
from security import (
    create_access_token,
    ensure_auth_bootstrap,
    extract_token_from_request,
    get_auth_config,
    hash_password,
    mask_secret,
    require_admin_if_enabled,
    resolve_secret_update,
    verify_access_token,
    verify_password,
)
from worker import (
    apply_check_outcome,
    is_in_maintenance,
    maybe_send_weekly_digest,
    ping_single_monitor,
    process_remote_probe_report,
    worker_loop,
)

STATIC_DIR = os.environ.get(
    "UPTIME_STATIC_DIR",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize database tables, auth bootstrap, and launch background pinger
    await init_db()
    await ensure_auth_bootstrap()
    worker_task = asyncio.create_task(worker_loop())
    yield
    # Shutdown: cancel background worker
    worker_task.cancel()
    try:
        await worker_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="UptimePulse API", version="2.0.0", lifespan=lifespan)

_raw_origins = os.environ.get("UPTIME_CORS_ORIGINS", "*").strip()
_cors_origins = [o.strip() for o in _raw_origins.split(",") if o.strip()] if _raw_origins != "*" else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

admin_router = APIRouter(dependencies=[Depends(require_admin_if_enabled)])


class MonitorCreate(BaseModel):
    name: str
    url: str = ""
    interval_seconds: Optional[int] = 60
    monitor_type: Optional[str] = "HTTP"
    http_method: Optional[str] = "GET"
    headers_json: Optional[str] = "{}"
    expected_status: Optional[str] = "200-399"
    keyword: Optional[str] = ""
    keyword_invert: Optional[bool] = False
    verify_ssl: Optional[bool] = False
    failure_threshold: Optional[int] = 2
    ssl_alert_threshold_days: Optional[int] = 14
    alert_channels: Optional[list[str]] = None
    maintenance_mode: Optional[bool] = False
    maintenance_until: Optional[str] = None
    heartbeat_grace_seconds: Optional[int] = 60
    json_path: Optional[str] = ""
    json_expected_value: Optional[str] = ""
    expected_headers_json: Optional[str] = "{}"
    max_latency_ms: Optional[int] = None
    workflow_steps_json: Optional[str] = "[]"
    consensus_regions: Optional[int] = 1
    group_name: Optional[str] = ""
    tags: Optional[list[str]] = None
    sla_target_pct: Optional[float] = 99.9


class MonitorUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    interval_seconds: Optional[int] = None
    monitor_type: Optional[str] = None
    http_method: Optional[str] = None
    headers_json: Optional[str] = None
    expected_status: Optional[str] = None
    keyword: Optional[str] = None
    keyword_invert: Optional[bool] = None
    verify_ssl: Optional[bool] = None
    failure_threshold: Optional[int] = None
    ssl_alert_threshold_days: Optional[int] = None
    alert_channels: Optional[list[str]] = None
    maintenance_mode: Optional[bool] = None
    maintenance_until: Optional[str] = None
    heartbeat_grace_seconds: Optional[int] = None
    json_path: Optional[str] = None
    json_expected_value: Optional[str] = None
    expected_headers_json: Optional[str] = None
    max_latency_ms: Optional[int] = None
    workflow_steps_json: Optional[str] = None
    consensus_regions: Optional[int] = None
    group_name: Optional[str] = None
    tags: Optional[list[str]] = None
    sla_target_pct: Optional[float] = None


class YamlImportRequest(BaseModel):
    yaml_content: str
    mode: Optional[str] = "upsert"


class ProbeAgentCreate(BaseModel):
    name: str
    region: str


class ProbeReportPayload(BaseModel):
    monitor_id: int
    is_up: bool
    status_code: int = 0
    latency_ms: int = 0
    error_message: Optional[str] = None
    region: Optional[str] = None


class MaintenanceToggle(BaseModel):
    enabled: bool
    duration_minutes: Optional[int] = None


class AlertSettingsUpdate(BaseModel):
    discord_webhook_url: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    slack_webhook_url: Optional[str] = None
    generic_webhook_url: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    smtp_to_email: Optional[str] = None
    smtp_use_tls: Optional[bool] = None
    alert_cooldown_seconds: Optional[int] = None
    escalation_enabled: Optional[bool] = None
    escalation_delay_minutes: Optional[int] = None
    escalation_channels: Optional[list[str]] = None
    notify_on_recovery: Optional[bool] = None
    enabled: Optional[bool] = None


class IncidentAcknowledgeRequest(BaseModel):
    acked_by: Optional[str] = "admin"


class IncidentUpdateCreate(BaseModel):
    status: str
    message: str
    author: Optional[str] = "admin"


class StatusSettingsUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    accent_color: Optional[str] = None
    logo_url: Optional[str] = None


class StatusSubscribeRequest(BaseModel):
    channel: str
    target: str


class StatusUnsubscribeRequest(BaseModel):
    token: str


class AISettingsUpdate(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    anomaly_z_threshold: Optional[float] = None
    proactive_anomaly_alerts: Optional[bool] = None
    anomaly_consecutive_threshold: Optional[int] = None
    weekly_digest_enabled: Optional[bool] = None


class AIChatRequest(BaseModel):
    question: str


class AIParseMonitorRequest(BaseModel):
    prompt: str


class LoginRequest(BaseModel):
    username: Optional[str] = "admin"
    password: str


class PasswordUpdateRequest(BaseModel):
    current_password: Optional[str] = None
    new_password: str


def _mask_alert_settings(settings: dict) -> dict:
    masked = dict(settings)
    for key in (
        "discord_webhook_url",
        "telegram_bot_token",
        "slack_webhook_url",
        "generic_webhook_url",
        "smtp_password",
    ):
        masked[key] = mask_secret(masked.get(key))
    return masked


def _mask_ai_settings(settings: dict) -> dict:
    masked = dict(settings)
    masked["api_key"] = mask_secret(masked.get("api_key"))
    return masked


def _normalize_monitor_type(raw_type: Optional[str]) -> str:
    val = (raw_type or "HTTP").strip().upper()
    if val not in {"HTTP", "TCP", "DNS", "PUSH", "WORKFLOW"}:
        raise HTTPException(status_code=400, detail="monitor_type must be HTTP, TCP, DNS, PUSH, or WORKFLOW")
    return val


def _normalize_http_method(raw_method: Optional[str]) -> str:
    val = (raw_method or "GET").strip().upper()
    if val not in {"GET", "HEAD", "POST"}:
        raise HTTPException(status_code=400, detail="http_method must be GET, HEAD, or POST")
    return val


def _normalize_target(raw_target: str, monitor_type: str, first_step_url: Optional[str] = None) -> str:
    """Normalizes target URL/host according to monitor_type."""
    target = (raw_target or "").strip()
    if monitor_type == "PUSH":
        return target or "push://heartbeat"
    if monitor_type == "WORKFLOW":
        candidate = target or (first_step_url or "").strip() or "workflow://chained"
        return candidate
    if monitor_type == "HTTP" and not (target.startswith("http://") or target.startswith("https://")):
        target = "https://" + target
    return target


def _validate_workflow_steps_json(raw_json: Optional[str], required: bool = False) -> tuple[str, Optional[str]]:
    """Validates workflow_steps_json and returns normalized JSON and first step URL."""
    if raw_json is None or not raw_json.strip():
        steps: list[dict] = []
    else:
        try:
            parsed = json.loads(raw_json)
        except Exception:
            raise HTTPException(status_code=400, detail="workflow_steps_json must be valid JSON")
        if not isinstance(parsed, list):
            raise HTTPException(status_code=400, detail="workflow_steps_json must be a JSON array")
        steps = parsed

    if required and len(steps) == 0:
        raise HTTPException(status_code=400, detail="WORKFLOW monitor requires at least one step")

    allowed_methods = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}
    normalized: list[dict] = []
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise HTTPException(status_code=400, detail=f"Workflow step {idx} must be an object")
        step_url = str(step.get("url") or "").strip()
        if required and not step_url:
            raise HTTPException(status_code=400, detail=f"Workflow step {idx} requires a URL")
        method = str(step.get("method") or "GET").strip().upper()
        if method not in allowed_methods:
            raise HTTPException(status_code=400, detail=f"Workflow step {idx} has unsupported HTTP method {method}")
        headers = step.get("headers") if isinstance(step.get("headers"), dict) else {}
        normalized.append(
            {
                "name": str(step.get("name") or f"Step {idx}").strip(),
                "method": method,
                "url": step_url,
                "headers": {str(k): str(v) for k, v in headers.items() if k},
                "body": "" if step.get("body") is None else str(step.get("body")),
                "expected_status": str(step.get("expected_status") or "200-399").strip() or "200-399",
                "json_path": str(step.get("json_path") or "").strip(),
                "json_expected_value": str(step.get("json_expected_value") or "").strip(),
                "extract_var": str(step.get("extract_var") or "").strip(),
                "extract_from": str(step.get("extract_from") or "").strip(),
            }
        )

    first_url = normalized[0]["url"] if normalized else None
    return json.dumps(normalized), first_url


def _clamp_consensus_regions(val: Optional[int], default: int = 1) -> int:
    """Clamps multi-region consensus requirement between 1 and 10."""
    return max(1, min(val if val is not None else default, 10))


def _validate_headers_json(raw_json: Optional[str]) -> str:
    if raw_json is None or not raw_json.strip():
        return "{}"
    try:
        parsed = json.loads(raw_json)
    except Exception:
        raise HTTPException(status_code=400, detail="headers_json must be valid JSON")
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="headers_json must be a JSON object")
    return json.dumps(parsed)


def _clamp_interval(interval: Optional[int], default: int = 60) -> int:
    """Clamps monitor check frequency between 10s and 3600s."""
    return max(10, min(interval or default, 3600))


def _clamp_threshold(val: Optional[int], default: int = 2) -> int:
    """Clamps consecutive failure threshold between 1 and 10."""
    return max(1, min(val if val is not None else default, 10))


def _clamp_ssl_days(val: Optional[int], default: int = 14) -> int:
    """Clamps SSL alert threshold days between 0 and 90."""
    return max(0, min(val if val is not None else default, 90))


def _clamp_grace_seconds(val: Optional[int], default: int = 60) -> int:
    """Clamps PUSH heartbeat grace window between 0 and 86400s."""
    return max(0, min(val if val is not None else default, 86400))


def _normalize_max_latency(val: Optional[int]) -> Optional[int]:
    if val is None or val <= 0:
        return None
    return max(10, min(int(val), 60000))


def _normalize_alert_channels(channels: Optional[list[str]]) -> str:
    """Validates and serializes monitor alert_channels list."""
    if channels is None:
        return json.dumps(list(ALL_ALERT_CHANNELS))
    valid = [ch.strip().lower() for ch in channels if ch and ch.strip().lower() in ALL_ALERT_CHANNELS]
    return json.dumps(valid)


def _clamp_sla_target(val: Optional[float], default: float = 99.9) -> float:
    """Clamps SLA target percentage between 50.0 and 100.0."""
    if val is None:
        return round(default, 3)
    return round(max(50.0, min(float(val), 100.0)), 3)


def _normalize_group_name(raw_group: Optional[str]) -> str:
    return (raw_group or "").strip()[:60]


def _normalize_tags(tags: Optional[list[str]]) -> str:
    if tags is None:
        return "[]"
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in tags:
        t = (raw or "").strip()[:32]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            cleaned.append(t)
        if len(cleaned) >= 20:
            break
    return json.dumps(cleaned)


async def _get_status_settings(db: aiosqlite.Connection) -> dict:
    db.row_factory = aiosqlite.Row
    c = await db.execute("SELECT title, description, accent_color, logo_url, updated_at FROM status_settings WHERE id = 1")
    row = await c.fetchone()
    if not row:
        return {
            "title": "UptimePulse Status",
            "description": "Real-Time Public Service Health",
            "accent_color": "#10b981",
            "logo_url": "",
            "updated_at": None,
        }
    return dict(row)


def _render_status_badge_svg(label: str, right_text: str, color_hex: str) -> str:
    safe_label = html.escape(label)
    safe_right = html.escape(right_text)
    left_width = max(56, len(label) * 7 + 16)
    right_width = max(68, len(right_text) * 7 + 16)
    total_width = left_width + right_width
    left_x = left_width / 2
    right_x = left_width + right_width / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_width}" height="20" role="img" '
        f'aria-label="{safe_label}: {safe_right}">'
        f'<linearGradient id="s" x2="0" y2="100%">'
        f'<stop offset="0" stop-color="#bbb" stop-opacity=".1"/>'
        f'<stop offset="1" stop-opacity=".1"/>'
        f'</linearGradient>'
        f'<clipPath id="r"><rect width="{total_width}" height="20" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)">'
        f'<rect width="{left_width}" height="20" fill="#1e293b"/>'
        f'<rect x="{left_width}" width="{right_width}" height="20" fill="{color_hex}"/>'
        f'<rect width="{total_width}" height="20" fill="url(#s)"/>'
        f'</g>'
        f'<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        f'text-rendering="geometricPrecision" font-size="11">'
        f'<text x="{left_x:.1f}" y="14" fill="#010101" fill-opacity=".3">{safe_label}</text>'
        f'<text x="{left_x:.1f}" y="13">{safe_label}</text>'
        f'<text x="{right_x:.1f}" y="14" fill="#010101" fill-opacity=".3">{safe_right}</text>'
        f'<text x="{right_x:.1f}" y="13">{safe_right}</text>'
        f'</g></svg>'
    )


async def _hydrate_monitor(db: aiosqlite.Connection, row: aiosqlite.Row, z_threshold: float = 2.5) -> dict:
    """Converts a monitor DB row into a dict with uptime windows, percentiles, anomaly check, and parsed fields."""
    m = dict(row)
    metrics = await get_monitor_metrics(db, m["id"])
    m.update(metrics)
    m["anomaly"] = await detect_latency_anomaly(db, m["id"], z_threshold=z_threshold)
    m["maintenance_mode"] = bool(m.get("maintenance_mode"))
    m["consensus_regions"] = max(1, int(m.get("consensus_regions") or 1))
    m["group_name"] = m.get("group_name") or ""
    try:
        parsed_tags = json.loads(m.get("tags_json") or "[]")
        m["tags"] = parsed_tags if isinstance(parsed_tags, list) else []
    except Exception:
        m["tags"] = []
    try:
        parsed_channels = json.loads(m.get("alert_channels_json") or "[]")
        m["alert_channels"] = parsed_channels if isinstance(parsed_channels, list) else list(ALL_ALERT_CHANNELS)
    except Exception:
        m["alert_channels"] = list(ALL_ALERT_CHANNELS)
    try:
        parsed_steps = json.loads(m.get("workflow_steps_json") or "[]")
        m["workflow_steps"] = parsed_steps if isinstance(parsed_steps, list) else []
    except Exception:
        m["workflow_steps"] = []

    c_rep = await db.execute(
        """
        SELECT region, is_up, status_code, latency_ms, error_message, reported_at
        FROM probe_reports
        WHERE monitor_id = ?
        ORDER BY region ASC
        """,
        (m["id"],),
    )
    m["probe_reports"] = [
        {
            "region": r["region"],
            "is_up": bool(r["is_up"]),
            "status_code": r["status_code"],
            "latency_ms": r["latency_ms"],
            "error_message": r["error_message"],
            "reported_at": r["reported_at"],
        }
        for r in await c_rep.fetchall()
    ]
    return m


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "app": "UptimePulse"}


@app.get("/api/auth/status")
async def auth_status(request: Request):
    cfg = await get_auth_config()
    auth_required = bool(cfg.get("password_hash"))
    authenticated = True
    if auth_required:
        token = extract_token_from_request(request)
        authenticated = verify_access_token(token or "", cfg.get("token_secret") or "") is not None
    return {
        "auth_required": auth_required,
        "authenticated": authenticated,
        "username": cfg.get("username") or "admin",
    }


@app.post("/api/auth/login")
async def login(payload: LoginRequest, response: Response):
    cfg = await get_auth_config()
    if not cfg.get("password_hash"):
        return {"ok": True, "auth_required": False, "token": None}

    username = (payload.username or "admin").strip()
    if username != (cfg.get("username") or "admin") or not verify_password(
        payload.password, cfg["password_hash"], cfg["password_salt"]
    ):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_access_token(username, cfg["token_secret"])
    response.set_cookie(
        key="uptime_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=7 * 86400,
    )
    return {"ok": True, "auth_required": True, "token": token, "username": username}


@app.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie("uptime_token")
    return {"ok": True}


@admin_router.post("/api/auth/password")
async def update_admin_password(payload: PasswordUpdateRequest):
    cfg = await get_auth_config()
    if cfg.get("password_hash"):
        if not payload.current_password or not verify_password(
            payload.current_password, cfg["password_hash"], cfg["password_salt"]
        ):
            raise HTTPException(status_code=401, detail="Current password is incorrect")

    new_pw = payload.new_password.strip()
    async with get_db() as db:
        if not new_pw:
            # Disable auth if new_password is empty
            await db.execute(
                "UPDATE auth_config SET password_hash = '', password_salt = '', updated_at = ? WHERE id = 1",
                (now_iso(),),
            )
            await db.commit()
            return {"ok": True, "auth_required": False}

        if len(new_pw) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

        pw_hash, pw_salt = hash_password(new_pw)
        await db.execute(
            "UPDATE auth_config SET password_hash = ?, password_salt = ?, updated_at = ? WHERE id = 1",
            (pw_hash, pw_salt, now_iso()),
        )
        await db.commit()

    token = create_access_token(cfg.get("username") or "admin", cfg["token_secret"])
    return {"ok": True, "auth_required": True, "token": token}


@admin_router.get("/api/summary")
async def get_summary():
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT COUNT(*) as total FROM monitors")
        total = (await c.fetchone())["total"]

        c = await db.execute("SELECT COUNT(*) as count FROM monitors WHERE status = 'UP'")
        up = (await c.fetchone())["count"]

        c = await db.execute("SELECT COUNT(*) as count FROM monitors WHERE status = 'DOWN'")
        down = (await c.fetchone())["count"]

        c = await db.execute("SELECT COUNT(*) as count FROM monitors WHERE status = 'DEGRADED'")
        degraded = (await c.fetchone())["count"]

        c = await db.execute("SELECT COUNT(*) as count FROM monitors WHERE status = 'MAINTENANCE'")
        maintenance = (await c.fetchone())["count"]

        c = await db.execute("SELECT AVG(last_latency_ms) as avg_latency FROM monitors WHERE last_latency_ms IS NOT NULL AND status = 'UP'")
        avg_row = await c.fetchone()
        avg_latency = int(avg_row["avg_latency"]) if avg_row and avg_row["avg_latency"] else 0

        c = await db.execute("SELECT COUNT(*) as open_incidents FROM incidents WHERE resolved_at IS NULL")
        open_incidents = (await c.fetchone())["open_incidents"]

        return {
            "total_monitors": total,
            "monitors_up": up,
            "monitors_degraded": degraded,
            "monitors_maintenance": maintenance,
            "monitors_down": down,
            "avg_latency_ms": avg_latency,
            "active_incidents": open_incidents,
        }


@admin_router.get("/api/monitors")
async def list_monitors():
    ai_cfg = await get_ai_settings()
    z_thresh = float(ai_cfg.get("anomaly_z_threshold") or 2.5)
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors ORDER BY created_at DESC")
        rows = await c.fetchall()
        return [await _hydrate_monitor(db, r, z_threshold=z_thresh) for r in rows]


@admin_router.post("/api/monitors", status_code=status.HTTP_201_CREATED)
async def create_monitor(payload: MonitorCreate):
    monitor_type = _normalize_monitor_type(payload.monitor_type)
    workflow_steps_json, first_step_url = _validate_workflow_steps_json(
        payload.workflow_steps_json,
        required=(monitor_type == "WORKFLOW"),
    )
    url = _normalize_target(payload.url, monitor_type, first_step_url=first_step_url)
    name = payload.name.strip() or url
    interval = _clamp_interval(payload.interval_seconds)
    http_method = _normalize_http_method(payload.http_method)
    headers_json = _validate_headers_json(payload.headers_json)
    expected_headers_json = _validate_headers_json(payload.expected_headers_json)
    expected_status = (payload.expected_status or "200-399").strip() or "200-399"
    keyword = (payload.keyword or "").strip()
    keyword_invert = int(bool(payload.keyword_invert))
    verify_ssl = int(bool(payload.verify_ssl))
    failure_threshold = _clamp_threshold(payload.failure_threshold, 2)
    ssl_alert_threshold_days = _clamp_ssl_days(payload.ssl_alert_threshold_days, 14)
    alert_channels_json = _normalize_alert_channels(payload.alert_channels)
    maintenance_mode = int(bool(payload.maintenance_mode))
    maintenance_until = (payload.maintenance_until or "").strip() or None
    heartbeat_grace_seconds = _clamp_grace_seconds(payload.heartbeat_grace_seconds, 60)
    json_path = (payload.json_path or "").strip()
    json_expected_value = (payload.json_expected_value or "").strip()
    max_latency_ms = _normalize_max_latency(payload.max_latency_ms)
    consensus_regions = _clamp_consensus_regions(payload.consensus_regions, 1)
    group_name = _normalize_group_name(payload.group_name)
    tags_json = _normalize_tags(payload.tags)
    sla_target_pct = _clamp_sla_target(payload.sla_target_pct, 99.9)
    push_token = secrets.token_urlsafe(16) if monitor_type == "PUSH" else None
    initial_status = "MAINTENANCE" if (maintenance_mode or maintenance_until) else "PENDING"
    now = now_iso()

    async with get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO monitors (
                name, url, interval_seconds, status, created_at,
                monitor_type, http_method, headers_json, expected_status,
                keyword, keyword_invert, verify_ssl, failure_threshold,
                consecutive_failures, ssl_alert_threshold_days,
                alert_channels_json, maintenance_mode, maintenance_until,
                push_token, heartbeat_grace_seconds, json_path,
                json_expected_value, expected_headers_json, max_latency_ms,
                workflow_steps_json, consensus_regions, group_name, tags_json, sla_target_pct
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                url,
                interval,
                initial_status,
                now,
                monitor_type,
                http_method,
                headers_json,
                expected_status,
                keyword,
                keyword_invert,
                verify_ssl,
                failure_threshold,
                ssl_alert_threshold_days,
                alert_channels_json,
                maintenance_mode,
                maintenance_until,
                push_token,
                heartbeat_grace_seconds,
                json_path,
                json_expected_value,
                expected_headers_json,
                max_latency_ms,
                workflow_steps_json,
                consensus_regions,
                group_name,
                tags_json,
                sla_target_pct,
            ),
        )
        await db.commit()
        monitor_id = cursor.lastrowid

    # Trigger immediate ping in background for active probes (PUSH waits for incoming ping)
    if initial_status != "MAINTENANCE" and monitor_type != "PUSH":
        asyncio.create_task(ping_single_monitor(monitor_id))

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        return await _hydrate_monitor(db, await c.fetchone())


@admin_router.get("/api/monitors/export/yaml")
async def export_monitors_yaml(download: bool = False):
    """Exports all monitor configurations as declarative YAML for Monitoring-as-Code."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors ORDER BY id ASC")
        rows = [dict(r) for r in await c.fetchall()]

    exported = []
    for r in rows:
        try:
            headers = json.loads(r.get("headers_json") or "{}")
            if not isinstance(headers, dict):
                headers = {}
        except Exception:
            headers = {}
        try:
            expected_headers = json.loads(r.get("expected_headers_json") or "{}")
            if not isinstance(expected_headers, dict):
                expected_headers = {}
        except Exception:
            expected_headers = {}
        try:
            workflow_steps = json.loads(r.get("workflow_steps_json") or "[]")
            if not isinstance(workflow_steps, list):
                workflow_steps = []
        except Exception:
            workflow_steps = []
        try:
            tags = json.loads(r.get("tags_json") or "[]")
            if not isinstance(tags, list):
                tags = []
        except Exception:
            tags = []
        try:
            channels = json.loads(r.get("alert_channels_json") or "[]")
            if not isinstance(channels, list):
                channels = list(ALL_ALERT_CHANNELS)
        except Exception:
            channels = list(ALL_ALERT_CHANNELS)

        item = {
            "name": r["name"],
            "url": r["url"],
            "monitor_type": r.get("monitor_type") or "HTTP",
            "interval_seconds": int(r.get("interval_seconds") or 60),
            "http_method": r.get("http_method") or "GET",
            "expected_status": r.get("expected_status") or "200-399",
            "failure_threshold": int(r.get("failure_threshold") or 2),
            "verify_ssl": bool(r.get("verify_ssl")),
            "ssl_alert_threshold_days": int(r["ssl_alert_threshold_days"]) if r.get("ssl_alert_threshold_days") is not None else 14,
            "consensus_regions": max(1, int(r.get("consensus_regions") or 1)),
            "sla_target_pct": float(r.get("sla_target_pct") or 99.9),
            "alert_channels": channels,
        }
        if r.get("group_name"):
            item["group_name"] = r["group_name"]
        if tags:
            item["tags"] = tags
        if headers:
            item["headers"] = headers
        if r.get("keyword"):
            item["keyword"] = r["keyword"]
            if r.get("keyword_invert"):
                item["keyword_invert"] = True
        if r.get("json_path"):
            item["json_path"] = r["json_path"]
            item["json_expected_value"] = r.get("json_expected_value") or ""
        if expected_headers:
            item["expected_headers"] = expected_headers
        if r.get("max_latency_ms") is not None:
            item["max_latency_ms"] = int(r["max_latency_ms"])
        if (r.get("monitor_type") or "HTTP").upper() == "PUSH":
            item["heartbeat_grace_seconds"] = int(r.get("heartbeat_grace_seconds") or 60)
        if workflow_steps:
            item["workflow_steps"] = workflow_steps
        exported.append(item)

    yaml_text = yaml.safe_dump({"version": 1, "monitors": exported}, sort_keys=False, allow_unicode=True)
    headers_resp = {"Content-Disposition": 'attachment; filename="monitors.yaml"'} if download else {}
    return Response(content=yaml_text, media_type="application/x-yaml", headers=headers_resp)


@admin_router.post("/api/monitors/import/yaml")
async def import_monitors_yaml(payload: YamlImportRequest):
    """Imports or syncs monitors from declarative YAML (mode='upsert' or 'sync')."""
    mode = (payload.mode or "upsert").strip().lower()
    if mode not in {"upsert", "sync"}:
        raise HTTPException(status_code=400, detail="mode must be 'upsert' or 'sync'")

    try:
        parsed = yaml.safe_load(payload.yaml_content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid YAML syntax: {exc}")

    if isinstance(parsed, dict):
        raw_monitors = parsed.get("monitors")
    elif isinstance(parsed, list):
        raw_monitors = parsed
    else:
        raw_monitors = None

    if not isinstance(raw_monitors, list):
        raise HTTPException(status_code=400, detail="YAML must contain a 'monitors' list or top-level array")

    normalized_entries: list[dict] = []
    seen_names: set[str] = set()
    for idx, entry in enumerate(raw_monitors, start=1):
        if not isinstance(entry, dict):
            raise HTTPException(status_code=400, detail=f"Monitor #{idx} must be a YAML mapping")
        m_type = _normalize_monitor_type(entry.get("monitor_type") or "HTTP")
        steps_val = entry.get("workflow_steps") if entry.get("workflow_steps") is not None else entry.get("workflow_steps_json")
        raw_steps_json = json.dumps(steps_val) if isinstance(steps_val, list) else (str(steps_val) if steps_val else "[]")
        wf_json, first_step_url = _validate_workflow_steps_json(raw_steps_json, required=(m_type == "WORKFLOW"))

        raw_url = str(entry.get("url") or "")
        url = _normalize_target(raw_url, m_type, first_step_url=first_step_url)
        name = str(entry.get("name") or url).strip()
        if not name:
            raise HTTPException(status_code=400, detail=f"Monitor #{idx} requires a name or url")
        if name.lower() in seen_names:
            raise HTTPException(status_code=400, detail=f"Duplicate monitor name '{name}' in YAML")
        seen_names.add(name.lower())

        headers_val = entry.get("headers") if entry.get("headers") is not None else entry.get("headers_json")
        headers_json = _validate_headers_json(json.dumps(headers_val) if isinstance(headers_val, dict) else (str(headers_val) if headers_val else "{}"))
        exp_headers_val = entry.get("expected_headers") if entry.get("expected_headers") is not None else entry.get("expected_headers_json")
        exp_headers_json = _validate_headers_json(json.dumps(exp_headers_val) if isinstance(exp_headers_val, dict) else (str(exp_headers_val) if exp_headers_val else "{}"))

        tags_raw = entry.get("tags")
        tags_list = [str(t) for t in tags_raw] if isinstance(tags_raw, list) else []
        channels_raw = entry.get("alert_channels")
        channels_list = [str(c) for c in channels_raw] if isinstance(channels_raw, list) else None

        normalized_entries.append(
            {
                "name": name,
                "url": url,
                "interval_seconds": _clamp_interval(entry.get("interval_seconds"), 60),
                "monitor_type": m_type,
                "http_method": _normalize_http_method(entry.get("http_method")),
                "headers_json": headers_json,
                "expected_status": str(entry.get("expected_status") or "200-399").strip() or "200-399",
                "keyword": str(entry.get("keyword") or "").strip(),
                "keyword_invert": int(bool(entry.get("keyword_invert", False))),
                "verify_ssl": int(bool(entry.get("verify_ssl", False))),
                "failure_threshold": _clamp_threshold(entry.get("failure_threshold"), 2),
                "ssl_alert_threshold_days": _clamp_ssl_days(entry.get("ssl_alert_threshold_days"), 14),
                "alert_channels_json": _normalize_alert_channels(channels_list),
                "heartbeat_grace_seconds": _clamp_grace_seconds(entry.get("heartbeat_grace_seconds"), 60),
                "json_path": str(entry.get("json_path") or "").strip(),
                "json_expected_value": str(entry.get("json_expected_value") or "").strip(),
                "expected_headers_json": exp_headers_json,
                "max_latency_ms": _normalize_max_latency(entry.get("max_latency_ms")),
                "workflow_steps_json": wf_json,
                "consensus_regions": _clamp_consensus_regions(entry.get("consensus_regions"), 1),
                "group_name": _normalize_group_name(entry.get("group_name")),
                "tags_json": _normalize_tags(tags_list),
                "sla_target_pct": _clamp_sla_target(entry.get("sla_target_pct"), 99.9),
            }
        )

    created_count = 0
    updated_count = 0
    deleted_count = 0
    now = now_iso()

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c_existing = await db.execute("SELECT id, name, monitor_type, push_token FROM monitors")
        existing_rows = [dict(r) for r in await c_existing.fetchall()]
        by_name = {r["name"].strip().lower(): r for r in existing_rows}

        kept_ids: set[int] = set()
        for item in normalized_entries:
            match = by_name.get(item["name"].lower())
            if match:
                mid = match["id"]
                kept_ids.add(mid)
                push_token = match["push_token"] or (secrets.token_urlsafe(16) if item["monitor_type"] == "PUSH" else None)
                await db.execute(
                    """
                    UPDATE monitors
                    SET name = ?, url = ?, interval_seconds = ?, monitor_type = ?,
                        http_method = ?, headers_json = ?, expected_status = ?, keyword = ?,
                        keyword_invert = ?, verify_ssl = ?, failure_threshold = ?,
                        ssl_alert_threshold_days = ?, alert_channels_json = ?, push_token = ?,
                        heartbeat_grace_seconds = ?, json_path = ?, json_expected_value = ?,
                        expected_headers_json = ?, max_latency_ms = ?, workflow_steps_json = ?,
                        consensus_regions = ?, group_name = ?, tags_json = ?, sla_target_pct = ?
                    WHERE id = ?
                    """,
                    (
                        item["name"],
                        item["url"],
                        item["interval_seconds"],
                        item["monitor_type"],
                        item["http_method"],
                        item["headers_json"],
                        item["expected_status"],
                        item["keyword"],
                        item["keyword_invert"],
                        item["verify_ssl"],
                        item["failure_threshold"],
                        item["ssl_alert_threshold_days"],
                        item["alert_channels_json"],
                        push_token,
                        item["heartbeat_grace_seconds"],
                        item["json_path"],
                        item["json_expected_value"],
                        item["expected_headers_json"],
                        item["max_latency_ms"],
                        item["workflow_steps_json"],
                        item["consensus_regions"],
                        item["group_name"],
                        item["tags_json"],
                        item["sla_target_pct"],
                        mid,
                    ),
                )
                updated_count += 1
            else:
                push_token = secrets.token_urlsafe(16) if item["monitor_type"] == "PUSH" else None
                cur = await db.execute(
                    """
                    INSERT INTO monitors (
                        name, url, interval_seconds, status, created_at,
                        monitor_type, http_method, headers_json, expected_status,
                        keyword, keyword_invert, verify_ssl, failure_threshold,
                        consecutive_failures, ssl_alert_threshold_days,
                        alert_channels_json, push_token, heartbeat_grace_seconds, json_path,
                        json_expected_value, expected_headers_json, max_latency_ms,
                        workflow_steps_json, consensus_regions, group_name, tags_json, sla_target_pct
                    )
                    VALUES (?, ?, ?, 'PENDING', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["name"],
                        item["url"],
                        item["interval_seconds"],
                        now,
                        item["monitor_type"],
                        item["http_method"],
                        item["headers_json"],
                        item["expected_status"],
                        item["keyword"],
                        item["keyword_invert"],
                        item["verify_ssl"],
                        item["failure_threshold"],
                        item["ssl_alert_threshold_days"],
                        item["alert_channels_json"],
                        push_token,
                        item["heartbeat_grace_seconds"],
                        item["json_path"],
                        item["json_expected_value"],
                        item["expected_headers_json"],
                        item["max_latency_ms"],
                        item["workflow_steps_json"],
                        item["consensus_regions"],
                        item["group_name"],
                        item["tags_json"],
                        item["sla_target_pct"],
                    ),
                )
                kept_ids.add(cur.lastrowid)
                created_count += 1

        if mode == "sync":
            to_delete = [r["id"] for r in existing_rows if r["id"] not in kept_ids]
            if to_delete:
                placeholders = ",".join("?" for _ in to_delete)
                cur_del = await db.execute(f"DELETE FROM monitors WHERE id IN ({placeholders})", tuple(to_delete))
                deleted_count = cur_del.rowcount or len(to_delete)

        await db.commit()

    return {
        "ok": True,
        "mode": mode,
        "created": created_count,
        "updated": updated_count,
        "deleted": deleted_count,
        "total": len(normalized_entries),
    }


@admin_router.get("/api/reports/sla")
async def get_sla_report(
    days: int = 30,
    target_pct: Optional[float] = None,
    format: str = "json",
):
    """Generates monthly/windowed SLA compliance report comparing target uptime vs actual uptime, MTTR, and incidents."""
    fmt = format.strip().lower()
    if fmt not in {"json", "csv"}:
        raise HTTPException(status_code=400, detail="format must be 'json' or 'csv'")

    async with get_db() as db:
        report = await generate_sla_report(db, days=days, target_pct_override=target_pct)

    if fmt == "json":
        return report

    fieldnames = [
        "monitor_id",
        "name",
        "url",
        "monitor_type",
        "group_name",
        "status",
        "target_sla_pct",
        "actual_uptime_pct",
        "sla_delta_pct",
        "sla_met",
        "total_checks",
        "failed_checks",
        "avg_latency_ms",
        "p95_latency_ms",
        "incident_count",
        "total_downtime_seconds",
        "mttr_seconds",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(report["services"])
    filename = f"uptimepulse-sla-report-{report['window_days']}d.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@admin_router.get("/api/monitors/{monitor_id}")
async def get_monitor(monitor_id: int):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        m = await c.fetchone()
        if not m:
            raise HTTPException(status_code=404, detail="Monitor not found")
        return await _hydrate_monitor(db, m)


@admin_router.put("/api/monitors/{monitor_id}")
@admin_router.patch("/api/monitors/{monitor_id}")
async def update_monitor(monitor_id: int, payload: MonitorUpdate):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        existing = await c.fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Monitor not found")

        new_type = _normalize_monitor_type(payload.monitor_type) if payload.monitor_type is not None else (existing["monitor_type"] or "HTTP")
        if payload.workflow_steps_json is not None:
            new_workflow_steps_json, first_step_url = _validate_workflow_steps_json(
                payload.workflow_steps_json,
                required=(new_type == "WORKFLOW"),
            )
        else:
            existing_steps = existing["workflow_steps_json"] or "[]"
            new_workflow_steps_json, first_step_url = _validate_workflow_steps_json(
                existing_steps,
                required=(new_type == "WORKFLOW"),
            )
        new_url = (
            _normalize_target(payload.url, new_type, first_step_url=first_step_url)
            if payload.url is not None and payload.url.strip()
            else _normalize_target(existing["url"], new_type, first_step_url=first_step_url)
        )
        new_name = payload.name.strip() if payload.name is not None and payload.name.strip() else existing["name"]
        new_interval = _clamp_interval(payload.interval_seconds, existing["interval_seconds"]) if payload.interval_seconds is not None else existing["interval_seconds"]
        new_method = _normalize_http_method(payload.http_method) if payload.http_method is not None else (existing["http_method"] or "GET")
        new_headers = _validate_headers_json(payload.headers_json) if payload.headers_json is not None else (existing["headers_json"] or "{}")
        new_expected_status = (payload.expected_status.strip() or "200-399") if payload.expected_status is not None else (existing["expected_status"] or "200-399")
        new_keyword = payload.keyword.strip() if payload.keyword is not None else (existing["keyword"] or "")
        new_keyword_invert = int(bool(payload.keyword_invert)) if payload.keyword_invert is not None else int(existing["keyword_invert"] or 0)
        new_verify_ssl = int(bool(payload.verify_ssl)) if payload.verify_ssl is not None else int(existing["verify_ssl"] or 0)
        new_failure_threshold = _clamp_threshold(payload.failure_threshold, existing["failure_threshold"] or 2) if payload.failure_threshold is not None else (existing["failure_threshold"] or 2)
        new_ssl_days = _clamp_ssl_days(payload.ssl_alert_threshold_days, existing["ssl_alert_threshold_days"] if existing["ssl_alert_threshold_days"] is not None else 14) if payload.ssl_alert_threshold_days is not None else (existing["ssl_alert_threshold_days"] if existing["ssl_alert_threshold_days"] is not None else 14)
        new_alert_channels_json = _normalize_alert_channels(payload.alert_channels) if payload.alert_channels is not None else (existing["alert_channels_json"] or json.dumps(list(ALL_ALERT_CHANNELS)))
        new_grace = _clamp_grace_seconds(payload.heartbeat_grace_seconds, existing["heartbeat_grace_seconds"] if existing["heartbeat_grace_seconds"] is not None else 60) if payload.heartbeat_grace_seconds is not None else (existing["heartbeat_grace_seconds"] if existing["heartbeat_grace_seconds"] is not None else 60)
        new_json_path = payload.json_path.strip() if payload.json_path is not None else (existing["json_path"] or "")
        new_json_expected = payload.json_expected_value.strip() if payload.json_expected_value is not None else (existing["json_expected_value"] or "")
        new_expected_headers = _validate_headers_json(payload.expected_headers_json) if payload.expected_headers_json is not None else (existing["expected_headers_json"] or "{}")
        new_max_latency = _normalize_max_latency(payload.max_latency_ms) if payload.max_latency_ms is not None else existing["max_latency_ms"]
        new_consensus_regions = _clamp_consensus_regions(
            payload.consensus_regions,
            existing["consensus_regions"] if existing["consensus_regions"] is not None else 1,
        ) if payload.consensus_regions is not None else (existing["consensus_regions"] if existing["consensus_regions"] is not None else 1)
        new_group_name = _normalize_group_name(payload.group_name) if payload.group_name is not None else (existing["group_name"] or "")
        new_tags_json = _normalize_tags(payload.tags) if payload.tags is not None else (existing["tags_json"] or "[]")
        new_sla_target = _clamp_sla_target(
            payload.sla_target_pct,
            float(existing["sla_target_pct"]) if existing["sla_target_pct"] is not None else 99.9,
        ) if payload.sla_target_pct is not None else (float(existing["sla_target_pct"]) if existing["sla_target_pct"] is not None else 99.9)
        new_push_token = existing["push_token"] or (secrets.token_urlsafe(16) if new_type == "PUSH" else None)

        target_changed = (new_url != existing["url"]) or (new_type != (existing["monitor_type"] or "HTTP"))
        assertions_changed = (
            new_method != (existing["http_method"] or "GET")
            or new_headers != (existing["headers_json"] or "{}")
            or new_expected_status != (existing["expected_status"] or "200-399")
            or new_keyword != (existing["keyword"] or "")
            or new_keyword_invert != int(existing["keyword_invert"] or 0)
            or new_verify_ssl != int(existing["verify_ssl"] or 0)
            or new_json_path != (existing["json_path"] or "")
            or new_json_expected != (existing["json_expected_value"] or "")
            or new_expected_headers != (existing["expected_headers_json"] or "{}")
            or new_max_latency != existing["max_latency_ms"]
            or new_workflow_steps_json != (existing["workflow_steps_json"] or "[]")
            or new_consensus_regions != (existing["consensus_regions"] or 1)
        )

        if target_changed:
            await db.execute(
                """
                UPDATE monitors
                SET name = ?, url = ?, interval_seconds = ?, status = 'PENDING',
                    consecutive_failures = 0,
                    ssl_issuer = NULL, ssl_expires_at = NULL, ssl_days_remaining = NULL,
                    last_ssl_alert_days = NULL,
                    monitor_type = ?, http_method = ?, headers_json = ?,
                    expected_status = ?, keyword = ?, keyword_invert = ?,
                    verify_ssl = ?, failure_threshold = ?, ssl_alert_threshold_days = ?,
                    alert_channels_json = ?, push_token = ?, heartbeat_grace_seconds = ?,
                    json_path = ?, json_expected_value = ?, expected_headers_json = ?, max_latency_ms = ?,
                    workflow_steps_json = ?, consensus_regions = ?, group_name = ?, tags_json = ?, sla_target_pct = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_url,
                    new_interval,
                    new_type,
                    new_method,
                    new_headers,
                    new_expected_status,
                    new_keyword,
                    new_keyword_invert,
                    new_verify_ssl,
                    new_failure_threshold,
                    new_ssl_days,
                    new_alert_channels_json,
                    new_push_token,
                    new_grace,
                    new_json_path,
                    new_json_expected,
                    new_expected_headers,
                    new_max_latency,
                    new_workflow_steps_json,
                    new_consensus_regions,
                    new_group_name,
                    new_tags_json,
                    new_sla_target,
                    monitor_id,
                ),
            )
        else:
            await db.execute(
                """
                UPDATE monitors
                SET name = ?, interval_seconds = ?,
                    http_method = ?, headers_json = ?,
                    expected_status = ?, keyword = ?, keyword_invert = ?,
                    verify_ssl = ?, failure_threshold = ?, ssl_alert_threshold_days = ?,
                    alert_channels_json = ?, push_token = ?, heartbeat_grace_seconds = ?,
                    json_path = ?, json_expected_value = ?, expected_headers_json = ?, max_latency_ms = ?,
                    workflow_steps_json = ?, consensus_regions = ?, group_name = ?, tags_json = ?, sla_target_pct = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_interval,
                    new_method,
                    new_headers,
                    new_expected_status,
                    new_keyword,
                    new_keyword_invert,
                    new_verify_ssl,
                    new_failure_threshold,
                    new_ssl_days,
                    new_alert_channels_json,
                    new_push_token,
                    new_grace,
                    new_json_path,
                    new_json_expected,
                    new_expected_headers,
                    new_max_latency,
                    new_workflow_steps_json,
                    new_consensus_regions,
                    new_group_name,
                    new_tags_json,
                    new_sla_target,
                    monitor_id,
                ),
            )
        await db.commit()

    if (target_changed or assertions_changed) and new_type != "PUSH":
        asyncio.create_task(ping_single_monitor(monitor_id))

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        return await _hydrate_monitor(db, await c.fetchone())


@admin_router.delete("/api/monitors/{monitor_id}")
async def delete_monitor(monitor_id: int):
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Monitor not found")
    return {"ok": True, "deleted_id": monitor_id}


@admin_router.post("/api/monitors/{monitor_id}/check")
async def trigger_check(monitor_id: int):
    async with get_db() as db:
        c = await db.execute("SELECT id FROM monitors WHERE id = ?", (monitor_id,))
        if not await c.fetchone():
            raise HTTPException(status_code=404, detail="Monitor not found")

    await ping_single_monitor(monitor_id)
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        m = await c.fetchone()
        return await _hydrate_monitor(db, m)


@admin_router.post("/api/monitors/{monitor_id}/maintenance")
async def set_monitor_maintenance(monitor_id: int, payload: MaintenanceToggle):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id FROM monitors WHERE id = ?", (monitor_id,))
        if not await c.fetchone():
            raise HTTPException(status_code=404, detail="Monitor not found")

        if payload.enabled:
            if payload.duration_minutes and payload.duration_minutes > 0:
                minutes = max(1, min(payload.duration_minutes, 10080))
                until_iso = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
                await db.execute(
                    """
                    UPDATE monitors
                    SET maintenance_mode = 0, maintenance_until = ?, status = 'MAINTENANCE', consecutive_failures = 0
                    WHERE id = ?
                    """,
                    (until_iso, monitor_id),
                )
            else:
                await db.execute(
                    """
                    UPDATE monitors
                    SET maintenance_mode = 1, maintenance_until = NULL, status = 'MAINTENANCE', consecutive_failures = 0
                    WHERE id = ?
                    """,
                    (monitor_id,),
                )
        else:
            await db.execute(
                """
                UPDATE monitors
                SET maintenance_mode = 0, maintenance_until = NULL, status = 'PENDING', consecutive_failures = 0
                WHERE id = ?
                """,
                (monitor_id,),
            )
        await db.commit()

    if not payload.enabled:
        asyncio.create_task(ping_single_monitor(monitor_id))

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        return await _hydrate_monitor(db, await c.fetchone())


@app.get("/api/heartbeat/{push_token}")
@app.post("/api/heartbeat/{push_token}")
async def receive_heartbeat(
    push_token: str,
    request: Request,
    status: str = "up",
    msg: Optional[str] = None,
    latency_ms: int = 0,
):
    """Public passive PUSH endpoint authenticated by each monitor's secret push_token."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            "SELECT * FROM monitors WHERE push_token = ? AND monitor_type = 'PUSH'",
            (push_token,),
        )
        row = await c.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Heartbeat monitor not found")
        m = dict(row)

    in_maint, _ = is_in_maintenance(m)
    if in_maint:
        return {"ok": True, "status": "MAINTENANCE", "ignored": True}

    body_data: dict = {}
    if request.method == "POST":
        try:
            raw = await request.body()
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    body_data = parsed
        except Exception:
            pass

    eff_status = str(body_data.get("status", status)).strip().lower()
    is_up = eff_status not in {"down", "fail", "error", "0", "false"}
    eff_msg = body_data.get("msg", msg)
    try:
        eff_latency = max(0, int(body_data.get("latency_ms", latency_ms) or 0))
    except Exception:
        eff_latency = 0

    res = {
        "url": m["url"],
        "is_up": is_up,
        "status_code": 1 if is_up else 0,
        "latency_ms": eff_latency,
        "error_message": None if is_up else (str(eff_msg or "Heartbeat reported failure")[:200]),
        "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
    }
    now = now_iso()
    await apply_check_outcome(m["id"], m, res, now, is_heartbeat_checkin=True)

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT status, last_heartbeat_at FROM monitors WHERE id = ?", (m["id"],))
        updated = await c.fetchone()
        return {
            "ok": True,
            "monitor_id": m["id"],
            "status": updated["status"] if updated else "UP",
            "last_heartbeat_at": updated["last_heartbeat_at"] if updated else now,
        }


@admin_router.get("/api/monitors/{monitor_id}/logs")
async def get_monitor_logs(monitor_id: int, limit: int = 40):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            """
            SELECT id, status_code, latency_ms, is_up, error_message, created_at,
                   response_headers_json, response_snippet, step_results_json
            FROM ping_logs
            WHERE monitor_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (monitor_id, limit),
        )
        rows = await c.fetchall()
        out = []
        for r in reversed(rows):
            item = dict(r)
            try:
                item["step_results"] = json.loads(item["step_results_json"]) if item.get("step_results_json") else None
            except Exception:
                item["step_results"] = None
            out.append(item)
        # Return in chronological order (oldest to newest) for chart display
        return out


async def _fetch_updates_for_incidents(db: aiosqlite.Connection, incident_ids: list[int]) -> dict[int, list[dict]]:
    if not incident_ids:
        return {}
    placeholders = ",".join("?" for _ in incident_ids)
    c = await db.execute(
        f"""
        SELECT id, incident_id, status, message, author, created_at
        FROM incident_updates
        WHERE incident_id IN ({placeholders})
        ORDER BY id ASC
        """,
        tuple(incident_ids),
    )
    grouped: dict[int, list[dict]] = {iid: [] for iid in incident_ids}
    for row in await c.fetchall():
        item = dict(row)
        grouped.setdefault(item["incident_id"], []).append(item)
    return grouped


@admin_router.get("/api/monitors/{monitor_id}/incidents")
async def get_monitor_incidents(monitor_id: int):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            """
            SELECT id, started_at, resolved_at, duration_seconds, cause, ai_analysis,
                   failure_snapshot, acked_by, acked_at, escalated_at, correlation_group_id
            FROM incidents
            WHERE monitor_id = ?
            ORDER BY id DESC
            """,
            (monitor_id,),
        )
        rows = [dict(r) for r in await c.fetchall()]
        updates_map = await _fetch_updates_for_incidents(db, [r["id"] for r in rows])
        for r in rows:
            r["updates"] = updates_map.get(r["id"], [])
        return rows


@admin_router.post("/api/incidents/{incident_id}/acknowledge")
async def acknowledge_incident(incident_id: int, payload: Optional[IncidentAcknowledgeRequest] = None):
    acked_by = ((payload.acked_by if payload else None) or "admin").strip()[:64] or "admin"
    now = now_iso()
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,))
        inc = await c.fetchone()
        if not inc:
            raise HTTPException(status_code=404, detail="Incident not found")
        await db.execute(
            "UPDATE incidents SET acked_by = ?, acked_at = COALESCE(acked_at, ?) WHERE id = ?",
            (acked_by, now, incident_id),
        )
        await db.commit()
        c2 = await db.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,))
        updated = dict(await c2.fetchone())
        updates_map = await _fetch_updates_for_incidents(db, [incident_id])
        updated["updates"] = updates_map.get(incident_id, [])
        return updated


@admin_router.post("/api/incidents/{incident_id}/updates", status_code=status.HTTP_201_CREATED)
async def create_incident_update(incident_id: int, payload: IncidentUpdateCreate):
    valid_statuses = {"Investigating", "Identified", "Monitoring", "Resolved"}
    status_norm = payload.status.strip().capitalize()
    if status_norm not in valid_statuses:
        raise HTTPException(status_code=400, detail="status must be Investigating, Identified, Monitoring, or Resolved")
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Update message cannot be empty")
    author = (payload.author or "admin").strip()[:64] or "admin"
    now = now_iso()

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            """
            SELECT i.*, m.name AS monitor_name
            FROM incidents i
            JOIN monitors m ON m.id = i.monitor_id
            WHERE i.id = ?
            """,
            (incident_id,),
        )
        inc = await c.fetchone()
        if not inc:
            raise HTTPException(status_code=404, detail="Incident not found")

        cursor = await db.execute(
            """
            INSERT INTO incident_updates (incident_id, status, message, author, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (incident_id, status_norm, message, author, now),
        )
        if status_norm == "Resolved" and not inc["resolved_at"]:
            try:
                start_dt = datetime.fromisoformat(inc["started_at"])
                curr_dt = datetime.fromisoformat(now)
                dur = max(0, int((curr_dt - start_dt).total_seconds()))
            except Exception:
                dur = 0
            await db.execute(
                "UPDATE incidents SET resolved_at = ?, duration_seconds = ? WHERE id = ?",
                (now, dur, incident_id),
            )
        await db.commit()
        update_id = cursor.lastrowid
        monitor_name = inc["monitor_name"]

    try:
        await notify_status_subscribers(
            event_type="INCIDENT_UPDATE",
            monitor_name=monitor_name,
            status_label=status_norm,
            message=message,
        )
    except Exception as exc:
        print(f"[Subscriber Update Error] {exc}")

    return {
        "id": update_id,
        "incident_id": incident_id,
        "status": status_norm,
        "message": message,
        "author": author,
        "created_at": now,
    }


@app.get("/api/monitors/{monitor_id}/badge.svg")
async def get_monitor_badge_svg(monitor_id: int, window: str = "30d", label: Optional[str] = None):
    """Public dynamic SVG status & uptime badge for READMEs and wikis."""
    window_norm = window.strip().lower()
    if window_norm not in {"24h", "7d", "30d"}:
        window_norm = "30d"

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, name, status FROM monitors WHERE id = ?", (monitor_id,))
        row = await c.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Monitor not found")
        metrics = await get_monitor_metrics(db, monitor_id)

    uptime_key = f"uptime_{window_norm}"
    uptime_pct = metrics.get(uptime_key, 100.0)
    mon_status = (row["status"] or "PENDING").upper()
    color_map = {
        "UP": "#10b981",
        "DEGRADED": "#f59e0b",
        "DOWN": "#f43f5e",
        "MAINTENANCE": "#6366f1",
        "PENDING": "#64748b",
    }
    badge_label = (label or row["name"] or f"Monitor {monitor_id}").strip()[:40]
    right_text = f"{mon_status} · {uptime_pct}%"
    svg = _render_status_badge_svg(badge_label, right_text, color_map.get(mon_status, "#64748b"))
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-cache, max-age=0"},
    )


@admin_router.get("/api/monitors/{monitor_id}/analytics")
async def get_monitor_analytics(monitor_id: int, days: int = 90):
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, name FROM monitors WHERE id = ?", (monitor_id,))
        m = await c.fetchone()
        if not m:
            raise HTTPException(status_code=404, detail="Monitor not found")

        metrics = await get_monitor_metrics(db, monitor_id)
        bars = await get_daily_bars(db, monitor_id, days=days)
        return {
            "monitor_id": monitor_id,
            "monitor_name": m["name"],
            **metrics,
            "daily_bars": bars,
        }


@admin_router.get("/api/monitors/{monitor_id}/export")
async def export_monitor_data(
    monitor_id: int,
    dataset: str = "logs",
    format: str = "csv",
    limit: int = 1000,
):
    dataset = dataset.lower().strip()
    fmt = format.lower().strip()
    if dataset not in {"logs", "incidents"}:
        raise HTTPException(status_code=400, detail="dataset must be 'logs' or 'incidents'")
    if fmt not in {"csv", "json"}:
        raise HTTPException(status_code=400, detail="format must be 'csv' or 'json'")

    limit = max(1, min(limit, 10000))
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, name FROM monitors WHERE id = ?", (monitor_id,))
        m = await c.fetchone()
        if not m:
            raise HTTPException(status_code=404, detail="Monitor not found")

        if dataset == "logs":
            q = await db.execute(
                """
                SELECT id, status_code, latency_ms, is_up, error_message, created_at
                FROM ping_logs
                WHERE monitor_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (monitor_id, limit),
            )
            fieldnames = ["id", "status_code", "latency_ms", "is_up", "error_message", "created_at"]
        else:
            q = await db.execute(
                """
                SELECT id, started_at, resolved_at, duration_seconds, cause
                FROM incidents
                WHERE monitor_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (monitor_id, limit),
            )
            fieldnames = ["id", "started_at", "resolved_at", "duration_seconds", "cause"]

        rows = [dict(r) for r in await q.fetchall()]

    filename = f"uptimepulse-monitor-{monitor_id}-{dataset}.{fmt}"
    if fmt == "json":
        return Response(
            content=json.dumps(rows, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/status")
async def get_public_status(days: int = 90):
    """Public read-only status summary with branding, 90-day uptime bars, and recent incidents."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        branding = await _get_status_settings(db)
        c = await db.execute(
            """
            SELECT id, name, monitor_type, status, last_checked_at, last_latency_ms, group_name, tags_json
            FROM monitors
            ORDER BY CASE WHEN group_name = '' THEN 1 ELSE 0 END, group_name ASC, name ASC
            """
        )
        monitor_rows = await c.fetchall()

        services = []
        statuses = set()
        for row in monitor_rows:
            m = dict(row)
            statuses.add(m["status"])
            metrics = await get_monitor_metrics(db, m["id"])
            bars = await get_daily_bars(db, m["id"], days=days)
            try:
                parsed_tags = json.loads(m.get("tags_json") or "[]")
                tags = parsed_tags if isinstance(parsed_tags, list) else []
            except Exception:
                tags = []
            services.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "monitor_type": m["monitor_type"] or "HTTP",
                    "status": m["status"],
                    "last_checked_at": m["last_checked_at"],
                    "last_latency_ms": m["last_latency_ms"],
                    "group_name": m.get("group_name") or "",
                    "tags": tags,
                    "uptime_24h": metrics["uptime_24h"],
                    "uptime_30d": metrics["uptime_30d"],
                    "p95_latency_ms": metrics["p95_latency_ms"],
                    "daily_bars": bars,
                }
            )

        if "DOWN" in statuses:
            overall_status = "PARTIAL_OUTAGE"
        elif "DEGRADED" in statuses:
            overall_status = "DEGRADED"
        elif statuses and statuses == {"MAINTENANCE"}:
            overall_status = "MAINTENANCE"
        else:
            overall_status = "OPERATIONAL"

        c_inc = await db.execute(
            """
            SELECT i.id, i.monitor_id, m.name AS monitor_name, i.started_at, i.resolved_at,
                   i.duration_seconds, i.cause, i.acked_by, i.acked_at
            FROM incidents i
            JOIN monitors m ON m.id = i.monitor_id
            ORDER BY i.id DESC
            LIMIT 15
            """
        )
        recent_incidents = [dict(r) for r in await c_inc.fetchall()]
        updates_map = await _fetch_updates_for_incidents(db, [inc["id"] for inc in recent_incidents])
        for inc in recent_incidents:
            inc["updates"] = updates_map.get(inc["id"], [])

        return {
            "overall_status": overall_status,
            "generated_at": now_iso(),
            "branding": branding,
            "services": services,
            "recent_incidents": recent_incidents,
        }


@admin_router.get("/api/settings/status")
async def read_status_settings():
    async with get_db() as db:
        return await _get_status_settings(db)


@admin_router.put("/api/settings/status")
async def update_status_settings(payload: StatusSettingsUpdate):
    async with get_db() as db:
        current = await _get_status_settings(db)
        title = (payload.title.strip()[:80] if payload.title is not None else current["title"]) or "UptimePulse Status"
        description = payload.description.strip()[:240] if payload.description is not None else current["description"]
        accent_raw = (payload.accent_color.strip() if payload.accent_color is not None else current["accent_color"]) or "#10b981"
        if not re.match(r"^#[0-9a-fA-F]{6}$", accent_raw):
            raise HTTPException(status_code=400, detail="accent_color must be a 6-digit hex color (e.g. #10b981)")
        logo_url = payload.logo_url.strip()[:300] if payload.logo_url is not None else current["logo_url"]
        if logo_url and not (logo_url.startswith("http://") or logo_url.startswith("https://") or logo_url.startswith("/")):
            raise HTTPException(status_code=400, detail="logo_url must start with http://, https://, or /")

        now = now_iso()
        await db.execute(
            """
            UPDATE status_settings
            SET title = ?, description = ?, accent_color = ?, logo_url = ?, updated_at = ?
            WHERE id = 1
            """,
            (title, description, accent_raw, logo_url, now),
        )
        await db.commit()
        return await _get_status_settings(db)


@app.post("/api/status/subscribe", status_code=status.HTTP_201_CREATED)
async def subscribe_status_updates(payload: StatusSubscribeRequest):
    channel = payload.channel.strip().lower()
    target = payload.target.strip()
    if channel not in {"email", "webhook"}:
        raise HTTPException(status_code=400, detail="channel must be 'email' or 'webhook'")
    if channel == "email":
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", target):
            raise HTTPException(status_code=400, detail="Please enter a valid email address")
        target = target.lower()
    else:
        if not (target.startswith("http://") or target.startswith("https://")):
            raise HTTPException(status_code=400, detail="Webhook URL must start with http:// or https://")

    now = now_iso()
    token = secrets.token_urlsafe(24)
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            "SELECT id, unsubscribe_token FROM status_subscribers WHERE channel = ? AND target = ?",
            (channel, target),
        )
        existing = await c.fetchone()
        if existing:
            return {
                "ok": True,
                "already_subscribed": True,
                "channel": channel,
                "unsubscribe_token": existing["unsubscribe_token"],
                "message": "Already subscribed to status updates.",
            }
        await db.execute(
            """
            INSERT INTO status_subscribers (channel, target, unsubscribe_token, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (channel, target, token, now),
        )
        await db.commit()

    return {
        "ok": True,
        "already_subscribed": False,
        "channel": channel,
        "unsubscribe_token": token,
        "message": "Subscribed to status updates.",
    }


@app.get("/api/status/unsubscribe")
async def unsubscribe_status_get(token: str, request: Request):
    clean_token = token.strip()
    if not clean_token:
        raise HTTPException(status_code=400, detail="Unsubscribe token required")
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM status_subscribers WHERE unsubscribe_token = ?", (clean_token,))
        await db.commit()
        removed = cursor.rowcount > 0

    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept and "application/json" not in accept:
        msg = "You have been unsubscribed from UptimePulse status notifications." if removed else "Subscription token not found or already unsubscribed."
        return HTMLResponse(
            f"<!doctype html><html><body style='font-family:sans-serif;background:#020617;color:#e2e8f0;padding:40px;text-align:center'>"
            f"<h2>UptimePulse Status</h2><p>{html.escape(msg)}</p></body></html>"
        )
    return {"ok": True, "unsubscribed": removed}


@app.post("/api/status/unsubscribe")
async def unsubscribe_status_post(payload: StatusUnsubscribeRequest):
    clean_token = payload.token.strip()
    if not clean_token:
        raise HTTPException(status_code=400, detail="Unsubscribe token required")
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM status_subscribers WHERE unsubscribe_token = ?", (clean_token,))
        await db.commit()
        return {"ok": True, "unsubscribed": cursor.rowcount > 0}


@admin_router.get("/api/status/subscribers")
async def list_status_subscribers():
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, channel, target, created_at FROM status_subscribers ORDER BY id DESC")
        return [dict(r) for r in await c.fetchall()]


@admin_router.delete("/api/status/subscribers/{sub_id}")
async def delete_status_subscriber(sub_id: int):
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM status_subscribers WHERE id = ?", (sub_id,))
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Subscriber not found")
    return {"ok": True, "deleted_id": sub_id}


@admin_router.post("/api/logs/prune")
async def trigger_log_prune(days: int = 30):
    deleted = await prune_old_ping_logs(retention_days=days)
    return {"ok": True, "deleted_logs": deleted, "retention_days": max(1, days)}


@admin_router.get("/api/settings/ai")
async def read_ai_settings():
    return _mask_ai_settings(await get_ai_settings())


@admin_router.put("/api/settings/ai")
async def update_ai_settings(payload: AISettingsUpdate):
    current = await get_ai_settings()
    provider = (payload.provider or current["provider"]).strip().upper()
    if provider not in VALID_AI_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"provider must be one of {sorted(VALID_AI_PROVIDERS)}")

    model = payload.model.strip() if payload.model is not None else current["model"]
    api_key = resolve_secret_update(payload.api_key, current.get("api_key"))
    base_url = payload.base_url.strip() if payload.base_url is not None else current["base_url"]
    z_thresh = (
        max(1.2, min(float(payload.anomaly_z_threshold), 10.0))
        if payload.anomaly_z_threshold is not None
        else float(current["anomaly_z_threshold"] or 2.5)
    )
    proactive_alerts = (
        int(bool(payload.proactive_anomaly_alerts))
        if payload.proactive_anomaly_alerts is not None
        else int(current.get("proactive_anomaly_alerts", 0))
    )
    consec_thresh = (
        max(1, min(int(payload.anomaly_consecutive_threshold), 20))
        if payload.anomaly_consecutive_threshold is not None
        else int(current.get("anomaly_consecutive_threshold") or 3)
    )
    digest_enabled = (
        int(bool(payload.weekly_digest_enabled))
        if payload.weekly_digest_enabled is not None
        else int(current.get("weekly_digest_enabled", 0))
    )

    async with get_db() as db:
        await db.execute(
            """
            UPDATE ai_settings
            SET provider = ?, model = ?, api_key = ?, base_url = ?, anomaly_z_threshold = ?,
                proactive_anomaly_alerts = ?, anomaly_consecutive_threshold = ?,
                weekly_digest_enabled = ?, updated_at = ?
            WHERE id = 1
            """,
            (provider, model, api_key, base_url, z_thresh, proactive_alerts, consec_thresh, digest_enabled, now_iso()),
        )
        await db.commit()

    return _mask_ai_settings(await get_ai_settings())


@admin_router.get("/api/incident-groups")
async def list_incident_groups(limit: int = 20):
    limit = max(1, min(limit, 100))
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            "SELECT * FROM incident_groups ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        groups = [dict(r) for r in await c.fetchall()]
        if groups:
            gids = [g["id"] for g in groups]
            placeholders = ",".join("?" for _ in gids)
            c_mem = await db.execute(
                f"""
                SELECT i.id, i.monitor_id, i.correlation_group_id, i.started_at, i.resolved_at, i.cause,
                       m.name AS monitor_name
                FROM incidents i
                JOIN monitors m ON m.id = i.monitor_id
                WHERE i.correlation_group_id IN ({placeholders})
                ORDER BY i.id ASC
                """,
                tuple(gids),
            )
            by_group: dict[int, list[dict]] = {gid: [] for gid in gids}
            for row in await c_mem.fetchall():
                item = dict(row)
                by_group.setdefault(item["correlation_group_id"], []).append(item)
            for g in groups:
                g["incidents"] = by_group.get(g["id"], [])
        return groups


@admin_router.get("/api/ai/digest")
async def preview_weekly_digest(days: int = 7):
    return await generate_weekly_digest(days=days)


@admin_router.post("/api/ai/digest/send")
async def send_weekly_digest_now():
    res = await maybe_send_weekly_digest(force=True)
    return res or {"ok": False}


@admin_router.post("/api/ai/parse-monitor")
async def ai_parse_monitor(payload: AIParseMonitorRequest):
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")
    return await parse_natural_language_monitor(prompt)


@admin_router.post("/api/incidents/{incident_id}/analyze")
async def analyze_incident_endpoint(incident_id: int, refresh: bool = False):
    res = await analyze_incident(incident_id, refresh=refresh)
    if not res:
        raise HTTPException(status_code=404, detail="Incident not found")
    return res


@admin_router.post("/api/ai/chat")
async def ai_ops_chat(payload: AIChatRequest):
    q = payload.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    return await answer_ops_question(q)


@admin_router.get("/api/settings/alerts")
async def read_alert_settings():
    return _mask_alert_settings(await get_alert_settings())


@admin_router.put("/api/settings/alerts")
async def update_alert_settings(payload: AlertSettingsUpdate):
    current = await get_alert_settings()
    discord_url = resolve_secret_update(payload.discord_webhook_url, current.get("discord_webhook_url"))
    tg_token = resolve_secret_update(payload.telegram_bot_token, current.get("telegram_bot_token"))
    tg_chat_id = payload.telegram_chat_id.strip() if payload.telegram_chat_id is not None else current["telegram_chat_id"]
    slack_url = resolve_secret_update(payload.slack_webhook_url, current.get("slack_webhook_url"))
    generic_url = resolve_secret_update(payload.generic_webhook_url, current.get("generic_webhook_url"))
    smtp_host = payload.smtp_host.strip() if payload.smtp_host is not None else current["smtp_host"]
    smtp_port = max(1, min(int(payload.smtp_port), 65535)) if payload.smtp_port is not None else int(current["smtp_port"] or 587)
    smtp_username = payload.smtp_username.strip() if payload.smtp_username is not None else current["smtp_username"]
    smtp_password = resolve_secret_update(payload.smtp_password, current.get("smtp_password"))
    smtp_from_email = payload.smtp_from_email.strip() if payload.smtp_from_email is not None else current["smtp_from_email"]
    smtp_to_email = payload.smtp_to_email.strip() if payload.smtp_to_email is not None else current["smtp_to_email"]
    smtp_use_tls = int(payload.smtp_use_tls) if payload.smtp_use_tls is not None else int(current["smtp_use_tls"])
    alert_cooldown_seconds = max(0, min(int(payload.alert_cooldown_seconds), 86400)) if payload.alert_cooldown_seconds is not None else int(current["alert_cooldown_seconds"] or 0)
    escalation_enabled = int(payload.escalation_enabled) if payload.escalation_enabled is not None else int(current.get("escalation_enabled", 0))
    escalation_delay_minutes = max(1, min(int(payload.escalation_delay_minutes), 1440)) if payload.escalation_delay_minutes is not None else int(current.get("escalation_delay_minutes") or 15)
    escalation_channels_json = _normalize_alert_channels(payload.escalation_channels) if payload.escalation_channels is not None else json.dumps(current.get("escalation_channels") or ["email", "webhook"])
    notify_on_recovery = int(payload.notify_on_recovery) if payload.notify_on_recovery is not None else int(current["notify_on_recovery"])
    enabled = int(payload.enabled) if payload.enabled is not None else int(current["enabled"])

    async with get_db() as db:
        await db.execute(
            """
            UPDATE alert_settings
            SET discord_webhook_url = ?, telegram_bot_token = ?, telegram_chat_id = ?,
                slack_webhook_url = ?, generic_webhook_url = ?,
                smtp_host = ?, smtp_port = ?, smtp_username = ?, smtp_password = ?,
                smtp_from_email = ?, smtp_to_email = ?, smtp_use_tls = ?,
                alert_cooldown_seconds = ?, escalation_enabled = ?, escalation_delay_minutes = ?,
                escalation_channels_json = ?, notify_on_recovery = ?, enabled = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                discord_url,
                tg_token,
                tg_chat_id,
                slack_url,
                generic_url,
                smtp_host,
                smtp_port,
                smtp_username,
                smtp_password,
                smtp_from_email,
                smtp_to_email,
                smtp_use_tls,
                alert_cooldown_seconds,
                escalation_enabled,
                escalation_delay_minutes,
                escalation_channels_json,
                notify_on_recovery,
                enabled,
                now_iso(),
            ),
        )
        await db.commit()

    return _mask_alert_settings(await get_alert_settings())


@admin_router.post("/api/settings/alerts/test")
async def test_alert_channels():
    settings = await get_alert_settings()
    has_discord = bool((settings.get("discord_webhook_url") or "").strip())
    has_telegram = bool((settings.get("telegram_bot_token") or "").strip() and (settings.get("telegram_chat_id") or "").strip())
    has_slack = bool((settings.get("slack_webhook_url") or "").strip())
    has_generic = bool((settings.get("generic_webhook_url") or "").strip())
    has_email = bool((settings.get("smtp_host") or "").strip() and (settings.get("smtp_to_email") or "").strip())

    if not any([has_discord, has_telegram, has_slack, has_generic, has_email]):
        raise HTTPException(status_code=400, detail="Configure at least one alert channel (Discord, Telegram, Slack, Webhook, or Email) first.")

    return await dispatch_alert(
        event_type="TEST",
        monitor_name="UptimePulse Test Monitor",
        url="https://uptimepulse.local",
        force=True,
    )


@admin_router.get("/api/probes")
async def list_probe_agents():
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT id, name, region, probe_token, last_seen_at, created_at FROM probe_agents ORDER BY created_at DESC")
        rows = await c.fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "region": r["region"],
                "probe_token": mask_secret(r["probe_token"]),
                "last_seen_at": r["last_seen_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]


@admin_router.post("/api/probes", status_code=status.HTTP_201_CREATED)
async def create_probe_agent(payload: ProbeAgentCreate):
    name = payload.name.strip()
    region = payload.region.strip().lower()
    if not name or not region:
        raise HTTPException(status_code=400, detail="Both probe name and region are required")
    probe_token = secrets.token_urlsafe(24)
    now = now_iso()

    async with get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO probe_agents (name, region, probe_token, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, region, probe_token, now),
        )
        await db.commit()
        probe_id = cursor.lastrowid

    return {
        "id": probe_id,
        "name": name,
        "region": region,
        "probe_token": probe_token,
        "last_seen_at": None,
        "created_at": now,
    }


@admin_router.delete("/api/probes/{probe_id}")
async def delete_probe_agent(probe_id: int):
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM probe_agents WHERE id = ?", (probe_id,))
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Probe agent not found")
    return {"ok": True, "deleted_id": probe_id}


async def _require_probe_agent(request: Request) -> dict:
    """Validates remote probe agent token from X-Probe-Token or Authorization Bearer header."""
    raw_token = (request.headers.get("X-Probe-Token") or "").strip()
    if not raw_token:
        raw_token = (extract_token_from_request(request) or "").strip()
    if not raw_token:
        raise HTTPException(status_code=401, detail="Probe token required")

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM probe_agents")
        agents = await c.fetchall()
        matched = None
        for row in agents:
            if hmac.compare_digest(row["probe_token"], raw_token):
                matched = dict(row)
                break
        if not matched:
            raise HTTPException(status_code=401, detail="Invalid probe token")
        now = now_iso()
        await db.execute("UPDATE probe_agents SET last_seen_at = ? WHERE id = ?", (now, matched["id"]))
        await db.commit()
        matched["last_seen_at"] = now
        return matched


@app.get("/api/probe/targets")
async def get_probe_targets(agent: dict = Depends(_require_probe_agent)):
    """Returns active monitors for stateless remote probe agents to check."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            """
            SELECT id, name, url, interval_seconds, monitor_type, http_method, headers_json,
                   expected_status, keyword, keyword_invert, verify_ssl, json_path,
                   json_expected_value, expected_headers_json, max_latency_ms,
                   workflow_steps_json, maintenance_mode, maintenance_until
            FROM monitors
            WHERE UPPER(monitor_type) != 'PUSH'
            ORDER BY id ASC
            """
        )
        rows = await c.fetchall()

    now_dt = datetime.now(timezone.utc)
    targets = []
    for row in rows:
        m = dict(row)
        in_maint, _ = is_in_maintenance(m, now_dt)
        if in_maint:
            continue
        m.pop("maintenance_mode", None)
        m.pop("maintenance_until", None)
        targets.append(m)

    return {"region": agent["region"], "targets": targets}


@app.post("/api/probe/report")
async def submit_probe_report(payload: ProbeReportPayload, agent: dict = Depends(_require_probe_agent)):
    """Receives a check result from a remote probe agent and evaluates multi-region consensus."""
    region = (payload.region or agent["region"]).strip().lower() or agent["region"]
    res = await process_remote_probe_report(
        monitor_id=payload.monitor_id,
        region=region,
        is_up=payload.is_up,
        status_code=payload.status_code,
        latency_ms=payload.latency_ms,
        error_message=payload.error_message,
        now=now_iso(),
    )
    if res is None:
        raise HTTPException(status_code=404, detail="Monitor not found")
    return res


app.include_router(admin_router)


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    """Serves built React frontend assets and SPA routes in single-port production mode."""
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="API endpoint not found")

    static_root = os.path.realpath(STATIC_DIR)
    index_file = os.path.join(static_root, "index.html")
    if not os.path.isfile(index_file):
        raise HTTPException(status_code=404, detail="Frontend build not found")

    if full_path:
        candidate = os.path.realpath(os.path.join(static_root, full_path))
        if candidate.startswith(static_root + os.sep) and os.path.isfile(candidate):
            if candidate.endswith(".webmanifest"):
                return FileResponse(
                    candidate,
                    media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache"},
                )
            if full_path == "sw.js":
                return FileResponse(
                    candidate,
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache"},
                )
            return FileResponse(candidate)

    return FileResponse(index_file)
