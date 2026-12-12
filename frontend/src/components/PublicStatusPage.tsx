import React, { useEffect, useState } from 'react'
import { Activity, ArrowLeft, CheckCircle2, AlertTriangle, XCircle, Wrench, Clock, BellPlus, CheckCheck, Tag } from 'lucide-react'
import { PublicStatusResponse, PublicStatusService } from '../types'

interface PublicStatusPageProps {
  onBackToDashboard: () => void
}

export function PublicStatusPage({ onBackToDashboard }: PublicStatusPageProps) {
  const [data, setData] = useState<PublicStatusResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [subChannel, setSubChannel] = useState<'email' | 'webhook'>('email')
  const [subTarget, setSubTarget] = useState('')
  const [submittingSub, setSubmittingSub] = useState(false)
  const [subFeedback, setSubFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  async function loadStatus() {
    try {
      const res = await fetch('/api/status?days=90')
      if (res.ok) {
        setData(await res.json())
      }
    } catch (err) {
      console.error('Failed to load public status', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadStatus()
    const timer = setInterval(loadStatus, 15000)
    return () => clearInterval(timer)
  }, [])

  async function handleSubscribe(e: React.FormEvent) {
    e.preventDefault()
    if (!subTarget.trim()) return
    setSubmittingSub(true)
    setSubFeedback(null)
    try {
      const res = await fetch('/api/status/subscribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ channel: subChannel, target: subTarget.trim() }),
      })
      const body = await res.json()
      if (!res.ok) throw new Error(body.detail || 'Subscription failed')
      setSubTarget('')
      setSubFeedback({
        type: 'success',
        text: `${body.message} (Unsubscribe token: ${body.unsubscribe_token})`,
      })
    } catch (err: any) {
      setSubFeedback({ type: 'error', text: err.message || 'Subscription failed' })
    } finally {
      setSubmittingSub(false)
    }
  }

  const branding = data?.branding
  const accentColor = branding?.accent_color || '#10b981'
  const groupedServices = (data?.services || []).reduce<Record<string, PublicStatusService[]>>((acc, svc) => {
    const grp = (svc.group_name || '').trim() || 'Services'
    if (!acc[grp]) acc[grp] = []
    acc[grp].push(svc)
    return acc
  }, {})
  const groupNames = Object.keys(groupedServices)
  const showGroupHeaders = groupNames.length > 1 || (groupNames.length === 1 && groupNames[0] !== 'Services')

  const overall = data?.overall_status || 'OPERATIONAL'

  const bannerConfig = {
    OPERATIONAL: {
      bg: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300',
      icon: <CheckCircle2 className="size-6 text-emerald-400 shrink-0" />,
      title: 'All Systems Operational',
      subtitle: 'All monitored services are responding normally.',
    },
    DEGRADED: {
      bg: 'bg-amber-500/10 border-amber-500/30 text-amber-300',
      icon: <AlertTriangle className="size-6 text-amber-400 shrink-0" />,
      title: 'Degraded System Performance',
      subtitle: 'One or more services are experiencing intermittent errors or retries.',
    },
    PARTIAL_OUTAGE: {
      bg: 'bg-rose-500/10 border-rose-500/30 text-rose-300',
      icon: <XCircle className="size-6 text-rose-400 shrink-0" />,
      title: 'Partial System Outage',
      subtitle: 'Active outage detected on one or more monitored services.',
    },
    MAINTENANCE: {
      bg: 'bg-indigo-500/10 border-indigo-500/30 text-indigo-300',
      icon: <Wrench className="size-6 text-indigo-400 shrink-0" />,
      title: 'Scheduled Maintenance',
      subtitle: 'Services are currently undergoing planned maintenance.',
    },
  }[overall]

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800/80 bg-slate-900/60 backdrop-blur-md sticky top-0 z-30">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            {branding?.logo_url ? (
              <img
                src={branding.logo_url}
                alt={branding.title || 'Status Logo'}
                className="size-9 rounded-xl object-cover border border-slate-700 bg-slate-800"
              />
            ) : (
              <div
                className="size-9 rounded-xl flex items-center justify-center shadow-lg"
                style={{ backgroundColor: accentColor }}
              >
                <Activity className="size-5 text-slate-950 stroke-[2.5]" />
              </div>
            )}
            <div>
              <span className="text-base font-bold tracking-tight text-white">
                {branding?.title || 'UptimePulse Status'}
              </span>
              <p className="text-[11px] text-slate-400">
                {branding?.description || 'Real-Time Public Service Health'}
              </p>
            </div>
          </div>

          <button
            onClick={onBackToDashboard}
            className="px-3.5 py-2 text-xs font-medium text-slate-200 bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition flex items-center gap-1.5"
          >
            <ArrowLeft className="size-3.5" />
            Admin Dashboard
          </button>
        </div>
      </header>

      <main className="max-w-4xl mx-auto px-4 sm:px-6 py-8 flex-1 w-full space-y-6">
        {/* Overall Banner */}
        <div className={`border rounded-2xl p-5 flex items-center justify-between gap-4 ${bannerConfig.bg}`}>
          <div className="flex items-center gap-3.5">
            {bannerConfig.icon}
            <div>
              <h1 className="text-base sm:text-lg font-bold text-white">{bannerConfig.title}</h1>
              <p className="text-xs opacity-90 mt-0.5">{bannerConfig.subtitle}</p>
            </div>
          </div>
          {data?.generated_at && (
            <div className="text-[11px] text-slate-400 hidden sm:flex items-center gap-1 shrink-0">
              <Clock className="size-3" />
              Updated {new Date(data.generated_at).toLocaleTimeString()}
            </div>
          )}
        </div>

        {/* Services with 90-day uptime bars */}
        {loading ? (
          <div className="py-16 text-center text-sm text-slate-500">Loading public service status...</div>
        ) : !data || data.services.length === 0 ? (
          <div className="py-12 text-center border border-dashed border-slate-800 rounded-2xl text-xs text-slate-400">
            No services registered yet.
          </div>
        ) : (
          <div className="space-y-6">
            {groupNames.map((grpName) => (
              <div key={grpName} className="space-y-3">
                {showGroupHeaders && (
                  <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400 px-1">
                    {grpName}
                  </h2>
                )}
                {groupedServices[grpName].map((svc) => {
                  const statusColor =
                    svc.status === 'UP'
                      ? 'text-emerald-400'
                      : svc.status === 'DEGRADED'
                      ? 'text-amber-400'
                      : svc.status === 'MAINTENANCE'
                      ? 'text-indigo-300'
                      : svc.status === 'DOWN'
                      ? 'text-rose-400'
                      : 'text-slate-400'

                  return (
                    <div
                      key={svc.id}
                      className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-white text-sm sm:text-base">{svc.name}</span>
                          <span className="text-[10px] uppercase font-bold px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                            {svc.monitor_type}
                          </span>
                          {(svc.tags || []).map((tag) => (
                            <span
                              key={tag}
                              className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800/70 text-slate-300 border border-slate-700/70 inline-flex items-center gap-0.5"
                            >
                              <Tag className="size-2.5 text-slate-400" />
                              {tag}
                            </span>
                          ))}
                        </div>
                        <div className="flex items-center gap-4 text-xs">
                          <span className="text-slate-400 hidden sm:inline">
                            30d Uptime: <strong className="text-slate-200">{svc.uptime_30d}%</strong>
                          </span>
                          <span className="text-slate-400 hidden sm:inline">
                            P95: <strong className="text-teal-400">{svc.p95_latency_ms} ms</strong>
                          </span>
                          <span className={`font-semibold ${statusColor}`}>
                            {svc.status === 'UP'
                              ? 'Operational'
                              : svc.status === 'DEGRADED'
                              ? 'Degraded'
                              : svc.status === 'MAINTENANCE'
                              ? 'Maintenance'
                              : svc.status === 'DOWN'
                              ? 'Outage'
                              : 'Pending'}
                          </span>
                        </div>
                      </div>

                      {/* 90-day uptime bars */}
                      <div>
                        <div className="flex items-center gap-[2px] h-7">
                          {svc.daily_bars.map((bar) => {
                            const barBg =
                              bar.state === 'UP'
                                ? 'bg-emerald-500/90 hover:bg-emerald-400'
                                : bar.state === 'DEGRADED'
                                ? 'bg-amber-400/90 hover:bg-amber-300'
                                : bar.state === 'DOWN'
                                ? 'bg-rose-500/90 hover:bg-rose-400'
                                : 'bg-slate-800 hover:bg-slate-700'
                            const tip =
                              bar.total_pings > 0
                                ? `${bar.day}: ${bar.uptime_pct}% uptime (${bar.total_pings} checks, ${bar.avg_latency_ms}ms avg)`
                                : `${bar.day}: No data`
                            return (
                              <div
                                key={bar.day}
                                title={tip}
                                className={`flex-1 h-full rounded-[2px] transition ${barBg}`}
                              />
                            )
                          })}
                        </div>
                        <div className="flex items-center justify-between text-[10px] text-slate-500 mt-1.5">
                          <span>90 days ago</span>
                          <span>24h Uptime: {svc.uptime_24h}%</span>
                          <span>Today</span>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            ))}
          </div>
        )}

        {/* Subscribe to Status Updates */}
        <section className="bg-slate-900/60 border border-slate-800 rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-1.5">
                <BellPlus className="size-4 text-sky-400" />
                Subscribe to Incident Updates
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                Receive real-time outage, incident timeline, and recovery alerts via email or webhook.
              </p>
            </div>
          </div>

          <form onSubmit={handleSubscribe} className="flex flex-col sm:flex-row gap-2">
            <select
              value={subChannel}
              onChange={(e) => setSubChannel(e.target.value as 'email' | 'webhook')}
              className="px-3 py-2 bg-slate-800/70 border border-slate-700 rounded-xl text-xs text-white"
            >
              <option value="email">Email</option>
              <option value="webhook">Webhook URL</option>
            </select>
            <input
              type={subChannel === 'email' ? 'email' : 'url'}
              required
              placeholder={subChannel === 'email' ? 'you@company.com' : 'https://hooks.example.com/status'}
              value={subTarget}
              onChange={(e) => setSubTarget(e.target.value)}
              className="flex-1 px-3 py-2 bg-slate-800/70 border border-slate-700 rounded-xl text-xs text-white placeholder-slate-500"
            />
            <button
              type="submit"
              disabled={submittingSub}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-950 transition disabled:opacity-50"
              style={{ backgroundColor: accentColor }}
            >
              {submittingSub ? 'Subscribing...' : 'Subscribe'}
            </button>
          </form>

          {subFeedback && (
            <div
              className={`p-2.5 text-xs rounded-xl border ${
                subFeedback.type === 'success'
                  ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                  : 'text-rose-300 bg-rose-500/10 border-rose-500/20'
              }`}
            >
              {subFeedback.text}
            </div>
          )}
        </section>

        {/* Recent Incidents */}
        <section className="bg-slate-900/60 border border-slate-800 rounded-2xl p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white">Recent Incidents</h2>
          {!data || data.recent_incidents.length === 0 ? (
            <p className="text-xs text-slate-500">No incidents recorded across monitored services.</p>
          ) : (
            <div className="space-y-2.5">
              {data.recent_incidents.map((inc) => (
                <div
                  key={inc.id}
                  className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl space-y-2 text-xs"
                >
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div>
                      <span className="font-semibold text-white">{inc.monitor_name}</span>
                      <span className="text-rose-400 ml-2">{inc.cause || 'Service Disruption'}</span>
                      {inc.acked_at && (
                        <span className="ml-2 px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 text-[10px] inline-flex items-center gap-1">
                          <CheckCheck className="size-2.5" />
                          Acknowledged
                        </span>
                      )}
                      <div className="text-[11px] text-slate-400 mt-0.5">
                        Started: {new Date(inc.started_at).toLocaleString()}
                      </div>
                    </div>
                    <div>
                      {inc.resolved_at ? (
                        <span className="text-emerald-400 font-medium">
                          Resolved in {inc.duration_seconds}s
                        </span>
                      ) : (
                        <span className="text-rose-400 font-bold animate-pulse">Ongoing Outage</span>
                      )}
                    </div>
                  </div>
                  {inc.updates && inc.updates.length > 0 && (
                    <div className="pl-3 border-l-2 border-slate-700 space-y-1">
                      {inc.updates.map((upd) => (
                        <div key={upd.id} className="text-[11px] text-slate-300">
                          <span className="font-semibold text-sky-300 mr-1.5">[{upd.status}]</span>
                          <span>{upd.message}</span>
                          <span className="text-[10px] text-slate-500 ml-1.5">
                            ({new Date(upd.created_at).toLocaleTimeString()})
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  )
}
