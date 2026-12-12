import React, { useEffect, useState } from 'react'
import { Bell, X, Send, CheckCircle2, AlertTriangle } from 'lucide-react'
import { apiFetch } from '../api'
import { AlertChannel, AlertSettings } from '../types'

interface AlertSettingsModalProps {
  isOpen: boolean
  onClose: () => void
}

type SettingsTab = 'webhooks' | 'email' | 'rules'

export function AlertSettingsModal({ isOpen, onClose }: AlertSettingsModalProps) {
  const [tab, setTab] = useState<SettingsTab>('webhooks')
  const [discordUrl, setDiscordUrl] = useState('')
  const [telegramToken, setTelegramToken] = useState('')
  const [telegramChatId, setTelegramChatId] = useState('')
  const [slackUrl, setSlackUrl] = useState('')
  const [genericWebhookUrl, setGenericWebhookUrl] = useState('')

  const [smtpHost, setSmtpHost] = useState('')
  const [smtpPort, setSmtpPort] = useState(587)
  const [smtpUsername, setSmtpUsername] = useState('')
  const [smtpPassword, setSmtpPassword] = useState('')
  const [smtpFromEmail, setSmtpFromEmail] = useState('')
  const [smtpToEmail, setSmtpToEmail] = useState('')
  const [smtpUseTls, setSmtpUseTls] = useState(true)

  const [alertCooldownSeconds, setAlertCooldownSeconds] = useState(0)
  const [escalationEnabled, setEscalationEnabled] = useState(false)
  const [escalationDelayMinutes, setEscalationDelayMinutes] = useState(15)
  const [escalationChannels, setEscalationChannels] = useState<AlertChannel[]>(['email', 'webhook'])
  const [notifyOnRecovery, setNotifyOnRecovery] = useState(true)
  const [enabled, setEnabled] = useState(true)

  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    if (!isOpen) return
    setFeedback(null)
    setLoading(true)
    apiFetch('/api/settings/alerts')
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error('Failed to load alert settings'))))
      .then((data: AlertSettings) => {
        setDiscordUrl(data.discord_webhook_url || '')
        setTelegramToken(data.telegram_bot_token || '')
        setTelegramChatId(data.telegram_chat_id || '')
        setSlackUrl(data.slack_webhook_url || '')
        setGenericWebhookUrl(data.generic_webhook_url || '')
        setSmtpHost(data.smtp_host || '')
        setSmtpPort(data.smtp_port || 587)
        setSmtpUsername(data.smtp_username || '')
        setSmtpPassword(data.smtp_password || '')
        setSmtpFromEmail(data.smtp_from_email || '')
        setSmtpToEmail(data.smtp_to_email || '')
        setSmtpUseTls(data.smtp_use_tls ?? true)
        setAlertCooldownSeconds(data.alert_cooldown_seconds || 0)
        setEscalationEnabled(Boolean(data.escalation_enabled))
        setEscalationDelayMinutes(data.escalation_delay_minutes || 15)
        setEscalationChannels(data.escalation_channels || ['email', 'webhook'])
        setNotifyOnRecovery(data.notify_on_recovery)
        setEnabled(data.enabled)
      })
      .catch((err) => setFeedback({ type: 'error', text: err.message }))
      .finally(() => setLoading(false))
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

  async function saveSettings(): Promise<boolean> {
    setSaving(true)
    setFeedback(null)
    try {
      const res = await apiFetch('/api/settings/alerts', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          discord_webhook_url: discordUrl.trim(),
          telegram_bot_token: telegramToken.trim(),
          telegram_chat_id: telegramChatId.trim(),
          slack_webhook_url: slackUrl.trim(),
          generic_webhook_url: genericWebhookUrl.trim(),
          smtp_host: smtpHost.trim(),
          smtp_port: Number(smtpPort) || 587,
          smtp_username: smtpUsername.trim(),
          smtp_password: smtpPassword,
          smtp_from_email: smtpFromEmail.trim(),
          smtp_to_email: smtpToEmail.trim(),
          smtp_use_tls: smtpUseTls,
          alert_cooldown_seconds: Number(alertCooldownSeconds) || 0,
          escalation_enabled: escalationEnabled,
          escalation_delay_minutes: Number(escalationDelayMinutes) || 15,
          escalation_channels: escalationChannels,
          notify_on_recovery: notifyOnRecovery,
          enabled,
        }),
      })
      if (!res.ok) {
        const err = await res.json()
        throw new Error(err.detail || 'Failed to save settings')
      }
      setFeedback({ type: 'success', text: 'Alert settings saved.' })
      return true
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Save failed' })
      return false
    } finally {
      setSaving(false)
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await saveSettings()
  }

  async function handleTestAlert() {
    const saved = await saveSettings()
    if (!saved) return

    setTesting(true)
    try {
      const res = await apiFetch('/api/settings/alerts/test', { method: 'POST' })
      const data = await res.json()
      if (!res.ok) {
        throw new Error(data.detail || 'Test alert failed')
      }

      const channels = data.channels || {}
      const entries = Object.entries(channels) as [string, { ok: boolean; error?: string }][]
      if (entries.length === 0) {
        setFeedback({ type: 'error', text: 'No channels configured.' })
        return
      }
      const failures = entries.filter(([, result]) => !result.ok)
      if (failures.length > 0) {
        const msg = failures.map(([ch, r]) => `${ch}: ${r.error || 'failed'}`).join('; ')
        setFeedback({ type: 'error', text: `Test failed (${msg})` })
      } else {
        setFeedback({
          type: 'success',
          text: `Test alert sent to ${entries.map(([ch]) => ch).join(' & ')}!`,
        })
      }
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Test alert failed' })
    } finally {
      setTesting(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="alerts-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-lg max-h-[90vh] overflow-y-auto shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 sticky top-0 bg-slate-900 z-10">
          <h2 id="alerts-modal-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Bell className="size-4 text-emerald-400" />
            Alert Notifications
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
          <div className="p-8 text-center text-xs text-slate-400">Loading alert settings...</div>
        ) : (
          <form onSubmit={handleSubmit} className="p-6 space-y-4">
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

            {/* Tabs */}
            <div className="grid grid-cols-3 gap-1.5 p-1 bg-slate-800/60 border border-slate-700/60 rounded-xl">
              {[
                { id: 'webhooks', label: 'Chat & Webhooks' },
                { id: 'email', label: 'Email (SMTP)' },
                { id: 'rules', label: 'Rules & Cooldown' },
              ].map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id as SettingsTab)}
                  className={`py-1.5 text-xs font-semibold rounded-lg transition ${
                    tab === item.id ? 'bg-emerald-400 text-slate-950 shadow' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>

            {tab === 'webhooks' && (
              <div className="space-y-3.5">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1.5">
                    Discord Webhook URL
                  </label>
                  <input
                    type="url"
                    placeholder="https://discord.com/api/webhooks/..."
                    value={discordUrl}
                    onChange={(e) => setDiscordUrl(e.target.value)}
                    className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1.5">
                    Slack Incoming Webhook URL
                  </label>
                  <input
                    type="url"
                    placeholder="https://hooks.slack.com/services/..."
                    value={slackUrl}
                    onChange={(e) => setSlackUrl(e.target.value)}
                    className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1.5">
                      Telegram Bot Token
                    </label>
                    <input
                      type="text"
                      placeholder="123456:ABC-DEF..."
                      value={telegramToken}
                      onChange={(e) => setTelegramToken(e.target.value)}
                      className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1.5">
                      Telegram Chat ID
                    </label>
                    <input
                      type="text"
                      placeholder="-1001234567890"
                      value={telegramChatId}
                      onChange={(e) => setTelegramChatId(e.target.value)}
                      className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1.5">
                    Generic JSON Webhook URL
                  </label>
                  <input
                    type="url"
                    placeholder="https://your-automation.example.com/hook"
                    value={genericWebhookUrl}
                    onChange={(e) => setGenericWebhookUrl(e.target.value)}
                    className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                  />
                </div>
              </div>
            )}

            {tab === 'email' && (
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-3">
                  <div className="col-span-2">
                    <label className="block text-xs font-medium text-slate-300 mb-1">SMTP Host</label>
                    <input
                      type="text"
                      placeholder="smtp.gmail.com"
                      value={smtpHost}
                      onChange={(e) => setSmtpHost(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">Port</label>
                    <input
                      type="number"
                      value={smtpPort}
                      onChange={(e) => setSmtpPort(Number(e.target.value))}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">Username</label>
                    <input
                      type="text"
                      placeholder="alerts@yourdomain.com"
                      value={smtpUsername}
                      onChange={(e) => setSmtpUsername(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">Password / App Key</label>
                    <input
                      type="password"
                      placeholder="••••••••"
                      value={smtpPassword}
                      onChange={(e) => setSmtpPassword(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">From Email</label>
                    <input
                      type="email"
                      placeholder="uptime@yourdomain.com"
                      value={smtpFromEmail}
                      onChange={(e) => setSmtpFromEmail(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">To Email</label>
                    <input
                      type="email"
                      placeholder="oncall@yourdomain.com"
                      value={smtpToEmail}
                      onChange={(e) => setSmtpToEmail(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                </div>

                <label className="flex items-center justify-between p-3 bg-slate-800/40 border border-slate-800 rounded-xl cursor-pointer">
                  <span className="text-xs font-medium text-white">Use STARTTLS</span>
                  <input
                    type="checkbox"
                    checked={smtpUseTls}
                    onChange={(e) => setSmtpUseTls(e.target.checked)}
                    className="size-4 accent-emerald-400 rounded"
                  />
                </label>
              </div>
            )}

            {tab === 'rules' && (
              <div className="space-y-3">
                <label className="flex items-center justify-between p-3 bg-slate-800/40 border border-slate-800 rounded-xl cursor-pointer">
                  <div>
                    <div className="text-xs font-semibold text-white">Enable Outbound Alerts</div>
                    <div className="text-[11px] text-slate-400">Master switch for all alert channels</div>
                  </div>
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => setEnabled(e.target.checked)}
                    className="size-4 accent-emerald-400 rounded"
                  />
                </label>

                <label className="flex items-center justify-between p-3 bg-slate-800/40 border border-slate-800 rounded-xl cursor-pointer">
                  <div>
                    <div className="text-xs font-semibold text-white">Notify on Recovery</div>
                    <div className="text-[11px] text-slate-400">Also alert when a broken monitor comes back UP</div>
                  </div>
                  <input
                    type="checkbox"
                    checked={notifyOnRecovery}
                    onChange={(e) => setNotifyOnRecovery(e.target.checked)}
                    className="size-4 accent-emerald-400 rounded"
                  />
                </label>

                <div className="p-3 bg-slate-800/40 border border-slate-800 rounded-xl flex items-center justify-between gap-4">
                  <div>
                    <div className="text-xs font-semibold text-white">Alert Cooldown (seconds)</div>
                    <div className="text-[11px] text-slate-400">Suppress repeat DOWN alerts within this window (0 = off)</div>
                  </div>
                  <input
                    type="number"
                    min={0}
                    max={86400}
                    value={alertCooldownSeconds}
                    onChange={(e) => setAlertCooldownSeconds(Number(e.target.value))}
                    className="w-24 px-2.5 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white text-center"
                  />
                </div>

                <div className="p-3.5 bg-slate-800/40 border border-slate-800 rounded-xl space-y-3">
                  <label className="flex items-center justify-between cursor-pointer">
                    <div>
                      <div className="text-xs font-semibold text-white">Incident Escalation Policy</div>
                      <div className="text-[11px] text-slate-400">
                        Escalate unacknowledged DOWN incidents to secondary channels
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={escalationEnabled}
                      onChange={(e) => setEscalationEnabled(e.target.checked)}
                      className="size-4 accent-emerald-400 rounded"
                    />
                  </label>
                  {escalationEnabled && (
                    <div className="space-y-2.5 pt-2 border-t border-slate-700/60">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-[11px] text-slate-300">Escalate after (minutes)</span>
                        <input
                          type="number"
                          min={1}
                          max={1440}
                          value={escalationDelayMinutes}
                          onChange={(e) => setEscalationDelayMinutes(Number(e.target.value))}
                          className="w-24 px-2.5 py-1 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white text-center"
                        />
                      </div>
                      <div>
                        <span className="block text-[11px] text-slate-400 mb-1.5">Escalation Channels</span>
                        <div className="flex flex-wrap gap-1.5">
                          {(['discord', 'telegram', 'slack', 'webhook', 'email'] as AlertChannel[]).map((ch) => {
                            const active = escalationChannels.includes(ch)
                            return (
                              <button
                                key={ch}
                                type="button"
                                onClick={() =>
                                  setEscalationChannels((prev) =>
                                    prev.includes(ch) ? prev.filter((x) => x !== ch) : [...prev, ch]
                                  )
                                }
                                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium border capitalize transition ${
                                  active
                                    ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                                    : 'bg-slate-900 text-slate-400 border-slate-700'
                                }`}
                              >
                                {ch}
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            <div className="pt-2 flex flex-wrap items-center justify-between gap-3">
              <button
                type="button"
                onClick={handleTestAlert}
                disabled={testing || saving}
                className="px-3.5 py-2 text-xs font-medium text-sky-300 hover:text-sky-200 bg-sky-500/10 hover:bg-sky-500/20 border border-sky-500/20 rounded-xl transition flex items-center gap-1.5 disabled:opacity-50"
              >
                <Send className="size-3.5" />
                {testing ? 'Sending...' : 'Send Test Alert'}
              </button>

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
                  disabled={saving || testing}
                  className="px-5 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl shadow-lg shadow-emerald-500/20 transition"
                >
                  {saving ? 'Saving...' : 'Save Settings'}
                </button>
              </div>
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
