"""Run every (scenario, system) pair, score it, and collect one record per run.

    for each scenario:
        for each system:
            run it -> report (or an error) + tokens + time
            score it with code (metrics.py), and optionally with the judge (judge.py)

A failed run (the model never submitted a report, an API error...) is kept
as a record with `error` set and counts as wrong: a system that crashes is
not a good system. Only a missing API key stops the whole run.

Spending guard: before each investigation the runner checks the money
spent so far against `max_cost_usd` and stops cleanly if it is reached,
keeping everything done up to then.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.investigator import InvestigationError
from app.ai.llm import LLMClient, LLMError
from app.ai.tools import format_logs, format_transaction
from app.api.schemas import TransactionLogOut
from app.config import Settings
from app.evaluation.dataset import EvalScenario
from app.evaluation.judge import judge_report
from app.evaluation.metrics import score_report
from app.evaluation.pricing import cost_usd
from app.evaluation.systems import run_system
from app.services import log_service, transaction_service


class EvalRecord(BaseModel):
    """One row of results.csv: one system on one scenario."""

    transaction_id: str
    system: str
    flow: str
    difficulty: str
    expected_category: str
    predicted_category: str | None = None
    confidence: str | None = None
    error: str | None = None
    # code-based scores (see metrics.py)
    category_correct: bool = False
    cause_correct: bool = False
    key_points_hit: int = 0
    key_points_total: int = 0
    missed_points: list[str] = []
    citations_total: int = 0
    citations_invalid: int = 0
    evidence_recall: float | None = None
    doc_grounded: bool | None = None
    # optional LLM judge
    judge_score: int | None = None
    judge_unsupported_claims: list[str] = []
    judge_reasoning: str | None = None
    # cost and speed
    latency_s: float = 0.0
    llm_turns: int = 0
    tool_calls: int = 0
    attempts: int | None = None  # workflow only: analysis attempts
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    judge_cost_usd: float | None = None
    # the full report, for reading the failures afterwards (saved to reports.jsonl, not the CSV)
    report: dict | None = None


@dataclass
class EvalRun:
    records: list[EvalRecord] = field(default_factory=list)
    stopped_early: str | None = None  # why the run stopped before the end, if it did

    @property
    def spent_usd(self) -> float:
        return sum((r.cost_usd or 0) + (r.judge_cost_usd or 0) for r in self.records)


def run_evaluation(
    scenarios: list[EvalScenario],
    systems: list[str],
    llm: LLMClient,
    db: Session,
    collection: Collection,
    settings: Settings,
    judge_llm: LLMClient | None = None,
    max_cost_usd: float | None = None,
    on_record: Callable[[EvalRecord, int, int], None] | None = None,
) -> EvalRun:
    run = EvalRun()
    total = len(scenarios) * len(systems)
    done = 0

    for scenario in scenarios:
        transaction = transaction_service.get_transaction(db, scenario.transaction_id)
        logs = log_service.get_transaction_logs(db, scenario.transaction_id)
        log_lines = [TransactionLogOut.model_validate(line).model_dump(mode="json") for line in logs]
        transaction_text = format_transaction(transaction)
        logs_text = format_logs(scenario.transaction_id, logs)

        for system in systems:
            if max_cost_usd is not None and run.spent_usd >= max_cost_usd:
                run.stopped_early = (
                    f"Spending limit reached: ${run.spent_usd:.2f} of ${max_cost_usd:.2f}. "
                    f"{total - done} run(s) skipped."
                )
                return run

            record = EvalRecord(
                transaction_id=scenario.transaction_id,
                system=system,
                flow=scenario.flow,
                difficulty=scenario.expected.difficulty,
                expected_category=scenario.expected.category,
            )
            started = time.perf_counter()
            try:
                result = run_system(system, scenario.transaction_id, llm, db, collection, settings)
            except (InvestigationError, LLMError) as exc:
                record.error = f"{type(exc).__name__}: {exc}"
                record.latency_s = round(time.perf_counter() - started, 2)
            else:
                record.latency_s = round(time.perf_counter() - started, 2)
                _fill_from_result(record, result, scenario, log_lines)
                if judge_llm is not None:
                    _judge(record, judge_llm, scenario, transaction_text, logs_text, result.report)

            run.records.append(record)
            done += 1
            if on_record:
                on_record(record, done, total)
    return run


def _fill_from_result(record: EvalRecord, result, scenario: EvalScenario, log_lines: list[dict]) -> None:
    report = result.report
    score = score_report(report, scenario.expected, log_lines, result.citation_warnings)
    record.predicted_category = report.probable_cause.category
    record.confidence = report.probable_cause.confidence
    record.category_correct = score.category_correct
    record.cause_correct = score.cause_correct
    record.key_points_hit = score.key_points_hit
    record.key_points_total = score.key_points_total
    record.missed_points = score.missed_points
    record.citations_total = score.citations_total
    record.citations_invalid = score.citations_invalid
    record.evidence_recall = score.evidence_recall
    record.doc_grounded = score.doc_grounded
    record.llm_turns = result.llm_turns
    record.tool_calls = sum(1 for call in result.tool_calls if call.name != "submit_report")
    record.attempts = result.workflow.attempts if result.workflow else None
    record.input_tokens = result.input_tokens
    record.output_tokens = result.output_tokens
    record.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
    record.report = report.model_dump()


def _judge(record: EvalRecord, judge_llm: LLMClient, scenario, transaction_text: str, logs_text: str, report) -> None:
    try:
        judged = judge_report(judge_llm, scenario, transaction_text, logs_text, report)
    except (InvestigationError, LLMError) as exc:
        record.judge_reasoning = f"Judge failed: {exc}"
        return
    record.judge_score = judged.verdict.root_cause_score
    record.judge_unsupported_claims = judged.verdict.unsupported_claims
    record.judge_reasoning = judged.verdict.reasoning
    record.judge_cost_usd = cost_usd(judge_llm.model, judged.input_tokens, judged.output_tokens)
