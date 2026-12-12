"""Network engine: HTTP(S) assertions (JSONPath/headers/SLA), TCP, DNS, and TLS/SSL inspection."""

import asyncio
from datetime import datetime, timezone
import json
import re
import socket
import ssl
import time
from typing import Any, Optional
from urllib.parse import urlparse
import httpx


def parse_expected_status(spec: Optional[str], status_code: int) -> bool:
    """Checks whether status_code matches a spec like '200', '200-299', or '200,201,204'."""
    if not spec or not spec.strip():
        return 200 <= status_code < 400

    matched_any_rule = False
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                low, high = int(bounds[0].strip()), int(bounds[1].strip())
                matched_any_rule = True
                if low <= status_code <= high:
                    return True
            except ValueError:
                continue
        else:
            try:
                code = int(part)
                matched_any_rule = True
                if status_code == code:
                    return True
            except ValueError:
                continue

    return False if matched_any_rule else (200 <= status_code < 400)


def _parse_headers(headers_json: Optional[str]) -> dict[str, str]:
    """Parses optional JSON string into sanitized HTTP request headers."""
    base = {"User-Agent": "UptimePulse/3.0 (HealthMonitor)"}
    if not headers_json or not headers_json.strip():
        return base
    try:
        parsed = json.loads(headers_json)
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                if k and v is not None:
                    base[str(k)] = str(v)
    except Exception:
        pass
    return base


def extract_json_path(data: Any, path: str) -> tuple[bool, Any]:
    """Evaluates simple JSONPath expressions like '$.status', 'data.items[0].ok', or 'items.length'."""
    cleaned = (path or "").strip()
    if not cleaned:
        return False, None
    if cleaned.startswith("$."):
        cleaned = cleaned[2:]
    elif cleaned.startswith("$"):
        cleaned = cleaned[1:]
    if not cleaned:
        return True, data

    tokens = re.findall(r"[^.\[\]]+|\[\d+\]", cleaned)
    curr = data
    for tok in tokens:
        if tok.startswith("[") and tok.endswith("]"):
            idx = int(tok[1:-1])
            if isinstance(curr, list) and 0 <= idx < len(curr):
                curr = curr[idx]
            else:
                return False, None
        elif tok == "length" and isinstance(curr, (list, dict, str)):
            curr = len(curr)
        elif isinstance(curr, dict) and tok in curr:
            curr = curr[tok]
        else:
            return False, None
    return True, curr


def _evaluate_json_assertion(body_text: str, json_path: str, expected_value: str) -> Optional[str]:
    """Returns error message if JSONPath assertion fails, or None if it passes."""
    try:
        parsed = json.loads(body_text)
    except Exception:
        return f'JSONPath "{json_path}" failed: response is not valid JSON'

    found, actual = extract_json_path(parsed, json_path)
    if not found:
        return f'JSONPath "{json_path}" not found in response'

    exp = (expected_value or "").strip()
    if not exp:
        if actual is None or actual is False or actual == "":
            return f'JSONPath "{json_path}" evaluated to falsy/empty ({actual!r})'
        return None

    actual_str = "true" if actual is True else ("false" if actual is False else str(actual))
    if actual_str.lower() != exp.lower() and str(actual) != exp:
        return f'JSONPath "{json_path}" expected "{exp}", got "{actual_str}"'
    return None


def _evaluate_expected_headers(response_headers: Any, expected_headers_json: Optional[str]) -> Optional[str]:
    """Validates that response headers contain expected key/substring pairs (case-insensitive)."""
    if not expected_headers_json or not expected_headers_json.strip() or expected_headers_json.strip() == "{}":
        return None
    try:
        expected = json.loads(expected_headers_json)
    except Exception:
        return None
    if not isinstance(expected, dict) or not expected:
        return None

    lower_actual = {str(k).lower(): str(v) for k, v in response_headers.items()}
    for k, exp_val in expected.items():
        lk = str(k).lower()
        if lk not in lower_actual:
            return f'Expected header "{k}" missing from response'
        if exp_val is not None and str(exp_val).lower() not in lower_actual[lk].lower():
            return f'Header "{k}" expected to include "{exp_val}", got "{lower_actual[lk]}"'
    return None


def apply_latency_sla(result: dict[str, Any], max_latency_ms: Optional[int]) -> dict[str, Any]:
    """Enforces optional max_latency_ms SLA budget on a passing check result."""
    if result.get("is_up") and max_latency_ms and max_latency_ms > 0:
        if result["latency_ms"] > max_latency_ms:
            result["is_up"] = False
            result["error_message"] = (
                f"Latency {result['latency_ms']} ms exceeded SLA budget ({max_latency_ms} ms)"
            )
    return result


