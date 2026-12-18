"""Score one report against its answer key, with plain code (free and repeatable).

    category_correct   probable_cause.category equals the expected category
    key points         which of the must-say points the report makes (phrase matching)
    cause_correct      category correct AND every key point made: our "probable-cause accuracy"
    citation validity  share of citations that point at something the system was really shown
    evidence recall    share of the key log events that the report cites (log:<n>)
    doc grounding      does the report cite at least one chunk from an expected document?

Phrase matching is crude: it can miss a correct answer worded differently, and
it can't tell "insufficient funds" from "not insufficient funds". It is cheap,
transparent and the same on every run. The optional LLM judge (judge.py)
complements it with a reading of the meaning.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.ai.report import InvestigationReport
from app.evaluation.dataset import Expected

# check_citations() writes warnings like: evidence citation 'log:99': no such log line was returned
BAD_CITATION = re.compile(r"^(?:fact|evidence|action) citation (['\"])(.*?)\1: ")


class ReportScore(BaseModel):
    category_correct: bool
    key_points_hit: int
    key_points_total: int
    missed_points: list[str]
    cause_correct: bool
    citations_total: int
    citations_invalid: int
    evidence_recall: float | None  # None when the scenario lists no key events
    doc_grounded: bool | None  # None when no document is expected (e.g. approved payments)

    @property
    def citation_validity(self) -> float | None:
        if self.citations_total == 0:
            return None
        return 1 - self.citations_invalid / self.citations_total


def report_text(report: InvestigationReport) -> str:
    """The parts of the report that make claims. Uncertainties are left out on purpose:
    "we can't tell whether stand-in was used" must not count as saying it was."""
    parts = [report.summary, report.probable_cause.summary, report.probable_cause.explanation]
    parts += [f.statement for f in report.facts]
    parts += [e.claim for e in report.evidence]
    parts += [a.action for a in report.recommended_actions]
    return "\n".join(parts)


def citations_of(report: InvestigationReport) -> list[str]:
    cited = [f.citation for f in report.facts] + [e.citation for e in report.evidence]
    cited += [a.citation for a in report.recommended_actions if a.citation.strip()]
    return [c.strip() for c in cited]


def invalid_citations(citation_warnings: list[str]) -> set[str]:
    """The citation strings that check_citations flagged."""
    bad = set()
    for warning in citation_warnings:
        match = BAD_CITATION.match(warning)
        if match:
            bad.add(match.group(2).strip())
    return bad


def score_report(
    report: InvestigationReport,
    expected: Expected,
    log_lines: list[dict],
    citation_warnings: list[str],
) -> ReportScore:
    """`log_lines`: the transaction's log as dicts with at least `sequence` and `event`."""
    category_correct = report.probable_cause.category == expected.category

    text = report_text(report)
    missed = [kp.point for kp in expected.key_points if not kp.found_in(text)]
    hit = len(expected.key_points) - len(missed)

    cited = citations_of(report)
    bad = invalid_citations(citation_warnings)
    invalid = sum(1 for c in cited if c in bad)
    valid = [c for c in cited if c not in bad]

    # Evidence recall: which key events (e.g. ISSUER_RESPONSE) have at least one of their log lines cited?
    cited_lines = {int(c.split(":", 1)[1]) for c in valid if c.startswith("log:") and c[4:].isdigit()}
    evidence_recall = None
    if expected.evidence_events:
        found = 0
        for event in expected.evidence_events:
            sequences = {line["sequence"] for line in log_lines if line["event"] == event}
            if sequences & cited_lines:
                found += 1
        evidence_recall = found / len(expected.evidence_events)

    doc_grounded = None
    if expected.expected_docs:
        cited_docs = {c[4:].split("::", 1)[0] for c in valid if c.startswith("doc:")}
        doc_grounded = bool(cited_docs & set(expected.expected_docs))

    return ReportScore(
        category_correct=category_correct,
        key_points_hit=hit,
        key_points_total=len(expected.key_points),
        missed_points=missed,
        cause_correct=category_correct and not missed,
        citations_total=len(cited),
        citations_invalid=invalid,
        evidence_recall=evidence_recall,
        doc_grounded=doc_grounded,
    )
