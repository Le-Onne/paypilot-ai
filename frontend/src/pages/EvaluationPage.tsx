import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api } from '../api/client'
import type { CsvRow, EvalRunDetail } from '../api/types'
import { CategoryBadge } from '../components/Badges'
import { EmptyState, ErrorNotice, SkeletonLines } from '../components/States'
import { formatDateTime, formatPercent, formatUsd, SYSTEM_LABELS } from '../lib/format'
import { useAsync } from '../lib/useAsync'

// Share-of-runs metrics (0..1) from summary.csv, in the order the eval report lists them.
const METRICS: { key: string; label: string; help: string }[] = [
  { key: 'cause_accuracy', label: 'Probable-cause accuracy', help: 'Category right and every key point made' },
  { key: 'category_accuracy', label: 'Category accuracy', help: 'Failure category matches the answer key' },
  { key: 'key_point_recall', label: 'Key-point recall', help: 'Share of the expected points the report makes' },
  { key: 'citation_validity', label: 'Citation validity', help: 'Citations that point at data the system was shown' },
  { key: 'evidence_recall', label: 'Evidence recall', help: 'Key log lines the report cites' },
  { key: 'doc_grounding', label: 'Doc grounding', help: 'Reports citing a relevant document' },
  { key: 'judge_score', label: 'Judge score', help: 'LLM judge grade, scaled to 0-100%' },
]

const systemLabel = (s: unknown) => SYSTEM_LABELS[String(s)] ?? String(s)
const num = (v: unknown): number | null => (typeof v === 'number' ? v : null)

