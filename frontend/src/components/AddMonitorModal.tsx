import React, { useEffect, useState } from 'react'
import { X, Globe, Clock, Tag, SlidersHorizontal, ChevronDown, ChevronUp, Plus, Trash2, ArrowUp, ArrowDown } from 'lucide-react'
import { apiFetch } from '../api'
import { AlertChannel, Monitor, MonitorType, WorkflowStep } from '../types'

interface WorkflowStepDraft {
  name: string
  method: WorkflowStep['method']
  url: string
  headersText: string
  body: string
  expected_status: string
  json_path: string
  json_expected_value: string
  extract_var: string
  extract_from: string
}

function emptyWorkflowStep(index: number): WorkflowStepDraft {
  return {
    name: `Step ${index}`,
    method: 'GET',
    url: '',
    headersText: '{}',
    body: '',
    expected_status: '200-399',
    json_path: '',
    json_expected_value: '',
    extract_var: '',
    extract_from: '',
  }
}

const ALL_CHANNELS: { id: AlertChannel; label: string }[] = [
  { id: 'discord', label: 'Discord' },
  { id: 'telegram', label: 'Telegram' },
  { id: 'slack', label: 'Slack' },
  { id: 'webhook', label: 'Webhook' },
  { id: 'email', label: 'Email' },
]

interface AddMonitorModalProps {
  isOpen: boolean
  onClose: () => void
  onSaved: () => void
  editingMonitor?: Monitor | null
}

