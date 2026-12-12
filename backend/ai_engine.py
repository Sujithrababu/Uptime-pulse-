"""AI Observability Engine: offline latency anomaly detection + LLM/heuristic incident & ops copilot."""

from datetime import datetime, timedelta, timezone
import json
import math
import re
from typing import Any, Optional
from urllib.parse import urlparse
import aiosqlite
import httpx

from analytics import get_monitor_metrics
from database import get_db, now_iso

VALID_AI_PROVIDERS = {"OFFLINE", "GEMINI", "OPENAI", "OLLAMA"}
ALL_CHANNELS = ("discord", "telegram", "slack", "webhook", "email")


async def get_ai_settings() -> dict[str, Any]:
    """Fetches AI provider & anomaly detection settings from SQLite."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM ai_settings WHERE id = 1")
        row = await c.fetchone()
        if not row:
            return {
                "provider": "OFFLINE",
                "model": "",
                "api_key": "",
                "base_url": "",
                "anomaly_z_threshold": 2.5,
                "proactive_anomaly_alerts": False,
                "anomaly_consecutive_threshold": 3,
                "weekly_digest_enabled": False,
                "last_weekly_digest_at": None,
                "updated_at": None,
            }
        data = dict(row)
        data["provider"] = (data.get("provider") or "OFFLINE").upper()
        data["anomaly_z_threshold"] = float(data.get("anomaly_z_threshold") or 2.5)
        data["proactive_anomaly_alerts"] = bool(data.get("proactive_anomaly_alerts", 0))
        data["anomaly_consecutive_threshold"] = max(1, int(data.get("anomaly_consecutive_threshold") or 3))
        data["weekly_digest_enabled"] = bool(data.get("weekly_digest_enabled", 0))
        return data


async def detect_latency_anomaly(
    db: aiosqlite.Connection,
    monitor_id: int,
    z_threshold: float = 2.5,
) -> dict[str, Any]:
    """Detects abnormal latency spikes comparing the latest healthy ping against prior baseline."""
    c = await db.execute(
        """
        SELECT latency_ms
        FROM ping_logs
        WHERE monitor_id = ? AND is_up = 1
        ORDER BY id DESC
        LIMIT 60
        """,
        (monitor_id,),
    )
    rows = await c.fetchall()
    values = [int(r["latency_ms"]) for r in rows]

    if len(values) < 6:
        return {
            "is_anomaly": False,
            "z_score": 0.0,
            "baseline_mean_ms": int(sum(values) / len(values)) if values else 0,
            "current_latency_ms": values[0] if values else 0,
            "severity": "NONE",
            "message": None,
        }

    latest = values[0]
    baseline = values[1:]
    mean = sum(baseline) / len(baseline)
    variance = sum((x - mean) ** 2 for x in baseline) / len(baseline)
    std = math.sqrt(variance)
    # 15ms floor prevents tiny local network jitter from triggering false anomaly alerts
    effective_std = max(std, 15.0)
    z_score = round((latest - mean) / effective_std, 2)

    is_anomaly = z_score >= z_threshold and latest >= max(80.0, mean * 1.5)
    severity = "HIGH" if z_score >= (z_threshold + 1.5) else ("MEDIUM" if is_anomaly else "NONE")
    message = (
        f"Latency spike: {latest} ms vs {int(round(mean))} ms baseline ({z_score}σ)"
        if is_anomaly
        else None
    )

    return {
        "is_anomaly": is_anomaly,
        "z_score": z_score,
        "baseline_mean_ms": int(round(mean)),
        "current_latency_ms": latest,
        "severity": severity,
        "message": message,
    }


async def call_configured_llm(
    settings: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
) -> tuple[Optional[str], str]:
    """Calls Gemini, OpenAI-compatible, or Ollama HTTP API if configured. Returns (text, provider_used)."""
    provider = (settings.get("provider") or "OFFLINE").upper()
    api_key = (settings.get("api_key") or "").strip()
    model = (settings.get("model") or "").strip()
    base_url = (settings.get("base_url") or "").strip().rstrip("/")

    if provider == "OFFLINE":
        return None, "OFFLINE"

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            if provider == "GEMINI":
                if not api_key:
                    return None, "OFFLINE_FALLBACK"
                gemini_model = model or "gemini-2.5-flash"
                endpoint = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{gemini_model}:generateContent?key={api_key}"
                )
                payload = {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                }
                res = await client.post(endpoint, json=payload)
                if 200 <= res.status_code < 300:
                    data = res.json()
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    if text:
                        return text, f"GEMINI ({gemini_model})"

            elif provider == "OPENAI":
                if not api_key:
                    return None, "OFFLINE_FALLBACK"
                openai_model = model or "gpt-4o-mini"
                endpoint = f"{base_url or 'https://api.openai.com/v1'}/chat/completions"
                payload = {
                    "model": openai_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                res = await client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
                if 200 <= res.status_code < 300:
                    data = res.json()
                    text = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                    if text:
                        return text, f"OPENAI ({openai_model})"

            elif provider == "OLLAMA":
                ollama_model = model or "llama3.1"
                endpoint = f"{base_url or 'http://localhost:11434'}/api/chat"
                payload = {
                    "model": ollama_model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                res = await client.post(endpoint, json=payload)
                if 200 <= res.status_code < 300:
                    data = res.json()
                    text = data.get("message", {}).get("content", "").strip()
                    if text:
                        return text, f"OLLAMA ({ollama_model})"
    except Exception:
        pass

    return None, "OFFLINE_FALLBACK"


def _heuristic_incident_analysis(
    monitor: dict[str, Any],
    incident: dict[str, Any],
    surrounding_logs: list[dict[str, Any]],
) -> str:
    """Produces a structured diagnostic root-cause & checklist without an external LLM."""
    cause = (incident.get("cause") or "Unknown error").strip()
    cause_lower = cause.lower()
    protocol = (monitor.get("monitor_type") or "HTTP").upper()
    duration = incident.get("duration_seconds")
    duration_text = f"{duration}s" if duration is not None else "Ongoing"

    if "name or service not known" in cause_lower or "name resolution" in cause_lower or "dns" in cause_lower:
        hypothesis = "DNS resolution failed — the hostname could not be resolved to an IP address."
        checks = [
            "Verify the domain's A/AAAA/CNAME records and ensure the domain has not expired.",
            "Check DNS provider health or local resolver connectivity on the monitoring host.",
            "Confirm there are no typos in the configured monitor target.",
        ]
    elif "timed out" in cause_lower or "timeout" in cause_lower:
        hypothesis = "Target accepted or dropped packets without responding within the timeout window (server overload, firewall drop, or upstream hang)."
        checks = [
            "Inspect CPU, memory, and thread/worker saturation on the target server.",
            "Check database slow queries or upstream API calls blocking request handlers.",
            "Verify firewall/security-group rules allow inbound traffic from UptimePulse.",
        ]
    elif "502" in cause or "503" in cause or "504" in cause:
        hypothesis = "Reverse proxy or load balancer returned a 502/503/504 gateway error because the upstream app process was unavailable or overloaded."
        checks = [
            "Check Nginx/Caddy/ALB error logs and confirm the backend app service is running.",
            "Inspect recent deployments, OOM kills (`dmesg`), or port mismatches.",
        ]
    elif "500" in cause:
        hypothesis = "Application server crashed internally while handling the health request (HTTP 500)."
        checks = [
            "Review application stack traces around the incident start timestamp.",
            "Verify database connection pool and required environment variables.",
        ]
    elif "keyword" in cause_lower:
        hypothesis = "The endpoint returned an HTTP success code, but the response body failed the configured keyword assertion."
        checks = [
            "Inspect the raw response HTML/JSON for maintenance banners or partial error templates.",
            "Confirm the health endpoint checks downstream dependencies (DB/cache).",
        ]
    elif "ssl" in cause_lower or "tls" in cause_lower or "certificate" in cause_lower:
        hypothesis = "TLS/SSL handshake failed due to an expired, mismatched, or untrusted certificate."
        checks = [
            "Check certificate expiration date and intermediate CA chain on the server.",
            "Renew the certificate (e.g. Certbot/ACME) and reload the web server.",
        ]
    elif "connection failed" in cause_lower or "refused" in cause_lower:
        hypothesis = f"TCP/network connection to the {protocol} target was refused or unreachable."
        checks = [
            "Verify the target service is listening on the expected host and port.",
            "Check recent host reboots, crash loops, or firewall changes.",
        ]
    else:
        hypothesis = f"Monitor failed health assertion with cause: {cause}."
        checks = [
            "Inspect server logs around the outage start time.",
            "Run a manual check from the monitoring host to reproduce the failure.",
        ]

    up_latencies = [l["latency_ms"] for l in surrounding_logs if l.get("is_up")]
    avg_lat = f"{int(sum(up_latencies) / len(up_latencies))} ms" if up_latencies else "N/A"
    ssl_note = (
        f"SSL expires in {monitor['ssl_days_remaining']} days ({monitor.get('ssl_issuer') or 'Unknown issuer'})."
        if monitor.get("ssl_days_remaining") is not None
        else "No SSL certificate data recorded."
    )

    checklist_md = "\n".join(f"- {item}" for item in checks)
    return (
        f"### Root Cause Hypothesis\n"
        f"{hypothesis}\n\n"
        f"### Evidence Observed\n"
        f"- **Service:** {monitor['name']} (`{protocol}` — `{monitor['url']}`)\n"
        f"- **Trigger Cause:** `{cause}`\n"
        f"- **Started:** {incident['started_at']} | **Duration:** {duration_text}\n"
        f"- **Surrounding Healthy Latency Avg:** {avg_lat}\n"
        f"- **TLS Status:** {ssl_note}\n\n"
        f"### Troubleshooting Checklist\n"
        f"{checklist_md}\n\n"
        f"### Post-Mortem Summary\n"
        f"At {incident['started_at']}, **{monitor['name']}** failed health verification (`{cause}`). "
        f"{'The service recovered after ' + str(duration) + 's.' if duration is not None else 'The outage is currently ongoing.'}"
    )


async def analyze_incident(incident_id: int, refresh: bool = False) -> Optional[dict[str, Any]]:
    """Generates or returns cached AI root-cause analysis and post-mortem for an incident."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c_inc = await db.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,))
        inc_row = await c_inc.fetchone()
        if not inc_row:
            return None
        incident = dict(inc_row)

        if incident.get("ai_analysis") and not refresh:
            return {
                "incident_id": incident_id,
                "provider": "CACHED",
                "analysis": incident["ai_analysis"],
            }

        c_mon = await db.execute("SELECT * FROM monitors WHERE id = ?", (incident["monitor_id"],))
        mon_row = await c_mon.fetchone()
        if not mon_row:
            return None
        monitor = dict(mon_row)

        c_logs = await db.execute(
            """
            SELECT status_code, latency_ms, is_up, error_message, created_at
            FROM ping_logs
            WHERE monitor_id = ?
            ORDER BY id DESC
            LIMIT 15
            """,
            (monitor["id"],),
        )
        logs = [dict(r) for r in await c_logs.fetchall()]

    settings = await get_ai_settings()
    system_prompt = (
        "You are an expert Site Reliability Engineer (SRE). Analyze the website/service outage telemetry "
        "and produce concise Markdown with sections: Root Cause Hypothesis, Evidence Observed, "
        "Troubleshooting Checklist, and Post-Mortem Summary. Only cite facts present in the telemetry."
    )
    user_prompt = (
        f"Monitor: {monitor['name']} (type={monitor.get('monitor_type', 'HTTP')}, target={monitor['url']})\n"
        f"Incident: id={incident['id']}, started_at={incident['started_at']}, "
        f"resolved_at={incident.get('resolved_at')}, duration_seconds={incident.get('duration_seconds')}, "
        f"cause={incident.get('cause')}\n"
        f"Failure Snapshot: {incident.get('failure_snapshot')}\n"
        f"SSL: issuer={monitor.get('ssl_issuer')}, days_remaining={monitor.get('ssl_days_remaining')}\n"
        f"Recent Ping Logs (newest first): {logs}"
    )

    llm_text, provider_used = await call_configured_llm(settings, system_prompt, user_prompt)
    analysis = llm_text or _heuristic_incident_analysis(monitor, incident, logs)

    async with get_db() as db:
        await db.execute("UPDATE incidents SET ai_analysis = ? WHERE id = ?", (analysis, incident_id))
        await db.commit()

    return {
        "incident_id": incident_id,
        "provider": provider_used,
        "analysis": analysis,
    }


