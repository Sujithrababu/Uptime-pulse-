# Project Plan: UptimePulse
**A Real-Time Website Uptime, Latency & SSL Health Monitor**

---

## 1. What is UptimePulse? (The Problem & The Idea)

### The Real-World Problem
Imagine you run a website, an online shop, or an API. 
* What happens if your server crashes at 3:00 AM while you are asleep?
* What happens if your HTTPS SSL certificate expires and Chrome blocks all visitors with a scary red warning: *"Your connection is not private"*?
* Most website owners only find out their site was broken when angry customers complain on social media hours later!

### The Solution: UptimePulse
**UptimePulse** is an automated guard dog for websites.
* You register your website URL (e.g., `https://mycompany.com`).
* Every 60 seconds (or 30 seconds), UptimePulse silently sends a test network request to your website.
* It measures:
  1. **Availability (Is it alive?):** Checks if the server returns `HTTP 200 OK` or if it's down (`500 Server Error`, `502 Bad Gateway`, `Connection Refused`).
  2. **Latency (Speed in ms):** Measures how many milliseconds the site took to respond (e.g. 85 ms vs 2,500 ms).
  3. **SSL Certificate Expiry:** Connects to the server's security handshake and counts exactly how many days remain before the SSL certificate expires.
* **Instant Alerts:** If the website goes down, UptimePulse detects it and fires an instant alert (via Discord webhook or Telegram) so developers can fix it immediately.

---

## 2. Architecture & Data Flow

```
┌────────────────────────────────────────────────────────────────────────┐
│                          UptimePulse Frontend                          │
│                     (React 19 + TypeScript + Vite)                     │
│   • Live Health Badges (UP / DOWN)                                     │
│   • Millisecond Response Latency Line Charts (Recharts)                │
│   • SSL Expiration Countdown                                           │
│   • Add/Edit/Delete Monitors Modal                                     │
└───────────────────────────────────▲────────────────────────────────────┘
                                    │ HTTP REST API (Fetch / Polling)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                          UptimePulse Backend                           │
│                       (Python FastAPI + Uvicorn)                       │
│                                                                        │
│   [REST API Routes]                [Async Background Worker]           │
│   • GET /api/monitors               • Runs in an infinite loop          │
│   • POST /api/monitors              • Pings active URLs every 60s       │
│   • GET /api/monitors/{id}/logs     • Measures latency (time.perf)      │
│   • DELETE /api/monitors/{id}       • Checks SSL cert (ssl.socket)      │
└───────────────────┬────────────────────────────────┬───────────────────┘
                    │ Reads & Writes                 │ Outbound Alerts
                    ▼                                ▼
┌───────────────────────────────────────┐   ┌────────────────────────────┐
│          SQLite Database              │   │   Discord / Telegram API   │
│  • Monitors (Target URLs & Status)    │   │  "🚨 Alert: Site is DOWN!" │
│  • PingLogs (Time-series latencies)   │   └────────────────────────────┘
│  • Incidents (Outage history & start) │
└───────────────────────────────────────┘
```

---

## 3. Database Schema Design (SQLite)

We use **SQLite** because it requires zero server setup, runs entirely in a local file (`uptime.db`), and is blazingly fast for read and write queries.

### Table 1: `monitors`
Stores the websites we want to monitor.
| Column | Type | Description |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Unique ID |
| `name` | TEXT | Friendly name (e.g., "Google Search", "My Portfolio") |
| `url` | TEXT | The exact URL to ping (e.g., `https://google.com`) |
| `interval_seconds`| INTEGER | How often to ping (default: 60 seconds) |
| `status` | TEXT | Current health: `'UP'`, `'DOWN'`, or `'PENDING'` |
| `last_checked_at` | DATETIME | When the last ping occurred |
| `ssl_issuer` | TEXT | Who issued the SSL cert (e.g., "Let's Encrypt", "Google Trust") |
| `ssl_expires_at` | DATETIME | Date & time when SSL certificate will expire |
| `ssl_days_remaining`| INTEGER | Days left before certificate expires |
| `created_at` | DATETIME | When the monitor was added |

