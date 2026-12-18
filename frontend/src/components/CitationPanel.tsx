import { useEffect } from 'react'
import { api } from '../api/client'
import type { LogLine, Transaction } from '../api/types'
import { parseCitation, transactionField } from '../lib/citations'
import { formatDateTime, humanize } from '../lib/format'
import { useAsync } from '../lib/useAsync'
import { ErrorNotice, Spinner } from './States'

interface Props {
  citation: string
  transaction?: Transaction
  logs?: LogLine[]
  warning?: string
  onClose: () => void
}

/** Side panel showing what a citation points at: a log line, a transaction field or a doc chunk. */
export function CitationPanel({ citation, transaction, logs, warning, onClose }: Props) {
  const parsed = parseCitation(citation)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const title =
    parsed?.kind === 'log' ? 'Log line' : parsed?.kind === 'doc' ? 'Documentation' : parsed?.kind === 'transaction' ? 'Transaction field' : 'Citation'

  return (
    <>
      <div className="panel-backdrop" onClick={onClose} />
      <aside className="panel" role="dialog" aria-modal="true" aria-label={`${title}: ${citation}`}>
        <header className="panel-header">
          <div className="stack" style={{ gap: 4, flex: 1, minWidth: 0 }}>
            <span className="label">{title}</span>
            <code style={{ overflowWrap: 'anywhere' }}>{citation}</code>
          </div>
          <button type="button" className="btn small ghost" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </header>
        <div className="panel-body stack">
          {warning && (
            <div className="notice bad">
              <span className="icon" aria-hidden>⚠</span>
              <div>
                <strong>Failed the citation check</strong>
                <p className="muted">{warning}</p>
              </div>
            </div>
          )}
          {parsed?.kind === 'log' && <LogDetail sequence={parsed.sequence} logs={logs} />}
          {parsed?.kind === 'transaction' && <FieldDetail path={parsed.ref} transaction={transaction} />}
          {parsed?.kind === 'doc' && <DocDetail chunkId={parsed.ref} />}
          {parsed?.kind === 'invalid' && (
            <p className="muted">
              This citation is not in a known format (<code>transaction:&lt;field&gt;</code>,{' '}
              <code>log:&lt;n&gt;</code> or <code>doc:&lt;chunk_id&gt;</code>).
            </p>
          )}
        </div>
      </aside>
    </>
  )
}

function LogDetail({ sequence, logs }: { sequence: number; logs?: LogLine[] }) {
  if (!logs) return <Spinner />
  const line = logs.find((l) => l.sequence === sequence)
  if (!line) return <p className="muted">The transaction has no log line {sequence}.</p>
  const neighbours = logs.filter((l) => Math.abs(l.sequence - sequence) <= 2)
  return (
    <>
      <dl className="kv">
        <div>
          <dt>Time</dt>
          <dd>{formatDateTime(line.logged_at)}</dd>
        </div>
        <div>
          <dt>Component</dt>
          <dd>{humanize(line.component)}</dd>
        </div>
        <div>
          <dt>Level</dt>
          <dd>{line.level}</dd>
        </div>
        <div>
          <dt>Event</dt>
          <dd className="mono">{line.event}</dd>
        </div>
      </dl>
      <div className="doc-text">{line.message}</div>
      <div>
        <p className="label" style={{ marginBottom: 6 }}>Context</p>
        <ol className="timeline card" style={{ overflow: 'hidden' }}>
          {neighbours.map((l) => (
            <li key={l.sequence} className={l.sequence === sequence ? 'cited' : ''} style={{ gridTemplateColumns: '24px 1fr' }}>
              <span className="seq">{l.sequence}</span>
              <span>{l.message}</span>
            </li>
          ))}
        </ol>
      </div>
      <a href={`#log-${sequence}`} className="subtle">Jump to it in the full log ↓</a>
    </>
  )
}

function FieldDetail({ path, transaction }: { path: string; transaction?: Transaction }) {
  if (!transaction) return <Spinner />
  const value = transactionField(transaction, path)
  if (value === undefined) return <p className="muted">The transaction has no field “{path}”.</p>
  return (
    <>
      <p className="muted">{humanize(path.replace(/\./g, '_'))}</p>
      <div className="doc-text mono">{typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)}</div>
    </>
  )
}

function DocDetail({ chunkId }: { chunkId: string }) {
  const { data, error, loading } = useAsync(() => api.getChunk(chunkId), [chunkId])
  if (loading) return <Spinner label="Loading the document…" />
  if (error) return <ErrorNotice title="Could not load this chunk" error={error} />
  if (!data) return null
  return (
    <>
      <div className="stack" style={{ gap: 4 }}>
        <h3>{data.title}</h3>
        <p className="muted">{data.section}</p>
        <div className="row">
          <span className="badge">{humanize(data.category)}</span>
          {data.codes.map((c) => (
            <span key={c} className="badge info">{c}</span>
          ))}
        </div>
      </div>
      <div className="doc-text">{unwrapMarkdown(data.text)}</div>
      <p className="subtle">Source: {data.source}</p>
    </>
  )
}

/** The docs are Markdown with hard-wrapped lines: join wrapped lines back into paragraphs, drop ** markers. */
function unwrapMarkdown(text: string): string {
  return text
    .replace(/\*\*/g, '')
    .replace(/([^\n])\n(?!\n|\s*[-*] |\s*\d+\. |#)/g, '$1 ')
}
