import { useEffect, useState } from 'react'
import { ExternalLink, RefreshCw, Trash2, Pencil, Wrench, Download, Sparkles, ShieldCheck, ShieldAlert, ChevronDown, ChevronUp, AlertCircle, Copy, Check, FileWarning, Globe2, Tag, CheckCheck, MessageSquarePlus } from 'lucide-react'
import { apiFetch, downloadWithAuth } from '../api'
import { Monitor, Incident, IncidentUpdate, PingLog, WorkflowStepResult } from '../types'
import { LatencyChart } from './LatencyChart'

interface MonitorCardProps {
  monitor: Monitor
  onDelete: (id: number) => void
  onEdit: (monitor: Monitor) => void
  onRefresh: () => void
}

export function MonitorCard({ monitor, onDelete, onEdit, onRefresh }: MonitorCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [checking, setChecking] = useState(false)
  const [togglingMaint, setTogglingMaint] = useState(false)
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [showIncidents, setShowIncidents] = useState(false)
  const [analyzingId, setAnalyzingId] = useState<number | null>(null)
  const [analysisProvider, setAnalysisProvider] = useState<Record<number, string>>({})
  const [copiedPush, setCopiedPush] = useState(false)
  const [copiedBadge, setCopiedBadge] = useState(false)
  const [openSnapshots, setOpenSnapshots] = useState<Record<number, boolean>>({})
  const [latestStepResults, setLatestStepResults] = useState<WorkflowStepResult[]>([])
  const [ackingId, setAckingId] = useState<number | null>(null)
  const [updateFormIncId, setUpdateFormIncId] = useState<number | null>(null)
  const [updateStatus, setUpdateStatus] = useState<IncidentUpdate['status']>('Investigating')
  const [updateMessage, setUpdateMessage] = useState('')
  const [postingUpdate, setPostingUpdate] = useState(false)

  function handleLogsLoaded(logs: PingLog[]) {
    if (protocol !== 'WORKFLOW' || logs.length === 0) return
    const latest = logs[logs.length - 1]
    if (latest.step_results && Array.isArray(latest.step_results)) {
      setLatestStepResults(latest.step_results)
    } else if (latest.step_results_json) {
      try {
        const parsed = JSON.parse(latest.step_results_json)
        if (Array.isArray(parsed)) setLatestStepResults(parsed)
      } catch {
        setLatestStepResults([])
      }
    }
  }

  const isUp = monitor.status === 'UP'
  const isDegraded = monitor.status === 'DEGRADED'
  const isDown = monitor.status === 'DOWN'
  const isMaintenance = monitor.status === 'MAINTENANCE'
  const isPending = monitor.status === 'PENDING'
  const protocol = (monitor.monitor_type || 'HTTP').toUpperCase()

  async function fetchIncidents() {
    try {
      const res = await apiFetch(`/api/monitors/${monitor.id}/incidents`)
      if (res.ok) {
        const data = await res.json()
        setIncidents(data)
      }
    } catch (err) {
      console.error('Failed to fetch incidents', err)
    }
  }

  useEffect(() => {
    if (showIncidents) {
      fetchIncidents()
    }
  }, [showIncidents, monitor.last_checked_at])

  async function handleManualCheck() {
    setChecking(true)
    try {
      await apiFetch(`/api/monitors/${monitor.id}/check`, { method: 'POST' })
      onRefresh()
    } catch (err) {
      console.error('Check failed', err)
    } finally {
      setChecking(false)
    }
  }

  async function handleToggleMaintenance() {
    setTogglingMaint(true)
    try {
      await apiFetch(`/api/monitors/${monitor.id}/maintenance`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !isMaintenance }),
      })
      onRefresh()
    } catch (err) {
      console.error('Failed to toggle maintenance', err)
    } finally {
      setTogglingMaint(false)
    }
  }

  function toggleIncidents() {
    setShowIncidents(!showIncidents)
  }

  async function handleAnalyzeIncident(incidentId: number, refresh = false) {
    setAnalyzingId(incidentId)
    try {
      const res = await apiFetch(`/api/incidents/${incidentId}/analyze?refresh=${refresh}`, {
        method: 'POST',
      })
      if (res.ok) {
        const data = await res.json()
        setIncidents((prev) =>
          prev.map((inc) => (inc.id === incidentId ? { ...inc, ai_analysis: data.analysis } : inc))
        )
        setAnalysisProvider((prev) => ({ ...prev, [incidentId]: data.provider }))
      }
    } catch (err) {
      console.error('Failed to analyze incident', err)
    } finally {
      setAnalyzingId(null)
    }
  }

  async function handleAcknowledgeIncident(incidentId: number) {
    setAckingId(incidentId)
    try {
      const res = await apiFetch(`/api/incidents/${incidentId}/acknowledge`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ acked_by: 'admin' }),
      })
      if (res.ok) {
        const updated = await res.json()
        setIncidents((prev) => prev.map((inc) => (inc.id === incidentId ? updated : inc)))
      }
    } catch (err) {
      console.error('Failed to acknowledge incident', err)
    } finally {
      setAckingId(null)
    }
  }

  async function handlePostIncidentUpdate(incidentId: number, e: React.FormEvent) {
    e.preventDefault()
    if (!updateMessage.trim()) return
    setPostingUpdate(true)
    try {
      const res = await apiFetch(`/api/incidents/${incidentId}/updates`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: updateStatus, message: updateMessage.trim(), author: 'admin' }),
      })
      if (res.ok) {
        setUpdateMessage('')
        setUpdateFormIncId(null)
        await fetchIncidents()
        onRefresh()
      }
    } catch (err) {
      console.error('Failed to post incident update', err)
    } finally {
      setPostingUpdate(false)
    }
  }

  return (
    <div className={`bg-slate-900/90 border rounded-2xl p-5 shadow-lg transition-all ${
      isDown
        ? 'border-rose-500/40 shadow-rose-500/5'
        : isDegraded
        ? 'border-amber-500/40 shadow-amber-500/5'
        : isMaintenance
        ? 'border-indigo-500/40 shadow-indigo-500/5'
        : 'border-slate-800 hover:border-slate-700/80'
    }`}>
      {/* Top Bar: Name, URL, Status */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="mt-1">
            {isUp && (
              <span className="relative flex size-3">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full size-3 bg-emerald-500"></span>
              </span>
            )}
            {isDegraded && (
              <span className="relative flex size-3">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full size-3 bg-amber-500"></span>
              </span>
            )}
            {isDown && (
              <span className="relative flex size-3">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full size-3 bg-rose-500"></span>
              </span>
            )}
            {isMaintenance && (
              <span className="relative inline-flex rounded-full size-3 bg-indigo-400"></span>
            )}
            {isPending && (
              <span className="relative inline-flex rounded-full size-3 bg-amber-400"></span>
            )}
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-white text-sm sm:text-base">{monitor.name}</h3>
              <span className="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                {protocol}
              </span>
              <span className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                isUp
                  ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                  : isDegraded
                  ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                  : isMaintenance
                  ? 'bg-indigo-500/10 text-indigo-300 border-indigo-500/20'
                  : isDown
                  ? 'bg-rose-500/10 text-rose-400 border-rose-500/20'
                  : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
              }`}>
                {isUp
                  ? 'Operational'
                  : isDegraded
                  ? `Degraded (${monitor.consecutive_failures || 1}/${monitor.failure_threshold || 2})`
                  : isMaintenance
                  ? 'Maintenance'
                  : isDown
                  ? 'Downtime'
                  : 'Pending Check'}
              </span>
              {monitor.keyword && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/20">
                  {protocol === 'DNS' ? 'IP Check' : 'Keyword'}
                </span>
              )}
              {monitor.json_path && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/10 text-cyan-300 border border-cyan-500/20">
                  JSONPath
                </span>
              )}
              {monitor.max_latency_ms ? (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-teal-500/10 text-teal-300 border border-teal-500/20">
                  SLA &le;{monitor.max_latency_ms}ms
                </span>
              ) : null}
              {protocol === 'WORKFLOW' && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/10 text-violet-300 border border-violet-500/20">
                  {(monitor.workflow_steps || []).length} Steps
                </span>
              )}
              {(monitor.consensus_regions || 1) > 1 && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-300 border border-indigo-500/20 inline-flex items-center gap-1">
                  <Globe2 className="size-2.5" />
                  {monitor.consensus_regions}-Region Consensus
                </span>
              )}
              {monitor.anomaly?.is_anomaly && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 flex items-center gap-1">
                  <Sparkles className="size-2.5" />
                  {monitor.anomaly.message}
                </span>
              )}
              {monitor.group_name && (
                <span className="text-[10px] font-medium px-2 py-0.5 rounded-md bg-slate-800/90 text-emerald-300 border border-emerald-500/25">
                  {monitor.group_name}
                </span>
              )}
              {(monitor.tags || []).map((tag) => (
                <span
                  key={tag}
                  className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-800/70 text-slate-300 border border-slate-700/70 inline-flex items-center gap-0.5"
                >
                  <Tag className="size-2.5 text-slate-400" />
                  {tag}
                </span>
              ))}
            </div>
            {protocol === 'HTTP' ? (
              <a
                href={monitor.url}
                target="_blank"
                rel="noreferrer"
                className="text-xs text-slate-400 hover:text-emerald-400 transition flex items-center gap-1 mt-0.5"
              >
                <span className="truncate max-w-xs sm:max-w-md">{monitor.url}</span>
                <ExternalLink className="size-3 shrink-0" />
              </a>
            ) : protocol === 'PUSH' && monitor.push_token ? (
              <div className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-400">
                <code className="px-2 py-0.5 rounded bg-slate-800/80 border border-slate-700/70 text-emerald-300 truncate max-w-xs sm:max-w-md">
                  /api/heartbeat/{monitor.push_token}
                </code>
                <button
                  type="button"
                  title="Copy full heartbeat URL"
                  onClick={() => {
                    navigator.clipboard?.writeText(`${window.location.origin}/api/heartbeat/${monitor.push_token}`)
                    setCopiedPush(true)
                    setTimeout(() => setCopiedPush(false), 1800)
                  }}
                  className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                >
                  {copiedPush ? <Check className="size-3 text-emerald-400" /> : <Copy className="size-3" />}
                </button>
              </div>
            ) : (
              <span className="text-xs text-slate-400 mt-0.5 block truncate max-w-xs sm:max-w-md">
                {monitor.url}
              </span>
            )}
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex items-center gap-2 self-end sm:self-center">
          <button
            onClick={handleToggleMaintenance}
            disabled={togglingMaint}
            title={isMaintenance ? 'Exit maintenance mode' : 'Enter maintenance mode'}
            aria-label={isMaintenance ? 'Exit maintenance mode' : 'Enter maintenance mode'}
            className={`p-1.5 rounded-lg transition disabled:opacity-50 ${
              isMaintenance
                ? 'text-indigo-300 bg-indigo-500/20 border border-indigo-500/30 hover:bg-indigo-500/30'
                : 'text-slate-400 hover:text-indigo-300 bg-slate-800/60 hover:bg-slate-800'
            }`}
          >
            <Wrench className="size-3.5" />
          </button>
          <button
            onClick={handleManualCheck}
            disabled={checking}
            title="Check now"
            aria-label="Check now"
            className="p-1.5 text-slate-400 hover:text-white bg-slate-800/60 hover:bg-slate-800 rounded-lg transition disabled:opacity-50"
          >
            <RefreshCw className={`size-3.5 ${checking ? 'animate-spin text-emerald-400' : ''}`} />
          </button>
          <button
            onClick={() => onEdit(monitor)}
            title="Edit monitor"
            aria-label="Edit monitor"
            className="p-1.5 text-slate-400 hover:text-sky-400 bg-slate-800/60 hover:bg-slate-800 rounded-lg transition"
          >
            <Pencil className="size-3.5" />
          </button>
          <button
            onClick={() => onDelete(monitor.id)}
            title="Delete monitor"
            aria-label="Delete monitor"
            className="p-1.5 text-slate-400 hover:text-rose-400 bg-slate-800/60 hover:bg-slate-800 rounded-lg transition"
          >
            <Trash2 className="size-3.5" />
          </button>
        </div>
      </div>

      {/* Stats Grid */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4 pt-4 border-t border-slate-800/80">
        <div>
          <span className="text-[11px] text-slate-400 block">Response Time</span>
          <span className={`text-sm font-semibold ${
            (monitor.last_latency_ms || 0) < 300
              ? 'text-emerald-400'
              : (monitor.last_latency_ms || 0) < 800
              ? 'text-amber-400'
              : 'text-rose-400'
          }`}>
            {monitor.last_latency_ms ? `${monitor.last_latency_ms} ms` : '—'}
          </span>
        </div>

        <div>
          <span className="text-[11px] text-slate-400 block">
            {protocol === 'HTTP' || protocol === 'WORKFLOW'
              ? 'HTTP Status'
              : protocol === 'PUSH'
              ? 'Last Heartbeat'
              : 'Probe Result'}
          </span>
          <span className="text-sm font-semibold text-slate-200">
            {protocol === 'HTTP' || protocol === 'WORKFLOW'
              ? monitor.last_status_code || '—'
              : protocol === 'PUSH'
              ? monitor.last_heartbeat_at
                ? new Date(monitor.last_heartbeat_at).toLocaleTimeString()
                : 'Awaiting ping'
              : monitor.last_checked_at
              ? monitor.last_status_code === 1
                ? protocol === 'TCP'
                  ? 'Port Open'
                  : 'Resolved'
                : 'Failed'
              : '—'}
          </span>
        </div>

        <div>
          <span className="text-[11px] text-slate-400 block">Uptime</span>
          <span className="text-sm font-semibold text-emerald-400">
            {monitor.uptime_percentage != null ? `${monitor.uptime_percentage}%` : '100%'}
          </span>
        </div>

        <div>
          <span className="text-[11px] text-slate-400 block">Check Interval</span>
          <span className="text-sm font-semibold text-slate-200">
            Every {monitor.interval_seconds}s
          </span>
        </div>
      </div>

      {/* Multi-Region Probe Status Pills */}
      {monitor.probe_reports && monitor.probe_reports.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-slate-500 mr-1">Regions:</span>
          {monitor.probe_reports.map((rep) => (
            <span
              key={rep.region}
              title={rep.error_message || `Reported ${new Date(rep.reported_at).toLocaleTimeString()}`}
              className={`px-2 py-0.5 rounded-lg border inline-flex items-center gap-1 ${
                rep.is_up
                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                  : 'bg-rose-500/10 text-rose-300 border-rose-500/20'
              }`}
            >
              <span className={`size-1.5 rounded-full ${rep.is_up ? 'bg-emerald-400' : 'bg-rose-400'}`} />
              {rep.region}: {rep.is_up ? `${rep.latency_ms}ms` : 'DOWN'}
            </span>
          ))}
        </div>
      )}

      {/* SSL Certificate Badge */}
      {monitor.ssl_days_remaining !== null && (
        <div className="mt-3 flex items-center justify-between text-xs px-3 py-1.5 bg-slate-800/40 border border-slate-800 rounded-xl">
          <div className="flex items-center gap-1.5 text-slate-300">
            {monitor.ssl_days_remaining > 14 ? (
              <ShieldCheck className="size-3.5 text-emerald-400 shrink-0" />
            ) : (
              <ShieldAlert className="size-3.5 text-amber-400 shrink-0" />
            )}
            <span>
              SSL Certificate: <strong className="text-white">{monitor.ssl_days_remaining} days remaining</strong>
            </span>
          </div>
          {monitor.ssl_issuer && (
            <span className="text-[11px] text-slate-400 hidden sm:inline">
              Issuer: {monitor.ssl_issuer}
            </span>
          )}
        </div>
      )}

      {/* Expand / Collapse Footer */}
      <div className="mt-4 pt-2 flex items-center justify-between text-xs">
        <button
          onClick={() => setExpanded(!expanded)}
          className="text-slate-400 hover:text-white flex items-center gap-1 transition"
        >
          {expanded ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
          {expanded ? 'Hide Latency Chart' : 'View Latency Chart'}
        </button>

        <button
          onClick={toggleIncidents}
          className="text-slate-400 hover:text-rose-400 flex items-center gap-1 transition text-[11px]"
        >
          <AlertCircle className="size-3" />
          {showIncidents ? 'Hide Outage Log' : 'Incident History'}
        </button>
      </div>

      {/* Latency Chart & Analytics Drawer */}
      {expanded && (
        <div className="mt-3 pt-3 border-t border-slate-800/80 space-y-3">
          <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">24h Uptime</span>
              <span className="text-xs font-semibold text-emerald-400">
                {monitor.uptime_24h != null ? `${monitor.uptime_24h}%` : '—'}
              </span>
            </div>
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">7d Uptime</span>
              <span className="text-xs font-semibold text-emerald-400">
                {monitor.uptime_7d != null ? `${monitor.uptime_7d}%` : '—'}
              </span>
            </div>
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">30d Uptime</span>
              <span className="text-xs font-semibold text-emerald-400">
                {monitor.uptime_30d != null ? `${monitor.uptime_30d}%` : '—'}
              </span>
            </div>
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">P50 Latency</span>
              <span className="text-xs font-semibold text-slate-200">
                {monitor.p50_latency_ms != null ? `${monitor.p50_latency_ms} ms` : '—'}
              </span>
            </div>
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">P95 Latency</span>
              <span className="text-xs font-semibold text-teal-400">
                {monitor.p95_latency_ms != null ? `${monitor.p95_latency_ms} ms` : '—'}
              </span>
            </div>
            <div className="p-2 bg-slate-800/40 rounded-lg border border-slate-800/80">
              <span className="text-[10px] text-slate-400 block">P99 Latency</span>
              <span className="text-xs font-semibold text-amber-400">
                {monitor.p99_latency_ms != null ? `${monitor.p99_latency_ms} ms` : '—'}
              </span>
            </div>
          </div>

          <LatencyChart monitorId={monitor.id} onLogsLoaded={handleLogsLoaded} />

          {protocol === 'WORKFLOW' && latestStepResults.length > 0 && (
            <div className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-2">
              <div className="text-[11px] font-semibold text-slate-300">Latest Workflow Step Breakdown</div>
              <div className="space-y-1.5">
                {latestStepResults.map((sr) => (
                  <div
                    key={sr.step}
                    className={`flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg border text-[11px] ${
                      sr.ok
                        ? 'bg-emerald-500/5 border-emerald-500/20 text-slate-200'
                        : 'bg-rose-500/10 border-rose-500/30 text-rose-200'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className={`font-bold ${sr.ok ? 'text-emerald-400' : 'text-rose-400'}`}>
                        #{sr.step}
                      </span>
                      <span className="font-medium truncate">{sr.name}</span>
                      <span className="text-[10px] font-mono text-slate-400">
                        {sr.method} {sr.status_code ? `• ${sr.status_code}` : ''}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {sr.error && <span className="text-[10px] text-rose-300">{sr.error}</span>}
                      <span className="text-[10px] font-mono text-slate-400">{sr.latency_ms} ms</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px]">
            <button
              type="button"
              onClick={() => {
                const badgeUrl = `${window.location.origin}/api/monitors/${monitor.id}/badge.svg`
                navigator.clipboard?.writeText(`![${monitor.name}](${badgeUrl})`)
                setCopiedBadge(true)
                setTimeout(() => setCopiedBadge(false), 1800)
              }}
              className="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-slate-800 text-emerald-300 border border-emerald-500/25 inline-flex items-center gap-1 transition"
            >
              {copiedBadge ? <Check className="size-3" /> : <Copy className="size-3" />}
              {copiedBadge ? 'Copied Badge Markdown' : 'Copy SVG Badge'}
            </button>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  downloadWithAuth(
                    `/api/monitors/${monitor.id}/export?dataset=logs&format=csv`,
                    `uptimepulse-monitor-${monitor.id}-logs.csv`
                  )
                }
                className="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-slate-800 text-slate-300 border border-slate-700/70 inline-flex items-center gap-1 transition"
              >
                <Download className="size-3" />
                Export Pings (CSV)
              </button>
              <button
                type="button"
                onClick={() =>
                  downloadWithAuth(
                    `/api/monitors/${monitor.id}/export?dataset=incidents&format=json`,
                    `uptimepulse-monitor-${monitor.id}-incidents.json`
                  )
                }
                className="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-slate-800 text-slate-300 border border-slate-700/70 inline-flex items-center gap-1 transition"
              >
                <Download className="size-3" />
                Export Incidents (JSON)
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Incidents Drawer */}
      {showIncidents && (
        <div className="mt-3 pt-3 border-t border-slate-800 text-xs">
          <div className="font-semibold text-slate-300 mb-2">Outage & Incident History</div>
          {incidents.length === 0 ? (
            <div className="text-slate-500 py-2">No downtime incidents recorded. 100% stable!</div>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {incidents.map((inc) => (
                <div key={inc.id} className="p-2.5 bg-slate-800/60 rounded-xl space-y-2 text-xs border border-slate-800">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <span className="font-medium text-rose-400">{inc.cause || 'Outage'}</span>
                      <span className="text-[10px] text-slate-400 block">
                        Started: {new Date(inc.started_at).toLocaleString()}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {!inc.resolved_at && !inc.acked_at && (
                        <button
                          type="button"
                          onClick={() => handleAcknowledgeIncident(inc.id)}
                          disabled={ackingId === inc.id}
                          className="px-2 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 text-[10px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                        >
                          <CheckCheck className="size-3" />
                          {ackingId === inc.id ? 'Acking...' : 'Acknowledge'}
                        </button>
                      )}
                      {inc.acked_at && (
                        <span className="px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 text-[10px] inline-flex items-center gap-1">
                          <CheckCheck className="size-2.5" />
                          Acked{inc.acked_by ? ` by ${inc.acked_by}` : ''}
                        </span>
                      )}
                      {inc.escalated_at && (
                        <span className="px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30 text-[10px]">
                          Escalated
                        </span>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setUpdateFormIncId(updateFormIncId === inc.id ? null : inc.id)
                          setUpdateStatus(inc.resolved_at ? 'Resolved' : 'Investigating')
                        }}
                        className="px-2 py-1 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30 text-[10px] font-medium inline-flex items-center gap-1 transition"
                      >
                        <MessageSquarePlus className="size-3" />
                        Update
                      </button>
                      {inc.failure_snapshot && (
                        <button
                          type="button"
                          onClick={() =>
                            setOpenSnapshots((prev) => ({ ...prev, [inc.id]: !prev[inc.id] }))
                          }
                          className="px-2 py-1 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30 text-[10px] font-medium inline-flex items-center gap-1 transition"
                        >
                          <FileWarning className="size-3" />
                          {openSnapshots[inc.id] ? 'Hide Snapshot' : 'Snapshot'}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleAnalyzeIncident(inc.id, Boolean(inc.ai_analysis))}
                        disabled={analyzingId === inc.id}
                        className="px-2 py-1 rounded-lg bg-violet-500/15 hover:bg-violet-500/25 text-violet-300 border border-violet-500/30 text-[10px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                      >
                        <Sparkles className="size-3" />
                        {analyzingId === inc.id
                          ? 'Analyzing...'
                          : inc.ai_analysis
                          ? 'Re-analyze'
                          : 'Analyze with AI'}
                      </button>
                      <div className="text-right">
                        {inc.resolved_at ? (
                          <span className="text-emerald-400 font-medium">Resolved in {inc.duration_seconds}s</span>
                        ) : (
                          <span className="text-rose-400 font-bold animate-pulse">Ongoing Outage</span>
                        )}
                      </div>
                    </div>
                  </div>
                  {inc.failure_snapshot && openSnapshots[inc.id] && (
                    <pre className="p-2.5 bg-slate-950/80 border border-amber-500/20 rounded-lg text-[10px] text-amber-100/90 overflow-x-auto max-h-44 whitespace-pre-wrap">
                      {inc.failure_snapshot}
                    </pre>
                  )}
                  {inc.updates && inc.updates.length > 0 && (
                    <div className="pl-2.5 border-l-2 border-slate-700 space-y-1.5">
                      {inc.updates.map((upd) => (
                        <div key={upd.id} className="text-[11px] text-slate-300">
                          <span className="font-semibold text-sky-300 mr-1.5">[{upd.status}]</span>
                          <span>{upd.message}</span>
                          <span className="text-[10px] text-slate-500 ml-1.5">
                            — {upd.author} · {new Date(upd.created_at).toLocaleTimeString()}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  {updateFormIncId === inc.id && (
                    <form
                      onSubmit={(e) => handlePostIncidentUpdate(inc.id, e)}
                      className="p-2.5 bg-slate-900/80 border border-slate-700/80 rounded-lg flex flex-col sm:flex-row gap-2"
                    >
                      <select
                        value={updateStatus}
                        onChange={(e) => setUpdateStatus(e.target.value as IncidentUpdate['status'])}
                        className="px-2 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-[11px] text-white"
                      >
                        <option value="Investigating">Investigating</option>
                        <option value="Identified">Identified</option>
                        <option value="Monitoring">Monitoring</option>
                        <option value="Resolved">Resolved</option>
                      </select>
                      <input
                        type="text"
                        required
                        placeholder="Share status update with subscribers..."
                        value={updateMessage}
                        onChange={(e) => setUpdateMessage(e.target.value)}
                        className="flex-1 px-2.5 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-[11px] text-white placeholder-slate-500"
                      />
                      <button
                        type="submit"
                        disabled={postingUpdate}
                        className="px-3 py-1.5 bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold rounded-lg text-[11px] transition disabled:opacity-50"
                      >
                        {postingUpdate ? 'Posting...' : 'Post Update'}
                      </button>
                    </form>
                  )}
                  {inc.ai_analysis && (
                    <div className="p-2.5 bg-slate-950/70 border border-violet-500/20 rounded-lg text-[11px] text-slate-300 whitespace-pre-wrap leading-relaxed">
                      <div className="flex items-center justify-between text-[10px] text-violet-300 font-semibold mb-1">
                        <span className="flex items-center gap-1">
                          <Sparkles className="size-3" />
                          AI Root-Cause & Post-Mortem
                        </span>
                        {analysisProvider[inc.id] && (
                          <span className="text-slate-400">{analysisProvider[inc.id]}</span>
                        )}
                      </div>
                      {inc.ai_analysis}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