### Table 2: `ping_logs`
Stores the time-series history of every single ping (used to draw the latency graphs).
| Column | Type | Description |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Unique log ID |
| `monitor_id` | INTEGER | Foreign key ➔ `monitors.id` |
| `status_code` | INTEGER | HTTP response code (e.g., 200, 404, 502, 0 for timeout) |
| `latency_ms` | INTEGER | Response time in milliseconds (e.g., 94 ms) |
| `is_up` | BOOLEAN | 1 if healthy, 0 if down |
| `error_message` | TEXT | Error text if failed (e.g., "Connection refused") |
| `created_at` | DATETIME | Exact timestamp of the ping |

### Table 3: `incidents`
Records every downtime event from when it broke to when it was fixed.
| Column | Type | Description |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Unique incident ID |
| `monitor_id` | INTEGER | Foreign key ➔ `monitors.id` |
| `started_at` | DATETIME | When the downtime began |
| `resolved_at` | DATETIME | When the site came back UP (NULL while currently down) |
| `duration_seconds`| INTEGER | Total seconds the site was broken |
| `cause` | TEXT | The error that caused the outage |

---

## 4. Phased Implementation Roadmap

We will build the application in **5 distinct phases**. Each phase will be marked `[x]` as soon as it is completed and tested.

### [x] Phase 1: Backend Foundation & Network Engine
- [x] Set up Python virtual environment (`.venv`) and install `fastapi`, `uvicorn`, `httpx`, `aiosqlite`.
- [x] Implement database initialization and SQLite schema tables in `database.py`.
- [x] Build the low-level network inspector in `checker.py`:
  - HTTP ping and precise millisecond latency timer (`time.perf_counter`).
  - Raw TLS socket connection (`ssl.create_default_context()`) to inspect X.509 certificate expiry date & issuer.

### [x] Phase 2: REST API & Background Ping Worker
- [x] Build the asynchronous background worker loop in `worker.py` (runs continuously, queries monitors, executes pings, writes logs, and tracks incidents).
- [x] Build FastAPI REST endpoints in `main.py`:
  - `GET /api/monitors` (list all monitors with latest status & stats)
  - `POST /api/monitors` (create a new monitor URL)
  - `DELETE /api/monitors/{id}` (delete a monitor)
  - `GET /api/monitors/{id}/logs` (historical latencies for charts)
  - `GET /api/monitors/{id}/incidents` (outage logs)
- [x] Verify API endpoints using curl/tests.

### [x] Phase 3: Frontend Scaffold & Dashboard Layout
- [x] Scaffold React + Vite + TypeScript application in `frontend/`.
- [x] Configure Tailwind CSS and Lucide icons.
- [x] Build the main Dashboard Shell:
  - Header with system summary counters: **Total Monitors**, **Operational (UP)**, **Incidents (DOWN)**.
  - "Add New Website" Modal button.

### [x] Phase 4: Monitor Cards, Latency Charts & Modals
- [x] Build the `MonitorCard` component:
  - Status badge (pulsing Green for UP, pulsing Red for DOWN).
  - Current latency (ms) and HTTP status code.
  - SSL Expiry badge (*e.g., "SSL valid for 86 days"*).
- [x] Build the interactive `LatencyChart` component using **Recharts**:
  - Live SVG area/line chart showing millisecond response times over the last 30 pings.
- [x] Build the `AddMonitorModal` form with URL validation.
- [x] Implement live polling (auto-refreshes stats every 4 seconds).

### [x] Phase 5: Incident History & Verification Testing
- [x] Build the Outage/Incident history drawer/section.
- [x] Add real websites (e.g. `https://google.com`, `https://github.com`) and test:
  - Valid pings & real SSL expiry extraction.
  - Test a broken/fake URL (`https://this-domain-does-not-exist-xyz999.com`) to verify that the system correctly detects `DOWN` state and records an Incident!
- [x] Create a convenient `start.sh` runner script to launch both backend and frontend with one single command.

---

## 5. How to Run (Once Built)

```bash
cd /home/entries/Desktop/uptime-pulse
./start.sh
```
* **Frontend Dashboard:** `http://localhost:5173`
* **Backend API Docs:** `http://localhost:8000/docs`

---

> **Next Evolution:** See [V2_MASTER_PLAN.md](./V2_MASTER_PLAN.md) for the complete UptimePulse v2 roadmap (multi-protocol checks, retry thresholds, SSL expiry alerts, Slack/Email webhooks, public status page, AI anomaly detection & incident copilot, auth, and Docker deployment).
