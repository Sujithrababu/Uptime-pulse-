"""Time-windowed uptime analytics, latency percentiles, daily rollups, and log pruning."""

from datetime import datetime, timedelta, timezone
import math
from typing import Any, Optional
import aiosqlite

from database import get_db


def compute_percentile(sorted_values: list[int], pct: float) -> int:
    """Computes nearest-rank percentile (e.g. 50, 95, 99) from a sorted list of integers."""
    if not sorted_values:
        return 0
    if len(sorted_values) == 1:
        return int(sorted_values[0])
    rank = max(1, math.ceil((pct / 100.0) * len(sorted_values)))
    return int(sorted_values[min(rank - 1, len(sorted_values) - 1)])


async def record_daily_rollup_from_ping(
    db: aiosqlite.Connection,
    monitor_id: int,
    day_str: str,
    is_up: bool,
    latency_ms: int,
) -> None:
    """Incrementally updates the daily_rollups summary row for a monitor and UTC day."""
    up_inc = 1 if is_up else 0
    lat_val = float(latency_ms) if is_up else 0.0
    await db.execute(
        """
        INSERT INTO daily_rollups (monitor_id, day, total_pings, up_pings, avg_latency_ms)
        VALUES (?, ?, 1, ?, ?)
        ON CONFLICT(monitor_id, day) DO UPDATE SET
            avg_latency_ms = CASE
                WHEN excluded.up_pings = 1 THEN
                    ((daily_rollups.avg_latency_ms * daily_rollups.up_pings) + excluded.avg_latency_ms)
                    / (daily_rollups.up_pings + 1)
                ELSE daily_rollups.avg_latency_ms
            END,
            total_pings = daily_rollups.total_pings + 1,
            up_pings = daily_rollups.up_pings + excluded.up_pings
        """,
        (monitor_id, day_str, up_inc, lat_val),
    )


async def _window_uptime(db: aiosqlite.Connection, monitor_id: int, since_iso: str) -> float:
    """Calculates uptime percentage from ping_logs since an ISO timestamp."""
    c = await db.execute(
        """
        SELECT COUNT(*) AS total_pings, SUM(is_up) AS up_pings
        FROM ping_logs
        WHERE monitor_id = ? AND created_at >= ?
        """,
        (monitor_id, since_iso),
    )
    row = await c.fetchone()
    total = row["total_pings"] or 0
    up = row["up_pings"] or 0
    if total > 0:
        return round((up / total) * 100, 2)
    return 100.0


async def _rollup_uptime(db: aiosqlite.Connection, monitor_id: int, since_day: str) -> float:
    """Calculates uptime percentage from daily_rollups since YYYY-MM-DD."""
    c = await db.execute(
        """
        SELECT SUM(total_pings) AS total_pings, SUM(up_pings) AS up_pings
        FROM daily_rollups
        WHERE monitor_id = ? AND day >= ?
        """,
        (monitor_id, since_day),
    )
    row = await c.fetchone()
    total = row["total_pings"] or 0
    up = row["up_pings"] or 0
    if total > 0:
        return round((up / total) * 100, 2)
    return 100.0


async def get_monitor_metrics(db: aiosqlite.Connection, monitor_id: int) -> dict[str, Any]:
    """Computes 24h/7d/30d uptime and P50/P95/P99 latency percentiles for a monitor."""
    now_dt = datetime.now(timezone.utc)
    since_24h = (now_dt - timedelta(hours=24)).isoformat()
    since_7d = (now_dt - timedelta(days=7)).isoformat()
    since_30d_day = (now_dt - timedelta(days=29)).strftime("%Y-%m-%d")

    uptime_24h = await _window_uptime(db, monitor_id, since_24h)
    uptime_7d = await _window_uptime(db, monitor_id, since_7d)
    uptime_30d = await _rollup_uptime(db, monitor_id, since_30d_day)

    # All-time uptime from rollups (fallback to ping_logs if rollups empty)
    c_all = await db.execute(
        "SELECT SUM(total_pings) AS total_pings, SUM(up_pings) AS up_pings FROM daily_rollups WHERE monitor_id = ?",
        (monitor_id,),
    )
    all_row = await c_all.fetchone()
    total_all = (all_row["total_pings"] or 0) if all_row else 0
    up_all = (all_row["up_pings"] or 0) if all_row else 0
    if total_all == 0:
        c_raw = await db.execute(
            "SELECT COUNT(*) AS total_pings, SUM(is_up) AS up_pings FROM ping_logs WHERE monitor_id = ?",
            (monitor_id,),
        )
        raw_row = await c_raw.fetchone()
        total_all = raw_row["total_pings"] or 0
        up_all = raw_row["up_pings"] or 0
    uptime_overall = round((up_all / total_all) * 100, 2) if total_all > 0 else 100.0

    # Latency percentiles across up to last 500 healthy pings
    c_lat = await db.execute(
        """
        SELECT latency_ms
        FROM ping_logs
        WHERE monitor_id = ? AND is_up = 1
        ORDER BY id DESC
        LIMIT 500
        """,
        (monitor_id,),
    )
    latencies = sorted(int(r["latency_ms"]) for r in await c_lat.fetchall())

    return {
        "uptime_percentage": uptime_overall,
        "uptime_24h": uptime_24h,
        "uptime_7d": uptime_7d,
        "uptime_30d": uptime_30d,
        "p50_latency_ms": compute_percentile(latencies, 50),
        "p95_latency_ms": compute_percentile(latencies, 95),
        "p99_latency_ms": compute_percentile(latencies, 99),
    }


