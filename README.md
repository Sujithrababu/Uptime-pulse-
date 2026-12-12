# ⚡ UptimePulse

**A full-stack, self-hosted synthetic monitoring, multi-region probing, and hybrid AI observability platform.**

Built with **FastAPI**, **React 18 + TypeScript**, and **SQLite (`aiosqlite`)**, UptimePulse runs as a single lightweight container with zero external database dependencies—combining multi-protocol health checks, chained API workflows, public status pages, SLA reporting, YAML Monitoring-as-Code, and an offline-first AI Ops Copilot.

---

## ✨ Key Features

### 🔍 Multi-Protocol & Synthetic Monitoring
* **HTTP(S) Assertions**: Custom methods (`GET`, `HEAD`, `POST`), custom request headers, status code rules (`200`, `200-299`, `200,204`), response keyword checks (`contains` / `not contains`), JSONPath assertions (e.g., `$.status == "ok"`), response header validation, and latency SLA budgets (`max_latency_ms`).
* **TCP, DNS & TLS/SSL Checks**: Socket latency checks for services like PostgreSQL/Redis/SSH, DNS resolution verification, and proactive SSL certificate expiration alerts.
* **Passive Push / Heartbeat Monitors (`PUSH`)**: Secret `/api/heartbeat/{push_token}` endpoints for cron jobs, backups, and internal workers behind firewalls with configurable grace windows.
* **Multi-Step Chained API Workflows (`WORKFLOW`)**: Ordered HTTP steps with variable extraction (`{{token}}`, `{{user_id}}`) across steps and per-step pass/fail & latency breakdowns.
* **Retry Thresholds & `DEGRADED` State**: Eliminates transient false alarms by requiring `failure_threshold` consecutive failures before opening an incident.

### 🌐 Multi-Region Probes & Incident Management
* **Stateless Remote Probe Agents (`probe_agent.py`)**: Run lightweight workers in secondary regions (`UPTIME_PROBE_REGION=eu-west`) and require cross-region consensus (`consensus_regions`) before confirming outages.
* **Correlated Incident Grouping**: Automatically groups simultaneous failures into correlated outage events instead of firing alert storms.
* **Incident Acknowledgement & Escalations**: Acknowledge active incidents, post status timeline updates (`Investigating` → `Identified` → `Monitoring` → `Resolved`), and escalate unacknowledged outages to secondary channels.
* **Failure Snapshot Forensics**: Captures response headers, truncated response body snippets, and TLS/DNS diagnostics directly on failed checks.
* **Maintenance Windows**: Suppress alerts and incident creation during planned deployments.

### 📊 Analytics, Status Pages & Monitoring-as-Code
* **Time-Windowed Metrics & Rollups**: Tracks `24h`, `7d`, and `30d` uptime percentages, **`p50` / `p95` / `p99`** latency percentiles, automatic log pruning, and 90-day daily SQLite rollups.
* **Public Status Page (`/status`)**: Custom-branded read-only status page with 90-day uptime bars, incident timelines, and **email/webhook subscriber notifications** (with unsubscribe tokens).
* **Dynamic SVG Badges**: Embeddable live status/uptime badges (`/api/monitors/{id}/badge.svg`).
* **YAML Import / Export & SLA Reports**: Version-control monitors in Git via declarative YAML sync and export monthly SLA compliance reports (actual vs. target uptime, MTTR, incident count) plus CSV/JSON logs.

### 🤖 Hybrid AI Observability Engine (Works Offline Out-of-the-Box)
* **Zero-Key Statistical Anomaly Detection**: Computes rolling Z-score latency baselines to detect sustained latency spikes before services crash.
* **Ops Copilot & Root-Cause Analysis**: Works offline with rule-based SRE diagnostics or connects seamlessly to **Gemini**, **OpenAI-compatible APIs**, or **local Ollama** for incident post-mortems, natural-language monitor creation, and weekly reliability digests.

### 🔐 Security & Packaging
* **Admin Authentication**: `scrypt` password hashing with random salts, constant-time HMAC session tokens, and masked secrets in API responses.
* **PWA Dashboard**: Installable React 18 + Tailwind CSS + Recharts web app served alongside FastAPI on a single port in production.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    UI["React 18 + TypeScript PWA"] -->|"REST API / Auth"| API["FastAPI Server (main.py)"]
    Probes["Remote Probe Agents (probe_agent.py)"] -->|"X-Probe-Token"| API
    Cron["Cron / Internal Jobs"] -->|"Heartbeat Ping"| API
    Worker["Async Check Worker (worker.py)"] -->|"HTTP / TCP / DNS / TLS / Workflow"| Targets["Monitored Services"]
    Worker --> DB["SQLite + Daily Rollups (aiosqlite)"]
    API --> DB
    Worker --> AI["AI Engine (Z-Score + Gemini / OpenAI / Ollama)"]
    Worker --> Alerts["Notifier (Slack / Discord / Telegram / SMTP / Webhook)"]