async def _gather_ops_context() -> dict[str, Any]:
    """Collects live monitor metrics, anomalies, SSL warnings, and recent incidents for the AI copilot."""
    settings = await get_ai_settings()
    z_thresh = float(settings.get("anomaly_z_threshold") or 2.5)

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c_mon = await db.execute("SELECT * FROM monitors ORDER BY name ASC")
        monitor_rows = await c_mon.fetchall()

        monitors_summary = []
        for row in monitor_rows:
            m = dict(row)
            metrics = await get_monitor_metrics(db, m["id"])
            anomaly = await detect_latency_anomaly(db, m["id"], z_threshold=z_thresh)
            monitors_summary.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "type": m.get("monitor_type") or "HTTP",
                    "url": m["url"],
                    "status": m["status"],
                    "last_latency_ms": m["last_latency_ms"],
                    "uptime_24h": metrics["uptime_24h"],
                    "uptime_30d": metrics["uptime_30d"],
                    "p95_latency_ms": metrics["p95_latency_ms"],
                    "ssl_days_remaining": m["ssl_days_remaining"],
                    "ssl_issuer": m["ssl_issuer"],
                    "anomaly": anomaly,
                }
            )

        c_inc = await db.execute(
            """
            SELECT i.id, m.name AS monitor_name, i.started_at, i.resolved_at, i.duration_seconds, i.cause
            FROM incidents i
            JOIN monitors m ON m.id = i.monitor_id
            ORDER BY i.id DESC
            LIMIT 15
            """
        )
        incidents = [dict(r) for r in await c_inc.fetchall()]

    return {"monitors": monitors_summary, "recent_incidents": incidents}


