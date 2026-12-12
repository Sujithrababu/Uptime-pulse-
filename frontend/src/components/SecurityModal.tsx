import React, { useEffect, useState } from 'react'
import { Shield, X, CheckCircle2, AlertTriangle, LogOut } from 'lucide-react'
import { apiFetch, setAuthToken } from '../api'

interface SecurityModalProps {
  isOpen: boolean
  onClose: () => void
  authRequired: boolean
  onAuthChanged: () => void
  onLogout: () => void
}

export function SecurityModal({
  isOpen,
  onClose,
  authRequired,
  onAuthChanged,
  onLogout,
}: SecurityModalProps) {
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    if (!isOpen) return
    setCurrentPassword('')
    setNewPassword('')
    setFeedback(null)
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  async function handleSave(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setFeedback(null)
    try {
      const res = await apiFetch('/api/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: currentPassword || null,
          new_password: newPassword,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to update password')

      if (data.token) {
        setAuthToken(data.token)
      } else if (!data.auth_required) {
        setAuthToken(null)
      }

      setCurrentPassword('')
      setNewPassword('')
      onAuthChanged()
      setFeedback({
        type: 'success',
        text: data.auth_required
          ? 'Admin password protection enabled & updated.'
          : 'Admin password lock disabled.',
      })
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Update failed' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="security-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-md shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80">
          <h2 id="security-modal-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Shield className="size-4 text-emerald-400" />
            Admin Security
          </h2>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800 transition"
          >
            <X className="size-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="p-6 space-y-4">
          <div className="p-3 bg-slate-800/40 border border-slate-800 rounded-xl text-xs text-slate-300">
            Status:{' '}
            <strong className={authRequired ? 'text-emerald-400' : 'text-amber-300'}>
              {authRequired ? 'Password Protected' : 'Open (Local Dev Mode)'}
            </strong>
            <p className="text-[11px] text-slate-400 mt-1">
              Public <code>/status</code> stays readable even when admin password protection is enabled.
            </p>
          </div>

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

          {authRequired && (
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Current Password
              </label>
              <input
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              {authRequired ? 'New Password (leave blank to disable lock)' : 'Set Admin Password (min 6 chars)'}
            </label>
            <input
              type="password"
              placeholder={authRequired ? 'Leave blank to disable auth' : 'Enter strong password'}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required={!authRequired}
              className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
            />
          </div>

          <div className="pt-2 flex items-center justify-between gap-2">
            {authRequired ? (
              <button
                type="button"
                onClick={onLogout}
                className="px-3.5 py-2 text-xs font-medium text-rose-300 hover:text-rose-200 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/20 rounded-xl transition flex items-center gap-1.5"
              >
                <LogOut className="size-3.5" />
                Log Out
              </button>
            ) : (
              <span />
            )}
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 text-xs font-medium text-slate-400 hover:text-slate-200 bg-slate-800/40 hover:bg-slate-800 rounded-xl transition"
              >
                Close
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl transition"
              >
                {saving ? 'Saving...' : 'Save'}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  )
}
