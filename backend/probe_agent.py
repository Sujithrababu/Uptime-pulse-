"""Stateless remote probe agent for UptimePulse multi-region checks.

Usage:
    UPTIME_PRIMARY_URL=https://uptime.example.com \
    UPTIME_PROBE_TOKEN=<token-from-ui> \
    UPTIME_PROBE_REGION=eu-west \
    python probe_agent.py
"""

import argparse
import asyncio
import os
import time
from typing import Any

import httpx

from worker import _run_check


async def run_probe_cycle(
    client: httpx.AsyncClient,
    primary_url: str,
    probe_token: str,
    region: str,
    last_checked: dict[int, float],
    force_all: bool = False,
) -> int:
    """Fetches due monitor targets from primary, runs checks, and posts regional reports."""
    headers = {"X-Probe-Token": probe_token}
    resp = await client.get(f"{primary_url.rstrip('/')}/api/probe/targets", headers=headers)
    resp.raise_for_status()
    data = resp.json()
    targets: list[dict[str, Any]] = data.get("targets") or []
    effective_region = region or data.get("region") or "remote"

    now_mono = time.monotonic()
    due_targets = []
    for target in targets:
        m_id = int(target["id"])
        interval = max(10, int(target.get("interval_seconds") or 60))
        if force_all or m_id not in last_checked or (now_mono - last_checked[m_id]) >= interval:
            due_targets.append(target)

    async def _probe_and_report(target: dict[str, Any]) -> None:
        m_id = int(target["id"])
        res = await _run_check(target)
        last_checked[m_id] = time.monotonic()
        payload = {
            "monitor_id": m_id,
            "is_up": bool(res.get("is_up")),
            "status_code": int(res.get("status_code") or 0),
            "latency_ms": int(res.get("latency_ms") or 0),
            "error_message": res.get("error_message"),
            "region": effective_region,
        }
        rep_resp = await client.post(
            f"{primary_url.rstrip('/')}/api/probe/report",
            headers=headers,
            json=payload,
        )
        rep_resp.raise_for_status()

    if due_targets:
        await asyncio.gather(*(_probe_and_report(t) for t in due_targets), return_exceptions=True)

    return len(due_targets)


async def probe_loop(primary_url: str, probe_token: str, region: str, once: bool = False) -> None:
    """Runs the remote probe polling loop."""
    last_checked: dict[int, float] = {}
    async with httpx.AsyncClient(timeout=15.0) as client:
        while True:
            try:
                count = await run_probe_cycle(
                    client,
                    primary_url=primary_url,
                    probe_token=probe_token,
                    region=region,
                    last_checked=last_checked,
                    force_all=once,
                )
                if once:
                    print(f"[Probe {region}] Completed {count} check(s).")
                    break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                print(f"[Probe {region} Error] {exc}")
                if once:
                    raise
            await asyncio.sleep(5)


def main() -> None:
    parser = argparse.ArgumentParser(description="UptimePulse Stateless Remote Probe Agent")
    parser.add_argument("--primary-url", default=os.environ.get("UPTIME_PRIMARY_URL", ""))
    parser.add_argument("--token", default=os.environ.get("UPTIME_PROBE_TOKEN", ""))
    parser.add_argument("--region", default=os.environ.get("UPTIME_PROBE_REGION", "remote"))
    parser.add_argument("--once", action="store_true", help="Run one probe cycle and exit")
    args = parser.parse_args()

    if not args.primary_url or not args.token:
        raise SystemExit("UPTIME_PRIMARY_URL and UPTIME_PROBE_TOKEN (or --primary-url / --token) are required.")

    asyncio.run(probe_loop(args.primary_url, args.token, args.region, once=args.once))


if __name__ == "__main__":
    main()
