# UptimePulse v3 Final Plan — Making It Outstanding

*(Builds on the completed v1 MVP in `PROJECT_PLAN.md` and v2 platform in `V2_MASTER_PLAN.md`.)*

---

## 1. Competitive Landscape: What Leading Tools Do Best

| Platform | Standout Features | Trade-offs |
|---|---|---|
| **Uptime Kuma** (Self-hosted OSS) | Push/Heartbeat monitors for cron jobs behind firewalls, JSON query assertions, Docker socket checks, Game/DB/gRPC protocols, 90+ alert integrations | No built-in AI diagnostics, no multi-step chained API workflows, no incident escalation/acknowledgement workflow, no status page subscriber emails |
| **Better Stack (Better Uptime)** (SaaS) | Multi-region probing, visual error diagnostics (headers/timeline), smart AI incident merging, on-call rotations & escalations, custom branded status pages | Paid SaaS, closed source, no local/self-hosted zero-cost option |
| **Checkly** (SaaS / Dev-first) | Multi-step chained API checks (`POST login` -> extract token -> `GET orders`), `expect()` JSON/header assertions, per-step timing, Monitoring-as-Code (CLI/YAML) | Complex setup for simple self-hosting, paid usage model, no built-in local AI ops copilot |
| **OneUptime** (Self-hosted OSS) | Cron/heartbeat checks, status page subscribers, Playwright synthetic flows, OpenTelemetry stack, AI Reliability Agent | Heavy multi-service infrastructure (Postgres, Redis, ClickHouse, K8s/large Docker stack) |

---

## 2. How UptimePulse Is Unique

1. **Zero-Bloat Single-Container + SQLite Simplicity:** Unlike OneUptime's heavy multi-database cluster, UptimePulse runs in **one lightweight container** with zero external database setup—yet still delivers rollups, percentiles, auth, and a public status page.
2. **Hybrid Zero-Key AI Built In:** Unlike Uptime Kuma (no AI) or SaaS tools (locked to paid cloud tiers), UptimePulse works **100% offline out-of-the-box** with Z-score latency anomaly detection and heuristic SRE diagnostics, while seamlessly upgrading to **Gemini, OpenAI, or local Ollama** whenever configured.
3. **All-in-One Control Plane:** Combines active multi-protocol checks, public `/status` page, multi-channel alerting, and an interactive AI Ops Copilot in one clean interface.

---

## 3. UptimePulse v3 Roadmap (Outstanding Differentiators)

### [x] Phase A: Passive Heartbeats, Deep Forensics & JSONPath Assertions
- [x] **Push / Heartbeat Monitors (`PUSH`)**:
  - Generate unique secret URLs (`/api/heartbeat/{token}`) for cron jobs, database backups, and internal scripts behind firewalls.
  - Configurable expected cadence + grace window; supports `?status=down&msg=...` so scripts can self-report failures immediately.
- [x] **JSONPath & Response Header Assertions**:
  - Assert nested JSON fields (e.g., `$.status == "ok"`, `$.queue_depth < 100`) and response headers (`Content-Type`, `Cache-Control`).
  - Optional **Latency SLA Budget** (`max_latency_ms`) to flag slow responses as degraded/failing.
- [x] **Failure Snapshot Forensics**:
  - Store captured response headers, truncated response body snippet (e.g., first 2 KB), and TLS/DNS error details on failed checks/incidents for instant debugging.

### [x] Phase B: Multi-Step Chained API Workflows & Multi-Region Probes
- [x] **Multi-Step Chained API Monitors (`WORKFLOW`)**:
  - Execute ordered HTTP steps with variable extraction (`{{token}}`, `{{user_id}}`) from JSON responses/headers into subsequent steps.
  - Record per-step pass/fail status and latency breakdown so outages pinpoint *which* step broke (e.g., Auth vs. Checkout).
- [x] **Lightweight Remote Probe Agents (Multi-Region Confirmation)**:
  - Optional stateless probe worker mode (`UPTIME_PROBE_REGION=eu-west`) that checks targets from a second/third server and reports back to the primary instance.
  - Cross-region consensus rule: confirm `DOWN` only when multiple regions agree (eliminating local network false positives).

### [x] Phase C: Incident Collaboration, Status Subscribers & Organization
- [x] **Monitor Tags, Groups & Dynamic SVG Badges**:
  - Organize monitors by tags/groups (`Production`, `Payments`, `Databases`) with grouped dashboard & status-page views.
  - Embeddable live SVG uptime/status badges (`/api/monitors/{id}/badge.svg`) for GitHub READMEs and internal wikis.
- [x] **Status Page Subscribers & Custom Branding**:
  - Allow visitors on `/status` to subscribe via email or webhook for real-time outage/recovery notices (with secure unsubscribe links).
  - Editable status page title, description, custom accent/logo, and manual **Incident Updates** (`Investigating` -> `Identified` -> `Monitoring` -> `Resolved`).
- [x] **Incident Acknowledgement & Escalation Policies**:
  - Add **Acknowledge** button (`acked_by`, `acked_at`) on active incidents.
  - Escalation timer: if a `DOWN` incident is unacknowledged after `N` minutes, escalate to secondary channels (e.g., Email/Pager webhook).

### [x] Phase D: Next-Gen AI Reliability Intelligence
- [x] **Correlated Outage / Incident Grouping**:
  - Automatically detect when multiple monitors fail within a tight time window (e.g., 60s) and group them under one correlated root-cause event instead of sending an alert storm.
- [x] **Proactive Anomaly Alerts & AI Weekly SLA Digest**:
  - Optional alert when sustained latency anomalies occur (e.g., `3` consecutive Z-score spikes) *before* a crash.
  - Automated weekly reliability digest (SLA %, slowest endpoints, recurring incident patterns) sent via configured alert channels.
- [x] **Natural-Language "Create Monitor with AI"**:
  - Inside AI Copilot, parse plain English (*"Monitor https://api.myapp.com every 30s, require JSON status=ok, alert Slack after 3 fails"*) into a validated monitor preview ready to save in 1 click.

### [x] Phase E: Monitoring-as-Code (YAML) & SLA Reporting
- [x] **Declarative YAML Import / Export (`monitors.yaml`)**:
  - Export full monitor configuration as clean YAML and import/sync monitors from YAML via UI or API so teams can version-control monitoring in Git.
- [x] **Automated Monthly SLA Reports**:
  - Printable/downloadable SLA compliance summary comparing target uptime (e.g. `99.9%`) vs. actual uptime, MTTR (Mean Time to Recovery), and incident count per service.
