import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api } from '../api/client'
import type { ChatMessage, Engine, InvestigationReport } from '../api/types'
import { isFlagged } from '../lib/citations'
import { splitCitations } from '../lib/citedText'
import { CitationChip } from './CitationChip'

interface Turn {
  question: string
  answer?: string
  warnings?: string[]
  error?: string
  tokens?: number
}

interface Props {
  transactionId: string
  engine: Engine
  report: InvestigationReport
  offline?: boolean
  onOpenCitation: (citation: string, warning?: string) => void
}

const SUGGESTIONS = [
  'Can the merchant retry this payment?',
  'Was the cardholder charged?',
  'What should support tell the merchant?',
  'Where exactly did the payment stop?',
]

const storageKey = (id: string, engine: Engine) => `paypilot.chat.v1.${id}|${engine}`

function loadTurns(key: string): Turn[] {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? '[]') as Turn[]
  } catch {
    return []
  }
}

/**
 * Follow-up questions about the report. Each answer is written from the same
 * evidence (transaction, log, cited docs) and its citations are checked on the
 * server, exactly like the report's.
 */
export function FollowUpChat({ transactionId, engine, report, offline, onOpenCitation }: Props) {
  const key = storageKey(transactionId, engine)
  const [turns, setTurns] = useState<Turn[]>(() => loadTurns(key))
  const [draft, setDraft] = useState('')
  const busy = turns.some((t) => t.answer === undefined && !t.error)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(turns.filter((t) => t.answer !== undefined || t.error)))
    } catch {
      // storage unavailable: the chat still works for this page view
    }
  }, [key, turns])

  // Keep the newest answer in view, but don't jump to the chat when the page first loads.
  const seenTurns = useRef(turns.length)
  useEffect(() => {
    if (turns.length > seenTurns.current) endRef.current?.scrollIntoView?.({ block: 'nearest' })
    seenTurns.current = turns.length
  }, [turns.length])

  const ask = async (question: string) => {
    const q = question.trim()
    if (!q || busy) return
    // The server keeps no state: send the answered turns so far as the history.
    const history: ChatMessage[] = turns
      .filter((t) => t.answer !== undefined)
      .flatMap((t) => [
        { role: 'user' as const, content: t.question },
        { role: 'assistant' as const, content: t.answer! },
      ])
    const index = turns.length
    setTurns((prev) => [...prev, { question: q }])
    setDraft('')
    try {
      const result = await api.followUp(transactionId, report, history, q)
      setTurns((prev) => prev.map((t, i) => (i === index ? {
        ...t, answer: result.answer, warnings: result.citation_warnings, tokens: result.input_tokens + result.output_tokens,
      } : t)))
    } catch (error) {
      setTurns((prev) => prev.map((t, i) => (i === index ? { ...t, error: (error as Error).message } : t)))
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void ask(draft)
  }

  return (
    <section className="card" aria-labelledby="chat-heading">
      <header className="card-header">
        <h2 id="chat-heading">Ask a follow-up</h2>
        <span className="count">answered from the same evidence, citations checked</span>
        <span className="spacer" />
        {turns.length > 0 && !busy && (
          <button type="button" className="btn small ghost" onClick={() => setTurns([])}>Clear</button>
        )}
      </header>
      <div className="card-body stack">
        {turns.length === 0 && (
          <div className="examples">
            {SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="btn small" onClick={() => void ask(s)}>{s}</button>
            ))}
          </div>
        )}

        {turns.length > 0 && (
          <ol className="chat" aria-live="polite">
            {turns.map((t, i) => (
              <li key={i} className="chat-turn">
                <div className="bubble user">{t.question}</div>
                {t.answer !== undefined && (
                  <div className="bubble assistant">
                    {splitCitations(t.answer).map((part, j) =>
                      part.kind === 'text' ? (
                        <span key={j}>{part.text}</span>
                      ) : (
                        <CitationChip
                          key={j}
                          citation={part.citation}
                          flagged={isFlagged(part.citation, t.warnings ?? [])}
                          onOpen={(c) => onOpenCitation(c, t.warnings?.find((w) => w.includes(`'${c}'`)))}
                        />
                      ),
                    )}
                    {t.warnings && t.warnings.length > 0 && (
                      <p className="chat-warning">⚠ {t.warnings.length} citation{t.warnings.length === 1 ? '' : 's'} failed the check</p>
                    )}
                  </div>
                )}
                {t.answer === undefined && !t.error && (
                  <div className="bubble assistant muted row"><span className="spinner" aria-hidden /> Checking the evidence…</div>
                )}
                {t.error && <div className="bubble assistant error">Could not answer: {t.error}</div>}
              </li>
            ))}
          </ol>
        )}
        <div ref={endRef} />

        <form className="search-row" onSubmit={submit}>
          <label htmlFor="followup" className="visually-hidden">Follow-up question</label>
          <input
            id="followup"
            className="input"
            style={{ flex: 1, minWidth: 0 }}
            placeholder="Ask about this payment…"
            value={draft}
            maxLength={2000}
            onChange={(e) => setDraft(e.target.value)}
            disabled={busy}
          />
          <button type="submit" className="btn primary" disabled={busy || draft.trim().length < 2}>Ask</button>
        </form>
        <p className="subtle">
          {offline
            ? 'Offline demo mode: answers come from a rule-based stand-in, not a real model.'
            : 'Each question calls the model once or twice (about a cent).'}
        </p>
      </div>
    </section>
  )
}
