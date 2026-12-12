export type MonitorType = 'HTTP' | 'TCP' | 'DNS' | 'PUSH' | 'WORKFLOW'
export type AlertChannel = 'discord' | 'telegram' | 'slack' | 'webhook' | 'email'

export interface WorkflowStep {
  name: string
  method: 'GET' | 'HEAD' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  url: string
  headers?: Record<string, string>
  body?: string
  expected_status?: string
  json_path?: string
  json_expected_value?: string
  extract_var?: string
  extract_from?: string
}

export interface WorkflowStepResult {
  step: number
  name: string
  method: string
  url: string
  status_code: number
  latency_ms: number
  ok: boolean
  error: string | null
}

export interface ProbeReport {
  region: string
  is_up: boolean
  status_code: number
  latency_ms: number
  error_message: string | null
  reported_at: string
}

export interface ProbeAgent {
  id: number
  name: string
  region: string
  probe_token: string
  last_seen_at: string | null
  created_at: string
}

export interface LatencyAnomaly {
  is_anomaly: boolean
  z_score: number
  baseline_mean_ms: number
  current_latency_ms: number
  severity: 'NONE' | 'MEDIUM' | 'HIGH'
  message: string | null
}

export interface Monitor {
  id: number
  name: string
  url: string
  interval_seconds: number
  status: 'UP' | 'DEGRADED' | 'DOWN' | 'PENDING' | 'MAINTENANCE'
  last_checked_at: string | null
  last_status_code: number | null
  last_latency_ms: number | null
  ssl_issuer: string | null
  ssl_expires_at: string | null
  ssl_days_remaining: number | null
  created_at: string
  uptime_percentage?: number
  uptime_24h?: number
  uptime_7d?: number
  uptime_30d?: number
  p50_latency_ms?: number
  p95_latency_ms?: number
  p99_latency_ms?: number
  monitor_type?: MonitorType
  http_method?: string
  headers_json?: string
  expected_status?: string
  keyword?: string
  keyword_invert?: number
  verify_ssl?: number
  failure_threshold?: number
  consecutive_failures?: number
  ssl_alert_threshold_days?: number
  maintenance_mode?: boolean
  maintenance_until?: string | null
  alert_channels?: AlertChannel[]
  anomaly?: LatencyAnomaly
  push_token?: string | null
  heartbeat_grace_seconds?: number
  last_heartbeat_at?: string | null
  json_path?: string
  json_expected_value?: string
  expected_headers_json?: string
  max_latency_ms?: number | null
  workflow_steps_json?: string
  workflow_steps?: WorkflowStep[]
  consensus_regions?: number
  probe_reports?: ProbeReport[]
  group_name?: string
  tags?: string[]
  sla_target_pct?: number
}

export interface IncidentUpdate {
  id: number
  incident_id: number
  status: 'Investigating' | 'Identified' | 'Monitoring' | 'Resolved'
  message: string
  author: string
  created_at: string
}

export interface PingLog {
  id: number
  status_code: number
  latency_ms: number
  is_up: number
  error_message: string | null
  created_at: string
  response_headers_json?: string | null
  response_snippet?: string | null
  step_results_json?: string | null
  step_results?: WorkflowStepResult[] | null
}

export interface Incident {
  id: number
  started_at: string
  resolved_at: string | null
  duration_seconds: number | null
  cause: string | null
  ai_analysis?: string | null
  failure_snapshot?: string | null
  acked_by?: string | null
  acked_at?: string | null
  escalated_at?: string | null
  correlation_group_id?: number | null
  updates?: IncidentUpdate[]
}

export interface IncidentGroup {
  id: number
  title: string
  root_cause_summary: string
  window_seconds: number
  started_at: string
  resolved_at: string | null
  created_at: string
  incidents?: {
    id: number
    monitor_id: number
    monitor_name: string
    started_at: string
    resolved_at: string | null
    cause: string | null
  }[]
}

export interface Summary {
  total_monitors: number
  monitors_up: number
  monitors_degraded?: number
  monitors_maintenance?: number
  monitors_down: number
  avg_latency_ms: number
  active_incidents: number
}

export interface AlertSettings {
  discord_webhook_url: string
  telegram_bot_token: string
  telegram_chat_id: string
  slack_webhook_url: string
  generic_webhook_url: string
  smtp_host: string
  smtp_port: number
  smtp_username: string
  smtp_password: string
  smtp_from_email: string
  smtp_to_email: string
  smtp_use_tls: boolean
  alert_cooldown_seconds: number
  escalation_enabled?: boolean
  escalation_delay_minutes?: number
  escalation_channels?: AlertChannel[]
  notify_on_recovery: boolean
  enabled: boolean
  updated_at: string | null
}

export interface StatusBranding {
  title: string
  description: string
  accent_color: string
  logo_url: string
  updated_at: string | null
}

export interface StatusSubscriber {
  id: number
  channel: 'email' | 'webhook'
  target: string
  created_at: string
}

export interface DailyBar {
  day: string
  uptime_pct: number | null
  total_pings: number
  avg_latency_ms: number
  state: 'UP' | 'DEGRADED' | 'DOWN' | 'NO_DATA'
}

export interface PublicStatusService {
  id: number
  name: string
  monitor_type: MonitorType
  status: 'UP' | 'DEGRADED' | 'DOWN' | 'PENDING' | 'MAINTENANCE'
  last_checked_at: string | null
  last_latency_ms: number | null
  group_name?: string
  tags?: string[]
  uptime_24h: number
  uptime_30d: number
  p95_latency_ms: number
  daily_bars: DailyBar[]
}

export interface PublicIncident {
  id: number
  monitor_id: number
  monitor_name: string
  started_at: string
  resolved_at: string | null
  duration_seconds: number | null
  cause: string | null
  acked_by?: string | null
  acked_at?: string | null
  updates?: IncidentUpdate[]
}

export interface PublicStatusResponse {
  overall_status: 'OPERATIONAL' | 'DEGRADED' | 'PARTIAL_OUTAGE' | 'MAINTENANCE'
  generated_at: string
  branding?: StatusBranding
  services: PublicStatusService[]
  recent_incidents: PublicIncident[]
}

export type AIProvider = 'OFFLINE' | 'GEMINI' | 'OPENAI' | 'OLLAMA'

export interface AISettings {
  provider: AIProvider
  model: string
  api_key: string
  base_url: string
  anomaly_z_threshold: number
  proactive_anomaly_alerts?: boolean
  anomaly_consecutive_threshold?: number
  weekly_digest_enabled?: boolean
  last_weekly_digest_at?: string | null
  updated_at: string | null
}

export interface WeeklyDigestResponse {
  window_days: number
  generated_at: string
  provider: string
  fleet_sla_pct: number
  monitor_count: number
  total_incidents: number
  avg_mttr_seconds: number
  summary: string
}

export interface SLAReportService {
  monitor_id: number
  name: string
  url: string
  monitor_type: MonitorType
  group_name: string
  status: string
  target_sla_pct: number
  actual_uptime_pct: number
  sla_delta_pct: number
  sla_met: boolean
  total_checks: number
  failed_checks: number
  avg_latency_ms: number
  p95_latency_ms: number
  incident_count: number
  total_downtime_seconds: number
  mttr_seconds: number
}

export interface SLAReportResponse {
  window_days: number
  generated_at: string
  summary: {
    total_services: number
    compliant_services: number
    breached_services: number
    fleet_uptime_pct: number
    total_incidents: number
    fleet_mttr_seconds: number
  }
  services: SLAReportService[]
}
