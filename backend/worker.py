"""Background asynchronous worker that periodically checks active monitors and missed heartbeats."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from typing import Any, Optional
import aiosqlite
from ai_engine import detect_latency_anomaly, generate_weekly_digest, get_ai_settings
from analytics import prune_old_ping_logs, record_daily_rollup_from_ping
from checker import apply_latency_sla, check_dns, check_tcp, check_url, check_workflow
from database import get_db, now_iso
from notifier import dispatch_alert, get_alert_settings, notify_status_subscribers


def _ssl_alert_bucket(days_remaining: Optional[int], threshold_days: int) -> Optional[int]:
    """Maps remaining SSL days into deduplicated alert buckets (threshold, 7, 1, 0)."""
    if days_remaining is None or threshold_days <= 0:
        return None
    if days_remaining <= 0:
        return 0
    if days_remaining <= 1:
        return 1
    if days_remaining <= 7 and threshold_days >= 7:
        return 7
    if days_remaining <= threshold_days:
        return threshold_days
    return None


def _parse_alert_channels(raw_json: Optional[str]) -> Optional[list[str]]:
    """Parses monitor.alert_channels_json into a list of channel names."""
    if not raw_json:
        return None
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except Exception:
        pass
    return None


def is_in_maintenance(monitor: dict, now_dt: Optional[datetime] = None) -> tuple[bool, bool]:
    """Returns (in_maintenance, expired_window_should_clear)."""
    if monitor.get("maintenance_mode"):
        return True, False
    until_str = monitor.get("maintenance_until")
    if not until_str:
        return False, False
    now_dt = now_dt or datetime.now(timezone.utc)
    try:
        until_dt = datetime.fromisoformat(until_str)
        if until_dt.tzinfo is None:
            until_dt = until_dt.replace(tzinfo=timezone.utc)
        if now_dt < until_dt:
            return True, False
        return False, True
    except Exception:
        return False, True


def _build_failure_snapshot(res: dict[str, Any]) -> Optional[str]:
    """Formats response headers and body snippet into a compact JSON snapshot for incidents."""
    headers_raw = res.get("response_headers_json")
    snippet = res.get("response_snippet")
    if not headers_raw and not snippet:
        return None
    headers_obj: Any = None
    if headers_raw:
        try:
            headers_obj = json.loads(headers_raw)
        except Exception:
            headers_obj = headers_raw
    return json.dumps({"headers": headers_obj, "body_snippet": snippet}, indent=2)


def _evaluate_push_deadline(monitor: dict[str, Any], now_dt: datetime) -> tuple[bool, dict[str, Any]]:
    """Evaluates whether a PUSH/Heartbeat monitor has missed its expected check-in deadline."""
    interval = max(10, int(monitor.get("interval_seconds") or 60))
    grace = max(0, int(monitor.get("heartbeat_grace_seconds") or 60))
    deadline = interval + grace
    ref_str = monitor.get("last_heartbeat_at") or monitor.get("created_at")
    try:
        ref_dt = datetime.fromisoformat(ref_str)
        if ref_dt.tzinfo is None:
            ref_dt = ref_dt.replace(tzinfo=timezone.utc)
        elapsed = max(0.0, (now_dt - ref_dt).total_seconds())
    except Exception:
        elapsed = float(deadline + 1)

    if elapsed > deadline:
        return True, {
            "url": monitor["url"],
            "is_up": False,
            "status_code": 0,
            "latency_ms": 0,
            "error_message": f"Missed heartbeat (last seen {int(elapsed)}s ago, limit {deadline}s)",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
    return False, {
        "url": monitor["url"],
        "is_up": True,
        "status_code": 1,
        "latency_ms": 0,
        "error_message": None,
        "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
    }


async def _run_check(monitor: dict) -> dict:
    """Dispatches check based on monitor_type and applies optional latency SLA budget."""
    m_type = (monitor.get("monitor_type") or "HTTP").upper()
    max_latency_ms = monitor.get("max_latency_ms")

    if m_type == "TCP":
        res = await check_tcp(monitor["url"], timeout=5.0)
        return apply_latency_sla(res, max_latency_ms)
    if m_type == "DNS":
        res = await check_dns(monitor["url"], expected_ip=monitor.get("keyword") or "", timeout=5.0)
        return apply_latency_sla(res, max_latency_ms)
    if m_type == "WORKFLOW":
        try:
            steps = json.loads(monitor.get("workflow_steps_json") or "[]")
            if not isinstance(steps, list):
                steps = []
        except Exception:
            steps = []
        return await check_workflow(
            steps=steps,
            verify_ssl=bool(monitor.get("verify_ssl")),
            max_latency_ms=max_latency_ms,
        )

    return await check_url(
        url=monitor["url"],
        method=monitor.get("http_method") or "GET",
        headers_json=monitor.get("headers_json"),
        expected_status=monitor.get("expected_status") or "200-399",
        keyword=monitor.get("keyword") or "",
        keyword_invert=bool(monitor.get("keyword_invert")),
        verify_ssl=bool(monitor.get("verify_ssl")),
        json_path=monitor.get("json_path") or "",
        json_expected_value=monitor.get("json_expected_value") or "",
        expected_headers_json=monitor.get("expected_headers_json"),
        max_latency_ms=max_latency_ms,
    )


async def upsert_probe_report(
    db: aiosqlite.Connection,
    monitor_id: int,
    region: str,
    is_up: bool,
    status_code: int,
    latency_ms: int,
    error_message: Optional[str],
    reported_at: str,
) -> None:
    """Records or updates the latest check result from a probe region."""
    await db.execute(
        """
        INSERT INTO probe_reports (monitor_id, region, is_up, status_code, latency_ms, error_message, reported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(monitor_id, region) DO UPDATE SET
            is_up = excluded.is_up,
            status_code = excluded.status_code,
            latency_ms = excluded.latency_ms,
            error_message = excluded.error_message,
            reported_at = excluded.reported_at
        """,
        (monitor_id, region, 1 if is_up else 0, status_code, latency_ms, error_message, reported_at),
    )


async def _evaluate_probe_consensus(
    db: aiosqlite.Connection,
    monitor_id: int,
    interval_seconds: int,
    consensus_regions: int,
    now_dt: datetime,
) -> tuple[bool, bool, int, int]:
    """Evaluates fresh multi-region probe reports and returns (has_up, consensus_waiting, down_count, up_count)."""
    fresh_window_sec = max(int(interval_seconds or 60) * 3, 180)
    cutoff_iso = (now_dt - timedelta(seconds=fresh_window_sec)).isoformat()
    c_rep = await db.execute(
        """
        SELECT region, is_up FROM probe_reports
        WHERE monitor_id = ? AND reported_at >= ?
        """,
        (monitor_id, cutoff_iso),
    )
    reports = await c_rep.fetchall()
    up_regions = sum(1 for r in reports if r["is_up"] == 1)
    down_regions = sum(1 for r in reports if r["is_up"] == 0)
    has_up = up_regions >= 1
    consensus_waiting = (not has_up) and (down_regions < consensus_regions)
    return has_up, consensus_waiting, down_regions, up_regions


async def _resolve_open_incident(
    db: aiosqlite.Connection,
    monitor_id: int,
    now: str,
) -> Optional[int]:
    """Resolves the most recent open incident for a monitor, closes any finished correlation group, and returns duration."""
    cursor = await db.execute(
        """
        SELECT id, started_at, correlation_group_id FROM incidents
        WHERE monitor_id = ? AND resolved_at IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (monitor_id,),
    )
    open_incident = await cursor.fetchone()
    if not open_incident:
        return None
    try:
        start_dt = datetime.fromisoformat(open_incident["started_at"])
        curr_dt = datetime.fromisoformat(now)
        duration = int((curr_dt - start_dt).total_seconds())
    except Exception:
        duration = 0
    await db.execute(
        """
        UPDATE incidents
        SET resolved_at = ?, duration_seconds = ?
        WHERE id = ?
        """,
        (now, duration, open_incident["id"]),
    )
    group_id = open_incident["correlation_group_id"]
    if group_id is not None:
        c_open = await db.execute(
            "SELECT COUNT(*) FROM incidents WHERE correlation_group_id = ? AND resolved_at IS NULL",
            (group_id,),
        )
        remaining = (await c_open.fetchone())[0]
        if remaining == 0:
            await db.execute(
                "UPDATE incident_groups SET resolved_at = ? WHERE id = ? AND resolved_at IS NULL",
                (now, group_id),
            )
    return duration


