import React, { useEffect, useState } from 'react'
import { Radio, X, Trash2, CheckCircle2, AlertTriangle, Users, Palette } from 'lucide-react'
import { apiFetch } from '../api'
import { StatusBranding, StatusSubscriber } from '../types'

interface StatusSettingsModalProps {
  isOpen: boolean
  onClose: () => void
}

export function StatusSettingsModal({ isOpen, onClose }: StatusSettingsModalProps) {
  const [title, setTitle] = useState('UptimePulse Status')
  const [description, setDescription] = useState('Real-Time Public Service Health')
  const [accentColor, setAccentColor] = useState('#10b981')
  const [logoUrl, setLogoUrl] = useState('')
  const [subscribers, setSubscribers] = useState<StatusSubscriber[]>([])
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  async function loadAll() {
    setLoading(true)
    setFeedback(null)
    try {
      const [settingsRes, subsRes] = await Promise.all([
        apiFetch('/api/settings/status'),
        apiFetch('/api/status/subscribers'),
      ])
      if (settingsRes.ok) {
        const s: StatusBranding = await settingsRes.json()
        setTitle(s.title || 'UptimePulse Status')
        setDescription(s.description || '')
        setAccentColor(s.accent_color || '#10b981')
        setLogoUrl(s.logo_url || '')
      }
      if (subsRes.ok) {
        setSubscribers(await subsRes.json())
      }
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Failed to load status settings' })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!isOpen) return
    loadAll()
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

  async function handleSave(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setFeedback(null)
    try {
      const res = await apiFetch('/api/settings/status', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: title.trim(),
          description: description.trim(),
          accent_color: accentColor.trim(),
          logo_url: logoUrl.trim(),
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to save branding')
      setFeedback({ type: 'success', text: 'Public status page branding saved.' })
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Save failed' })
    } finally {
      setSaving(false)
    }
  }

  async function handleDeleteSubscriber(id: number) {
    try {
      const res = await apiFetch(`/api/status/subscribers/${id}`, { method: 'DELETE' })
      if (res.ok) {
        setSubscribers((prev) => prev.filter((s) => s.id !== id))
      }
    } catch (err) {
      console.error('Failed to delete subscriber', err)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="status-settings-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-lg max-h-[90vh] overflow-y-auto shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 sticky top-0 bg-slate-900 z-10">
          <h2 id="status-settings-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Radio className="size-4 text-sky-400" />
            Status Page &amp; Subscribers
          </h2>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800 transition"
          >
            <X className="size-4" />
          </button>
        </div>

        {loading ? (
          <div className="p-8 text-center text-xs text-slate-400">Loading status page configuration...</div>
        ) : (
          <div className="p-6 space-y-6">
            {feedback && (
              <div
                className={`p-3 text-xs rounded-xl border flex items-center gap-2 ${
                  feedback.type === 'success'
                    ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                    : 'text-rose-300 bg-rose-500/10 border-rose-500/20'
                }`}
              >
                {feedback.type === 'success' ? (
                  <CheckCircle2 className="size-4 shrink-0" />
                ) : (
                  <AlertTriangle className="size-4 shrink-0" />
                )}
                <span>{feedback.text}</span>
              </div>
            )}

            <form onSubmit={handleSave} className="space-y-3.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                <Palette className="size-3.5 text-emerald-400" />
                Custom Branding
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Page Title</label>
                <input
                  type="text"
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Subtitle / Description</label>
                <input
                  type="text"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Accent Color</label>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      value={accentColor}
                      onChange={(e) => setAccentColor(e.target.value)}
                      className="h-9 w-11 rounded-lg bg-slate-800 border border-slate-700 cursor-pointer"
                    />
                    <input
                      type="text"
                      value={accentColor}
                      onChange={(e) => setAccentColor(e.target.value)}
                      className="flex-1 px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white font-mono"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Logo URL (Optional)</label>
                  <input
                    type="text"
                    placeholder="https://example.com/logo.png"
                    value={logoUrl}
                    onChange={(e) => setLogoUrl(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                  />
                </div>
              </div>
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl transition"
                >
                  {saving ? 'Saving...' : 'Save Branding'}
                </button>
              </div>
            </form>

            <div className="pt-4 border-t border-slate-800 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                  <Users className="size-3.5 text-sky-400" />
                  Status Page Subscribers ({subscribers.length})
                </div>
              </div>
              {subscribers.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No visitors subscribed yet. Visitors can subscribe directly from /status.
                </p>
              ) : (
                <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                  {subscribers.map((sub) => (
                    <div
                      key={sub.id}
                      className="flex items-center justify-between gap-2 px-3 py-2 bg-slate-800/50 border border-slate-800 rounded-xl text-xs"
                    >
                      <div className="min-w-0">
                        <span className="text-[10px] uppercase font-bold px-1.5 py-0.5 rounded bg-slate-700 text-slate-200 mr-2">
                          {sub.channel}
                        </span>
                        <span className="text-slate-200 truncate">{sub.target}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeleteSubscriber(sub.id)}
                        aria-label="Remove subscriber"
                        className="p-1 text-slate-400 hover:text-rose-400 rounded hover:bg-slate-800 transition shrink-0"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
