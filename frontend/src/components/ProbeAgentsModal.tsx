import React, { useEffect, useState } from 'react'
import { X, Server, Plus, Trash2, Copy, Check } from 'lucide-react'
import { apiFetch } from '../api'
import { ProbeAgent } from '../types'

interface ProbeAgentsModalProps {
  isOpen: boolean
  onClose: () => void
}

export function ProbeAgentsModal({ isOpen, onClose }: ProbeAgentsModalProps) {
  const [agents, setAgents] = useState<ProbeAgent[]>([])
  const [loading, setLoading] = useState(false)
  const [name, setName] = useState('')
  const [region, setRegion] = useState('')
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [createdToken, setCreatedToken] = useState<{ region: string; token: string } | null>(null)
  const [copiedCmd, setCopiedCmd] = useState(false)

  async function loadAgents() {
    setLoading(true)
    try {
      const res = await apiFetch('/api/probes')
      if (res.ok) {
        setAgents(await res.json())
      }
    } catch {
      // ignore
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!isOpen) return
    setError(null)
    setCreatedToken(null)
    loadAgents()
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    if (!name.trim() || !region.trim()) {
      setError('Both agent name and region are required.')
      return
    }

    setCreating(true)
    try {
      const res = await apiFetch('/api/probes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), region: region.trim().toLowerCase() }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to register probe agent')
      setCreatedToken({ region: data.region, token: data.probe_token })
      setName('')
      setRegion('')
      loadAgents()
    } catch (err: any) {
      setError(err.message || 'Failed to register probe agent')
    } finally {
      setCreating(false)
    }
  }

  async function handleDelete(id: number) {
    try {
      const res = await apiFetch(`/api/probes/${id}`, { method: 'DELETE' })
      if (res.ok) {
        setAgents((prev) => prev.filter((a) => a.id !== id))
      }
    } catch {
      // ignore
    }
  }

  const runCommand = createdToken
    ? `UPTIME_PRIMARY_URL="${window.location.origin}" UPTIME_PROBE_TOKEN="${createdToken.token}" UPTIME_PROBE_REGION="${createdToken.region}" python backend/probe_agent.py`
    : ''

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="probes-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-xl max-h-[90vh] overflow-y-auto shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 sticky top-0 bg-slate-900 z-10">
          <h2 id="probes-modal-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Server className="size-4 text-indigo-400" />
            Multi-Region Remote Probes
          </h2>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800 transition"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="p-6 space-y-5">
          <p className="text-xs text-slate-400 leading-relaxed">
            Register stateless remote probe agents in secondary regions (e.g., <code className="text-slate-200">eu-west</code>,{' '}
            <code className="text-slate-200">ap-south</code>) to confirm outages via cross-region consensus and eliminate local network false alarms.
          </p>

          {error && (
            <div className="p-3 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/20 rounded-xl">
              {error}
            </div>
          )}

          <form onSubmit={handleCreate} className="grid grid-cols-1 sm:grid-cols-5 gap-2.5">
            <input
              type="text"
              placeholder="Agent Name (e.g. Frankfurt VPS)"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="sm:col-span-2 px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
            />
            <input
              type="text"
              placeholder="Region (e.g. eu-west)"
              value={region}
              onChange={(e) => setRegion(e.target.value)}
              className="sm:col-span-2 px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
            />
            <button
              type="submit"
              disabled={creating}
              className="px-3 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl transition inline-flex items-center justify-center gap-1"
            >
              <Plus className="size-3.5" />
              {creating ? 'Adding...' : 'Register'}
            </button>
          </form>

          {createdToken && (
            <div className="p-3.5 bg-emerald-500/10 border border-emerald-500/30 rounded-xl space-y-2">
              <div className="text-xs font-semibold text-emerald-300">
                Probe Agent Registered ({createdToken.region}) — Copy Token Now
              </div>
              <div className="text-[11px] text-slate-300">
                Run this command on your remote server (the full token is shown only once):
              </div>
              <div className="flex items-start gap-2">
                <pre className="flex-1 p-2.5 bg-slate-950 border border-slate-800 rounded-lg text-[10px] font-mono text-emerald-200 overflow-x-auto whitespace-pre-wrap break-all">
                  {runCommand}
                </pre>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(runCommand)
                    setCopiedCmd(true)
                    setTimeout(() => setCopiedCmd(false), 1800)
                  }}
                  title="Copy probe command"
                  className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 transition shrink-0"
                >
                  {copiedCmd ? <Check className="size-3.5 text-emerald-400" /> : <Copy className="size-3.5" />}
                </button>
              </div>
            </div>
          )}

          <div className="space-y-2">
            <div className="text-xs font-semibold text-slate-300">Registered Probe Agents</div>
            {loading ? (
              <div className="text-xs text-slate-500 py-4 text-center">Loading probe agents...</div>
            ) : agents.length === 0 ? (
              <div className="text-xs text-slate-500 py-6 text-center border border-dashed border-slate-800 rounded-xl">
                No remote probe agents registered yet. Primary node runs in <code className="text-slate-300">primary</code> region.
              </div>
            ) : (
              <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                {agents.map((agent) => (
                  <div
                    key={agent.id}
                    className="flex items-center justify-between gap-3 p-3 bg-slate-800/50 border border-slate-800 rounded-xl text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-white truncate">{agent.name}</span>
                        <span className="px-1.5 py-0.5 text-[10px] font-mono rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                          {agent.region}
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-400 mt-0.5">
                        Token: <code className="text-slate-300">{agent.probe_token}</code> &bull;{' '}
                        {agent.last_seen_at
                          ? `Last seen ${new Date(agent.last_seen_at).toLocaleString()}`
                          : 'Never connected'}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDelete(agent.id)}
                      title="Delete probe agent"
                      aria-label={`Delete ${agent.name}`}
                      className="p-1.5 text-slate-400 hover:text-rose-400 bg-slate-800/70 hover:bg-slate-800 rounded-lg transition"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