async def _correlate_new_incident(
    db: aiosqlite.Connection,
    incident_id: int,
    monitor_id: int,
    monitor_name: str,
    cause: str,
    now_str: str,
    window_seconds: int = 60,
) -> Optional[dict[str, Any]]:
    """Groups incidents across distinct monitors occurring within window_seconds into a single correlated outage event."""
    try:
        curr_dt = datetime.fromisoformat(now_str)
        if curr_dt.tzinfo is None:
            curr_dt = curr_dt.replace(tzinfo=timezone.utc)
    except Exception:
        curr_dt = datetime.now(timezone.utc)
    cutoff_iso = (curr_dt - timedelta(seconds=window_seconds)).isoformat()

    c_recent = await db.execute(
        """
        SELECT i.id, i.monitor_id, i.started_at, i.cause, i.correlation_group_id, m.name AS monitor_name
        FROM incidents i
        JOIN monitors m ON m.id = i.monitor_id
        WHERE i.id != ? AND i.monitor_id != ? AND i.started_at >= ?
        ORDER BY i.id ASC
        """,
        (incident_id, monitor_id, cutoff_iso),
    )
    peers = [dict(r) for r in await c_recent.fetchall()]
    if not peers:
        return None

    existing_group_id = next((p["correlation_group_id"] for p in peers if p.get("correlation_group_id")), None)
    all_names = sorted({p["monitor_name"] for p in peers} | {monitor_name})
    causes = list(dict.fromkeys([p["cause"] for p in peers if p.get("cause")] + ([cause] if cause else [])))
    title = f"Correlated Outage: {len(all_names)} services impacted"
    summary = (
        f"Affected services ({len(all_names)} within {window_seconds}s): "
        f"{', '.join(all_names)}. Causes: {'; '.join(causes[:3])}"
    )

    if existing_group_id is not None:
        await db.execute(
            "UPDATE incidents SET correlation_group_id = ? WHERE id = ?",
            (existing_group_id, incident_id),
        )
        await db.execute(
            "UPDATE incident_groups SET title = ?, root_cause_summary = ?, resolved_at = NULL WHERE id = ?",
            (title, summary, existing_group_id),
        )
        return {
            "group_id": existing_group_id,
            "is_new_group": False,
            "member_count": len(all_names),
            "title": title,
            "summary": summary,
        }

    earliest_start = min([p["started_at"] for p in peers] + [now_str])
    cursor = await db.execute(
        """
        INSERT INTO incident_groups (title, root_cause_summary, window_seconds, started_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (title, summary, window_seconds, earliest_start, now_str),
    )
    group_id = cursor.lastrowid
    target_ids = [p["id"] for p in peers] + [incident_id]
    placeholders = ",".join("?" for _ in target_ids)
    await db.execute(
        f"UPDATE incidents SET correlation_group_id = ? WHERE id IN ({placeholders})",
        tuple([group_id] + target_ids),
    )
    return {
        "group_id": group_id,
        "is_new_group": True,
        "member_count": len(all_names),
        "title": title,
        "summary": summary,
    }


async def _dispatch_monitor_alerts(
    monitor_id: int,
    m: dict[str, Any],
    payloads: list[Optional[dict[str, Any]]],
    now: str,
) -> None:
    """Dispatches non-null alert payloads for a monitor and updates last_alerted_at."""
    allowed_channels = _parse_alert_channels(m.get("alert_channels_json"))
    any_dispatched = False
    for payload in payloads:
        if payload:
            try:
                dispatch_res = await dispatch_alert(
                    event_type=payload["event_type"],
                    monitor_name=m["name"],
                    url=m["url"],
                    cause=payload.get("cause"),
                    status_code=payload.get("status_code"),
                    latency_ms=payload.get("latency_ms"),
                    duration_seconds=payload.get("duration_seconds"),
                    ssl_days_remaining=payload.get("ssl_days_remaining"),
                    ssl_issuer=payload.get("ssl_issuer"),
                    allowed_channels=allowed_channels,
                    last_alerted_at=m.get("last_alerted_at"),
                )
                if not dispatch_res.get("skipped"):
                    any_dispatched = True
            except Exception as exc:
                print(f"[Notifier Error] {exc}")

            if payload["event_type"] in {"DOWN", "RECOVERY"}:
                try:
                    status_label = "Outage" if payload["event_type"] == "DOWN" else "Operational"
                    msg = (
                        payload.get("cause") or "Service disruption detected"
                        if payload["event_type"] == "DOWN"
                        else f"Service recovered (outage duration: {payload.get('duration_seconds', 0)}s)"
                    )
                    await notify_status_subscribers(
                        event_type=payload["event_type"],
                        monitor_name=m["name"],
                        status_label=status_label,
                        message=msg,
                    )
                except Exception as exc:
                    print(f"[Subscriber Notifier Error] {exc}")

    if any_dispatched:
        async with get_db() as db:
            await db.execute("UPDATE monitors SET last_alerted_at = ? WHERE id = ?", (now, monitor_id))
            await db.commit()


async def process_remote_probe_report(
    monitor_id: int,
    region: str,
    is_up: bool,
    status_code: int,
    latency_ms: int,
    error_message: Optional[str],
    now: str,
) -> Optional[dict[str, Any]]:
    """Stores a remote probe report and updates multi-region consensus status when needed."""
    alert_payload: Optional[dict[str, Any]] = None
    m_dict: Optional[dict[str, Any]] = None
    result_status: Optional[str] = None
    consensus_summary: dict[str, Any] = {}

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        row = await c.fetchone()
        if not row:
            return None
        m_dict = dict(row)

        await upsert_probe_report(
            db,
            monitor_id,
            region,
            is_up,
            status_code,
            latency_ms,
            error_message,
            now,
        )

        m_type = (m_dict.get("monitor_type") or "HTTP").upper()
        consensus_regions = max(1, int(m_dict.get("consensus_regions") or 1))
        prev_status = m_dict["status"]
        result_status = prev_status
        in_maint, _ = is_in_maintenance(m_dict)

        if consensus_regions > 1 and m_type != "PUSH" and not in_maint:
            has_up, consensus_waiting, down_regions, up_regions = await _evaluate_probe_consensus(
                db,
                monitor_id,
                int(m_dict.get("interval_seconds") or 60),
                consensus_regions,
                datetime.now(timezone.utc),
            )
            consensus_summary = {
                "consensus_regions": consensus_regions,
                "up_regions": up_regions,
                "down_regions": down_regions,
                "consensus_waiting": consensus_waiting,
            }

            threshold = max(1, int(m_dict.get("failure_threshold") or 1))
            consecutive_failures = int(m_dict.get("consecutive_failures") or 0)

            if has_up and prev_status in ("DEGRADED", "DOWN"):
                duration = await _resolve_open_incident(db, monitor_id, now) if prev_status == "DOWN" else None
                await db.execute(
                    "UPDATE monitors SET status = 'UP', consecutive_failures = 0 WHERE id = ?",
                    (monitor_id,),
                )
                result_status = "UP"
                if prev_status == "DOWN":
                    alert_payload = {
                        "event_type": "RECOVERY",
                        "latency_ms": latency_ms,
                        "duration_seconds": duration,
                    }
            elif not has_up and not consensus_waiting:
                new_failures = consecutive_failures + 1
                if new_failures >= threshold and prev_status != "DOWN":
                    cause = error_message or f"Multi-region consensus failure ({down_regions}/{consensus_regions} regions down)"
                    c_inc = await db.execute(
                        """
                        INSERT INTO incidents (monitor_id, started_at, cause, failure_snapshot)
                        VALUES (?, ?, ?, ?)
                        """,
                        (monitor_id, now, cause, json.dumps({"region": region, "down_regions": down_regions})),
                    )
                    inc_id = c_inc.lastrowid
                    corr = await _correlate_new_incident(
                        db,
                        inc_id,
                        monitor_id,
                        m_dict["name"],
                        cause,
                        now,
                    )
                    await db.execute(
                        "UPDATE monitors SET status = 'DOWN', consecutive_failures = ? WHERE id = ?",
                        (new_failures, monitor_id),
                    )
                    result_status = "DOWN"
                    if corr:
                        if corr["is_new_group"]:
                            alert_payload = {
                                "event_type": "CORRELATED_OUTAGE",
                                "cause": corr["summary"],
                                "status_code": status_code,
                            }
                    else:
                        alert_payload = {
                            "event_type": "DOWN",
                            "cause": cause,
                            "status_code": status_code,
                        }
                else:
                    next_status = "DEGRADED" if prev_status == "UP" else prev_status
                    await db.execute(
                        "UPDATE monitors SET status = ?, consecutive_failures = ? WHERE id = ?",
                        (next_status, new_failures, monitor_id),
                    )
                    result_status = next_status

        await db.commit()

    if alert_payload and m_dict:
        await _dispatch_monitor_alerts(monitor_id, m_dict, [alert_payload], now)

    return {
        "ok": True,
        "monitor_id": monitor_id,
        "region": region,
        "status": result_status,
        **consensus_summary,
    }


async def apply_check_outcome(
    monitor_id: int,
    m: dict[str, Any],
    res: dict[str, Any],
    now: str,
    is_heartbeat_checkin: bool = False,
) -> None:
    """Persists ping log, daily rollup, multi-region consensus, retry state machine, incidents, and alerts."""
    prev_status = m["status"]
    m_type = (m.get("monitor_type") or "HTTP").upper()
    primary_region = os.environ.get("UPTIME_PROBE_REGION", "primary").strip() or "primary"
    step_results_json = json.dumps(res["step_results"]) if res.get("step_results") is not None else None

    async with get_db() as db:
        db.row_factory = aiosqlite.Row

        # 1. Insert Ping Log & update daily rollup
        await db.execute(
            """
            INSERT INTO ping_logs (
                monitor_id, status_code, latency_ms, is_up, error_message, created_at,
                response_headers_json, response_snippet, step_results_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                monitor_id,
                res["status_code"],
                res["latency_ms"],
                1 if res["is_up"] else 0,
                res["error_message"],
                now,
                res.get("response_headers_json"),
                res.get("response_snippet"),
                step_results_json,
            ),
        )
        await record_daily_rollup_from_ping(db, monitor_id, now[:10], res["is_up"], res["latency_ms"])

        if not is_heartbeat_checkin and m_type != "PUSH":
            await upsert_probe_report(
                db,
                monitor_id,
                primary_region,
                res["is_up"],
                res["status_code"],
                res["latency_ms"],
                res.get("error_message"),
                now,
            )

        # Evaluate multi-region consensus if configured
        effective_is_up = bool(res["is_up"])
        consensus_waiting = False
        consensus_regions = max(1, int(m.get("consensus_regions") or 1))
        if consensus_regions > 1 and not is_heartbeat_checkin and m_type != "PUSH" and not effective_is_up:
            has_up, consensus_waiting, _, _ = await _evaluate_probe_consensus(
                db,
                monitor_id,
                int(m.get("interval_seconds") or 60),
                consensus_regions,
                datetime.now(timezone.utc),
            )
            if has_up:
                effective_is_up = True

        # 2. Retry / Consecutive-Failure State Machine
        threshold = max(1, int(m.get("failure_threshold") or 1))
        prev_failures = int(m.get("consecutive_failures") or 0)
        alert_payload = None
        anomaly_alert_payload = None
        consecutive_anomalies = int(m.get("consecutive_anomalies") or 0)
        last_anomaly_alerted_at = m.get("last_anomaly_alerted_at")

        if effective_is_up:
            consecutive_failures = 0
            new_status = "UP"
            if prev_status == "DOWN":
                duration = await _resolve_open_incident(db, monitor_id, now)
                alert_payload = {
                    "event_type": "RECOVERY",
                    "latency_ms": res["latency_ms"],
                    "duration_seconds": duration,
                }
            if m_type != "PUSH" and not is_heartbeat_checkin:
                ai_cfg = await get_ai_settings()
                z_thresh = float(ai_cfg.get("anomaly_z_threshold") or 2.5)
                anom = await detect_latency_anomaly(db, monitor_id, z_threshold=z_thresh)
                if anom.get("is_anomaly"):
                    consecutive_anomalies += 1
                    consec_req = max(1, int(ai_cfg.get("anomaly_consecutive_threshold") or 3))
                    if ai_cfg.get("proactive_anomaly_alerts") and consecutive_anomalies >= consec_req:
                        cooldown_ok = True
                        if last_anomaly_alerted_at:
                            try:
                                prev_dt = datetime.fromisoformat(last_anomaly_alerted_at)
                                if prev_dt.tzinfo is None:
                                    prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                                cooldown_ok = (datetime.now(timezone.utc) - prev_dt).total_seconds() >= 1800
                            except Exception:
                                cooldown_ok = True
                        if cooldown_ok:
                            anomaly_alert_payload = {
                                "event_type": "LATENCY_ANOMALY",
                                "cause": f"{anom.get('message')} ({consecutive_anomalies} consecutive spikes)",
                                "latency_ms": res["latency_ms"],
                            }
                            last_anomaly_alerted_at = now
                else:
                    consecutive_anomalies = 0
        else:
            consecutive_failures = prev_failures + 1
            consecutive_anomalies = 0
            if consecutive_failures >= threshold and not consensus_waiting:
                new_status = "DOWN"
                if prev_status != "DOWN":
                    cause = res["error_message"] or f"Status {res['status_code']}"
                    snapshot = _build_failure_snapshot(res)
                    c_inc = await db.execute(
                        """
                        INSERT INTO incidents (monitor_id, started_at, cause, failure_snapshot)
                        VALUES (?, ?, ?, ?)
                        """,
                        (monitor_id, now, cause, snapshot),
                    )
                    inc_id = c_inc.lastrowid
                    corr = await _correlate_new_incident(
                        db,
                        inc_id,
                        monitor_id,
                        m["name"],
                        cause,
                        now,
                    )
                    if corr:
                        if corr["is_new_group"]:
                            alert_payload = {
                                "event_type": "CORRELATED_OUTAGE",
                                "cause": corr["summary"],
                                "status_code": res["status_code"],
                            }
                    else:
                        alert_payload = {
                            "event_type": "DOWN",
                            "cause": cause,
                            "status_code": res["status_code"],
                        }
            else:
                new_status = "DEGRADED"

        # 3. SSL Expiry Alert Evaluation
        ssl_info = res.get("ssl", {})
        days_remaining = ssl_info.get("days_remaining")
        ssl_threshold = int(m["ssl_alert_threshold_days"]) if m.get("ssl_alert_threshold_days") is not None else 14
        prev_ssl_alert = m.get("last_ssl_alert_days")
        ssl_alert_payload = None

        if days_remaining is not None:
            bucket = _ssl_alert_bucket(days_remaining, ssl_threshold)
            if bucket is not None:
                if prev_ssl_alert is None or bucket < prev_ssl_alert:
                    ssl_alert_payload = {
                        "event_type": "SSL_EXPIRY",
                        "ssl_days_remaining": days_remaining,
                        "ssl_issuer": ssl_info.get("issuer") or m.get("ssl_issuer"),
                    }
                    new_last_ssl_alert_days = bucket
                else:
                    new_last_ssl_alert_days = prev_ssl_alert
            else:
                new_last_ssl_alert_days = None
        else:
            new_last_ssl_alert_days = prev_ssl_alert

        # 4. Update Monitor details
        last_heartbeat_at = now if is_heartbeat_checkin else m.get("last_heartbeat_at")
        await db.execute(
            """
            UPDATE monitors
            SET status = ?,
                consecutive_failures = ?,
                last_checked_at = ?,
                last_heartbeat_at = ?,
                last_status_code = ?,
                last_latency_ms = ?,
                ssl_issuer = COALESCE(?, ssl_issuer),
                ssl_expires_at = COALESCE(?, ssl_expires_at),
                ssl_days_remaining = COALESCE(?, ssl_days_remaining),
                last_ssl_alert_days = ?,
                consecutive_anomalies = ?,
                last_anomaly_alerted_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                consecutive_failures,
                now,
                last_heartbeat_at,
                res["status_code"],
                res["latency_ms"],
                ssl_info.get("issuer"),
                ssl_info.get("expires_at"),
                days_remaining,
                new_last_ssl_alert_days,
                consecutive_anomalies,
                last_anomaly_alerted_at,
                monitor_id,
            ),
        )

        await db.commit()

    # Dispatch outbound notifications after DB commit
    await _dispatch_monitor_alerts(monitor_id, m, [alert_payload, ssl_alert_payload, anomaly_alert_payload], now)


async def ping_single_monitor(monitor_id: int):
    """Checks a single monitor (active probe or passive PUSH deadline), updates status, and manages incidents."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,))
        row = await cursor.fetchone()
        if not row:
            return
        m = dict(row)

        now_dt = datetime.now(timezone.utc)
        in_maint, expired_maint = is_in_maintenance(m, now_dt)
        if in_maint:
            if m["status"] != "MAINTENANCE":
                await db.execute(
                    "UPDATE monitors SET status = 'MAINTENANCE', consecutive_failures = 0 WHERE id = ?",
                    (monitor_id,),
                )
                await db.commit()
            return
        if expired_maint:
            await db.execute("UPDATE monitors SET maintenance_until = NULL WHERE id = ?", (monitor_id,))
            await db.commit()

    m_type = (m.get("monitor_type") or "HTTP").upper()
    if m_type == "PUSH":
        overdue, res = _evaluate_push_deadline(m, now_dt)
        if not overdue and not m.get("last_heartbeat_at"):
            # Waiting for initial heartbeat within grace window; stay PENDING
            return
    else:
        res = await _run_check(m)

    await apply_check_outcome(monitor_id, m, res, now_iso(), is_heartbeat_checkin=False)


async def process_incident_escalations(now_dt: Optional[datetime] = None) -> int:
    """Escalates unacknowledged open incidents that exceed the configured escalation delay."""
    settings = await get_alert_settings()
    if not settings.get("enabled") or not settings.get("escalation_enabled"):
        return 0

    delay_seconds = max(1, int(settings.get("escalation_delay_minutes") or 15)) * 60
    esc_channels = settings.get("escalation_channels") or ["email", "webhook"]
    if not esc_channels:
        return 0

    curr_dt = now_dt or datetime.now(timezone.utc)
    now_str = curr_dt.isoformat()
    escalated_count = 0

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute(
            """
            SELECT i.id, i.monitor_id, i.started_at, i.cause,
                   m.name AS monitor_name, m.url AS monitor_url, m.last_status_code
            FROM incidents i
            JOIN monitors m ON m.id = i.monitor_id
            WHERE i.resolved_at IS NULL
              AND i.acked_at IS NULL
              AND i.escalated_at IS NULL
            """
        )
        open_incidents = [dict(r) for r in await c.fetchall()]

    for inc in open_incidents:
        try:
            started_dt = datetime.fromisoformat(inc["started_at"])
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=timezone.utc)
            elapsed = (curr_dt - started_dt).total_seconds()
        except Exception:
            continue

        if elapsed < delay_seconds:
            continue

        res = await dispatch_alert(
            event_type="ESCALATION",
            monitor_name=inc["monitor_name"],
            url=inc["monitor_url"],
            cause=inc.get("cause"),
            status_code=inc.get("last_status_code"),
            duration_seconds=int(elapsed),
            allowed_channels=esc_channels,
            force=True,
        )
        if not res.get("skipped"):
            async with get_db() as db:
                await db.execute(
                    "UPDATE incidents SET escalated_at = ? WHERE id = ? AND escalated_at IS NULL",
                    (now_str, inc["id"]),
                )
                await db.commit()
            escalated_count += 1

    return escalated_count


