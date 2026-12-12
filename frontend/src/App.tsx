import React, { useEffect, useState } from 'react'
import { Activity, Plus, Search, CheckCircle2, XCircle, Gauge, Globe2, Bell, Radio, Sparkles, Shield, Lock, Server, Palette, Layers, AlertOctagon, FileCode2, Smartphone } from 'lucide-react'
import { apiFetch, setAuthToken, setOnUnauthorized } from './api'

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}
import { IncidentGroup, Monitor, Summary } from './types'
import { MonitorCard } from './components/MonitorCard'
import { AddMonitorModal } from './components/AddMonitorModal'
import { AlertSettingsModal } from './components/AlertSettingsModal'
import { PublicStatusPage } from './components/PublicStatusPage'
import { AIAssistantModal } from './components/AIAssistantModal'
import { SecurityModal } from './components/SecurityModal'
import { ProbeAgentsModal } from './components/ProbeAgentsModal'
import { StatusSettingsModal } from './components/StatusSettingsModal'
import { YamlSlaModal } from './components/YamlSlaModal'

export default function App() {
  const [viewMode, setViewMode] = useState<'dashboard' | 'status'>(() =>
    window.location.pathname === '/status' ? 'status' : 'dashboard'
  )
  const [authChecked, setAuthChecked] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)
  const [authenticated, setAuthenticated] = useState(false)
  const [loginPassword, setLoginPassword] = useState('')
  const [loginError, setLoginError] = useState<string | null>(null)
  const [loggingIn, setLoggingIn] = useState(false)

  const [monitors, setMonitors] = useState<Monitor[]>([])
  const [summary, setSummary] = useState<Summary | null>(null)
  const [incidentGroups, setIncidentGroups] = useState<IncidentGroup[]>([])
  const [loading, setLoading] = useState(true)
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [editingMonitor, setEditingMonitor] = useState<Monitor | null>(null)
  const [isAlertsOpen, setIsAlertsOpen] = useState(false)
  const [isAIOpen, setIsAIOpen] = useState(false)
  const [isSecurityOpen, setIsSecurityOpen] = useState(false)
  const [isProbesOpen, setIsProbesOpen] = useState(false)
  const [isStatusSettingsOpen, setIsStatusSettingsOpen] = useState(false)
  const [isYamlSlaOpen, setIsYamlSlaOpen] = useState(false)
  const [installPrompt, setInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<'ALL' | 'UP' | 'DEGRADED' | 'MAINTENANCE' | 'DOWN'>('ALL')
  const [groupFilter, setGroupFilter] = useState<string>('ALL')
  const [groupView, setGroupView] = useState<boolean>(true)

  async function refreshAuthStatus() {
    try {
      const res = await apiFetch('/api/auth/status')
      if (res.ok) {
        const data = await res.json()
        setAuthRequired(Boolean(data.auth_required))
        setAuthenticated(Boolean(data.authenticated))
      }
    } catch {
      // keep state
    } finally {
      setAuthChecked(true)
    }
  }

  async function loadData() {
    try {
      const [sumRes, monRes, grpRes] = await Promise.all([
        apiFetch('/api/summary'),
        apiFetch('/api/monitors'),
        apiFetch('/api/incident-groups?limit=10'),
      ])

      if (sumRes.ok) setSummary(await sumRes.json())
      if (monRes.ok) setMonitors(await monRes.json())
      if (grpRes.ok) setIncidentGroups(await grpRes.json())
    } catch (err) {
      console.error('Failed to load monitors', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setOnUnauthorized(() => {
      setAuthRequired(true)
      setAuthenticated(false)
    })
    refreshAuthStatus()
    return () => setOnUnauthorized(null)
  }, [])

  useEffect(() => {
    const onPopState = () => {
      setViewMode(window.location.pathname === '/status' ? 'status' : 'dashboard')
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  useEffect(() => {
    const handleBeforeInstall = (e: Event) => {
      e.preventDefault()
      setInstallPrompt(e as BeforeInstallPromptEvent)
    }
    const handleInstalled = () => setInstallPrompt(null)
    window.addEventListener('beforeinstallprompt', handleBeforeInstall)
    window.addEventListener('appinstalled', handleInstalled)
    return () => {
      window.removeEventListener('beforeinstallprompt', handleBeforeInstall)
      window.removeEventListener('appinstalled', handleInstalled)
    }
  }, [])

  async function handleInstallApp() {
    if (!installPrompt) return
    await installPrompt.prompt()
    const choice = await installPrompt.userChoice
    if (choice.outcome === 'accepted') {
      setInstallPrompt(null)
    }
  }

  function navigateTo(mode: 'dashboard' | 'status') {
    const nextPath = mode === 'status' ? '/status' : '/'
    if (window.location.pathname !== nextPath) {
      window.history.pushState({}, '', nextPath)
    }
    setViewMode(mode)
  }

  useEffect(() => {
    if (viewMode !== 'dashboard' || !authChecked || (authRequired && !authenticated)) return
    loadData()
    // Live update every 4 seconds
    const interval = setInterval(loadData, 4000)
    return () => clearInterval(interval)
  }, [viewMode, authChecked, authRequired, authenticated])

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault()
    setLoggingIn(true)
    setLoginError(null)
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: 'admin', password: loginPassword }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Invalid password')
      if (data.token) setAuthToken(data.token)
      setLoginPassword('')
      setAuthenticated(true)
      setLoading(true)
    } catch (err: any) {
      setLoginError(err.message || 'Login failed')
    } finally {
      setLoggingIn(false)
    }
  }

  async function handleLogout() {
    await fetch('/api/auth/logout', { method: 'POST' })
    setAuthToken(null)
    setIsSecurityOpen(false)
    setAuthenticated(false)
  }

  async function handleDelete(id: number) {
    if (!confirm('Are you sure you want to delete this monitor?')) return
    try {
      await apiFetch(`/api/monitors/${id}`, { method: 'DELETE' })
      loadData()
    } catch (err) {
      console.error('Delete failed', err)
    }
  }

  const availableGroups = Array.from(
    new Set(monitors.map((m) => (m.group_name || '').trim()).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b))

  const filteredMonitors = monitors.filter((m) => {
    const q = search.toLowerCase()
    const matchesSearch =
      !q ||
      m.name.toLowerCase().includes(q) ||
      m.url.toLowerCase().includes(q) ||
      (m.group_name || '').toLowerCase().includes(q) ||
      (m.tags || []).some((t) => t.toLowerCase().includes(q))

    if (!matchesSearch) return false
    if (groupFilter !== 'ALL' && (m.group_name || '').trim() !== groupFilter) return false
    if (filter === 'UP') return m.status === 'UP'
    if (filter === 'DEGRADED') return m.status === 'DEGRADED'
    if (filter === 'MAINTENANCE') return m.status === 'MAINTENANCE'
    if (filter === 'DOWN') return m.status === 'DOWN'
    return true
  })

  const groupedFilteredMonitors = filteredMonitors.reduce<Record<string, Monitor[]>>((acc, m) => {
    const grp = (m.group_name || '').trim() || 'Ungrouped'
    if (!acc[grp]) acc[grp] = []
    acc[grp].push(m)
    return acc
  }, {})
  const groupedKeys = Object.keys(groupedFilteredMonitors).sort((a, b) => {
    if (a === 'Ungrouped') return 1
    if (b === 'Ungrouped') return -1
    return a.localeCompare(b)
  })
  const showGroupedSections = groupView && availableGroups.length > 0

  const degradedCount = monitors.filter((m) => m.status === 'DEGRADED').length
  const maintenanceCount = monitors.filter((m) => m.status === 'MAINTENANCE').length

  if (viewMode === 'status') {
    return <PublicStatusPage onBackToDashboard={() => navigateTo('dashboard')} />
  }

  if (authChecked && authRequired && !authenticated) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-4">
        <div className="w-full max-w-sm bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl space-y-5">
          <div className="flex items-center gap-3">
            <div className="size-10 rounded-xl bg-gradient-to-tr from-emerald-500 to-teal-400 flex items-center justify-center shadow-lg shadow-emerald-500/20">
              <Lock className="size-5 text-slate-950 stroke-[2.5]" />
            </div>
            <div>
              <h1 className="text-base font-bold text-white">UptimePulse Admin</h1>
              <p className="text-xs text-slate-400">Sign in to manage monitors & alerts</p>
            </div>
          </div>

          {loginError && (
            <div className="p-3 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/20 rounded-xl">
              {loginError}
            </div>
          )}

          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Admin Password</label>
              <input
                type="password"
                required
                autoFocus
                placeholder="Enter admin password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
              />
            </div>
            <button
              type="submit"
              disabled={loggingIn}
              className="w-full py-2.5 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl transition"
            >
              {loggingIn ? 'Signing in...' : 'Unlock Dashboard'}
            </button>
          </form>

          <button
            type="button"
            onClick={() => navigateTo('status')}
            className="w-full py-2 text-xs font-medium text-slate-400 hover:text-white border border-slate-800 hover:border-slate-700 rounded-xl transition flex items-center justify-center gap-1.5"
          >
            <Radio className="size-3.5 text-sky-400" />
            View Public Status Page
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-[100dvh] bg-slate-950 text-slate-100 flex flex-col pb-16 sm:pb-0">
      {/* Top Navigation Bar */}
      <header className="border-b border-slate-800/80 bg-slate-900/60 backdrop-blur-md sticky top-0 z-40">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-2">
          <div className="flex items-center gap-3">
            <div className="size-9 rounded-xl bg-gradient-to-tr from-emerald-500 to-teal-400 flex items-center justify-center shadow-lg shadow-emerald-500/20">
              <Activity className="size-5 text-slate-950 stroke-[2.5]" />
            </div>
            <div>
              <span className="text-base font-bold tracking-tight text-white flex items-center gap-1.5">
                UptimePulse
                <span className="text-[10px] uppercase font-bold tracking-wider px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                  Live
                </span>
              </span>
              <p className="text-[11px] text-slate-400 hidden sm:block">Automated Health, Latency & SSL Monitor</p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 overflow-x-auto">
            {installPrompt && (
              <button
                onClick={handleInstallApp}
                title="Install UptimePulse Mobile/Desktop App"
                className="px-3 py-2 text-xs sm:text-sm font-medium text-emerald-200 bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 rounded-xl transition flex items-center gap-1.5 shrink-0"
              >
                <Smartphone className="size-4 text-emerald-400" />
                <span>Install</span>
              </button>
            )}
            <button
              onClick={() => setIsAIOpen(true)}
              className="hidden sm:flex px-3.5 py-2 text-xs sm:text-sm font-medium text-violet-200 bg-violet-500/15 hover:bg-violet-500/25 border border-violet-500/30 rounded-xl transition items-center gap-2 shrink-0"
            >
              <Sparkles className="size-4 text-violet-400" />
              <span>AI Copilot</span>
            </button>
            <button
              onClick={() => navigateTo('status')}
              className="hidden sm:flex px-3.5 py-2 text-xs sm:text-sm font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition items-center gap-2 shrink-0"
            >
              <Radio className="size-4 text-sky-400" />
              <span>Status Page</span>
            </button>
            <button
              onClick={() => setIsStatusSettingsOpen(true)}
              title="Status page branding & subscribers"
              aria-label="Status page branding and subscribers"
              className="px-2.5 sm:px-3 py-2 text-xs sm:text-sm font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition flex items-center gap-1.5 shrink-0"
            >
              <Palette className="size-4 text-sky-400" />
            </button>
            <button
              onClick={() => setIsProbesOpen(true)}
              title="Remote Probe Agents"
              aria-label="Remote Probe Agents"
              className="px-2.5 sm:px-3.5 py-2 text-xs sm:text-sm font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition flex items-center gap-2 shrink-0"
            >
              <Server className="size-4 text-indigo-400" />
              <span className="hidden sm:inline">Probes</span>
            </button>
            <button
              onClick={() => setIsYamlSlaOpen(true)}
              title="YAML Monitoring-as-Code & Monthly SLA Reports"
              aria-label="YAML and SLA Reports"
              className="px-2.5 sm:px-3.5 py-2 text-xs sm:text-sm font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition flex items-center gap-2 shrink-0"
            >
              <FileCode2 className="size-4 text-teal-400" />
              <span className="hidden sm:inline">YAML &amp; SLA</span>
            </button>
            <button
              onClick={() => setIsAlertsOpen(true)}
              className="hidden sm:flex px-3.5 py-2 text-xs sm:text-sm font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition items-center gap-2 shrink-0"
            >
              <Bell className="size-4 text-emerald-400" />
              <span>Alerts</span>
            </button>
            <button
              onClick={() => setIsSecurityOpen(true)}
              title="Admin security settings"
              aria-label="Admin security settings"
              className={`px-2.5 sm:px-3 py-2 text-xs sm:text-sm font-medium rounded-xl border transition flex items-center gap-1.5 shrink-0 ${
                authRequired
                  ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/30 hover:bg-emerald-500/20'
                  : 'text-slate-300 bg-slate-800/80 border-slate-700/80 hover:bg-slate-800'
              }`}
            >
              <Shield className="size-4" />
            </button>
            <button
              onClick={() => {
                setEditingMonitor(null)
                setIsModalOpen(true)
              }}
              className="hidden sm:flex px-4 py-2 text-xs sm:text-sm font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 rounded-xl shadow-lg shadow-emerald-500/20 transition items-center gap-2 shrink-0"
            >
              <Plus className="size-4" />
              Add Website
            </button>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-8 flex-1 w-full space-y-6">
        {/* Metric Summary Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-slate-900/70 border border-slate-800 rounded-2xl p-4 shadow-sm">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>Operational (UP)</span>
              <CheckCircle2 className="size-4 text-emerald-400" />
            </div>
            <div className="text-2xl font-bold text-white mt-2">
              {summary ? summary.monitors_up : '—'}
            </div>
            <span className="text-[11px] text-emerald-400/80 mt-1 block">Healthy & responding</span>
          </div>

          <div className="bg-slate-900/70 border border-slate-800 rounded-2xl p-4 shadow-sm">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>Outages (DOWN)</span>
              <XCircle className="size-4 text-rose-400" />
            </div>
            <div className={`text-2xl font-bold mt-2 ${summary && summary.monitors_down > 0 ? 'text-rose-400' : 'text-white'}`}>
              {summary ? summary.monitors_down : '—'}
            </div>
            <span className="text-[11px] text-slate-400 mt-1 block">
              {summary && (summary.monitors_degraded || 0) > 0
                ? `${summary.monitors_degraded} degraded (retrying)`
                : 'Active incidents'}
            </span>
          </div>

          <div className="bg-slate-900/70 border border-slate-800 rounded-2xl p-4 shadow-sm">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>Average Latency</span>
              <Gauge className="size-4 text-teal-400" />
            </div>
            <div className="text-2xl font-bold text-teal-400 mt-2">
              {summary ? `${summary.avg_latency_ms} ms` : '—'}
            </div>
            <span className="text-[11px] text-slate-400 mt-1 block">Across all live servers</span>
          </div>

          <div className="bg-slate-900/70 border border-slate-800 rounded-2xl p-4 shadow-sm">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>Total Monitored</span>
              <Globe2 className="size-4 text-sky-400" />
            </div>
            <div className="text-2xl font-bold text-white mt-2">
              {summary ? summary.total_monitors : '—'}
            </div>
            <span className="text-[11px] text-slate-400 mt-1 block">Registered endpoints</span>
          </div>
        </div>

        {/* Active Correlated Outage Events */}
        {incidentGroups.filter((g) => !g.resolved_at).length > 0 && (
          <div className="space-y-2">
            {incidentGroups
              .filter((g) => !g.resolved_at)
              .map((g) => (
                <div
                  key={g.id}
                  className="p-4 rounded-2xl bg-rose-500/10 border border-rose-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                >
                  <div className="flex items-start gap-2.5">
                    <AlertOctagon className="size-4 text-rose-400 shrink-0 mt-0.5" />
                    <div>
                      <div className="text-xs font-bold text-rose-200">{g.title}</div>
                      <div className="text-[11px] text-rose-200/80 mt-0.5">{g.root_cause_summary}</div>
                    </div>
                  </div>
                  <span className="text-[10px] text-rose-300/80 shrink-0">
                    Started {new Date(g.started_at).toLocaleTimeString()}
                  </span>
                </div>
              ))}
          </div>
        )}

        {/* Filter & Search Bar */}
        <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-2">
          <div className="relative w-full sm:w-72">
            <Search className="size-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="Search monitors..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-4 py-2 bg-slate-900/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/40 transition"
            />
          </div>

          <div className="flex items-center gap-1.5 self-end sm:self-center p-1 bg-slate-900 border border-slate-800 rounded-xl text-xs">
            <button
              onClick={() => setFilter('ALL')}
              className={`px-3 py-1 rounded-lg font-medium transition ${
                filter === 'ALL' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              All ({monitors.length})
            </button>
            <button
              onClick={() => setFilter('UP')}
              className={`px-3 py-1 rounded-lg font-medium transition ${
                filter === 'UP' ? 'bg-emerald-500/20 text-emerald-400' : 'text-slate-400 hover:text-white'
              }`}
            >
              Operational ({monitors.filter((m) => m.status === 'UP').length})
            </button>
            {degradedCount > 0 && (
              <button
                onClick={() => setFilter('DEGRADED')}
                className={`px-3 py-1 rounded-lg font-medium transition ${
                  filter === 'DEGRADED' ? 'bg-amber-500/20 text-amber-400' : 'text-slate-400 hover:text-white'
                }`}
              >
                Degraded ({degradedCount})
              </button>
            )}
            {maintenanceCount > 0 && (
              <button
                onClick={() => setFilter('MAINTENANCE')}
                className={`px-3 py-1 rounded-lg font-medium transition ${
                  filter === 'MAINTENANCE' ? 'bg-indigo-500/20 text-indigo-300' : 'text-slate-400 hover:text-white'
                }`}
              >
                Maintenance ({maintenanceCount})
              </button>
            )}
            <button
              onClick={() => setFilter('DOWN')}
              className={`px-3 py-1 rounded-lg font-medium transition ${
                filter === 'DOWN' ? 'bg-rose-500/20 text-rose-400' : 'text-slate-400 hover:text-white'
              }`}
            >
              Down ({monitors.filter((m) => m.status === 'DOWN').length})
            </button>
          </div>
        </div>

        {/* Group Filter Bar */}
        {availableGroups.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-slate-500 mr-1">Groups:</span>
              <button
                onClick={() => setGroupFilter('ALL')}
                className={`px-2.5 py-1 rounded-lg border transition ${
                  groupFilter === 'ALL'
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-white'
                }`}
              >
                All Groups
              </button>
              {availableGroups.map((grp) => (
                <button
                  key={grp}
                  onClick={() => setGroupFilter(grp)}
                  className={`px-2.5 py-1 rounded-lg border transition ${
                    groupFilter === grp
                      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                      : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-white'
                  }`}
                >
                  {grp}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setGroupView((v) => !v)}
              className={`px-2.5 py-1 rounded-lg border inline-flex items-center gap-1.5 transition ${
                groupView
                  ? 'bg-slate-800 text-white border-slate-700'
                  : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-white'
              }`}
            >
              <Layers className="size-3.5 text-emerald-400" />
              {groupView ? 'Grouped View' : 'Flat View'}
            </button>
          </div>
        )}

        {/* Monitors Grid / List */}
        {loading ? (
          <div className="py-20 text-center text-slate-500 text-sm">Loading monitors...</div>
        ) : filteredMonitors.length === 0 ? (
          <div className="py-16 text-center border border-dashed border-slate-800 rounded-2xl p-8">
            <Globe2 className="size-10 text-slate-600 mx-auto mb-3" />
            <h3 className="text-base font-semibold text-white">No websites monitored yet</h3>
            <p className="text-xs text-slate-400 mt-1 max-w-sm mx-auto">
              Add your first website, web application, or API URL to begin 24/7 uptime and SSL tracking.
            </p>
            <button
              onClick={() => {
                setEditingMonitor(null)
                setIsModalOpen(true)
              }}
              className="mt-4 px-4 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 rounded-xl transition inline-flex items-center gap-2"
            >
              <Plus className="size-3.5" />
              Add Website
            </button>
          </div>
        ) : showGroupedSections ? (
          <div className="space-y-6">
            {groupedKeys.map((grpKey) => (
              <div key={grpKey} className="space-y-3">
                <div className="flex items-center justify-between px-1">
                  <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                    {grpKey} ({groupedFilteredMonitors[grpKey].length})
                  </h2>
                </div>
                <div className="grid grid-cols-1 gap-4">
                  {groupedFilteredMonitors[grpKey].map((m) => (
                    <MonitorCard
                      key={m.id}
                      monitor={m}
                      onDelete={handleDelete}
                      onEdit={(monitor) => {
                        setEditingMonitor(monitor)
                        setIsModalOpen(true)
                      }}
                      onRefresh={loadData}
                    />
                  ))}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4">
            {filteredMonitors.map((m) => (
              <MonitorCard
                key={m.id}
                monitor={m}
                onDelete={handleDelete}
                onEdit={(monitor) => {
                  setEditingMonitor(monitor)
                  setIsModalOpen(true)
                }}
                onRefresh={loadData}
              />
            ))}
          </div>
        )}
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-800/80 py-6 text-center text-xs text-slate-500 mt-auto">
        UptimePulse &bull; Open-Source Distributed Health & SSL Monitor &bull; Built with FastAPI & React
      </footer>

      {/* Mobile Bottom Quick-Action Bar */}
      <nav
        aria-label="Mobile quick navigation"
        className="sm:hidden fixed bottom-0 inset-x-0 z-40 bg-slate-900/95 backdrop-blur-md border-t border-slate-800 px-2 pt-1.5 pb-safe grid grid-cols-4 gap-1 text-[11px]"
      >
        <button
          type="button"
          onClick={() => setIsAIOpen(true)}
          className="flex flex-col items-center justify-center py-1 rounded-lg text-violet-300 hover:bg-slate-800/60"
        >
          <Sparkles className="size-4 mb-0.5" />
          <span>AI</span>
        </button>
        <button
          type="button"
          onClick={() => navigateTo('status')}
          className="flex flex-col items-center justify-center py-1 rounded-lg text-sky-300 hover:bg-slate-800/60"
        >
          <Radio className="size-4 mb-0.5" />
          <span>Status</span>
        </button>
        <button
          type="button"
          onClick={() => setIsAlertsOpen(true)}
          className="flex flex-col items-center justify-center py-1 rounded-lg text-slate-200 hover:bg-slate-800/60"
        >
          <Bell className="size-4 mb-0.5 text-emerald-400" />
          <span>Alerts</span>
        </button>
        <button
          type="button"
          onClick={() => {
            setEditingMonitor(null)
            setIsModalOpen(true)
          }}
          className="flex flex-col items-center justify-center py-1 rounded-lg text-emerald-300 font-semibold hover:bg-slate-800/60"
        >
          <Plus className="size-4 mb-0.5" />
          <span>Add</span>
        </button>
      </nav>

      {/* Add / Edit Modal */}
      <AddMonitorModal
        isOpen={isModalOpen}
        onClose={() => {
          setIsModalOpen(false)
          setEditingMonitor(null)
        }}
        onSaved={loadData}
        editingMonitor={editingMonitor}
      />

      {/* Alert Settings Modal */}
      <AlertSettingsModal
        isOpen={isAlertsOpen}
        onClose={() => setIsAlertsOpen(false)}
      />

      {/* AI Copilot Modal */}
      <AIAssistantModal
        isOpen={isAIOpen}
        onClose={() => setIsAIOpen(false)}
        onMonitorCreated={loadData}
      />

      {/* Admin Security Modal */}
      <SecurityModal
        isOpen={isSecurityOpen}
        onClose={() => setIsSecurityOpen(false)}
        authRequired={authRequired}
        onAuthChanged={refreshAuthStatus}
        onLogout={handleLogout}
      />

      {/* Multi-Region Probe Agents Modal */}
      <ProbeAgentsModal
        isOpen={isProbesOpen}
        onClose={() => setIsProbesOpen(false)}
      />

      {/* Status Page Branding & Subscribers Modal */}
      <StatusSettingsModal
        isOpen={isStatusSettingsOpen}
        onClose={() => setIsStatusSettingsOpen(false)}
      />

      {/* YAML Monitoring-as-Code & SLA Report Modal */}
      <YamlSlaModal
        isOpen={isYamlSlaOpen}
        onClose={() => setIsYamlSlaOpen(false)}
        onApplied={loadData}
      />
    </div>
  )
}
