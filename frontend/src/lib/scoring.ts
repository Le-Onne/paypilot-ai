// The same key-point check the Phase 5 evaluation uses (backend/app/evaluation/metrics.py),
// so the dashboard's "answer key" panel agrees with the eval numbers.

import type { EvalScenario, InvestigationReport } from '../api/types'

/** The parts of a report that make claims (uncertainties are left out on purpose, as in metrics.py). */
export function reportText(report: InvestigationReport): string {
  return [
    report.summary,
    report.probable_cause.summary,
    report.probable_cause.explanation,
    ...report.facts.map((f) => f.statement),
    ...report.evidence.map((e) => e.claim),
    ...report.recommended_actions.map((a) => a.action),
  ].join('\n')
}

/** A key point is made when, for every phrase group, at least one phrase appears (case-insensitive). */
export function keyPointFound(match: string[][], text: string): boolean {
  const lower = text.toLowerCase()
  return match.every((group) => group.some((phrase) => lower.includes(phrase.toLowerCase())))
}

export interface Score {
  categoryCorrect: boolean
  points: { point: string; found: boolean }[]
  causeCorrect: boolean
}

export function scoreReport(report: InvestigationReport, scenario: EvalScenario): Score {
  const text = reportText(report)
  const points = scenario.expected.key_points.map((k) => ({ point: k.point, found: keyPointFound(k.match, text) }))
  const categoryCorrect = report.probable_cause.category === scenario.expected.category
  return { categoryCorrect, points, causeCorrect: categoryCorrect && points.every((p) => p.found) }
}