export function EvaluationPage() {
  const runs = useAsync(() => api.listEvalRuns(), [])
  const [params, setParams] = useSearchParams()
  const selected = params.get('run') ?? runs.data?.[0]?.run_id

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Evaluation</h1>
          <p>How well each system finds the real cause, on 40 labelled scenarios. Results come from <code>scripts/evaluate.py</code>.</p>
        </div>
        {runs.data && runs.data.length > 0 && (
          <div className="row">
            <label htmlFor="run" className="subtle">Run</label>
            <select id="run" className="select" value={selected} onChange={(e) => setParams({ run: e.target.value })}>
              {runs.data.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.started_at ? formatDateTime(r.started_at) : r.run_id} · {r.offline ? 'offline' : r.model} · {r.scenario_count ?? '?'} scenarios
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {runs.error && <ErrorNotice title="Could not list evaluation runs" error={runs.error} />}
      {runs.loading && <div className="card card-body"><SkeletonLines /></div>}
      {runs.data?.length === 0 && (
        <section className="card">
          <EmptyState title="No evaluation runs yet">
            <p>Run the evaluation once and its results appear here. The offline run is free and needs no API key:</p>
            <pre>{'.venv\\Scripts\\python.exe scripts\\evaluate.py --offline'}</pre>
            <p className="subtle" style={{ marginTop: 12 }}>
              A real run uses your Claude key and shows a cost estimate before it starts.
            </p>
          </EmptyState>
        </section>
      )}
      {selected && <RunView key={selected} runId={selected} />}
    </>
  )
}

function RunView({ runId }: { runId: string }) {
  const { data, error, loading } = useAsync(() => api.getEvalRun(runId), [runId])
  if (error) return <ErrorNotice title={`Could not load run ${runId}`} error={error} />
  if (loading || !data) return <div className="card card-body"><SkeletonLines count={5} /></div>
  return <RunDetail run={data} />
}

function RunDetail({ run }: { run: EvalRunDetail }) {
  const systems = run.summary.map((s) => String(s.system))
  const metrics = METRICS.filter((m) => run.summary.some((s) => num(s[m.key]) !== null))
  const best = [...run.summary].sort((a, b) => (num(b.cause_accuracy) ?? 0) - (num(a.cause_accuracy) ?? 0))[0]

  return (
    <div className="stack">
      {run.offline && (
        <div className="notice warn">
          <span className="icon" aria-hidden>⚠</span>
          <div>
            <strong>Offline run</strong>
            <p className="muted">A rule-based fake stood in for the model. These numbers test the pipeline, not the AI.</p>
          </div>
        </div>
      )}

      <div className="stat-tiles">
        <Stat label="Model" value={run.offline ? 'offline fake' : (run.model ?? 'n/a')} small />
        <Stat label="Scenarios" value={String(run.scenario_count ?? 'n/a')} />
        <Stat label="Systems compared" value={String(systems.length)} />
        {best && <Stat label={`Best cause accuracy · ${systemLabel(best.system)}`} value={formatPercent(num(best.cause_accuracy))} />}
        <Stat label="Total cost" value={formatUsd(run.spent_usd, 2)} />
      </div>

      <section className="card">
        <header className="card-header">
          <h2>Quality by system</h2>
          <span className="count">higher is better</span>
        </header>
        <div className="card-body metric-bars">
          {metrics.map((m) => (
            <figure key={m.key}>
              <figcaption title={m.help}>{m.label}</figcaption>
              {run.summary.map((s) => {
                const value = num(s[m.key])
                return (
                  <div key={String(s.system)} className="bar-row" title={`${systemLabel(s.system)}: ${formatPercent(value, 1)} (${m.help})`}>
                    <span className="name">{systemLabel(s.system)}</span>
                    <span className="track">
                      {value !== null && <span className="fill" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />}
                    </span>
                    <span className="value">{formatPercent(value)}</span>
                  </div>
                )
              })}
            </figure>
          ))}
        </div>
      </section>

      <section className="card">
        <header className="card-header"><h2>All metrics</h2><span className="count">summary.csv</span></header>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Metric</th>
                {systems.map((s) => <th key={s} className="num">{systemLabel(s)}</th>)}
              </tr>
            </thead>
            <tbody>
              {metrics.map((m) => (
                <tr key={m.key}>
                  <td>{m.label}</td>
                  {run.summary.map((s) => <td key={String(s.system)} className="num">{formatPercent(num(s[m.key]))}</td>)}
                </tr>
              ))}
              <SummaryRow label="Errors (no report)" rows={run.summary} fmt={(s) => `${s.errors ?? 0}/${s.runs ?? 0}`} />
              <SummaryRow label="Latency, median" rows={run.summary} fmt={(s) => `${(num(s.latency_median_s) ?? 0).toFixed(1)}s`} />
              <SummaryRow label="Model calls per run" rows={run.summary} fmt={(s) => (num(s.avg_llm_turns) ?? 0).toFixed(1)} />
              <SummaryRow label="Tokens per run (in / out)" rows={run.summary}
                fmt={(s) => `${Math.round(num(s.avg_input_tokens) ?? 0).toLocaleString()} / ${Math.round(num(s.avg_output_tokens) ?? 0).toLocaleString()}`} />
              <SummaryRow label="Cost per run" rows={run.summary} fmt={(s) => formatUsd(num(s.cost_per_run_usd))} />
            </tbody>
          </table>
        </div>
      </section>

      <ResultsTable results={run.results} systems={systems} />

      {run.report_markdown && (
        <details className="card collapsible">
          <summary>Full report (report.md)</summary>
          <pre className="markdown-pre">{run.report_markdown}</pre>
        </details>
      )}
    </div>
  )
}

function SummaryRow({ label, rows, fmt }: { label: string; rows: CsvRow[]; fmt: (row: CsvRow) => string }) {
  return (
    <tr>
      <td>{label}</td>
      {rows.map((s) => <td key={String(s.system)} className="num">{fmt(s)}</td>)}
    </tr>
  )
}

function Stat({ label, value, small }: { label: string; value: string; small?: boolean }) {
  return (
    <div className="card stat">
      <div className="label">{label}</div>
      <div className="value" style={small ? { fontSize: 15, fontFamily: 'var(--font-mono)', paddingTop: 6 } : undefined}>{value}</div>
    </div>
  )
}

function ResultsTable({ results, systems }: { results: CsvRow[]; systems: string[] }) {
  const [system, setSystem] = useState('')
  const [onlyWrong, setOnlyWrong] = useState(false)
  const rows = useMemo(
    () =>
      results.filter(
        (r) => (!system || r.system === system) && (!onlyWrong || r.error || !r.cause_correct || num(r.citations_invalid)),
      ),
    [results, system, onlyWrong],
  )

  return (
    <section className="card">
      <header className="card-header" style={{ flexWrap: 'wrap', gap: 12 }}>
        <h2>Per scenario</h2>
        <span className="count">{rows.length} of {results.length} runs</span>
        <span className="spacer" />
        <div className="segmented" role="group" aria-label="Filter by system">
          <button type="button" aria-pressed={system === ''} onClick={() => setSystem('')}>All</button>
          {systems.map((s) => (
            <button key={s} type="button" aria-pressed={system === s} onClick={() => setSystem(s)}>{systemLabel(s)}</button>
          ))}
        </div>
        <label className="row subtle" style={{ gap: 6 }}>
          <input type="checkbox" checked={onlyWrong} onChange={(e) => setOnlyWrong(e.target.checked)} />
          Only problems
        </label>
      </header>
      <div className="table-wrap" style={{ maxHeight: 560, overflowY: 'auto' }}>
        <table className="table">
          <thead>
            <tr>
              <th>Transaction</th>
              <th>System</th>
              <th>Flow</th>
              <th>Difficulty</th>
              <th>Expected</th>
              <th>Predicted</th>
              <th>Cause</th>
              <th className="num">Key points</th>
              <th className="num">Bad citations</th>
              <th className="num">Time</th>
              <th className="num">Cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.transaction_id}|${r.system}`}>
                <td className="mono" style={{ whiteSpace: 'nowrap' }}><Link to={`/investigate/${r.transaction_id}`}>{String(r.transaction_id)}</Link></td>
                <td style={{ whiteSpace: 'nowrap' }}>{systemLabel(r.system)}</td>
                <td className="muted">{String(r.flow ?? '')}</td>
                <td className="muted">{String(r.difficulty ?? '')}</td>
                <td><CategoryBadge category={r.expected_category as string} /></td>
                <td>{r.error ? <span className="badge bad" title={String(r.error)}>error</span> : <CategoryBadge category={r.predicted_category as string} />}</td>
                <td>
                  <span className={`badge ${r.cause_correct ? 'good' : 'bad'}`} title={r.missed_points ? `Missed: ${r.missed_points}` : undefined}>
                    {r.cause_correct ? '✓ right' : '✗ wrong'}
                  </span>
                </td>
                <td className="num">{r.key_points_hit ?? 0}/{r.key_points_total ?? 0}</td>
                <td className="num">{num(r.citations_invalid) ? <span style={{ color: 'var(--bad)', fontWeight: 600 }}>{String(r.citations_invalid)}</span> : '0'}</td>
                <td className="num">{(num(r.latency_s) ?? 0).toFixed(1)}s</td>
                <td className="num">{formatUsd(num(r.cost_usd))}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <EmptyState title="Nothing to show">No runs match these filters.</EmptyState>}
      </div>
    </section>
  )
}
