import { useEffect, useState } from 'react'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts'
import { apiFetch } from '../api'
import { PingLog } from '../types'

interface LatencyChartProps {
  monitorId: number
  onLogsLoaded?: (logs: PingLog[]) => void
}

export function LatencyChart({ monitorId, onLogsLoaded }: LatencyChartProps) {
  const [logs, setLogs] = useState<PingLog[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let mounted = true
    async function fetchLogs() {
      try {
        const res = await apiFetch(`/api/monitors/${monitorId}/logs?limit=30`)
        if (res.ok) {
          const data = await res.json()
          if (mounted) {
            setLogs(data)
            onLogsLoaded?.(data)
          }
        }
      } catch (err) {
        console.error('Failed to fetch logs', err)
      } finally {
        if (mounted) setLoading(false)
      }
    }

    fetchLogs()
    const timer = setInterval(fetchLogs, 5000)
    return () => {
      mounted = false
      clearInterval(timer)
    }
  }, [monitorId])

  if (loading) {
    return <div className="h-32 flex items-center justify-center text-xs text-slate-500">Loading latency history...</div>
  }

  if (logs.length === 0) {
    return <div className="h-32 flex items-center justify-center text-xs text-slate-500">No ping data recorded yet.</div>
  }

  const chartData = logs.map((log) => {
    const time = new Date(log.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
    return {
      time,
      latency: log.is_up ? log.latency_ms : 0,
      isUp: log.is_up,
      status: log.status_code,
    }
  })

  return (
    <div className="w-full pt-3">
      <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
        <span className="font-medium">Response Latency (last 30 pings)</span>
        <span className="text-[11px] text-slate-500">Updated live</span>
      </div>
      <div className="h-28 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} margin={{ top: 5, right: 5, left: -25, bottom: 0 }}>
            <defs>
              <linearGradient id={`grad-${monitorId}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#10B981" stopOpacity={0.35} />
                <stop offset="95%" stopColor="#10B981" stopOpacity={0.0} />
              </linearGradient>
            </defs>
            <XAxis dataKey="time" hide />
            <YAxis
              tick={{ fontSize: 10, fill: '#64748B' }}
              axisLine={false}
              tickLine={false}
              unit="ms"
            />
            <Tooltip
              content={({ active, payload }) => {
                if (active && payload && payload.length) {
                  const d = payload[0].payload
                  return (
                    <div className="bg-slate-900 border border-slate-700/80 px-2.5 py-1.5 rounded-lg shadow-xl text-xs">
                      <div className="text-slate-400">{d.time}</div>
                      <div className="font-semibold text-emerald-400">{d.latency} ms</div>
                      <div className="text-[10px] text-slate-400">Status: {d.status || 'Down'}</div>
                    </div>
                  )
                }
                return null
              }}
            />
            <Area
              type="monotone"
              dataKey="latency"
              stroke="#10B981"
              strokeWidth={2}
              fillOpacity={1}
              fill={`url(#grad-${monitorId})`}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
