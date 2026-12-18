import { Fragment } from 'react'
import { api } from '../api/client'
import type { ToolCallRecord, WorkflowGraph, WorkflowTrace } from '../api/types'
import { layoutRows, type Row } from '../lib/workflowLayout'
import { humanize } from '../lib/format'
import { useAsync } from '../lib/useAsync'

// Used if /investigations/graph can't be loaded: the Phase 4 graph's shape.
const FALLBACK_GRAPH: WorkflowGraph = {
  nodes: [
    { id: '__start__', kind: 'start' },
    { id: 'fetch_transaction', kind: 'step' },
    { id: 'fetch_logs', kind: 'step' },
    { id: 'classify_failure', kind: 'step' },
    ...['issuer_decline_docs', 'network_system_docs', 'gateway_docs', 'authentication_docs', 'approved_docs', 'general_docs'].map(
      (id) => ({ id, kind: 'retrieval' as const }),
    ),
    { id: 'analyze', kind: 'llm' },
    { id: 'check_report', kind: 'step' },
    { id: '__end__', kind: 'end' },
  ],
  edges: [],
}

const NODE_NOTES: Record<string, string> = {
  fetch_transaction: 'code',
  fetch_logs: 'code',
  classify_failure: 'rules',
  analyze: 'LLM',
  check_report: 'code',
}

/** The LangGraph workflow, with the nodes this investigation visited highlighted. */
export function WorkflowPath({ trace }: { trace: WorkflowTrace }) {
  const { data } = useAsync(() => api.workflowGraph(), [])
  const graph = data ?? FALLBACK_GRAPH
  const visited = new Set(['__start__', ...trace.path, ...(trace.path.includes('check_report') ? ['__end__'] : [])])
  const rows = layoutRows(graph)
  const isOn = (row: Row) => (row.kind === 'single' ? visited.has(row.id) : row.ids.some((id) => visited.has(id)))

  return (
    <div className="stack">
      <div className="flow" aria-label="Workflow graph">
        {rows.map((row, i) => (
          <Fragment key={row.kind === 'single' ? row.id : 'branches'}>
            {i > 0 && <div className={`flow-arrow ${isOn(row) && isOn(rows[i - 1]) ? 'on' : ''}`} aria-hidden />}
            {row.kind === 'single' ? (
              <div className="flow-row">
                <Node id={row.id} kind={row.nodeKind} visited={visited.has(row.id)} />
              </div>
            ) : (
              <div className="flow-row flow-branches">
                {row.ids.map((id) => (
                  <Node key={id} id={id} kind="retrieval" visited={visited.has(id)} />
                ))}
              </div>
            )}
            {row.kind === 'single' && row.id === 'check_report' && (
              <div className={`flow-loop ${trace.attempts > 1 ? 'on' : ''}`}>
                ↺ {trace.attempts > 1 ? `revised: ${trace.attempts} analysis attempts` : 'passed the checks first time'}
              </div>
            )}
          </Fragment>
        ))}
      </div>
      <dl className="kv" style={{ gridTemplateColumns: '1fr 1fr' }}>
        <div>
          <dt>Classified as</dt>
          <dd>{humanize(trace.failure_type)}</dd>
        </div>
        <div>
          <dt>Stopped at</dt>
          <dd>{trace.failure_point ? humanize(trace.failure_point) : '—'}</dd>
        </div>
        <div>
          <dt>Retrieval branch</dt>
          <dd className="mono">{trace.branch}</dd>
        </div>
        <div>
          <dt>Attempts</dt>
          <dd>{trace.attempts}</dd>
        </div>
      </dl>
      {trace.unresolved_issues.length > 0 && (
        <div className="notice warn">
          <span className="icon" aria-hidden>⚠</span>
          <div>
            <strong>Checks still failing after the last attempt</strong>
            <ul>
              {trace.unresolved_issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  )
}

function Node({ id, kind, visited }: { id: string; kind: string; visited: boolean }) {
  const terminal = kind === 'start' || kind === 'end'
  const label = terminal ? (kind === 'start' ? 'Start' : 'End') : id
  const note = NODE_NOTES[id]
  return (
    <span
      className={`node ${terminal ? 'terminal' : ''} ${kind} ${visited ? 'visited' : ''}`}
      title={visited ? `${id}: visited` : `${id}: not visited`}
    >
      {label}
      {note && <span className="tag">{note}</span>}
      <span className="visually-hidden">{visited ? '(visited)' : '(skipped)'}</span>
    </span>
  )
}

/** For the agent engine (no graph): the model's own sequence of tool calls. */
export function ToolTrail({ calls }: { calls: ToolCallRecord[] }) {
  if (calls.length === 0) return <p className="muted">No tool calls.</p>
  return (
    <ol className="trail">
      {calls.map((call, i) => (
        <li key={i}>
          <div style={{ minWidth: 0 }}>
            <code style={{ color: call.is_error ? 'var(--bad)' : undefined }}>{call.name}</code>
            {call.is_error && <span className="badge bad" style={{ marginLeft: 6 }}>error</span>}
            {Object.keys(call.arguments).length > 0 && call.name !== 'submit_report' && (
              <div className="args">
                {Object.entries(call.arguments)
                  .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
                  .join('  ')}
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}
