# UptimePulse v2 Master Plan
**An AI-Powered Real-Time Uptime, Multi-Protocol Health & Observability Platform**

*(Original v1 MVP blueprint is preserved in `PROJECT_PLAN.md`. This document is the complete end-to-end roadmap for upgrading UptimePulse from an MVP into a production-ready, AI-assisted observability platform.)*

---

## Vision & Goals
Turn UptimePulse into a genuinely reliable, self-hosted alternative to tools like Uptime Kuma + Statuspage + an AI Operations Assistant:
* **Zero false alarms** via consecutive-failure retry thresholds.
* **Deep accuracy** via response keyword assertions, custom HTTP methods/headers, strict TLS verification, TCP/DNS checks, and proactive SSL expiry alerts.
* **Practical AI** via always-on offline statistical anomaly detection (latency baseline/Z-score) plus an LLM incident root-cause & post-mortem copilot (Gemini / OpenAI / local Ollama).
* **Production ready** via time-windowed analytics, automatic log pruning, public `/status` page, authentication & secret masking, and single-port Docker deployment.

---

## Phased Implementation Roadmap

### [x] Phase 1: Bulletproof Monitoring Engine (Accuracy & Multi-Protocol)
- [x] **Schema Migration (`database.py`)**: Safely migrate existing SQLite `monitors` table without data loss (`monitor_type`, `http_method`, `headers_json`, `expected_status`, `keyword`, `keyword_invert`, `verify_ssl`, `failure_threshold`, `consecutive_failures`, `ssl_alert_threshold_days`, `last_ssl_alert_days`).
- [x] **Multi-Protocol Network Engine (`checker.py`)**:
  - HTTP(S): custom method (`GET`, `HEAD`, `POST`), custom JSON headers, expected status code parser (`200`, `200-299`, `200,204`), response body keyword assertion (`contains` / `not contains`), and optional strict TLS verification (`verify=True`).
  - TCP Port check: connect to `host:port` and measure socket handshake latency (e.g., PostgreSQL `5432`, Redis `6379`, SSH `22`).
  - DNS check: resolve hostname via `getaddrinfo` and optionally verify expected IP match.
- [x] **Retry Thresholds & `DEGRADED` State (`worker.py`)**:
  - Require `failure_threshold` consecutive failed checks before transitioning to `DOWN`, opening an incident, or firing a `DOWN` alert.
  - Enter `DEGRADED` state during retries and re-check rapidly on the next worker tick.
- [x] **Proactive SSL Expiry Alerts (`worker.py` + `notifier.py`)**:
  - Alert when `ssl_days_remaining` drops into `<= 14`, `<= 7`, `<= 1`, or `<= 0` days (deduplicated via `last_ssl_alert_days`).
- [x] **API & UI Support**:
  - Extend `MonitorCreate` / `MonitorUpdate` in `main.py` and `/api/summary` (`monitors_degraded`).
  - Add protocol selector, `DEGRADED` badge, and collapsible **Advanced Health Rules** in `AddMonitorModal.tsx` & `MonitorCard.tsx`.

---

### [x] Phase 2: Multi-Channel Alerting & Maintenance Windows
- [x] **Additional Alert Channels (`notifier.py`)**:
  - Slack Incoming Webhooks.
  - Generic JSON Webhook (custom endpoint for PagerDuty / Zapier / automation).
  - SMTP Email alerts (startTLS/SSL).
- [x] **Per-Monitor Alert Routing & Cooldowns**:
  - Select which alert channels apply per monitor and avoid alert storms with configurable cooldown intervals.
- [x] **Maintenance Windows**:
  - One-click Maintenance Mode toggle + scheduled time windows (`maintenance_until`) that pause incident creation and suppress alerts during planned deployments.

---

### [x] Phase 3: Real-World Analytics, Retention & Public Status Page
- [x] **Time-Windowed Metrics & Percentiles**:
  - Calculate `24h`, `7d`, and `30d` uptime percentages.
  - Compute **P50 / P95 / P99** response latency percentiles per monitor.
- [x] **Automatic Log Retention & Rollups**:
  - Background housekeeping task to prune `ping_logs` older than configurable retention (default `30` days) while keeping hourly/daily summary rollups for 90-day bars.
- [x] **Public Read-Only Status Page (`/status`)**:
  - Dedicated public view showing overall system banner, 90-day daily uptime bars per service, and active/recent incidents without exposing admin controls or internal settings.
- [x] **Data Export**:
  - Export monitor ping logs and incident history as **CSV** or **JSON**.

---

### [x] Phase 4: Practical AI Observability Engine
- [x] **Offline Statistical Anomaly Detection (Zero API Keys Required)**:
  - Compute rolling latency baseline (mean & standard deviation / Z-score) across recent healthy pings per monitor.
  - Flag **Latency Anomaly** warnings when current latency spikes far above normal baseline *before* a full outage occurs.
- [x] **LLM Ops Copilot & Incident Post-Mortem Generator**:
  - Configurable AI settings in DB & UI: provider (`Offline Rule-Based`, `Gemini`, `OpenAI-Compatible`, `Local Ollama`), model name, and API key/base URL.
  - **"Analyze Incident with AI"** button on incidents: inspects error cause, status codes, SSL state, and surrounding ping logs to produce a root-cause analysis, fix checklist, and Markdown post-mortem.
  - **AI Operations Chat Drawer**: Ask natural-language questions backed by live SQLite monitor/incident context (e.g., *"Which monitor was slowest today?"*, *"Summarize outages from the past week"*).

---

### [x] Phase 5: Security, Authentication & Production Deployment
- [x] **Admin Authentication & Secret Protection**:
  - Password login with secure hashed password + signed session token/JWT protecting all write/settings/AI endpoints.
  - Mask sensitive values (Discord webhook URLs, Telegram bot tokens, SMTP passwords, LLM API keys) when returning settings to the frontend.
  - Configurable CORS origins via environment variables.
- [x] **Single-Port Production Serving & Containerization**:
  - Serve built `frontend/dist` static files directly from FastAPI when present (one process, one port).
  - Add `Dockerfile`, `docker-compose.yml` (with persistent `/data` SQLite volume and container healthcheck), and `.env.example`.
- [x] **Comprehensive Automated Test Suite**:
  - Unit & integration tests covering every protocol, retry state machine, SSL expiry alerting, maintenance mode, analytics rollups, AI fallback/mocked LLM, and auth enforcement.
