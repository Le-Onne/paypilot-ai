import type { InvestigationReport } from '../api/types'
import { isFlagged } from '../lib/citations'
import { OWNER_LABELS } from '../lib/format'
import { CategoryBadge, ConfidenceMeter } from './Badges'
import { CitationChip } from './CitationChip'

interface Props {
  report: InvestigationReport
  warnings: string[]
  selected: string | null
  onOpenCitation: (citation: string) => void
}

/** The structured report: probable cause, summary, facts, evidence, actions, uncertainties. */
export function ReportView({ report, warnings, selected, onOpenCitation }: Props) {
  const chip = (citation: string) =>
    citation.trim() ? (
      <CitationChip
        citation={citation}
        flagged={isFlagged(citation, warnings)}
        selected={selected === citation}
        onOpen={onOpenCitation}
      />
    ) : null
  const cause = report.probable_cause

  return (
    <div className="stack">
      <section className="card" aria-labelledby="cause-heading">
        <div className="card-body cause">
          <div className="row">
            <span className="label" id="cause-heading">Probable cause</span>
            <CategoryBadge category={cause.category} />
            <span className="spacer" />
            <ConfidenceMeter confidence={cause.confidence} />
          </div>
          <p className="cause-title">{cause.summary}</p>
          <p className="explanation">{cause.explanation}</p>
          <div className="summary-callout">
            <span className="label">For the merchant</span>
            <p>{report.summary}</p>
          </div>
        </div>
      </section>

      <Section title="Evidence" count={report.evidence.length} empty="No evidence was given.">
        {report.evidence.map((e, i) => (
          <li key={i}>
            <span className="index">{i + 1}</span>
            <span className="text">{e.claim}</span>
            <span className="meta">{chip(e.citation)}</span>
          </li>
        ))}
      </Section>

      <Section title="Facts" count={report.facts.length} empty="No facts were listed.">
        {report.facts.map((f, i) => (
          <li key={i}>
            <span className="text">{f.statement}</span>
            <span className="meta">{chip(f.citation)}</span>
          </li>
        ))}
      </Section>

      <Section title="Recommended actions" count={report.recommended_actions.length} empty="No actions recommended.">
        {report.recommended_actions.map((a, i) => (
          <li key={i}>
            <span className="index">{i + 1}</span>
            <span className="text">{a.action}</span>
            <span className="meta">
              <span className="badge info">{OWNER_LABELS[a.owner] ?? a.owner}</span>
              {chip(a.citation)}
            </span>
          </li>
        ))}
      </Section>

      <Section title="Uncertainties" count={report.uncertainties.length} empty="The model reported no open questions.">
        {report.uncertainties.map((u, i) => (
          <li key={i}>
            <span className="text muted">{u}</span>
          </li>
        ))}
      </Section>
    </div>
  )
}

function Section({ title, count, empty, children }: { title: string; count: number; empty: string; children: React.ReactNode }) {
  return (
    <section className="card">
      <header className="card-header">
        <h2>{title}</h2>
        <span className="count">{count}</span>
      </header>
      {count === 0 ? <p className="card-body muted">{empty}</p> : <ul className="list">{children}</ul>}
    </section>
  )
}