```

---

## 🛠️ Tech Stack

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.12, FastAPI, Uvicorn, `httpx`, `aiosqlite`, `PyYAML`, Pydantic |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Recharts, Lucide Icons, PWA |
| **Database** | SQLite (13 tables with schema migrations & incremental daily rollups) |
| **Deployment** | Multi-stage Docker build, Docker Compose, healthcheck & persistent `/data` volume |

---

## 🚀 Quick Start

### Option 1: Docker Compose (Recommended)

```bash
git clone https://github.com/Sujithrababu/Uptime-pulse-.git
cd Uptime-pulse-
cp .env.example .env
docker compose up --build -d
```

Once running:
* **Dashboard:** `http://localhost:8000`
* **Public Status Page:** `http://localhost:8000/status`
* **Interactive API Docs:** `http://localhost:8000/docs`

### Option 2: Local Development

**1. Backend setup:**
```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd ..
```

**2. Frontend setup:**
```bash
cd frontend
npm install
cd ..
```

**3. Start both servers:**
```bash
./start.sh
```
* **Frontend (Vite):** `http://localhost:5173`
* **Backend (FastAPI):** `http://127.0.0.1:8000/docs`

### Option 3: Running a Remote Probe Agent

Generate a probe token in the **Probe Agents** modal in the UI, then run on any secondary server:

```bash
UPTIME_PRIMARY_URL=https://your-uptimepulse-host \
UPTIME_PROBE_TOKEN=<token-from-ui> \
UPTIME_PROBE_REGION=eu-west \
python backend/probe_agent.py
```

---

## ⚙️ Environment Variables

See [`.env.example`](.env.example) for all options:

| Variable | Default | Description |
|---|---|---|
| `UPTIME_DB_PATH` | `backend/uptime.db` (`/data/uptime.db` in Docker) | Path to the SQLite database file |
| `UPTIME_ADMIN_PASSWORD` | *(empty — open local dev)* | Enables login gate on dashboard & write APIs |
| `UPTIME_AUTH_SECRET` | *(auto-generated)* | Secret key for signing HMAC session tokens |
| `UPTIME_CORS_ORIGINS` | `*` | Comma-separated allowed CORS origins |
| `UPTIME_LOG_RETENTION_DAYS` | `30` | Days to retain raw `ping_logs` before pruning |
| `UPTIME_PROBE_REGION` | `primary` | Region label for primary or remote probe agent |

---

## 🧪 Running Tests & Type Checks

**Backend unit & API test suite (25 tests):**
```bash
backend/.venv/bin/python -m unittest backend/tests/test_uptime_pulse.py
```

**Frontend TypeScript & production build check:**
```bash
cd frontend
npx tsc --noEmit
npm run build
```

---

## 📁 Project Structure

```text
uptime-pulse/
├── backend/
│   ├── main.py              # FastAPI REST API (40+ routes) & static SPA serving
│   ├── worker.py            # Async check scheduler, workflows, rollups & escalation
│   ├── checker.py           # HTTP(S), JSONPath/header assertions, TCP, DNS, TLS engine
│   ├── ai_engine.py         # Offline Z-score anomaly detection + LLM ops copilot
│   ├── analytics.py         # Uptime windows, P50/P95/P99 percentiles, daily rollups
│   ├── notifier.py          # Discord, Slack, Telegram, Webhook & SMTP email alerts
│   ├── probe_agent.py       # Stateless multi-region remote probe agent CLI
│   ├── security.py          # scrypt password hashing, HMAC tokens & secret masking
│   ├── database.py          # SQLite schema initialization & automatic migrations
│   └── tests/
│       └── test_uptime_pulse.py
├── frontend/
│   ├── public/              # PWA manifest, service worker & icons
│   └── src/
│       ├── App.tsx          # Main dashboard, filters, auth gate & modal orchestration
│       └── components/      # MonitorCard, LatencyChart, PublicStatusPage & modals
├── Dockerfile               # Multi-stage Node + Python production container
├── docker-compose.yml       # Single-port service with persistent /data volume
├── start.sh                 # Local dev launcher (FastAPI + Vite)
└── .env.example
```