async def maybe_send_weekly_digest(now_dt: Optional[datetime] = None, force: bool = False) -> Optional[dict[str, Any]]:
    """Dispatches the AI Weekly SLA Digest if enabled and 7+ days have passed (or forced)."""
    ai_cfg = await get_ai_settings()
    if not force and not ai_cfg.get("weekly_digest_enabled"):
        return None

    curr_dt = now_dt or datetime.now(timezone.utc)
    last_sent = ai_cfg.get("last_weekly_digest_at")
    if not force and last_sent:
        try:
            last_dt = datetime.fromisoformat(last_sent)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if (curr_dt - last_dt).total_seconds() < 7 * 86400:
                return None
        except Exception:
            pass

    digest = await generate_weekly_digest(days=7)
    dispatch_res = await dispatch_alert(
        event_type="WEEKLY_DIGEST",
        monitor_name=f"Fleet SLA {digest['fleet_sla_pct']}%",
        url="UptimePulse Weekly Report",
        cause=digest["summary"],
        force=True,
    )
    if not dispatch_res.get("skipped"):
        async with get_db() as db:
            await db.execute(
                "UPDATE ai_settings SET last_weekly_digest_at = ? WHERE id = 1",
                (curr_dt.isoformat(),),
            )
            await db.commit()
    return {"digest": digest, "dispatch": dispatch_res}