async def get_daily_bars(db: aiosqlite.Connection, monitor_id: int, days: int = 90) -> list[dict[str, Any]]:
    """Returns chronological daily uptime bars for the last N days."""
    days = max(1, min(days, 365))
    now_dt = datetime.now(timezone.utc)
    start_day = (now_dt - timedelta(days=days - 1)).strftime("%Y-%m-%d")

    c = await db.execute(
        """
        SELECT day, total_pings, up_pings, avg_latency_ms
        FROM daily_rollups
        WHERE monitor_id = ? AND day >= ?
        ORDER BY day ASC
        """,
        (monitor_id, start_day),
    )
    by_day = {row["day"]: dict(row) for row in await c.fetchall()}

    bars: list[dict[str, Any]] = []
    for offset in range(days - 1, -1, -1):
        day_str = (now_dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        rec = by_day.get(day_str)
        if not rec or rec["total_pings"] == 0:
            bars.append(
                {
                    "day": day_str,
                    "uptime_pct": None,
                    "total_pings": 0,
                    "avg_latency_ms": 0,
                    "state": "NO_DATA",
                }
            )
        else:
            pct = round((rec["up_pings"] / rec["total_pings"]) * 100, 2)
            state = "UP" if pct >= 99.5 else ("DEGRADED" if pct >= 95.0 else "DOWN")
            bars.append(
                {
                    "day": day_str,
                    "uptime_pct": pct,
                    "total_pings": rec["total_pings"],
                    "avg_latency_ms": round(rec["avg_latency_ms"] or 0, 1),
                    "state": state,
                }
            )
    return bars


async def prune_old_ping_logs(retention_days: int = 30) -> int:
    """Deletes raw ping_logs older than retention_days while keeping daily_rollups intact."""
    retention_days = max(1, retention_days)
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM ping_logs WHERE created_at < ?", (cutoff_iso,))
        deleted = cursor.rowcount or 0
        await db.commit()
    return deleted


async def generate_sla_report(
    db: aiosqlite.Connection,
    days: int = 30,
    target_pct_override: Optional[float] = None,
) -> dict[str, Any]:
    """Generates an SLA compliance report comparing target uptime vs actual uptime, MTTR, and incidents per service."""
    days = max(1, min(int(days or 30), 365))
    now_dt = datetime.now(timezone.utc)
    since_iso = (now_dt - timedelta(days=days)).isoformat()
    since_day = (now_dt - timedelta(days=days - 1)).strftime("%Y-%m-%d")

    db.row_factory = aiosqlite.Row
    c_mon = await db.execute(
        """
        SELECT id, name, url, monitor_type, status, group_name, sla_target_pct
        FROM monitors
        ORDER BY CASE WHEN group_name = '' THEN 1 ELSE 0 END, group_name ASC, name ASC
        """
    )
    monitors = [dict(r) for r in await c_mon.fetchall()]

    services: list[dict[str, Any]] = []
    all_mttr_samples: list[int] = []
    total_incidents_all = 0

    for m in monitors:
        mid = m["id"]
        c_roll = await db.execute(
            """
            SELECT SUM(total_pings) AS total_pings, SUM(up_pings) AS up_pings,
                   AVG(CASE WHEN total_pings > 0 THEN avg_latency_ms ELSE NULL END) AS avg_lat
            FROM daily_rollups
            WHERE monitor_id = ? AND day >= ?
            """,
            (mid, since_day),
        )
        r_row = await c_roll.fetchone()
        total_checks = int(r_row["total_pings"] or 0) if r_row else 0
        up_checks = int(r_row["up_pings"] or 0) if r_row else 0
        avg_lat = round(float(r_row["avg_lat"] or 0), 1) if r_row else 0.0

        if total_checks == 0:
            c_raw = await db.execute(
                """
                SELECT COUNT(*) AS total_pings, SUM(is_up) AS up_pings,
                       AVG(CASE WHEN is_up = 1 THEN latency_ms ELSE NULL END) AS avg_lat
                FROM ping_logs
                WHERE monitor_id = ? AND created_at >= ?
                """,
                (mid, since_iso),
            )
            raw_row = await c_raw.fetchone()
            total_checks = int(raw_row["total_pings"] or 0) if raw_row else 0
            up_checks = int(raw_row["up_pings"] or 0) if raw_row else 0
            avg_lat = round(float(raw_row["avg_lat"] or 0), 1) if raw_row else 0.0

        failed_checks = max(0, total_checks - up_checks)
        actual_uptime = round((up_checks / total_checks) * 100, 3) if total_checks > 0 else 100.0

        c_lat = await db.execute(
            """
            SELECT latency_ms
            FROM ping_logs
            WHERE monitor_id = ? AND is_up = 1 AND created_at >= ?
            ORDER BY id DESC
            LIMIT 500
            """,
            (mid, since_iso),
        )
        latencies = sorted(int(r["latency_ms"]) for r in await c_lat.fetchall())
        p95_ms = compute_percentile(latencies, 95)

        c_inc = await db.execute(
            """
            SELECT started_at, resolved_at, duration_seconds
            FROM incidents
            WHERE monitor_id = ? AND started_at >= ?
            """,
            (mid, since_iso),
        )
        inc_rows = [dict(r) for r in await c_inc.fetchall()]
        incident_count = len(inc_rows)
        total_incidents_all += incident_count

        downtime_sec = 0
        resolved_durs: list[int] = []
        for inc in inc_rows:
            if inc.get("duration_seconds") is not None:
                dur = max(0, int(inc["duration_seconds"]))
                downtime_sec += dur
                resolved_durs.append(dur)
            else:
                try:
                    st = datetime.fromisoformat(inc["started_at"])
                    if st.tzinfo is None:
                        st = st.replace(tzinfo=timezone.utc)
                    downtime_sec += max(0, int((now_dt - st).total_seconds()))
                except Exception:
                    pass

        all_mttr_samples.extend(resolved_durs)
        mttr_sec = int(round(sum(resolved_durs) / len(resolved_durs))) if resolved_durs else 0

        raw_target = target_pct_override if target_pct_override is not None else (m.get("sla_target_pct") or 99.9)
        target_sla = round(max(50.0, min(float(raw_target), 100.0)), 3)
        sla_met = actual_uptime >= target_sla
        sla_delta = round(actual_uptime - target_sla, 3)

        services.append(
            {
                "monitor_id": mid,
                "name": m["name"],
                "url": m["url"],
                "monitor_type": m.get("monitor_type") or "HTTP",
                "group_name": m.get("group_name") or "",
                "status": m["status"],
                "target_sla_pct": target_sla,
                "actual_uptime_pct": actual_uptime,
                "sla_delta_pct": sla_delta,
                "sla_met": sla_met,
                "total_checks": total_checks,
                "failed_checks": failed_checks,
                "avg_latency_ms": avg_lat,
                "p95_latency_ms": p95_ms,
                "incident_count": incident_count,
                "total_downtime_seconds": downtime_sec,
                "mttr_seconds": mttr_sec,
            }
        )

    compliant_count = sum(1 for s in services if s["sla_met"])
    breached_count = len(services) - compliant_count
    fleet_uptime = round(sum(s["actual_uptime_pct"] for s in services) / len(services), 3) if services else 100.0
    fleet_mttr = int(round(sum(all_mttr_samples) / len(all_mttr_samples))) if all_mttr_samples else 0

    return {
        "window_days": days,
        "generated_at": now_dt.isoformat(),
        "summary": {
            "total_services": len(services),
            "compliant_services": compliant_count,
            "breached_services": breached_count,
            "fleet_uptime_pct": fleet_uptime,
            "total_incidents": total_incidents_all,
            "fleet_mttr_seconds": fleet_mttr,
        },
        "services": services,
    }