def inspect_ssl(hostname: str, port: int = 443, timeout: float = 5.0) -> dict[str, Any]:
    """Connects via raw TLS socket to inspect the peer X.509 certificate."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((hostname, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=hostname) as ssock:
                cert = ssock.getpeercert()
                if not cert:
                    return {"issuer": None, "expires_at": None, "days_remaining": None}

                not_after_str = cert.get("notAfter")
                if not_after_str:
                    exp_date = datetime.strptime(not_after_str, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
                    now = datetime.now(timezone.utc)
                    days_remaining = (exp_date - now).days
                    exp_iso = exp_date.isoformat()
                else:
                    exp_iso = None
                    days_remaining = None

                issuer_dict = dict(x[0] for x in cert.get("issuer", ()))
                issuer_name = issuer_dict.get("organizationName") or issuer_dict.get("commonName") or "Unknown"

                return {
                    "issuer": issuer_name,
                    "expires_at": exp_iso,
                    "days_remaining": days_remaining,
                }
    except Exception as e:
        return {"issuer": None, "expires_at": None, "days_remaining": None, "error": str(e)}


async def check_url(
    url: str,
    timeout: float = 10.0,
    method: str = "GET",
    headers_json: Optional[str] = None,
    expected_status: str = "200-399",
    keyword: str = "",
    keyword_invert: bool = False,
    verify_ssl: bool = False,
    json_path: str = "",
    json_expected_value: str = "",
    expected_headers_json: Optional[str] = None,
    max_latency_ms: Optional[int] = None,
) -> dict[str, Any]:
    """Pings an HTTP(S) URL, validates status/headers/keyword/JSONPath/SLA, and captures failure snapshots."""
    parsed = urlparse(url)
    if not parsed.scheme:
        url = "https://" + url
        parsed = urlparse(url)

    hostname = parsed.hostname
    is_https = parsed.scheme.lower() == "https"
    port = parsed.port or (443 if is_https else 80)
    http_method = (method or "GET").upper()
    if http_method not in {"GET", "HEAD", "POST"}:
        http_method = "GET"

    status_code = 0
    latency_ms = 0
    is_up = False
    error_message = None
    response_headers_json: Optional[str] = None
    response_snippet: Optional[str] = None

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(follow_redirects=True, verify=bool(verify_ssl), timeout=timeout) as client:
            headers = _parse_headers(headers_json)
            res = await client.request(http_method, url, headers=headers)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            status_code = res.status_code
            status_ok = parse_expected_status(expected_status, status_code)

            if not status_ok:
                is_up = False
                error_message = f"HTTP {status_code} {res.reason_phrase} (expected {expected_status or '200-399'})"
            else:
                header_err = _evaluate_expected_headers(res.headers, expected_headers_json)
                if header_err:
                    is_up = False
                    error_message = header_err
                elif keyword and http_method != "HEAD":
                    body_text = res.text or ""
                    found = keyword in body_text
                    if keyword_invert and found:
                        is_up = False
                        error_message = f'Forbidden keyword "{keyword}" found in response'
                    elif not keyword_invert and not found:
                        is_up = False
                        error_message = f'Expected keyword "{keyword}" not found in response'
                    else:
                        is_up = True
                else:
                    is_up = True

                if is_up and json_path and json_path.strip() and http_method != "HEAD":
                    json_err = _evaluate_json_assertion(res.text or "", json_path.strip(), json_expected_value)
                    if json_err:
                        is_up = False
                        error_message = json_err

            if is_up and max_latency_ms and max_latency_ms > 0 and latency_ms > max_latency_ms:
                is_up = False
                error_message = f"Latency {latency_ms} ms exceeded SLA budget ({max_latency_ms} ms)"

            if not is_up:
                try:
                    captured = {str(k): str(v) for k, v in list(res.headers.items())[:25]}
                    response_headers_json = json.dumps(captured)
                except Exception:
                    response_headers_json = None
                if http_method != "HEAD" and res.text is not None:
                    response_snippet = res.text[:1500]
    except httpx.TimeoutException:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        error_message = f"Request timed out after {int(timeout)}s"
    except httpx.ConnectError as e:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        error_message = f"Connection failed: {str(e)[:120]}"
    except Exception as e:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        error_message = str(e)[:120]

    ssl_info: dict[str, Any] = {"issuer": None, "expires_at": None, "days_remaining": None}
    if is_https and hostname:
        ssl_info = await asyncio.to_thread(inspect_ssl, hostname, port)

    return {
        "url": url,
        "is_up": is_up,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "error_message": error_message,
        "ssl": ssl_info,
        "response_headers_json": response_headers_json,
        "response_snippet": response_snippet,
    }


async def check_tcp(target: str, timeout: float = 5.0) -> dict[str, Any]:
    """Tests TCP port reachability (host:port) and measures handshake latency."""
    parsed = urlparse(target if "://" in target else f"tcp://{target}")
    hostname = parsed.hostname
    port = parsed.port

    if not hostname or not port:
        return {
            "url": target,
            "is_up": False,
            "status_code": 0,
            "latency_ms": 0,
            "error_message": "TCP target must include host:port (e.g. db.example.com:5432)",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }

    t0 = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(hostname, port), timeout=timeout)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return {
            "url": target,
            "is_up": True,
            "status_code": 1,
            "latency_ms": latency_ms,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
    except asyncio.TimeoutError:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "url": target,
            "is_up": False,
            "status_code": 0,
            "latency_ms": latency_ms,
            "error_message": f"TCP connection timed out after {int(timeout)}s",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "url": target,
            "is_up": False,
            "status_code": 0,
            "latency_ms": latency_ms,
            "error_message": f"TCP connection failed: {str(exc)[:120]}",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }


async def check_dns(target: str, expected_ip: str = "", timeout: float = 5.0) -> dict[str, Any]:
    """Resolves a hostname via DNS and optionally asserts expected IP match."""
    parsed = urlparse(target if "://" in target else f"dns://{target}")
    hostname = parsed.hostname or target.strip()

    t0 = time.perf_counter()
    try:
        infos = await asyncio.wait_for(
            asyncio.to_thread(socket.getaddrinfo, hostname, None),
            timeout=timeout,
        )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        ips = sorted({info[4][0] for info in infos if info and info[4]})
        if not ips:
            return {
                "url": target,
                "is_up": False,
                "status_code": 0,
                "latency_ms": latency_ms,
                "error_message": f"DNS returned no records for {hostname}",
                "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
            }

        expected_clean = expected_ip.strip()
        if expected_clean:
            allowed = {item.strip() for item in expected_clean.split(",") if item.strip()}
            if not any(ip in allowed for ip in ips):
                return {
                    "url": target,
                    "is_up": False,
                    "status_code": 0,
                    "latency_ms": latency_ms,
                    "error_message": f"DNS resolved to {', '.join(ips)} (expected {expected_clean})",
                    "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
                }

        return {
            "url": target,
            "is_up": True,
            "status_code": 1,
            "latency_ms": latency_ms,
            "error_message": None,
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
    except asyncio.TimeoutError:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "url": target,
            "is_up": False,
            "status_code": 0,
            "latency_ms": latency_ms,
            "error_message": f"DNS lookup timed out after {int(timeout)}s",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "url": target,
            "is_up": False,
            "status_code": 0,
            "latency_ms": latency_ms,
            "error_message": f"DNS lookup failed: {str(exc)[:120]}",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
        }


def _interpolate_vars(raw: Optional[str], variables: dict[str, str]) -> str:
    """Replaces {{var}} placeholders with values extracted from earlier workflow steps."""
    text = raw or ""
    for key, val in variables.items():
        text = text.replace(f"{{{{{key}}}}}", val)
    return text


async def check_workflow(
    steps: list[dict[str, Any]],
    verify_ssl: bool = False,
    max_latency_ms: Optional[int] = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Executes multi-step chained HTTP workflow with variable extraction and per-step reporting."""
    if not steps:
        return {
            "url": "workflow://empty",
            "is_up": False,
            "status_code": 0,
            "latency_ms": 0,
            "error_message": "Workflow monitor has no steps configured",
            "ssl": {"issuer": None, "expires_at": None, "days_remaining": None},
            "step_results": [],
        }

    variables: dict[str, str] = {}
    step_results: list[dict[str, Any]] = []
    total_latency_ms = 0
    last_status = 0
    first_url = str(steps[0].get("url") or "workflow://steps")
    failure_headers_json: Optional[str] = None
    failure_snippet: Optional[str] = None
    failure_message: Optional[str] = None

    async with httpx.AsyncClient(follow_redirects=True, verify=bool(verify_ssl), timeout=timeout) as client:
        for idx, raw_step in enumerate(steps, start=1):
            step_name = str(raw_step.get("name") or f"Step {idx}")
            method = str(raw_step.get("method") or "GET").upper()
            if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}:
                method = "GET"

            raw_url = _interpolate_vars(str(raw_step.get("url") or ""), variables).strip()
            if raw_url and not (raw_url.startswith("http://") or raw_url.startswith("https://")):
                raw_url = "https://" + raw_url

            raw_headers = raw_step.get("headers") or {}
            headers = {"User-Agent": "UptimePulse/3.0 (WorkflowMonitor)"}
            if isinstance(raw_headers, dict):
                for hk, hv in raw_headers.items():
                    if hk and hv is not None:
                        headers[str(hk)] = _interpolate_vars(str(hv), variables)

            body_raw = raw_step.get("body")
            body_str = _interpolate_vars(str(body_raw), variables) if body_raw is not None and str(body_raw) != "" else None
            if body_str is not None and "content-type" not in {k.lower() for k in headers}:
                if body_str.lstrip().startswith("{") or body_str.lstrip().startswith("["):
                    headers["Content-Type"] = "application/json"

            expected_status = str(raw_step.get("expected_status") or "200-399")
            json_path = str(raw_step.get("json_path") or "").strip()
            json_expected = str(raw_step.get("json_expected_value") or "").strip()
            extract_var = str(raw_step.get("extract_var") or "").strip()
            extract_from = str(raw_step.get("extract_from") or "").strip()

            t0 = time.perf_counter()
            step_ok = False
            step_status = 0
            step_err: Optional[str] = None

            try:
                res = await client.request(method, raw_url, headers=headers, content=body_str)
                step_lat = int((time.perf_counter() - t0) * 1000)
                total_latency_ms += step_lat
                step_status = res.status_code
                last_status = step_status

                if not parse_expected_status(expected_status, step_status):
                    step_err = f"HTTP {step_status} {res.reason_phrase} (expected {expected_status})"
                elif json_path and method != "HEAD":
                    step_err = _evaluate_json_assertion(res.text or "", json_path, json_expected)

                if step_err is None:
                    step_ok = True
                    if extract_var and extract_from:
                        if extract_from.lower().startswith("header:"):
                            hdr_name = extract_from.split(":", 1)[1].strip().lower()
                            lower_hdrs = {str(k).lower(): str(v) for k, v in res.headers.items()}
                            if hdr_name in lower_hdrs:
                                variables[extract_var] = lower_hdrs[hdr_name]
                            else:
                                step_ok = False
                                step_err = f'Could not extract header "{hdr_name}" into {{{{{extract_var}}}}}'
                        else:
                            try:
                                parsed_json = json.loads(res.text or "")
                                found, extracted = extract_json_path(parsed_json, extract_from)
                                if found and extracted is not None:
                                    variables[extract_var] = str(extracted)
                                else:
                                    step_ok = False
                                    step_err = f'Could not extract "{extract_from}" into {{{{{extract_var}}}}}'
                            except Exception:
                                step_ok = False
                                step_err = f'Extract "{extract_from}" failed: response is not valid JSON'

                if not step_ok:
                    try:
                        failure_headers_json = json.dumps({str(k): str(v) for k, v in list(res.headers.items())[:25]})
                    except Exception:
                        failure_headers_json = None
                    if method != "HEAD" and res.text is not None:
                        failure_snippet = res.text[:1500]
            except httpx.TimeoutException:
                step_lat = int((time.perf_counter() - t0) * 1000)
                total_latency_ms += step_lat
                step_err = f"Request timed out after {int(timeout)}s"
            except Exception as exc:
                step_lat = int((time.perf_counter() - t0) * 1000)
                total_latency_ms += step_lat
                step_err = str(exc)[:120]

            step_results.append(
                {
                    "step": idx,
                    "name": step_name,
                    "method": method,
                    "url": raw_url,
                    "status_code": step_status,
                    "latency_ms": step_lat,
                    "ok": step_ok,
                    "error": step_err,
                }
            )
            if not step_ok:
                failure_message = f"Step {idx} ({step_name}) failed: {step_err}"
                break

    is_up = failure_message is None
    if is_up and max_latency_ms and max_latency_ms > 0 and total_latency_ms > max_latency_ms:
        is_up = False
        failure_message = f"Workflow latency {total_latency_ms} ms exceeded SLA budget ({max_latency_ms} ms)"

    ssl_info: dict[str, Any] = {"issuer": None, "expires_at": None, "days_remaining": None}
    parsed_first = urlparse(first_url if "://" in first_url else f"https://{first_url}")
    if parsed_first.scheme.lower() == "https" and parsed_first.hostname:
        ssl_info = await asyncio.to_thread(inspect_ssl, parsed_first.hostname, parsed_first.port or 443)

    return {
        "url": first_url,
        "is_up": is_up,
        "status_code": last_status,
        "latency_ms": total_latency_ms,
        "error_message": failure_message,
        "ssl": ssl_info,
        "response_headers_json": failure_headers_json,
        "response_snippet": failure_snippet,
        "step_results": step_results,
    }