async def worker_loop():
    """Infinite background loop that checks all monitors according to their intervals."""
    last_prune_dt: Optional[datetime] = None
    retention_days = int(os.environ.get("UPTIME_LOG_RETENTION_DAYS", "30"))

    while True:
        try:
            async with get_db() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    """
                    SELECT id, interval_seconds, last_checked_at, status, maintenance_mode,
                           maintenance_until, monitor_type, heartbeat_grace_seconds,
                           last_heartbeat_at, created_at
                    FROM monitors
                    """
                )
                monitors = await cursor.fetchall()

            now_dt = datetime.now(timezone.utc)
            tasks = []
            for row in monitors:
                m = dict(row)
                in_maint, expired_maint = is_in_maintenance(m, now_dt)
                if in_maint:
                    if m["status"] != "MAINTENANCE":
                        tasks.append(ping_single_monitor(m["id"]))
                    continue

                if (m.get("monitor_type") or "HTTP").upper() == "PUSH":
                    overdue, _ = _evaluate_push_deadline(m, now_dt)
                    if not overdue:
                        continue
                    effective_interval = 5 if m["status"] == "DEGRADED" else m["interval_seconds"]
                    if not m["last_checked_at"]:
                        tasks.append(ping_single_monitor(m["id"]))
                    else:
                        try:
                            last_dt = datetime.fromisoformat(m["last_checked_at"])
                            if (now_dt - last_dt).total_seconds() >= effective_interval:
                                tasks.append(ping_single_monitor(m["id"]))
                        except Exception:
                            tasks.append(ping_single_monitor(m["id"]))
                    continue

                should_check = expired_maint or m["status"] == "MAINTENANCE"
                if not should_check:
                    if not m["last_checked_at"]:
                        should_check = True
                    else:
                        effective_interval = 5 if m["status"] == "DEGRADED" else m["interval_seconds"]
                        try:
                            last_dt = datetime.fromisoformat(m["last_checked_at"])
                            if (now_dt - last_dt).total_seconds() >= effective_interval:
                                should_check = True
                        except Exception:
                            should_check = True

                if should_check:
                    tasks.append(ping_single_monitor(m["id"]))

            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

            await process_incident_escalations(now_dt)
            await maybe_send_weekly_digest(now_dt)

            # Hourly retention cleanup of raw ping_logs older than retention_days
            if last_prune_dt is None or (now_dt - last_prune_dt).total_seconds() >= 3600:
                await prune_old_ping_logs(retention_days)
                last_prune_dt = now_dt

        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Worker Error] {e}")

        # Sleep briefly before evaluating next due intervals
        await asyncio.sleep(5)