def _offline_ops_answer(question: str, context: dict[str, Any]) -> str:
    """Deterministic natural-language assistant grounded in live monitor & incident telemetry."""
    q = question.lower()
    monitors = context["monitors"]
    incidents = context["recent_incidents"]

    if not monitors:
        return "No monitors are registered yet. Add a website, TCP port, or DNS monitor first so I can analyze its health."

    down = [m for m in monitors if m["status"] == "DOWN"]
    degraded = [m for m in monitors if m["status"] == "DEGRADED"]
    anomalies = [m for m in monitors if m["anomaly"]["is_anomaly"]]
    expiring_ssl = [
        m for m in monitors if m["ssl_days_remaining"] is not None and m["ssl_days_remaining"] <= 14
    ]
    slowest = sorted(
        [m for m in monitors if m["last_latency_ms"] is not None],
        key=lambda x: x["last_latency_ms"],
        reverse=True,
    )

    if any(word in q for word in ["slow", "latency", "fast", "speed", "p95"]):
        if not slowest:
            return "No latency measurements have been recorded yet."
        lines = ["**Slowest Monitors (by latest response time & P95):**"]
        for m in slowest[:5]:
            anom = f" — **ANOMALY ({m['anomaly']['message']})**" if m["anomaly"]["is_anomaly"] else ""
            lines.append(
                f"- **{m['name']}**: {m['last_latency_ms']} ms latest (P95: {m['p95_latency_ms']} ms){anom}"
            )
        return "\n".join(lines)

    if any(word in q for word in ["ssl", "cert", "tls", "expir"]):
        ssl_sites = [m for m in monitors if m["ssl_days_remaining"] is not None]
        if not ssl_sites:
            return "No HTTPS SSL certificates have been inspected yet."
        ssl_sites.sort(key=lambda x: x["ssl_days_remaining"])
        lines = ["**SSL Certificate Status (soonest expiring first):**"]
        for m in ssl_sites:
            flag = " (Warning <= 14d)" if m["ssl_days_remaining"] <= 14 else ""
            lines.append(
                f"- **{m['name']}**: {m['ssl_days_remaining']} days remaining (Issuer: {m['ssl_issuer'] or 'Unknown'}){flag}"
            )
        return "\n".join(lines)

    if any(word in q for word in ["anomal", "spike", "degrad"]):
        if not anomalies and not degraded:
            return "No latency anomalies or degraded monitors are currently detected across your fleet."
        lines = []
        if anomalies:
            lines.append("**Latency Anomalies Detected:**")
            for m in anomalies:
                lines.append(f"- **{m['name']}**: {m['anomaly']['message']}")
        if degraded:
            lines.append("**Degraded Monitors (Retrying):**")
            for m in degraded:
                lines.append(f"- **{m['name']}** ({m['url']})")
        return "\n".join(lines)

    if any(word in q for word in ["outage", "incident", "down", "fail", "broken", "error"]):
        lines = []
        if down:
            lines.append(f"**Currently DOWN ({len(down)}):** " + ", ".join(m["name"] for m in down))
        else:
            lines.append("No monitors are currently DOWN.")
        if incidents:
            lines.append("\n**Recent Incidents:**")
            for inc in incidents[:6]:
                dur = f"resolved in {inc['duration_seconds']}s" if inc["resolved_at"] else "ONGOING"
                lines.append(f"- **{inc['monitor_name']}**: {inc['cause'] or 'Outage'} ({dur})")
        else:
            lines.append("No incidents have been recorded yet.")
        return "\n".join(lines)

    # Default fleet overview
    up_count = sum(1 for m in monitors if m["status"] == "UP")
    lines = [
        f"**Fleet Health Overview ({len(monitors)} monitors):** {up_count} UP, {len(degraded)} Degraded, {len(down)} DOWN.",
    ]
    if anomalies:
        lines.append(f"**Latency Anomalies ({len(anomalies)}):** " + ", ".join(m["name"] for m in anomalies))
    if expiring_ssl:
        lines.append(
            "**SSL Expiring Soon:** "
            + ", ".join(f"{m['name']} ({m['ssl_days_remaining']}d)" for m in expiring_ssl)
        )
    if slowest:
        top = slowest[0]
        lines.append(f"**Slowest Right Now:** {top['name']} at {top['last_latency_ms']} ms (P95: {top['p95_latency_ms']} ms)")
    if incidents:
        lines.append(f"**Latest Incident:** {incidents[0]['monitor_name']} — {incidents[0]['cause'] or 'Outage'}")
    return "\n".join(lines)


