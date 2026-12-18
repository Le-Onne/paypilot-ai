import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { api } from '../api/client'
import type { Engine, InvestigationResult } from '../api/types'
import { AnswerKey } from '../components/AnswerKey'
import { CategoryBadge } from '../components/Badges'
import { CitationPanel } from '../components/CitationPanel'
import { LogTimeline } from '../components/LogTimeline'
import { ReportView } from '../components/ReportView'
import { FollowUpChat } from '../components/FollowUpChat'
import { EmptyState, ErrorNotice, SkeletonLines, Spinner } from '../components/States'
import { TransactionCard } from '../components/TransactionCard'
import { ToolTrail, WorkflowPath } from '../components/WorkflowPath'
import { citedLogSequences } from '../lib/citations'
import { formatNumber, humanize } from '../lib/format'
import { useInvestigations } from '../lib/investigations'
import { useSystem } from '../lib/system'
import { useAsync } from '../lib/useAsync'

const ID_PATTERN = /^TXN-\d{4}-\d{3,}$/i

export function InvestigatePage() {
  const { transactionId } = useParams()
  const [params, setParams] = useSearchParams()
  const system = useSystem()
  const engine: Engine = (params.get('engine') as Engine | null) ?? system.data?.default_engine ?? 'workflow'
  const setEngine = (next: Engine) =>
    setParams((p) => {
      p.set('engine', next)
      return p
    })

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Investigate a payment</h1>
          <p>Enter a transaction ID. PayPilot reads its record and logs, retrieves the right runbooks, and explains why it failed, citing every claim.</p>
        </div>
      </div>
      <div className="stack">
        <SearchCard key={`search-${transactionId ?? ''}`} initialId={transactionId ?? ''} engine={engine} onEngineChange={setEngine} />
        {transactionId ? <InvestigationView key={`view-${transactionId}`} transactionId={transactionId.toUpperCase()} engine={engine} /> : <StartHere />}
      </div>
    </>
  )
}

function SearchCard({ initialId, engine, onEngineChange }: { initialId: string; engine: Engine; onEngineChange: (e: Engine) => void }) {
  const [value, setValue] = useState(initialId)
  const navigate = useNavigate()
  const store = useInvestigations()
  const valid = ID_PATTERN.test(value.trim())
  const running = valid && store.get(value.trim(), engine)?.running

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const id = value.trim().toUpperCase()
    if (!ID_PATTERN.test(id)) return
    navigate(`/investigate/${id}?engine=${engine}`)
    // Submitting the form is an explicit request to run, unless a result is already here.
    if (!store.get(id, engine)?.result && !store.get(id, engine)?.running) void store.run(id, engine)
  }

  return (
    <form className="card hero" onSubmit={submit} style={{ padding: 20 }}>
      <div className="search-row">
        <label htmlFor="txn-id" className="visually-hidden">Transaction ID</label>
        <input
          id="txn-id"
          className="input large"
          placeholder="TXN-2026-001"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={value !== '' && !valid}
        />
        <div className="segmented" role="group" aria-label="Investigation engine">
          {(['workflow', 'agent'] as Engine[]).map((e) => (
            <button key={e} type="button" aria-pressed={engine === e} onClick={() => onEngineChange(e)}
              title={e === 'workflow' ? 'LangGraph workflow: code runs fixed steps, the LLM only analyses' : 'Tool-calling agent: the LLM decides every step'}>
              {e === 'workflow' ? 'Workflow' : 'Agent'}
            </button>
          ))}
        </div>
        <button type="submit" className="btn primary large" disabled={!valid || !!running}>
          {running ? <span className="spinner" aria-hidden /> : null}
          Investigate
        </button>
      </div>
      {value !== '' && !valid && <p className="subtle">Transaction IDs look like TXN-2026-001.</p>}
    </form>
  )
}

