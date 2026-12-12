import React, { useEffect, useState } from 'react'
import { Sparkles, X, Send, CheckCircle2, AlertTriangle, Settings2, Wand2, FileBarChart2, PlusCircle } from 'lucide-react'
import { apiFetch } from '../api'
import { AIProvider, AISettings, WeeklyDigestResponse } from '../types'

interface AIAssistantModalProps {
  isOpen: boolean
  onClose: () => void
  onMonitorCreated?: () => void
}

interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
  provider?: string
}

const QUICK_PROMPTS = [
  'Give me a fleet health overview',
  'Which service is slowest right now?',
  'Any SSL certificates expiring soon?',
  'Summarize recent outages and incidents',
  'Check for latency anomalies',
]

const NL_EXAMPLES = [
  'Monitor https://api.myapp.com every 30s, require JSON status=ok, alert Slack after 3 fails',
  'Check db.prod.internal:5432 TCP every 60s, alert email and discord after 2 failures',
  'Monitor https://shop.example.com every 15s under 400ms, verify ssl',
]

export function AIAssistantModal({ isOpen, onClose, onMonitorCreated }: AIAssistantModalProps) {
  const [tab, setTab] = useState<'chat' | 'create' | 'digest' | 'settings'>('chat')
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: 'assistant',
      text: 'Ask me anything about your monitored services, slowest endpoints, SSL expirations, latency anomalies, or recent outages.',
      provider: 'UptimePulse AI',
    },
  ])

  const [nlPrompt, setNlPrompt] = useState('')
  const [parsingMonitor, setParsingMonitor] = useState(false)
  const [parsedResult, setParsedResult] = useState<{
    preview: Record<string, any>
    explanation: string
    provider: string
  } | null>(null)
  const [savingParsedMonitor, setSavingParsedMonitor] = useState(false)
  const [nlFeedback, setNlFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  const [digest, setDigest] = useState<WeeklyDigestResponse | null>(null)
  const [loadingDigest, setLoadingDigest] = useState(false)
  const [sendingDigest, setSendingDigest] = useState(false)
  const [digestFeedback, setDigestFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  const [provider, setProvider] = useState<AIProvider>('OFFLINE')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [zThreshold, setZThreshold] = useState(2.5)
  const [proactiveAnomalyAlerts, setProactiveAnomalyAlerts] = useState(false)
  const [anomalyConsecutiveThreshold, setAnomalyConsecutiveThreshold] = useState(3)
  const [weeklyDigestEnabled, setWeeklyDigestEnabled] = useState(false)
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    if (!isOpen) return
    setFeedback(null)
    setNlFeedback(null)
    setDigestFeedback(null)
    apiFetch('/api/settings/ai')
      .then((res) => (res.ok ? res.json() : null))
      .then((data: AISettings | null) => {
        if (!data) return
        setProvider(data.provider)
        setModel(data.model || '')
        setApiKey(data.api_key || '')
        setBaseUrl(data.base_url || '')
        setZThreshold(data.anomaly_z_threshold ?? 2.5)
        setProactiveAnomalyAlerts(Boolean(data.proactive_anomaly_alerts))
        setAnomalyConsecutiveThreshold(data.anomaly_consecutive_threshold ?? 3)
        setWeeklyDigestEnabled(Boolean(data.weekly_digest_enabled))
      })
      .catch(() => {})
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

  async function askQuestion(promptText: string) {
    const trimmed = promptText.trim()
    if (!trimmed || asking) return

    setMessages((prev) => [...prev, { role: 'user', text: trimmed }])
    setQuestion('')
    setAsking(true)
    try {
      const res = await apiFetch('/api/ai/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: trimmed }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'AI query failed')
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: data.answer, provider: data.provider },
      ])
    } catch (err: any) {
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: err.message || 'Unable to reach AI copilot.' },
      ])
    } finally {
      setAsking(false)
    }
  }

  async function handleChatSubmit(e: React.FormEvent) {
    e.preventDefault()
    await askQuestion(question)
  }

  async function handleParseMonitor(e: React.FormEvent) {
    e.preventDefault()
    if (!nlPrompt.trim()) return
    setParsingMonitor(true)
    setNlFeedback(null)
    try {
      const res = await apiFetch('/api/ai/parse-monitor', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: nlPrompt.trim() }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to parse prompt')
      setParsedResult(data)
    } catch (err: any) {
      setNlFeedback({ type: 'error', text: err.message || 'Parse failed' })
    } finally {
      setParsingMonitor(false)
    }
  }

  async function handleSaveParsedMonitor() {
    if (!parsedResult) return
    setSavingParsedMonitor(true)
    setNlFeedback(null)
    try {
      const res = await apiFetch('/api/monitors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(parsedResult.preview),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to create monitor')
      setNlFeedback({ type: 'success', text: `Monitor "${data.name}" created and live!` })
      setParsedResult(null)
      setNlPrompt('')
      onMonitorCreated?.()
    } catch (err: any) {
      setNlFeedback({ type: 'error', text: err.message || 'Create failed' })
    } finally {
      setSavingParsedMonitor(false)
    }
  }

  async function loadDigest() {
    setLoadingDigest(true)
    setDigestFeedback(null)
    try {
      const res = await apiFetch('/api/ai/digest?days=7')
      if (res.ok) {
        setDigest(await res.json())
      }
    } catch (err: any) {
      setDigestFeedback({ type: 'error', text: err.message || 'Failed to load digest' })
    } finally {
      setLoadingDigest(false)
    }
  }

  async function handleSendDigest() {
    setSendingDigest(true)
    setDigestFeedback(null)
    try {
      const res = await apiFetch('/api/ai/digest/send', { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Send failed')
      if (data.digest) setDigest(data.digest)
      if (data.dispatch?.skipped) {
        setDigestFeedback({ type: 'error', text: data.dispatch.reason || 'No alert channels configured' })
      } else {
        setDigestFeedback({ type: 'success', text: 'Weekly reliability digest sent to configured alert channels!' })
      }
    } catch (err: any) {
      setDigestFeedback({ type: 'error', text: err.message || 'Failed to send digest' })
    } finally {
      setSendingDigest(false)
    }
  }

  async function handleSaveSettings(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setFeedback(null)
    try {
      const res = await apiFetch('/api/settings/ai', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          provider,
          model: model.trim(),
          api_key: apiKey.trim(),
          base_url: baseUrl.trim(),
          anomaly_z_threshold: Number(zThreshold) || 2.5,
          proactive_anomaly_alerts: proactiveAnomalyAlerts,
          anomaly_consecutive_threshold: Number(anomalyConsecutiveThreshold) || 3,
          weekly_digest_enabled: weeklyDigestEnabled,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to save AI settings')
      setFeedback({ type: 'success', text: `AI settings saved (${data.provider}).` })
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Save failed' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="ai-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-2xl max-h-[88vh] flex flex-col shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80">
          <h2 id="ai-modal-title" className="text-base font-semibold text-white flex items-center gap-2">
            <Sparkles className="size-4 text-violet-400" />
            AI Ops Copilot
            <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/30">
              {provider}
            </span>
          </h2>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setTab('chat')}
              className={`px-2.5 py-1 text-xs font-medium rounded-lg border transition ${
                tab === 'chat'
                  ? 'bg-violet-500/20 text-violet-200 border-violet-500/40'
                  : 'text-slate-300 hover:text-white bg-slate-800/70 border-slate-700/70'
              }`}
            >
              Chat
            </button>
            <button
              type="button"
              onClick={() => setTab('create')}
              className={`px-2.5 py-1 text-xs font-medium rounded-lg border flex items-center gap-1 transition ${
                tab === 'create'
                  ? 'bg-emerald-500/20 text-emerald-200 border-emerald-500/40'
                  : 'text-slate-300 hover:text-white bg-slate-800/70 border-slate-700/70'
              }`}
            >
              <Wand2 className="size-3" />
              Create
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('digest')
                if (!digest) loadDigest()
              }}
              className={`px-2.5 py-1 text-xs font-medium rounded-lg border flex items-center gap-1 transition ${
                tab === 'digest'
                  ? 'bg-sky-500/20 text-sky-200 border-sky-500/40'
                  : 'text-slate-300 hover:text-white bg-slate-800/70 border-slate-700/70'
              }`}
            >
              <FileBarChart2 className="size-3" />
              Digest
            </button>
            <button
              type="button"
              onClick={() => setTab('settings')}
              className={`px-2.5 py-1 text-xs font-medium rounded-lg border flex items-center gap-1 transition ${
                tab === 'settings'
                  ? 'bg-slate-700 text-white border-slate-600'
                  : 'text-slate-300 hover:text-white bg-slate-800/70 border-slate-700/70'
              }`}
            >
              <Settings2 className="size-3.5" />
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

        {tab === 'chat' ? (
          <>
            {/* Quick Prompts */}
            <div className="px-6 py-2.5 border-b border-slate-800/60 flex flex-wrap gap-1.5 bg-slate-900/50">
              {QUICK_PROMPTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => askQuestion(p)}
                  disabled={asking}
                  className="text-[11px] px-2.5 py-1 rounded-full bg-slate-800/80 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 transition disabled:opacity-50"
                >
                  {p}
                </button>
              ))}
            </div>

            {/* Messages */}
            <div className="flex-1 overflow-y-auto p-6 space-y-3">
              {messages.map((msg, i) => (
                <div
                  key={i}
                  className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                      msg.role === 'user'
                        ? 'bg-emerald-500/20 text-emerald-100 border border-emerald-500/30'
                        : 'bg-slate-800/70 text-slate-200 border border-slate-700/70'
                    }`}
                  >
                    {msg.provider && msg.role === 'assistant' && (
                      <div className="text-[10px] text-violet-300 font-semibold mb-1">{msg.provider}</div>
                    )}
                    {msg.text}
                  </div>
                </div>
              ))}
              {asking && (
                <div className="text-xs text-slate-400 animate-pulse">Analyzing live monitor telemetry...</div>
              )}
            </div>

            {/* Input */}
            <form onSubmit={handleChatSubmit} className="p-4 border-t border-slate-800/80 flex items-center gap-2">
              <input
                type="text"
                placeholder="Ask about outages, latency spikes, or SSL expiry..."
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                className="flex-1 px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
              />
              <button
                type="submit"
                disabled={asking || !question.trim()}
                className="px-4 py-2.5 text-xs font-semibold text-slate-950 bg-violet-400 hover:bg-violet-300 disabled:opacity-50 rounded-xl transition flex items-center gap-1.5"
              >
                <Send className="size-3.5" />
                Ask
              </button>
            </form>
          </>
        ) : tab === 'create' ? (
          <div className="p-6 space-y-4 overflow-y-auto">
            <div>
              <h3 className="text-xs font-semibold text-white">Natural-Language Monitor Builder</h3>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Describe what you want to monitor in plain English and save a validated monitor in 1 click.
              </p>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {NL_EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  type="button"
                  onClick={() => setNlPrompt(ex)}
                  className="text-[10px] px-2.5 py-1 rounded-full bg-slate-800/80 hover:bg-slate-800 text-slate-300 border border-slate-700/70 transition text-left"
                >
                  {ex}
                </button>
              ))}
            </div>

            <form onSubmit={handleParseMonitor} className="space-y-3">
              <textarea
                rows={3}
                required
                placeholder="e.g. Monitor https://api.myapp.com every 30s, require JSON status=ok, alert Slack after 3 fails"
                value={nlPrompt}
                onChange={(e) => setNlPrompt(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
              />
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={parsingMonitor || !nlPrompt.trim()}
                  className="px-4 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl inline-flex items-center gap-1.5 transition"
                >
                  <Wand2 className="size-3.5" />
                  {parsingMonitor ? 'Parsing...' : 'Generate Preview'}
                </button>
              </div>
            </form>

            {nlFeedback && (
              <div
                className={`p-3 text-xs rounded-xl border flex items-center gap-2 ${
                  nlFeedback.type === 'success'
                    ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                    : 'text-rose-300 bg-rose-500/10 border-rose-500/20'
                }`}
              >
                {nlFeedback.type === 'success' ? (
                  <CheckCircle2 className="size-4 shrink-0" />
                ) : (
                  <AlertTriangle className="size-4 shrink-0" />
                )}
                <span>{nlFeedback.text}</span>
              </div>
            )}

            {parsedResult && (
              <div className="p-4 bg-slate-950/70 border border-emerald-500/30 rounded-xl space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-emerald-300">{parsedResult.explanation}</span>
                  <span className="text-[10px] text-slate-400">{parsedResult.provider}</span>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]">
                  <div className="p-2 bg-slate-900 rounded-lg border border-slate-800">
                    <span className="text-slate-500 block">Type</span>
                    <strong className="text-white">{parsedResult.preview.monitor_type}</strong>
                  </div>
                  <div className="p-2 bg-slate-900 rounded-lg border border-slate-800 col-span-2">
                    <span className="text-slate-500 block">Target</span>
                    <strong className="text-white break-all">{parsedResult.preview.url}</strong>
                  </div>
                  <div className="p-2 bg-slate-900 rounded-lg border border-slate-800">
                    <span className="text-slate-500 block">Interval</span>
                    <strong className="text-white">{parsedResult.preview.interval_seconds}s</strong>
                  </div>
                  <div className="p-2 bg-slate-900 rounded-lg border border-slate-800">
                    <span className="text-slate-500 block">Failure Threshold</span>
                    <strong className="text-white">{parsedResult.preview.failure_threshold}</strong>
                  </div>
                  <div className="p-2 bg-slate-900 rounded-lg border border-slate-800">
                    <span className="text-slate-500 block">Channels</span>
                    <strong className="text-white">
                      {(parsedResult.preview.alert_channels || []).join(', ')}
                    </strong>
                  </div>
                  {parsedResult.preview.json_path && (
                    <div className="p-2 bg-slate-900 rounded-lg border border-slate-800 col-span-3">
                      <span className="text-slate-500 block">JSON Assertion</span>
                      <strong className="text-cyan-300">
                        {parsedResult.preview.json_path} == {parsedResult.preview.json_expected_value}
                      </strong>
                    </div>
                  )}
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleSaveParsedMonitor}
                    disabled={savingParsedMonitor}
                    className="px-4 py-2 text-xs font-semibold text-slate-950 bg-emerald-400 hover:bg-emerald-300 disabled:opacity-50 rounded-xl inline-flex items-center gap-1.5 transition"
                  >
                    <PlusCircle className="size-3.5" />
                    {savingParsedMonitor ? 'Saving...' : 'Save Monitor in 1 Click'}
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : tab === 'digest' ? (
          <div className="p-6 space-y-4 overflow-y-auto">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-semibold text-white">AI Weekly Reliability &amp; SLA Digest</h3>
                <p className="text-[11px] text-slate-400">7-day fleet SLA, slowest endpoints, and recurring incident patterns.</p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={loadDigest}
                  disabled={loadingDigest}
                  className="px-3 py-1.5 text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg transition disabled:opacity-50"
                >
                  {loadingDigest ? 'Refreshing...' : 'Refresh'}
                </button>
                <button
                  type="button"
                  onClick={handleSendDigest}
                  disabled={sendingDigest}
                  className="px-3 py-1.5 text-xs font-semibold bg-sky-400 hover:bg-sky-300 text-slate-950 rounded-lg transition disabled:opacity-50"
                >
                  {sendingDigest ? 'Sending...' : 'Send Now'}
                </button>
              </div>
            </div>

            {digestFeedback && (
              <div
                className={`p-3 text-xs rounded-xl border ${
                  digestFeedback.type === 'success'
                    ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                    : 'text-rose-300 bg-rose-500/10 border-rose-500/20'
                }`}
              >
                {digestFeedback.text}
              </div>
            )}

            {digest ? (
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-2 text-xs">
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">7d Fleet SLA</span>
                    <strong className="text-base text-emerald-400">{digest.fleet_sla_pct}%</strong>
                  </div>
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">7d Incidents</span>
                    <strong className="text-base text-white">{digest.total_incidents}</strong>
                  </div>
                  <div className="p-3 bg-slate-800/50 border border-slate-800 rounded-xl">
                    <span className="text-[10px] text-slate-400 block">Avg MTTR</span>
                    <strong className="text-base text-sky-400">{digest.avg_mttr_seconds}s</strong>
                  </div>
                </div>
                <pre className="p-3.5 bg-slate-950/70 border border-slate-800 rounded-xl text-xs text-slate-200 whitespace-pre-wrap leading-relaxed font-sans">
                  {digest.summary}
                </pre>
              </div>
            ) : (
              <div className="py-10 text-center text-xs text-slate-400">
                {loadingDigest ? 'Generating weekly reliability digest...' : 'Click Refresh to generate digest.'}
              </div>
            )}
          </div>
        ) : (
          <form onSubmit={handleSaveSettings} className="p-6 space-y-4 overflow-y-auto">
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

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">AI Provider</label>
              <select
                value={provider}
                onChange={(e) => setProvider(e.target.value as AIProvider)}
                className="w-full px-3.5 py-2.5 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white"
              >
                <option value="OFFLINE">Offline Rule-Based & Statistical Engine (No API Key Needed)</option>
                <option value="GEMINI">Google Gemini API</option>
                <option value="OPENAI">OpenAI / OpenAI-Compatible API</option>
                <option value="OLLAMA">Local Ollama Server</option>
              </select>
            </div>

            {provider !== 'OFFLINE' && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1.5">Model Name</label>
                    <input
                      type="text"
                      placeholder={
                        provider === 'GEMINI'
                          ? 'gemini-2.5-flash'
                          : provider === 'OPENAI'
                          ? 'gpt-4o-mini'
                          : 'llama3.1'
                      }
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                  {provider !== 'OLLAMA' && (
                    <div>
                      <label className="block text-xs font-medium text-slate-300 mb-1.5">API Key</label>
                      <input
                        type="password"
                        placeholder="Paste API key..."
                        value={apiKey}
                        onChange={(e) => setApiKey(e.target.value)}
                        className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                      />
                    </div>
                  )}
                </div>

                {(provider === 'OPENAI' || provider === 'OLLAMA') && (
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1.5">
                      Custom Base URL (Optional)
                    </label>
                    <input
                      type="url"
                      placeholder={
                        provider === 'OLLAMA' ? 'http://localhost:11434' : 'https://api.openai.com/v1'
                      }
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      className="w-full px-3.5 py-2 bg-slate-800/60 border border-slate-700/80 rounded-xl text-xs text-white placeholder-slate-500"
                    />
                  </div>
                )}
              </>
            )}

            <div className="p-3 bg-slate-800/40 border border-slate-800 rounded-xl flex items-center justify-between gap-4">
              <div>
                <div className="text-xs font-semibold text-white">Latency Anomaly Sensitivity (Z-Score)</div>
                <div className="text-[11px] text-slate-400">
                  Lower = more sensitive (default 2.5 standard deviations above baseline)
                </div>
              </div>
              <input
                type="number"
                step="0.1"
                min={1.2}
                max={10}
                value={zThreshold}
                onChange={(e) => setZThreshold(Number(e.target.value))}
                className="w-20 px-2.5 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white text-center"
              />
            </div>

            <div className="p-3.5 bg-slate-800/40 border border-slate-800 rounded-xl space-y-2.5">
              <label className="flex items-center justify-between cursor-pointer">
                <div>
                  <div className="text-xs font-semibold text-white">Proactive Latency Anomaly Alerts</div>
                  <div className="text-[11px] text-slate-400">Alert before outages after consecutive Z-score spikes</div>
                </div>
                <input
                  type="checkbox"
                  checked={proactiveAnomalyAlerts}
                  onChange={(e) => setProactiveAnomalyAlerts(e.target.checked)}
                  className="size-4 accent-violet-400 rounded"
                />
              </label>
              {proactiveAnomalyAlerts && (
                <div className="flex items-center justify-between pt-2 border-t border-slate-700/60">
                  <span className="text-[11px] text-slate-300">Consecutive spikes required</span>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={anomalyConsecutiveThreshold}
                    onChange={(e) => setAnomalyConsecutiveThreshold(Number(e.target.value))}
                    className="w-20 px-2 py-1 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white text-center"
                  />
                </div>
              )}
            </div>

            <label className="flex items-center justify-between p-3 bg-slate-800/40 border border-slate-800 rounded-xl cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-white">Automated Weekly SLA Digest</div>
                <div className="text-[11px] text-slate-400">Automatically send a weekly fleet SLA report to alert channels</div>
              </div>
              <input
                type="checkbox"
                checked={weeklyDigestEnabled}
                onChange={(e) => setWeeklyDigestEnabled(e.target.checked)}
                className="size-4 accent-violet-400 rounded"
              />
            </label>

            <div className="pt-2 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setTab('chat')}
                className="px-4 py-2 text-xs font-medium text-slate-400 hover:text-slate-200 bg-slate-800/40 hover:bg-slate-800 rounded-xl transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-5 py-2 text-xs font-semibold text-slate-950 bg-violet-400 hover:bg-violet-300 disabled:opacity-50 rounded-xl transition"
              >
                {saving ? 'Saving...' : 'Save AI Settings'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