async def answer_ops_question(question: str) -> dict[str, Any]:
    """Answers a natural-language operations question using live telemetry and optional LLM."""
    context = await _gather_ops_context()
    settings = await get_ai_settings()

    system_prompt = (
        "You are UptimePulse AI Ops Copilot. Answer the operator's question concisely using ONLY "
        "the live monitoring telemetry JSON provided. Highlight outages, latency anomalies, and expiring SSL certs."
    )
    user_prompt = f"Question: {question}\n\nLive Telemetry:\n{context}"

    llm_text, provider_used = await call_configured_llm(settings, system_prompt, user_prompt)
    answer = llm_text or _offline_ops_answer(question, context)

    return {
        "answer": answer,
        "provider": provider_used,
        "monitor_count": len(context["monitors"]),
        "incident_count": len(context["recent_incidents"]),
    }


async def generate_weekly_digest(days: int = 7) -> dict[str, Any]:
    """Generates a weekly SLA & reliability digest across all monitored services."""
    days = max(1, min(int(days or 7), 90))
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c_mon = await db.execute("SELECT id, name, url, monitor_type, status, last_latency_ms FROM monitors ORDER BY name ASC")
        monitor_rows = [dict(r) for r in await c_mon.fetchall()]

        services = []
        for m in monitor_rows:
            metrics = await get_monitor_metrics(db, m["id"])
            services.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "url": m["url"],
                    "monitor_type": m.get("monitor_type") or "HTTP",
                    "status": m["status"],
                    "uptime_7d": metrics["uptime_7d"],
                    "uptime_30d": metrics["uptime_30d"],
                    "p95_latency_ms": metrics["p95_latency_ms"],
                    "last_latency_ms": m.get("last_latency_ms") or 0,
                }
            )

        c_inc = await db.execute(
            """
            SELECT i.id, i.monitor_id, m.name AS monitor_name, i.started_at, i.resolved_at,
                   i.duration_seconds, i.cause
            FROM incidents i
            JOIN monitors m ON m.id = i.monitor_id
            WHERE i.started_at >= ?
            ORDER BY i.id DESC
            """,
            (cutoff_iso,),
        )
        recent_incidents = [dict(r) for r in await c_inc.fetchall()]

    fleet_sla_pct = round(
        sum(s["uptime_7d"] for s in services) / len(services),
        2,
    ) if services else 100.0
    slowest_endpoints = sorted(
        services,
        key=lambda s: (s["p95_latency_ms"], s["last_latency_ms"]),
        reverse=True,
    )[:5]

    resolved_durations = [int(i["duration_seconds"]) for i in recent_incidents if i.get("duration_seconds") is not None]
    avg_mttr = int(round(sum(resolved_durations) / len(resolved_durations))) if resolved_durations else 0

    by_monitor: dict[str, int] = {}
    for inc in recent_incidents:
        by_monitor[inc["monitor_name"]] = by_monitor.get(inc["monitor_name"], 0) + 1
    recurring_patterns = [
        {"monitor_name": name, "incident_count": cnt}
        for name, cnt in sorted(by_monitor.items(), key=lambda x: x[1], reverse=True)
        if cnt >= 1
    ][:5]

    offline_lines = [
        f"### Weekly Reliability & SLA Digest ({days}d)",
        f"- **Fleet SLA ({days}d avg):** {fleet_sla_pct}% across {len(services)} service(s)",
        f"- **Incidents:** {len(recent_incidents)} total | **Avg MTTR:** {avg_mttr}s",
    ]
    if slowest_endpoints:
        offline_lines.append("\n**Slowest Endpoints (P95):**")
        for s in slowest_endpoints:
            offline_lines.append(f"- {s['name']}: P95 {s['p95_latency_ms']} ms (7d uptime {s['uptime_7d']}%)")
    if recurring_patterns:
        offline_lines.append("\n**Most Frequent Incidents:**")
        for p in recurring_patterns:
            offline_lines.append(f"- {p['monitor_name']}: {p['incident_count']} incident(s)")
    else:
        offline_lines.append("\nNo incidents occurred during this window.")
    offline_summary = "\n".join(offline_lines)

    settings = await get_ai_settings()
    system_prompt = (
        "You are an SRE writing a concise Weekly Reliability Digest in Markdown. "
        "Include Fleet SLA %, Incident Summary & MTTR, Slowest Endpoints, and Recurring Incident Patterns."
    )
    user_prompt = (
        f"Window: {days} days\nFleet SLA: {fleet_sla_pct}%\n"
        f"Services: {services}\nIncidents: {recent_incidents}"
    )
    llm_text, provider_used = await call_configured_llm(settings, system_prompt, user_prompt)
    summary_md = llm_text or offline_summary

    return {
        "window_days": days,
        "generated_at": now_iso(),
        "provider": provider_used,
        "fleet_sla_pct": fleet_sla_pct,
        "monitor_count": len(services),
        "total_incidents": len(recent_incidents),
        "avg_mttr_seconds": avg_mttr,
        "slowest_endpoints": slowest_endpoints,
        "recurring_patterns": recurring_patterns,
        "summary": summary_md,
    }