function StartHere() {
  const store = useInvestigations()
  const examples = useAsync(() => api.listTransactions({ limit: 200 }), [])
  // One example per kind of failure, so the chips show the range of what PayPilot handles.
  const picks = useMemo(() => {
    const seen = new Set<string>()
    // Failures first, the approved example last.
    const items = [...(examples.data?.items ?? [])].sort((a, b) => Number(a.status === 'APPROVED') - Number(b.status === 'APPROVED'))
    return items.filter((t) => {
      const key = t.response_category ?? t.status
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
  }, [examples.data])

  return (
    <div className="grid grid-report">
      <section className="card">
        <header className="card-header">
          <h2>Try one of these</h2>
          <span className="count">one per kind of failure</span>
        </header>
        <div className="card-body">
          {examples.loading && <SkeletonLines />}
          {examples.error && <ErrorNotice title="Could not load transactions" error={examples.error} />}
          <ul className="list">
            {picks.map((t) => (
              <li key={t.transaction_id}>
                <span className="text">
                  <Link to={`/investigate/${t.transaction_id}`} className="mono">{t.transaction_id}</Link>
                  <span className="muted"> · {t.merchant_name} · {t.response_code ? `${t.response_code} ${t.response_description}` : 'no response code'}</span>
                </span>
                <span className="meta"><CategoryBadge category={t.response_category} /></span>
              </li>
            ))}
          </ul>
          {!examples.loading && (
            <p className="subtle" style={{ marginTop: 12 }}>
              Or browse all of them on the <Link to="/transactions">Transactions</Link> page.
            </p>
          )}
        </div>
      </section>
      <section className="card">
        <header className="card-header"><h2>Recent investigations</h2></header>
        {store.history.length === 0 ? (
          <p className="card-body muted">None yet in this browser tab.</p>
        ) : (
          <ul className="list">
            {store.history.slice(0, 8).map((h) => (
              <li key={`${h.transactionId}|${h.engine}`}>
                <span className="text">
                  <Link to={`/investigate/${h.transactionId}?engine=${h.engine}`} className="mono">{h.transactionId}</Link>
                  <span className="subtle"> · {h.engine}</span>
                </span>
                <span className="meta"><CategoryBadge category={h.category} /></span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function InvestigationView({ transactionId, engine }: { transactionId: string; engine: Engine }) {
  const store = useInvestigations()
  const system = useSystem()
  const entry = store.get(transactionId, engine)
  const transaction = useAsync(() => api.getTransaction(transactionId), [transactionId])
  const logs = useAsync(() => api.getTransactionLogs(transactionId), [transactionId])
  const [open, setOpen] = useState<{ citation: string; warning?: string } | null>(null)
  const closePanel = useCallback(() => setOpen(null), [])

  if (transaction.error) {
    return <ErrorNotice title={`Can't load ${transactionId}`} error={transaction.error} />
  }

  const run = () => void store.run(transactionId, engine)
  const result = entry?.result
  const offline = system.data?.offline_mode
  const openCitation = (citation: string, warning?: string) =>
    setOpen({ citation, warning: warning ?? result?.citation_warnings.find((w) => w.includes(`'${citation}'`)) })

  return (
    <>
      {transaction.data ? (
        <TransactionCard
          transaction={transaction.data}
          actions={
            result && !entry?.running ? (
              <button type="button" className="btn" onClick={run} title="Run the investigation again">↻ Run again</button>
            ) : null
          }
        />
      ) : (
        <div className="card card-body"><SkeletonLines /></div>
      )}

      {entry?.running && <RunningCard engine={engine} startedAt={entry.startedAt} />}

      {!entry?.running && entry?.error && (
        <ErrorNotice title="The investigation failed" error={entry.error}>
          <button type="button" className="btn small" onClick={run} style={{ marginTop: 8 }}>Try again</button>
        </ErrorNotice>
      )}

      {!entry && transaction.data && (
        <section className="card">
          <EmptyState title="Ready to investigate">
            <p>
              {offline
                ? 'Offline demo mode: a rule-based stand-in writes the report. Free and instant, but not real AI.'
                : `This calls ${system.data?.llm_model ?? 'the LLM'} through the ${engine} engine. It usually takes 20 to 90 seconds and costs a few cents.`}
            </p>
            <button type="button" className="btn primary large" style={{ marginTop: 16 }} onClick={run}>
              Run investigation
            </button>
          </EmptyState>
        </section>
      )}

      {result && !entry?.running && (
        <ResultView
          result={result}
          seconds={entry.finishedAt && entry.startedAt ? (entry.finishedAt - entry.startedAt) / 1000 : undefined}
          logs={logs}
          onOpenCitation={openCitation}
          selected={open?.citation ?? null}
          chat={
            <FollowUpChat transactionId={transactionId} engine={engine} report={result.report} offline={offline} onOpenCitation={openCitation} />
          }
        />
      )}

      {open && (
        <CitationPanel
          citation={open.citation}
          transaction={transaction.data}
          logs={logs.data?.logs}
          warning={open.warning}
          onClose={closePanel}
        />
      )}
    </>
  )
}

function RunningCard({ engine, startedAt }: { engine: Engine; startedAt?: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(timer)
  }, [])
  const seconds = startedAt ? Math.max(0, Math.floor((now - startedAt) / 1000)) : 0
  const steps =
    engine === 'workflow'
      ? ['Fetch the transaction and its logs', 'Classify the failure (rules)', 'Retrieve the matching docs', 'LLM analysis with citations', 'Check citations and consistency']
      : ['The model looks up the transaction and logs', 'It searches the documentation', 'It submits a structured report', 'Citations are checked']

  return (
    <section className="card" aria-live="polite">
      <div className="card-body stack">
        <div className="row">
          <Spinner label={`Investigating with the ${engine} engine…`} />
          <span className="spacer" />
          <span className="subtle mono">{seconds}s</span>
        </div>
        <ul className="running-steps">
          {steps.map((s) => (
            <li key={s}><span className="tick" aria-hidden>·</span>{s}</li>
          ))}
        </ul>
        <p className="subtle">These steps run on the server. You can leave this page; the result is kept for this tab.</p>
      </div>
    </section>
  )
}

function ResultView({
  result,
  seconds,
  logs,
  onOpenCitation,
  selected,
  chat,
}: {
  chat: React.ReactNode
  result: InvestigationResult
  seconds?: number
  logs: ReturnType<typeof useAsync<import('../api/types').TransactionLogs>>
  onOpenCitation: (c: string) => void
  selected: string | null
}) {
  const r = result.report
  const cited = citedLogSequences([...r.facts.map((f) => f.citation), ...r.evidence.map((e) => e.citation)])
  const selectedLog = selected?.startsWith('log:') ? Number.parseInt(selected.slice(4), 10) : null

  return (
    <div className="grid grid-report">
      <div className="stack">
        {result.citation_warnings.length > 0 && (
          <div className="notice warn" role="alert">
            <span className="icon" aria-hidden>⚠</span>
            <div>
              <strong>{result.citation_warnings.length} citation {result.citation_warnings.length === 1 ? 'problem' : 'problems'}</strong>
              <p className="muted">These citations don't point at data the model was given. Treat those claims with care.</p>
              <ul>{result.citation_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </div>
          </div>
        )}
        <ReportView report={r} warnings={result.citation_warnings} selected={selected} onOpenCitation={(c) => onOpenCitation(c)} />
        {chat}
        <section className="card">
          <header className="card-header">
            <h2>Processing log</h2>
            <span className="count">{logs.data ? `${logs.data.count} lines · ${cited.size} cited` : ''}</span>
          </header>
          {logs.error ? (
            <div className="card-body"><ErrorNotice error={logs.error} /></div>
          ) : logs.data ? (
            <LogTimeline logs={logs.data.logs} cited={cited} focus={selectedLog} />
          ) : (
            <div className="card-body"><SkeletonLines /></div>
          )}
        </section>
      </div>

      <aside className="stack">
        <section className="card">
          <header className="card-header">
            <h2>{result.workflow ? 'Workflow path' : 'Agent tool calls'}</h2>
            <span className="count">{result.engine}</span>
          </header>
          <div className="card-body">
            {result.workflow ? <WorkflowPath trace={result.workflow} /> : <ToolTrail calls={result.tool_calls} />}
          </div>
        </section>

        <AnswerKey transactionId={result.transaction_id} report={r} />

        <section className="card">
          <header className="card-header"><h2>Run details</h2></header>
          <dl className="card-body kv" style={{ gridTemplateColumns: '1fr 1fr' }}>
            <div><dt>Model</dt><dd className="mono">{result.model}</dd></div>
            <div><dt>Engine</dt><dd>{humanize(result.engine)}</dd></div>
            <div><dt>LLM turns</dt><dd>{result.llm_turns}</dd></div>
            <div><dt>Tool calls</dt><dd>{result.tool_calls.length}</dd></div>
            <div><dt>Input tokens</dt><dd>{formatNumber(result.input_tokens)}</dd></div>
            <div><dt>Output tokens</dt><dd>{formatNumber(result.output_tokens)}</dd></div>
            {seconds !== undefined && <div><dt>Time</dt><dd>{seconds.toFixed(1)}s</dd></div>}
          </dl>
          {result.workflow && result.tool_calls.length > 0 && (
            <details className="collapsible" style={{ borderTop: '1px solid var(--border)' }}>
              <summary>Tool calls during analysis</summary>
              <div className="card-body"><ToolTrail calls={result.tool_calls} /></div>
            </details>
          )}
        </section>
      </aside>
    </div>
  )
}