export function AddMonitorModal({ isOpen, onClose, onSaved, editingMonitor }: AddMonitorModalProps) {
  const [monitorType, setMonitorType] = useState<MonitorType>('HTTP')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [interval, setInterval] = useState(60)
  const [showAdvanced, setShowAdvanced] = useState(false)

  // Advanced health rules
  const [failureThreshold, setFailureThreshold] = useState(2)
  const [httpMethod, setHttpMethod] = useState('GET')
  const [expectedStatus, setExpectedStatus] = useState('200-399')
  const [keyword, setKeyword] = useState('')
  const [keywordInvert, setKeywordInvert] = useState(false)
  const [headersJson, setHeadersJson] = useState('{}')
  const [verifySsl, setVerifySsl] = useState(false)
  const [sslAlertDays, setSslAlertDays] = useState(14)
  const [heartbeatGraceSeconds, setHeartbeatGraceSeconds] = useState(60)
  const [jsonPath, setJsonPath] = useState('')
  const [jsonExpectedValue, setJsonExpectedValue] = useState('')
  const [expectedHeadersJson, setExpectedHeadersJson] = useState('{}')
  const [maxLatencyMs, setMaxLatencyMs] = useState('')
  const [consensusRegions, setConsensusRegions] = useState(1)
  const [groupName, setGroupName] = useState('')
  const [tagsInput, setTagsInput] = useState('')
  const [slaTargetPct, setSlaTargetPct] = useState(99.9)
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStepDraft[]>([emptyWorkflowStep(1)])
  const [alertChannels, setAlertChannels] = useState<AlertChannel[]>([
    'discord',
    'telegram',
    'slack',
    'webhook',
    'email',
  ])

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const isEditing = Boolean(editingMonitor)

  useEffect(() => {
    if (!isOpen) return
    setError(null)
    if (editingMonitor) {
      setMonitorType((editingMonitor.monitor_type as MonitorType) || 'HTTP')
      setName(editingMonitor.name)
      setUrl(editingMonitor.url)
      setInterval(editingMonitor.interval_seconds)
      setFailureThreshold(editingMonitor.failure_threshold ?? 2)
      setHttpMethod(editingMonitor.http_method || 'GET')
      setExpectedStatus(editingMonitor.expected_status || '200-399')
      setKeyword(editingMonitor.keyword || '')
      setKeywordInvert(Boolean(editingMonitor.keyword_invert))
      setHeadersJson(editingMonitor.headers_json || '{}')
      setVerifySsl(Boolean(editingMonitor.verify_ssl))
      setSslAlertDays(editingMonitor.ssl_alert_threshold_days ?? 14)
      setHeartbeatGraceSeconds(editingMonitor.heartbeat_grace_seconds ?? 60)
      setJsonPath(editingMonitor.json_path || '')
      setJsonExpectedValue(editingMonitor.json_expected_value || '')
      setExpectedHeadersJson(editingMonitor.expected_headers_json || '{}')
      setMaxLatencyMs(editingMonitor.max_latency_ms ? String(editingMonitor.max_latency_ms) : '')
      setConsensusRegions(editingMonitor.consensus_regions ?? 1)
      setGroupName(editingMonitor.group_name || '')
      setTagsInput((editingMonitor.tags || []).join(', '))
      setSlaTargetPct(editingMonitor.sla_target_pct ?? 99.9)
      let parsedSteps: WorkflowStep[] = editingMonitor.workflow_steps || []
      if (parsedSteps.length === 0 && editingMonitor.workflow_steps_json) {
        try {
          const raw = JSON.parse(editingMonitor.workflow_steps_json)
          if (Array.isArray(raw)) parsedSteps = raw
        } catch {
          parsedSteps = []
        }
      }
      setWorkflowSteps(
        parsedSteps.length > 0
          ? parsedSteps.map((s, idx) => ({
              name: s.name || `Step ${idx + 1}`,
              method: (s.method || 'GET') as WorkflowStep['method'],
              url: s.url || '',
              headersText: s.headers && Object.keys(s.headers).length > 0 ? JSON.stringify(s.headers) : '{}',
              body: s.body || '',
              expected_status: s.expected_status || '200-399',
              json_path: s.json_path || '',
              json_expected_value: s.json_expected_value || '',
              extract_var: s.extract_var || '',
              extract_from: s.extract_from || '',
            }))
          : [emptyWorkflowStep(1)]
      )
      setAlertChannels(
        editingMonitor.alert_channels || ['discord', 'telegram', 'slack', 'webhook', 'email']
      )
      setShowAdvanced(
        Boolean(
          editingMonitor.keyword ||
            editingMonitor.verify_ssl ||
            editingMonitor.json_path ||
            editingMonitor.max_latency_ms ||
            (editingMonitor.consensus_regions && editingMonitor.consensus_regions > 1) ||
            (editingMonitor.expected_headers_json && editingMonitor.expected_headers_json !== '{}') ||
            (editingMonitor.http_method && editingMonitor.http_method !== 'GET') ||
            (editingMonitor.expected_status && editingMonitor.expected_status !== '200-399') ||
            (editingMonitor.headers_json && editingMonitor.headers_json !== '{}')
        )
      )
    } else {
      setMonitorType('HTTP')
      setName('')
      setUrl('')
      setInterval(60)
      setFailureThreshold(2)
      setHttpMethod('GET')
      setExpectedStatus('200-399')
      setKeyword('')
      setKeywordInvert(false)
      setHeadersJson('{}')
      setVerifySsl(false)
      setSslAlertDays(14)
      setHeartbeatGraceSeconds(60)
      setJsonPath('')
      setJsonExpectedValue('')
      setExpectedHeadersJson('{}')
      setMaxLatencyMs('')
      setConsensusRegions(1)
      setGroupName('')
      setTagsInput('')
      setSlaTargetPct(99.9)
      setWorkflowSteps([emptyWorkflowStep(1)])
      setAlertChannels(['discord', 'telegram', 'slack', 'webhook', 'email'])
      setShowAdvanced(false)
    }
  }, [isOpen, editingMonitor])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    if (monitorType !== 'PUSH' && monitorType !== 'WORKFLOW' && !url.trim()) {
      setError('Please enter a valid target URL or host.')
      return
    }

    let serializedWorkflowSteps = '[]'
    if (monitorType === 'WORKFLOW') {
      if (workflowSteps.length === 0) {
        setError('Workflow monitors require at least one step.')
        return
      }
      const builtSteps: WorkflowStep[] = []
      for (let i = 0; i < workflowSteps.length; i++) {
        const st = workflowSteps[i]
        if (!st.url.trim()) {
          setError(`Step ${i + 1} (${st.name || 'Step'}) requires a URL.`)
          return
        }
        let parsedHeaders: Record<string, string> = {}
        if (st.headersText.trim()) {
          try {
            const obj = JSON.parse(st.headersText)
            if (typeof obj !== 'object' || obj === null || Array.isArray(obj)) {
              setError(`Step ${i + 1} headers must be a JSON object.`)
              return
            }
            parsedHeaders = obj
          } catch {
            setError(`Step ${i + 1} headers must be valid JSON.`)
            return
          }
        }
        builtSteps.push({
          name: st.name.trim() || `Step ${i + 1}`,
          method: st.method,
          url: st.url.trim(),
          headers: parsedHeaders,
          body: st.body,
          expected_status: st.expected_status.trim() || '200-399',
          json_path: st.json_path.trim(),
          json_expected_value: st.json_expected_value.trim(),
          extract_var: st.extract_var.trim(),
          extract_from: st.extract_from.trim(),
        })
      }
      serializedWorkflowSteps = JSON.stringify(builtSteps)
    }

    if (monitorType === 'HTTP') {
      for (const [label, rawVal] of [
        ['Custom headers', headersJson],
        ['Expected response headers', expectedHeadersJson],
      ]) {
        if (rawVal.trim()) {
          try {
            const parsed = JSON.parse(rawVal)
            if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
              setError(`${label} must be a JSON object.`)
              return
            }
          } catch {
            setError(`${label} must be valid JSON.`)
            return
          }
        }
      }
    }

    setLoading(true)
    try {
      const endpoint = editingMonitor ? `/api/monitors/${editingMonitor.id}` : '/api/monitors'
      const method = editingMonitor ? 'PUT' : 'POST'
      const res = await apiFetch(endpoint, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name:
            name.trim() ||
            url.trim() ||
            (monitorType === 'WORKFLOW' ? workflowSteps[0]?.url.trim() || 'API Workflow' : 'Heartbeat Job'),
          url:
            monitorType === 'PUSH'
              ? url.trim() || 'push://heartbeat'
              : monitorType === 'WORKFLOW'
              ? url.trim() || workflowSteps[0]?.url.trim() || 'workflow://chained'
              : url.trim(),
          interval_seconds: Number(interval),
          monitor_type: monitorType,
          http_method: httpMethod,
          headers_json: headersJson.trim() || '{}',
          expected_status: expectedStatus.trim() || '200-399',
          keyword: keyword.trim(),
          keyword_invert: keywordInvert,
          verify_ssl: verifySsl,
          failure_threshold: Number(failureThreshold),
          ssl_alert_threshold_days: Number(sslAlertDays),
          heartbeat_grace_seconds: Number(heartbeatGraceSeconds) || 0,
          json_path: jsonPath.trim(),
          json_expected_value: jsonExpectedValue.trim(),
          expected_headers_json: expectedHeadersJson.trim() || '{}',
          max_latency_ms: maxLatencyMs.trim() ? Number(maxLatencyMs) : null,
          workflow_steps_json: serializedWorkflowSteps,
          consensus_regions: Number(consensusRegions) || 1,
          group_name: groupName.trim(),
          tags: tagsInput
            .split(',')
            .map((t) => t.trim())
            .filter(Boolean),
          sla_target_pct: Number(slaTargetPct) || 99.9,
          alert_channels: alertChannels,
        }),
      })

      if (!res.ok) {
        const errData = await res.json()
        throw new Error(errData.detail || `Failed to ${isEditing ? 'update' : 'create'} monitor`)
      }

      onSaved()
      onClose()
    } catch (err: any) {
      setError(err.message || 'Something went wrong')
    } finally {
      setLoading(false)
    }
  }

  function updateStep(index: number, patch: Partial<WorkflowStepDraft>) {
    setWorkflowSteps((prev) => prev.map((s, idx) => (idx === index ? { ...s, ...patch } : s)))
  }

  function moveStep(index: number, dir: -1 | 1) {
    const target = index + dir
    if (target < 0 || target >= workflowSteps.length) return
    setWorkflowSteps((prev) => {
      const next = [...prev]
      const [item] = next.splice(index, 1)
      next.splice(target, 0, item)
      return next
    })
  }

  const presetIntervals = [15, 30, 60, 300]
  const hasCustomInterval = !presetIntervals.includes(interval)

  const targetPlaceholder =
    monitorType === 'TCP'
      ? 'db.example.com:5432 or 127.0.0.1:6379'
      : monitorType === 'DNS'
      ? 'example.com'
      : monitorType === 'PUSH'
      ? 'e.g. Nightly DB Backup Cron (optional note)'
      : monitorType === 'WORKFLOW'
      ? 'Auto-uses Step 1 URL if left blank'
      : 'https://example.com or api.myapp.com'

  const targetLabel =
    monitorType === 'TCP'
      ? 'Host & Port'
      : monitorType === 'DNS'
      ? 'Hostname'
      : monitorType === 'PUSH'
      ? 'Job Description (Optional)'
      : monitorType === 'WORKFLOW'
      ? 'Primary Entry URL (Optional)'
      : 'Website URL'

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="monitor-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 sticky top-0 bg-slate-900 z-10">
          <h2 id="monitor-modal-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Globe className="size-4 text-emerald-400" />
            {isEditing ? 'Edit Monitor' : 'Add New Monitor'}
          </h2>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800 transition"
          >
            <X className="size-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {error && (
            <div className="p-3 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/20 rounded-xl">
              {error}
            </div>
          )}

          {/* Protocol Selector */}
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Monitor Type</label>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5 p-1 bg-slate-800/60 border border-slate-700/60 rounded-xl">
              {(['HTTP', 'TCP', 'DNS', 'PUSH', 'WORKFLOW'] as MonitorType[]).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setMonitorType(t)}
                  className={`py-1.5 text-xs font-semibold rounded-lg transition ${
                    monitorType === t
                      ? 'bg-emerald-400 text-slate-950 shadow'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {t === 'HTTP'
                    ? 'HTTP(S)'
                    : t === 'TCP'
                    ? 'TCP Port'
                    : t === 'DNS'
                    ? 'DNS'
                    : t === 'PUSH'
                    ? 'Heartbeat'
                    : 'Workflow'}
                </button>
              ))}
            </div>
          </div>

          {monitorType !== 'WORKFLOW' && (
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5 flex items-center gap-1.5">
                <Globe className="size-3.5 text-slate-400" />
                {targetLabel} {monitorType !== 'PUSH' && <span className="text-emerald-400">*</span>}
              </label>
              <input
                type="text"
                placeholder={targetPlaceholder}
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                required={monitorType !== 'PUSH'}
                className="w-full px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
              />
            </div>
          )}

          {monitorType === 'WORKFLOW' && (
            <div className="space-y-3 p-3.5 bg-slate-800/30 border border-slate-800 rounded-xl">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-semibold text-white">Chained API Workflow Steps</div>
                  <div className="text-[11px] text-slate-400">
                    Extract values (e.g. <code className="text-emerald-300">$.token</code> into <code className="text-emerald-300">token</code>) and reuse as <code className="text-emerald-300">{'{{token}}'}</code>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setWorkflowSteps((prev) => [...prev, emptyWorkflowStep(prev.length + 1)])}
                  className="px-2.5 py-1.5 text-[11px] font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 rounded-lg transition inline-flex items-center gap-1"
                >
                  <Plus className="size-3" />
                  Add Step
                </button>
              </div>

              <div className="space-y-2.5">
                {workflowSteps.map((step, idx) => (
                  <div key={idx} className="p-3 bg-slate-900/80 border border-slate-800 rounded-xl space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 flex-1">
                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          #{idx + 1}
                        </span>
                        <input
                          type="text"
                          placeholder={`Step ${idx + 1} name`}
                          value={step.name}
                          onChange={(e) => updateStep(idx, { name: e.target.value })}
                          className="flex-1 px-2.5 py-1 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500"
                        />
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => moveStep(idx, -1)}
                          disabled={idx === 0}
                          aria-label="Move step up"
                          className="p-1 text-slate-400 hover:text-white disabled:opacity-30 rounded hover:bg-slate-800"
                        >
                          <ArrowUp className="size-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveStep(idx, 1)}
                          disabled={idx === workflowSteps.length - 1}
                          aria-label="Move step down"
                          className="p-1 text-slate-400 hover:text-white disabled:opacity-30 rounded hover:bg-slate-800"
                        >
                          <ArrowDown className="size-3" />
                        </button>
                        {workflowSteps.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setWorkflowSteps((prev) => prev.filter((_, i) => i !== idx))}
                            aria-label="Remove step"
                            className="p-1 text-slate-400 hover:text-rose-400 rounded hover:bg-slate-800"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                      <select
                        value={step.method}
                        onChange={(e) => updateStep(idx, { method: e.target.value as WorkflowStep['method'] })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white"
                      >
                        <option value="GET">GET</option>
                        <option value="POST">POST</option>
                        <option value="PUT">PUT</option>
                        <option value="PATCH">PATCH</option>
                        <option value="DELETE">DELETE</option>
                        <option value="HEAD">HEAD</option>
                      </select>
                      <input
                        type="text"
                        placeholder="https://api.example.com/auth or /orders/{{id}}"
                        value={step.url}
                        onChange={(e) => updateStep(idx, { url: e.target.value })}
                        className="sm:col-span-2 px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500"
                      />
                      <input
                        type="text"
                        placeholder="Status e.g. 200-299"
                        value={step.expected_status}
                        onChange={(e) => updateStep(idx, { expected_status: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500"
                      />
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <input
                        type="text"
                        placeholder='Headers JSON e.g. {"Authorization":"Bearer {{token}}"}'
                        value={step.headersText}
                        onChange={(e) => updateStep(idx, { headersText: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] font-mono text-white placeholder-slate-500"
                      />
                      <input
                        type="text"
                        placeholder='Body (optional) e.g. {"user":"demo"}'
                        value={step.body}
                        onChange={(e) => updateStep(idx, { body: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] font-mono text-white placeholder-slate-500"
                      />
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      <input
                        type="text"
                        placeholder="Assert JSONPath ($.ok)"
                        value={step.json_path}
                        onChange={(e) => updateStep(idx, { json_path: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] font-mono text-white placeholder-slate-500"
                      />
                      <input
                        type="text"
                        placeholder="Expected value"
                        value={step.json_expected_value}
                        onChange={(e) => updateStep(idx, { json_expected_value: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] text-white placeholder-slate-500"
                      />
                      <input
                        type="text"
                        placeholder="Extract var (token)"
                        value={step.extract_var}
                        onChange={(e) => updateStep(idx, { extract_var: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] font-mono text-white placeholder-slate-500"
                      />
                      <input
                        type="text"
                        placeholder="From ($.token / header:x-id)"
                        value={step.extract_from}
                        onChange={(e) => updateStep(idx, { extract_from: e.target.value })}
                        className="px-2.5 py-1.5 bg-slate-800/60 border border-slate-700/80 rounded-lg text-[11px] font-mono text-white placeholder-slate-500"
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {monitorType === 'PUSH' && (
            <div className="p-3 bg-slate-800/40 border border-slate-800 rounded-xl space-y-2">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-xs font-medium text-white">Grace Window (seconds)</div>
                  <div className="text-[11px] text-slate-400">Extra buffer before missed ping triggers outage</div>
                </div>
                <input
                  type="number"
                  min={0}
                  max={86400}
                  value={heartbeatGraceSeconds}
                  onChange={(e) => setHeartbeatGraceSeconds(Number(e.target.value))}
                  className="w-24 px-2.5 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white text-center"
                />
              </div>
              {editingMonitor?.push_token && (
                <div className="text-[11px] text-slate-400 break-all">
                  Ping URL:{' '}
                  <code className="text-emerald-300">
                    {window.location.origin}/api/heartbeat/{editingMonitor.push_token}
                  </code>
                </div>
              )}
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5 flex items-center gap-1.5">
              <Tag className="size-3.5 text-slate-400" />
              Friendly Name (Optional)
            </label>
            <input
              type="text"
              placeholder="e.g. Production Web App"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Group / Category (Optional)
              </label>
              <input
                type="text"
                placeholder="e.g. Production, Payments, Databases"
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
                className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Tags (Comma-separated)
              </label>
              <input
                type="text"
                placeholder="e.g. api, critical, eu-west"
                value={tagsInput}
                onChange={(e) => setTagsInput(e.target.value)}
                className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5 flex items-center gap-1.5">
                <Clock className="size-3.5 text-slate-400" />
                Check Frequency
              </label>
              <select
                value={interval}
                onChange={(e) => setInterval(Number(e.target.value))}
                className="w-full px-3 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
              >
                <option value={15}>Every 15 seconds</option>
                <option value={30}>Every 30 seconds</option>
                <option value={60}>Every 1 minute</option>
                <option value={300}>Every 5 minutes</option>
                {hasCustomInterval && <option value={interval}>Every {interval} seconds</option>}
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Retries Before DOWN
              </label>
              <select
                value={failureThreshold}
                onChange={(e) => setFailureThreshold(Number(e.target.value))}
                className="w-full px-3 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white focus:outline-none focus:ring-2 focus:ring-emerald-500/50 focus:border-emerald-500 transition"
              >
                <option value={1}>1 failure (Immediate)</option>
                <option value={2}>2 consecutive (Recommended)</option>
                <option value={3}>3 consecutive</option>
                <option value={5}>5 consecutive</option>
              </select>
            </div>
          </div>

          {/* Collapsible Advanced Health Rules */}
          <div className="border border-slate-800 rounded-xl overflow-hidden">
            <button
              type="button"
              onClick={() => setShowAdvanced(!showAdvanced)}
              className="w-full px-3.5 py-2.5 bg-slate-800/40 hover:bg-slate-800/70 flex items-center justify-between text-xs font-medium text-slate-300 transition"
            >
              <span className="flex items-center gap-1.5">
                <SlidersHorizontal className="size-3.5 text-emerald-400" />
                Advanced Health Rules
              </span>
              {showAdvanced ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
            </button>

            {showAdvanced && (
              <div className="p-3.5 space-y-3 bg-slate-900/60 border-t border-slate-800">
                {monitorType === 'HTTP' && (
                  <>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          HTTP Method
                        </label>
                        <select
                          value={httpMethod}
                          onChange={(e) => setHttpMethod(e.target.value)}
                          className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                        >
                          <option value="GET">GET</option>
                          <option value="HEAD">HEAD</option>
                          <option value="POST">POST</option>
                        </select>
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          Expected Status
                        </label>
                        <input
                          type="text"
                          placeholder="200-399 or 200,204"
                          value={expectedStatus}
                          onChange={(e) => setExpectedStatus(e.target.value)}
                          className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-400 mb-1">
                        Response Body Keyword (Optional)
                      </label>
                      <input
                        type="text"
                        placeholder='e.g. "status":"ok" or Database Error'
                        value={keyword}
                        onChange={(e) => setKeyword(e.target.value)}
                        className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                      />
                      <label className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-400 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={keywordInvert}
                          onChange={(e) => setKeywordInvert(e.target.checked)}
                          className="size-3.5 accent-emerald-400 rounded"
                        />
                        Fail if keyword IS found (invert match)
                      </label>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-400 mb-1">
                        Custom Request Headers (JSON)
                      </label>
                      <input
                        type="text"
                        placeholder='{"Authorization": "Bearer token"}'
                        value={headersJson}
                        onChange={(e) => setHeadersJson(e.target.value)}
                        className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                      />
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          JSONPath Assertion (Optional)
                        </label>
                        <input
                          type="text"
                          placeholder="$.status or data.healthy"
                          value={jsonPath}
                          onChange={(e) => setJsonPath(e.target.value)}
                          className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          Expected JSON Value (Optional)
                        </label>
                        <input
                          type="text"
                          placeholder="ok or true"
                          value={jsonExpectedValue}
                          onChange={(e) => setJsonExpectedValue(e.target.value)}
                          className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-400 mb-1">
                        Expected Response Headers (JSON)
                      </label>
                      <input
                        type="text"
                        placeholder='{"content-type": "application/json"}'
                        value={expectedHeadersJson}
                        onChange={(e) => setExpectedHeadersJson(e.target.value)}
                        className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                      />
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                      <label className="flex items-center justify-between p-2.5 bg-slate-800/40 border border-slate-800 rounded-lg cursor-pointer">
                        <span className="text-[11px] text-slate-300">Strict SSL Verify</span>
                        <input
                          type="checkbox"
                          checked={verifySsl}
                          onChange={(e) => setVerifySsl(e.target.checked)}
                          className="size-3.5 accent-emerald-400 rounded"
                        />
                      </label>

                      <div className="flex items-center justify-between gap-2 p-2 bg-slate-800/40 border border-slate-800 rounded-lg">
                        <span className="text-[11px] text-slate-300">SSL Alert (days)</span>
                        <input
                          type="number"
                          min={0}
                          max={90}
                          value={sslAlertDays}
                          onChange={(e) => setSslAlertDays(Number(e.target.value))}
                          className="w-14 px-2 py-1 bg-slate-900 border border-slate-700 rounded text-xs text-white text-center"
                        />
                      </div>
                    </div>
                  </>
                )}

                {monitorType === 'DNS' && (
                  <div>
                    <label className="block text-[11px] font-medium text-slate-400 mb-1">
                      Expected Resolved IP(s) (Optional)
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. 93.184.216.34"
                      value={keyword}
                      onChange={(e) => setKeyword(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                    />
                  </div>
                )}

                {monitorType === 'TCP' && (
                  <p className="text-[11px] text-slate-400">
                    TCP checks verify socket port reachability and measure handshake latency.
                  </p>
                )}

                {monitorType === 'PUSH' && (
                  <p className="text-[11px] text-slate-400">
                    Cron jobs or internal scripts ping your secret heartbeat URL on schedule; missed check-ins trigger alerts.
                  </p>
                )}

                {monitorType === 'WORKFLOW' && (
                  <p className="text-[11px] text-slate-400">
                    Workflow monitors run each step sequentially, extracting variables for downstream requests and recording per-step latency &amp; failure pinpoint logs.
                  </p>
                )}

                {monitorType !== 'PUSH' && (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2 p-2.5 bg-slate-800/40 border border-slate-800 rounded-lg">
                      <div>
                        <span className="text-[11px] text-slate-300 block">Latency SLA Budget (ms)</span>
                        <span className="text-[10px] text-slate-500">Fail check if response is slower than budget</span>
                      </div>
                      <input
                        type="number"
                        min={10}
                        max={60000}
                        placeholder="e.g. 500"
                        value={maxLatencyMs}
                        onChange={(e) => setMaxLatencyMs(e.target.value)}
                        className="w-24 px-2 py-1 bg-slate-900 border border-slate-700 rounded text-xs text-white text-center placeholder-slate-500"
                      />
                    </div>

                    <div className="flex items-center justify-between gap-2 p-2.5 bg-slate-800/40 border border-slate-800 rounded-lg">
                      <div>
                        <span className="text-[11px] text-slate-300 block">Multi-Region Consensus</span>
                        <span className="text-[10px] text-slate-500">Require N probe regions to agree DOWN before alerting</span>
                      </div>
                      <select
                        value={consensusRegions}
                        onChange={(e) => setConsensusRegions(Number(e.target.value))}
                        className="px-2.5 py-1 bg-slate-900 border border-slate-700 rounded text-xs text-white"
                      >
                        <option value={1}>1 region (Single Probe)</option>
                        <option value={2}>2 regions agree</option>
                        <option value={3}>3 regions agree</option>
                      </select>
                    </div>
                  </div>
                )}

                <div className="flex items-center justify-between gap-2 p-2.5 bg-slate-800/40 border border-slate-800 rounded-lg">
                  <div>
                    <span className="text-[11px] text-slate-300 block">Monthly SLA Target (%)</span>
                    <span className="text-[10px] text-slate-500">Compliance threshold for SLA reports (default 99.9%)</span>
                  </div>
                  <input
                    type="number"
                    step="0.01"
                    min={50}
                    max={100}
                    value={slaTargetPct}
                    onChange={(e) => setSlaTargetPct(Number(e.target.value))}
                    className="w-24 px-2 py-1 bg-slate-900 border border-slate-700 rounded text-xs text-white text-center"
                  />
                </div>

                <div className="pt-1 border-t border-slate-800/80">
                  <label className="block text-[11px] font-medium text-slate-400 mb-1.5">
                    Alert Routing Channels
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {ALL_CHANNELS.map((ch) => {
                      const active = alertChannels.includes(ch.id)
                      return (
                        <button
                          key={ch.id}
                          type="button"
                          onClick={() =>
                            setAlertChannels((prev) =>
                              prev.includes(ch.id)
                                ? prev.filter((item) => item !== ch.id)
                                : [...prev, ch.id]
                            )
                          }
                          className={`px-2.5 py-1 text-[11px] font-medium rounded-lg border transition ${
                            active
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                              : 'bg-slate-800/60 text-slate-400 border-slate-700/60 hover:text-white'
                          }`}
                        >
                          {ch.label}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>

          <div className="pt-2 flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-xs font-medium text-slate-400 hover:text-slate-200 bg-slate-800/40 hover:bg-slate-800 rounded-xl transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={loading}
              className="px-5 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl shadow-lg shadow-emerald-500/20 transition flex items-center gap-2"
            >
              {loading ? (isEditing ? 'Saving...' : 'Creating...') : (isEditing ? 'Save Changes' : 'Start Monitoring')}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
