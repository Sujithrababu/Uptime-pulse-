import React, { useEffect, useState } from 'react'
import { FileCode2, FileSpreadsheet, X, Download, Upload, Copy, Check, Printer, CheckCircle2, AlertTriangle, RefreshCw } from 'lucide-react'
import { apiFetch, downloadWithAuth } from '../api'
import { SLAReportResponse } from '../types'

interface YamlSlaModalProps {
  isOpen: boolean
  onClose: () => void
  onApplied: () => void
}

export function YamlSlaModal({ isOpen, onClose, onApplied }: YamlSlaModalProps) {
  const [tab, setTab] = useState<'yaml' | 'sla'>('yaml')

  // YAML state
  const [yamlContent, setYamlContent] = useState('')
  const [syncMode, setSyncMode] = useState<'upsert' | 'sync'>('upsert')
  const [loadingYaml, setLoadingYaml] = useState(false)
  const [importingYaml, setImportingYaml] = useState(false)
  const [copiedYaml, setCopiedYaml] = useState(false)
  const [yamlFeedback, setYamlFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  // SLA state
  const [slaDays, setSlaDays] = useState(30)
  const [targetOverride, setTargetOverride] = useState('')
  const [slaReport, setSlaReport] = useState<SLAReportResponse | null>(null)
  const [loadingSla, setLoadingSla] = useState(false)
  const [slaError, setSlaError] = useState<string | null>(null)

  async function loadYaml() {
    setLoadingYaml(true)
    setYamlFeedback(null)
    try {
      const res = await apiFetch('/api/monitors/export/yaml')
      if (res.ok) {
        setYamlContent(await res.text())
      }
    } catch (err: any) {
      setYamlFeedback({ type: 'error', text: err.message || 'Failed to export YAML' })
    } finally {
      setLoadingYaml(false)
    }
  }

  async function loadSlaReport(daysVal = slaDays, overrideVal = targetOverride) {
    setLoadingSla(true)
    setSlaError(null)
    try {
      const params = new URLSearchParams({ days: String(daysVal), format: 'json' })
      if (overrideVal.trim()) {
        params.set('target_pct', overrideVal.trim())
      }
      const res = await apiFetch(`/api/reports/sla?${params.toString()}`)
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to load SLA report')
      setSlaReport(data)
    } catch (err: any) {
      setSlaError(err.message || 'Failed to generate SLA report')
    } finally {
      setLoadingSla(false)
    }
  }

  useEffect(() => {
    if (!isOpen) return
    loadYaml()
    loadSlaReport(slaDays, targetOverride)
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, onClose])

  if (!isOpen) return null

  async function handleImportYaml(e: React.FormEvent) {
    e.preventDefault()
    if (!yamlContent.trim()) return
    setImportingYaml(true)
    setYamlFeedback(null)
    try {
      const res = await apiFetch('/api/monitors/import/yaml', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ yaml_content: yamlContent, mode: syncMode }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'YAML import failed')
      setYamlFeedback({
        type: 'success',
        text: `Applied YAML (${data.mode}): ${data.created} created, ${data.updated} updated, ${data.deleted} deleted.`,
      })
      onApplied()
    } catch (err: any) {
      setYamlFeedback({ type: 'error', text: err.message || 'YAML import failed' })
    } finally {
      setImportingYaml(false)
    }
  }

  function handleFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setYamlContent(reader.result)
        setYamlFeedback({ type: 'success', text: `Loaded ${file.name}. Click "Apply YAML" to sync monitors.` })
      }
    }
    reader.readAsText(file)
    e.target.value = ''
  }

  function formatDuration(sec: number) {
    if (sec < 60) return `${sec}s`
    if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s`
    return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="yaml-sla-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-4xl max-h-[90vh] flex flex-col shadow-2xl overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 px-6 py-4 border-b border-slate-800/80">
          <h2 id="yaml-sla-title" className="text-base font-semibold text-white flex items-center gap-2">
            {tab === 'yaml' ? (
              <FileCode2 className="size-4 text-emerald-400" />
            ) : (
              <FileSpreadsheet className="size-4 text-sky-400" />
            )}
            Monitoring-as-Code &amp; SLA Reports
          </h2>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setTab('yaml')}
              className={`px-3 py-1.5 text-xs font-medium rounded-lg border inline-flex items-center gap-1.5 transition ${
                tab === 'yaml'
                  ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                  : 'bg-slate-800/70 text-slate-300 border-slate-700/70 hover:text-white'
              }`}
            >
              <FileCode2 className="size-3.5" />
              monitors.yaml
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('sla')
                loadSlaReport(slaDays, targetOverride)
              }}
              className={`px-3 py-1.5 text-xs font-medium rounded-lg border inline-flex items-center gap-1.5 transition ${
                tab === 'sla'
                  ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
                  : 'bg-slate-800/70 text-slate-300 border-slate-700/70 hover:text-white'
              }`}
            >
              <FileSpreadsheet className="size-3.5" />
              SLA Report
            </button>
            <button
              onClick={onClose}
              aria-label="Close modal"
              className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800 transition"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>

        {tab === 'yaml' ? (
          <form onSubmit={handleImportYaml} className="p-6 space-y-4 overflow-y-auto flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-slate-400">
                Version-control your monitors in Git via declarative <code className="text-emerald-300">monitors.yaml</code>.
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={loadYaml}
                  disabled={loadingYaml}
                  className="px-2.5 py-1.5 text-[11px] font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg inline-flex items-center gap-1 transition"
                >
                  <RefreshCw className={`size-3 ${loadingYaml ? 'animate-spin' : ''}`} />
                  Refresh
                </button>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(yamlContent)
                    setCopiedYaml(true)
                    setTimeout(() => setCopiedYaml(false), 1800)
                  }}
                  className="px-2.5 py-1.5 text-[11px] font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg inline-flex items-center gap-1 transition"
                >
                  {copiedYaml ? <Check className="size-3 text-emerald-400" /> : <Copy className="size-3" />}
                  {copiedYaml ? 'Copied' : 'Copy'}
                </button>
                <button
                  type="button"
                  onClick={() => downloadWithAuth('/api/monitors/export/yaml?download=true', 'monitors.yaml')}
                  className="px-2.5 py-1.5 text-[11px] font-medium bg-slate-800 hover:bg-slate-700 text-emerald-300 rounded-lg inline-flex items-center gap-1 transition"
                >
                  <Download className="size-3" />
                  Download YAML
                </button>
                <label className="px-2.5 py-1.5 text-[11px] font-medium bg-slate-800 hover:bg-slate-700 text-sky-300 rounded-lg inline-flex items-center gap-1 cursor-pointer transition">
                  <Upload className="size-3" />
                  Upload File
                  <input type="file" accept=".yaml,.yml" onChange={handleFileUpload} className="hidden" />
                </label>
              </div>
            </div>

            {yamlFeedback && (
              <div
                className={`p-3 text-xs rounded-xl border flex items-center gap-2 ${
                  yamlFeedback.type === 'success'
                    ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                    : 'text-rose-300 bg-rose-500/10 border-rose-500/20'
                }`}
              >
                {yamlFeedback.type === 'success' ? (
                  <CheckCircle2 className="size-4 shrink-0" />
                ) : (
                  <AlertTriangle className="size-4 shrink-0" />
                )}
                <span>{yamlFeedback.text}</span>
              </div>
            )}

            <textarea
              rows={14}
              value={yamlContent}
              onChange={(e) => setYamlContent(e.target.value)}
              spellCheck={false}
              placeholder="version: 1&#10;monitors:&#10;  - name: API&#10;    url: https://api.example.com"
              className="w-full p-3.5 bg-slate-950/90 border border-slate-800 rounded-xl text-xs font-mono text-emerald-100 placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-emerald-500/40"
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs">
                <span className="text-slate-400">Import Mode:</span>
                <select
                  value={syncMode}
                  onChange={(e) => setSyncMode(e.target.value as 'upsert' | 'sync')}
                  className="px-3 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-xs text-white"
                >
                  <option value="upsert">Upsert (Add &amp; update matching names)</option>
                  <option value="sync">Full Sync (Also delete monitors omitted from YAML)</option>
                </select>
              </div>
              <button
                type="submit"
                disabled={importingYaml || !yamlContent.trim()}
                className="px-5 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl transition"
              >
                {importingYaml ? 'Applying YAML...' : 'Apply YAML'}
              </button>
            </div>
          </form>
        ) : (
          <div className="p-6 space-y-4 overflow-y-auto flex-1">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  value={slaDays}
                  onChange={(e) => {
                    const next = Number(e.target.value)
                    setSlaDays(next)
                    loadSlaReport(next, targetOverride)
                  }}
                  className="px-3 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-xs text-white"
                >
                  <option value={7}>Last 7 Days</option>
                  <option value={30}>Monthly (30 Days)</option>
                  <option value={90}>Quarterly (90 Days)</option>
                </select>
                <input
                  type="number"
                  step="0.01"
                  min={50}
                  max={100}
                  placeholder="Override target % (e.g. 99.9)"
                  value={targetOverride}
                  onChange={(e) => setTargetOverride(e.target.value)}
                  className="w-48 px-3 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-xs text-white placeholder-slate-500"
                />
                <button
                  type="button"
                  onClick={() => loadSlaReport(slaDays, targetOverride)}
                  disabled={loadingSla}
                  className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-xs transition"
                >
                  Recalculate
                </button>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const params = new URLSearchParams({ days: String(slaDays), format: 'csv' })
                    if (targetOverride.trim()) params.set('target_pct', targetOverride.trim())
                    downloadWithAuth(`/api/reports/sla?${params.toString()}`, `uptimepulse-sla-report-${slaDays}d.csv`)
                  }}
                  className="px-3 py-1.5 text-xs font-medium bg-slate-800 hover:bg-slate-700 text-emerald-300 rounded-lg inline-flex items-center gap-1.5 transition"
                >
                  <Download className="size-3.5" />
                  Export CSV
                </button>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="px-3 py-1.5 text-xs font-medium bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30 rounded-lg inline-flex items-center gap-1.5 transition"
                >
                  <Printer className="size-3.5" />
                  Print
                </button>
              </div>
            </div>

            {slaError && (
              <div className="p-3 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/20 rounded-xl">
                {slaError}
              </div>
            )}

            {loadingSla ? (
              <div className="py-12 text-center text-xs text-slate-400">Calculating SLA compliance report...</div>
            ) : slaReport ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">Fleet Uptime ({slaReport.window_days}d)</span>
                    <strong className="text-lg text-emerald-400">{slaReport.summary.fleet_uptime_pct}%</strong>
                  </div>
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">SLA Compliant</span>
                    <strong className="text-lg text-white">
                      {slaReport.summary.compliant_services} / {slaReport.summary.total_services}
                    </strong>
                  </div>
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">Total Incidents</span>
                    <strong className="text-lg text-rose-400">{slaReport.summary.total_incidents}</strong>
                  </div>
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">Fleet MTTR</span>
                    <strong className="text-lg text-sky-400">{formatDuration(slaReport.summary.fleet_mttr_seconds)}</strong>
                  </div>
                </div>

                <div className="overflow-x-auto border border-slate-800 rounded-xl">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-800/70 text-[11px] text-slate-300">
                      <tr>
                        <th className="px-3 py-2.5">Service</th>
                        <th className="px-3 py-2.5">Target SLA</th>
                        <th className="px-3 py-2.5">Actual Uptime</th>
                        <th className="px-3 py-2.5">Compliance</th>
                        <th className="px-3 py-2.5">Incidents</th>
                        <th className="px-3 py-2.5">Downtime</th>
                        <th className="px-3 py-2.5">MTTR</th>
                        <th className="px-3 py-2.5">P95</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/80">
                      {slaReport.services.length === 0 ? (
                        <tr>
                          <td colSpan={8} className="px-3 py-6 text-center text-slate-500">
                            No monitors available for SLA reporting.
                          </td>
                        </tr>
                      ) : (
                        slaReport.services.map((svc) => (
                          <tr key={svc.monitor_id} className="hover:bg-slate-800/30">
                            <td className="px-3 py-2.5">
                              <div className="font-medium text-white">{svc.name}</div>
                              {svc.group_name && (
                                <span className="text-[10px] text-slate-400">{svc.group_name}</span>
                              )}
                            </td>
                            <td className="px-3 py-2.5 text-slate-300">{svc.target_sla_pct}%</td>
                            <td className="px-3 py-2.5 font-semibold text-white">{svc.actual_uptime_pct}%</td>
                            <td className="px-3 py-2.5">
                              <span
                                className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                                  svc.sla_met
                                    ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                                    : 'bg-rose-500/10 text-rose-300 border-rose-500/30'
                                }`}
                              >
                                {svc.sla_met ? 'SLA MET' : `BREACHED (${svc.sla_delta_pct}%)`}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-slate-300">{svc.incident_count}</td>
                            <td className="px-3 py-2.5 text-slate-300">{formatDuration(svc.total_downtime_seconds)}</td>
                            <td className="px-3 py-2.5 text-sky-300">{formatDuration(svc.mttr_seconds)}</td>
                            <td className="px-3 py-2.5 text-teal-300">{svc.p95_latency_ms} ms</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}