def _offline_parse_monitor_prompt(prompt: str) -> tuple[dict[str, Any], str]:
    """Deterministic natural-language monitor parser when no external LLM is configured."""
    text = prompt.strip()
    lower = text.lower()

    # 1. Determine monitor type & target URL/host
    monitor_type = "HTTP"
    url_match = re.search(r"https?://[^\s,;'\"`]+", text, re.IGNORECASE)
    host_port_match = re.search(r"\b([a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|localhost|\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})\b", text)
    domain_match = re.search(r"\b([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)\b", text)

    if any(k in lower for k in ("heartbeat", "cron", "push monitor", "passive")):
        monitor_type = "PUSH"
    elif "tcp" in lower or (host_port_match and not url_match):
        monitor_type = "TCP"
    elif "dns" in lower:
        monitor_type = "DNS"

    if monitor_type == "PUSH":
        url = "push://heartbeat"
    elif url_match:
        url = url_match.group(0).rstrip(".,)")
    elif host_port_match:
        url = f"{host_port_match.group(1)}:{host_port_match.group(2)}"
    elif domain_match:
        dom = domain_match.group(1)
        url = dom if monitor_type in {"TCP", "DNS"} else f"https://{dom}"
    else:
        url = "https://example.com"

    # 2. Interval parsing (e.g., "every 30s", "every 5m", "every 1 hour")
    interval_seconds = 60
    int_match = re.search(r"(?:every|interval)\s+(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)?\b", lower)
    if int_match:
        val = int(int_match.group(1))
        unit = (int_match.group(2) or "s")[0]
        if unit == "m":
            interval_seconds = val * 60
        elif unit == "h":
            interval_seconds = val * 3600
        else:
            interval_seconds = val
    interval_seconds = max(10, min(interval_seconds, 3600))

    # 3. Failure threshold (e.g., "after 3 fails", "3 failures", "3 retries")
    failure_threshold = 2
    fail_match = re.search(r"(?:after\s+)?(\d+)\s*(?:consecutive\s+)?(?:fail|fails|failure|failures|retry|retries)", lower)
    if fail_match:
        failure_threshold = max(1, min(int(fail_match.group(1)), 10))

    # 4. JSONPath assertion (e.g., "JSON status=ok", "json $.data.ok == true")
    json_path = ""
    json_expected_value = ""
    jp_match = re.search(r"json(?:\s+path)?\s+(\$?\.[a-zA-Z0-9_.\[\]]+|[a-zA-Z0-9_.]+)\s*(?:==|=|is)\s*['\"]?([a-zA-Z0-9_.-]+)['\"]?", text, re.IGNORECASE)
    if jp_match:
        raw_path = jp_match.group(1)
        json_path = raw_path if raw_path.startswith("$") else f"$.{raw_path.lstrip('.')}"
        json_expected_value = jp_match.group(2)

    # 5. Keyword & Expected Status & Max Latency SLA
    keyword = ""
    kw_match = re.search(r"(?:contains|keyword)\s+['\"]([^'\"]+)['\"]", text, re.IGNORECASE)
    if kw_match:
        keyword = kw_match.group(1).strip()

    expected_status = "200-399"
    st_match = re.search(r"(?:status(?:\s+code)?|expect)\s+(\d{3}(?:-\d{3})?(?:,\d{3})*)", lower)
    if st_match:
        expected_status = st_match.group(1)

    max_latency_ms = None
    lat_match = re.search(r"(?:under|below|sla|max(?:_latency)?|<)\s*(\d+)\s*ms\b", lower)
    if lat_match:
        max_latency_ms = max(10, min(int(lat_match.group(1)), 60000))

    # 6. HTTP Method
    http_method = "GET"
    for m in ("POST", "HEAD"):
        if re.search(rf"\b{m}\b", text):
            http_method = m
            break

    # 7. Alert Channels
    mentioned_channels = [ch for ch in ALL_CHANNELS if re.search(rf"\b{ch}\b", lower)]
    alert_channels = mentioned_channels if mentioned_channels else list(ALL_CHANNELS)

    # 8. Friendly Name & Group
    parsed_host = urlparse(url).hostname or url
    name = parsed_host if monitor_type != "PUSH" else "Heartbeat Job"
    name_match = re.search(r"(?:named|called)\s+['\"]([^'\"]+)['\"]", text, re.IGNORECASE)
    if name_match:
        name = name_match.group(1).strip()

    group_name = ""
    grp_match = re.search(r"(?:group|in)\s+['\"]([a-zA-Z0-9 _-]+)['\"]", text, re.IGNORECASE)
    if grp_match:
        group_name = grp_match.group(1).strip()

    preview = {
        "name": name,
        "url": url,
        "monitor_type": monitor_type,
        "interval_seconds": interval_seconds,
        "http_method": http_method,
        "expected_status": expected_status,
        "keyword": keyword,
        "json_path": json_path,
        "json_expected_value": json_expected_value,
        "max_latency_ms": max_latency_ms,
        "failure_threshold": failure_threshold,
        "verify_ssl": "strict ssl" in lower or "verify ssl" in lower,
        "alert_channels": alert_channels,
        "group_name": group_name,
        "tags": [],
    }
    explanation = (
        f"Parsed {monitor_type} monitor for `{url}` every {interval_seconds}s "
        f"(threshold: {failure_threshold}, channels: {', '.join(alert_channels)})."
    )
    return preview, explanation


