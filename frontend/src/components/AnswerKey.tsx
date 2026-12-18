import { api } from '../api/client'
import type { InvestigationReport } from '../api/types'
import { categoryLabel } from '../lib/format'
import { scoreReport } from '../lib/scoring'
import { useAsync } from '../lib/useAsync'

/**
 * Compare a live report with the evaluation set's answer key, when the
 * transaction has one. Uses the same scoring rule as the Phase 5 harness.
 */
export function AnswerKey({ transactionId, report }: { transactionId: string; report: InvestigationReport }) {
  const { data: scenario } = useAsync(() => api.getScenario(transactionId).catch(() => undefined), [transactionId])
  if (!scenario) return null
  const score = scoreReport(report, scenario)

  return (
    <details className="card collapsible">
      <summary style={{ flexWrap: 'wrap' }}>
        <span style={{ whiteSpace: 'nowrap' }}>Answer key</span>
        <span className={`badge ${score.causeCorrect ? 'good' : 'bad'}`}>
          {score.causeCorrect ? '✓ Matches' : '✗ Differs'}
        </span>
        <span className="subtle" style={{ fontWeight: 400, marginLeft: 'auto' }}>
          {scenario.expected.difficulty} · {scenario.flow}
        </span>
      </summary>
      <div className="card-body stack">
        <p className="subtle">
          This transaction is in the labelled evaluation set. The AI never sees this answer key; it is shown here
          to check the report the same way the evaluation does.
        </p>
        <dl className="kv" style={{ gridTemplateColumns: '1fr 1fr' }}>
          <div>
            <dt>Expected category</dt>
            <dd>{categoryLabel(scenario.expected.category)}</dd>
          </div>
          <div>
            <dt>Report says</dt>
            <dd>
              {categoryLabel(report.probable_cause.category)} {score.categoryCorrect ? '✓' : '✗'}
            </dd>
          </div>
        </dl>
        <div>
          <p className="label">Root cause</p>
          <p>{scenario.expected.root_cause}</p>
        </div>
        <div>
          <p className="label" style={{ marginBottom: 4 }}>Key points</p>
          <ul className="list card" style={{ boxShadow: 'none' }}>
            {score.points.map((p) => (
              <li key={p.point}>
                <span className="text">{p.point}</span>
                <span className={`badge ${p.found ? 'good' : 'bad'}`}>{p.found ? '✓ made' : '✗ missing'}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </details>
  )
}