async def parse_natural_language_monitor(prompt: str) -> dict[str, Any]:
    """Converts a plain-English monitoring request into a validated monitor config preview."""
    clean_prompt = prompt.strip()
    offline_preview, offline_expl = _offline_parse_monitor_prompt(clean_prompt)
    settings = await get_ai_settings()

    system_prompt = (
        "Convert the user's monitoring request into a single JSON object with keys: "
        "name, url, monitor_type (HTTP|TCP|DNS|PUSH), interval_seconds (10-3600), "
        "http_method (GET|HEAD|POST), expected_status, keyword, json_path, json_expected_value, "
        "max_latency_ms (integer or null), failure_threshold (1-10), verify_ssl (bool), "
        "alert_channels (subset of [discord,telegram,slack,webhook,email]), group_name, tags (list). "
        "Return ONLY valid JSON."
    )
    llm_text, provider_used = await call_configured_llm(settings, system_prompt, clean_prompt)

    preview = dict(offline_preview)
    explanation = offline_expl
    final_provider = "OFFLINE"

    if llm_text:
        try:
            raw_json = llm_text.strip()
            if raw_json.startswith("```"):
                raw_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json, flags=re.DOTALL).strip()
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                m_type = str(parsed.get("monitor_type") or preview["monitor_type"]).upper()
                if m_type in {"HTTP", "TCP", "DNS", "PUSH"}:
                    preview["monitor_type"] = m_type
                if parsed.get("name"):
                    preview["name"] = str(parsed["name"]).strip()[:80]
                if parsed.get("url"):
                    preview["url"] = str(parsed["url"]).strip()
                if parsed.get("interval_seconds") is not None:
                    preview["interval_seconds"] = max(10, min(int(parsed["interval_seconds"]), 3600))
                if parsed.get("http_method") and str(parsed["http_method"]).upper() in {"GET", "HEAD", "POST"}:
                    preview["http_method"] = str(parsed["http_method"]).upper()
                if parsed.get("expected_status"):
                    preview["expected_status"] = str(parsed["expected_status"]).strip()
                if parsed.get("keyword") is not None:
                    preview["keyword"] = str(parsed["keyword"]).strip()
                if parsed.get("json_path") is not None:
                    preview["json_path"] = str(parsed["json_path"]).strip()
                if parsed.get("json_expected_value") is not None:
                    preview["json_expected_value"] = str(parsed["json_expected_value"]).strip()
                if parsed.get("max_latency_ms") is not None:
                    preview["max_latency_ms"] = max(10, min(int(parsed["max_latency_ms"]), 60000))
                if parsed.get("failure_threshold") is not None:
                    preview["failure_threshold"] = max(1, min(int(parsed["failure_threshold"]), 10))
                if parsed.get("verify_ssl") is not None:
                    preview["verify_ssl"] = bool(parsed["verify_ssl"])
                if isinstance(parsed.get("alert_channels"), list):
                    ch = [str(x).lower() for x in parsed["alert_channels"] if str(x).lower() in ALL_CHANNELS]
                    if ch:
                        preview["alert_channels"] = ch
                if parsed.get("group_name") is not None:
                    preview["group_name"] = str(parsed["group_name"]).strip()[:60]
                if isinstance(parsed.get("tags"), list):
                    preview["tags"] = [str(t).strip()[:32] for t in parsed["tags"] if str(t).strip()][:10]
                final_provider = provider_used
                explanation = (
                    f"AI parsed {preview['monitor_type']} monitor `{preview['url']}` "
                    f"({preview['interval_seconds']}s, {len(preview['alert_channels'])} channel(s))."
                )
        except Exception:
            final_provider = "OFFLINE_FALLBACK"

    return {
        "preview": preview,
        "explanation": explanation,
        "provider": final_provider,
    }
