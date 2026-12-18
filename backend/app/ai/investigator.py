"""The investigation loop: the model calls tools until it submits a report.

    user: "Investigate TXN-2026-001"
      -> model: call get_transaction + get_transaction_logs
      -> us:    run them, send results back
      -> model: call search_docs("response code 05 meaning")
      -> us:    run it, send results back
      -> model: call submit_report({...})
      -> us:    validate the report, check its citations, done

This is the "agent" engine: the model decides every step. Phase 4 added a
second engine, the LangGraph workflow in app/ai/workflow/, where code runs the
fixed steps and the model only does the analysis. Both share
`run_until_report` and `check_citations` below.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.ai.llm import Conversation, LLMClient, LLMTurn, ToolResult, ToolSpec
from app.ai.prompts import SUBMIT_REPORT_DESCRIPTION, SYSTEM_PROMPT, investigation_request
from app.ai.report import InvestigationReport, strict_json_schema
from app.ai.tools import InvestigationToolbox
from app.api.schemas import TransactionOut
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.services import transaction_service

SUBMIT_REPORT = ToolSpec(
    name="submit_report",
    description=SUBMIT_REPORT_DESCRIPTION,
    input_schema=strict_json_schema(InvestigationReport),
)

DEFAULT_MAX_TURNS = 10
NUDGE = "Please call submit_report with your findings now. Don't answer in plain text."
CITATION = re.compile(r"^(transaction|log|doc):(.+)$")


class InvestigationError(Exception):
    """The model didn't produce a usable report (mapped to HTTP 502)."""


class ToolCallRecord(BaseModel):
    name: str
    arguments: dict
    is_error: bool


class WorkflowTrace(BaseModel):
    """What the Phase 4 workflow did. Absent (null) for the Phase 3 agent engine."""

    failure_type: str  # the rule-based classification made before any LLM call
    failure_point: str | None  # component where the payment stopped, e.g. ISSUER
    branch: str  # which retrieval branch ran, e.g. issuer_decline_docs
    path: list[str]  # the nodes visited, in order
    attempts: int  # analysis attempts (1 = the first report passed the checks)
    unresolved_issues: list[str]  # check problems still present in the final report


class InvestigationResult(BaseModel):
    transaction_id: str
    engine: str = "agent"  # "agent" (Phase 3 loop) or "workflow" (Phase 4 graph)
    model: str
    report: InvestigationReport
    citation_warnings: list[str]  # citations that don't match anything the tools returned
    tool_calls: list[ToolCallRecord]  # the trail of what the model looked at, in order
    llm_turns: int
    input_tokens: int
    output_tokens: int
    workflow: WorkflowTrace | None = None


def investigate(
    transaction_id: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
    max_turns: int = DEFAULT_MAX_TURNS,
) -> InvestigationResult:
    """Investigate one transaction and return a validated, citation-checked report."""
    transaction_id = transaction_id.strip()
    # Fail fast, before spending any tokens: unknown id -> 404, empty index -> 503.
    transaction_service.get_transaction(db, transaction_id)
    if collection.count() == 0:
        raise KnowledgeBaseNotReadyError()

    toolbox = InvestigationToolbox(db, collection)
    conversation = llm.start_conversation(SYSTEM_PROMPT, [*toolbox.specs, SUBMIT_REPORT])
    outcome = run_until_report(conversation, toolbox, investigation_request(transaction_id), max_turns)

    return InvestigationResult(
        transaction_id=transaction_id,
        model=llm.model,
        report=outcome.report,
        citation_warnings=check_citations(outcome.report, transaction_id, toolbox),
        tool_calls=outcome.trail,
        llm_turns=outcome.turns,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
    )


@dataclass
class LoopOutcome:
    report: InvestigationReport
    trail: list[ToolCallRecord]
    turns: int
    input_tokens: int
    output_tokens: int


def run_until_report(
    conversation: Conversation,
    toolbox: InvestigationToolbox,
    opening_message: str,
    max_turns: int,
) -> LoopOutcome:
    """The tool-calling loop: run the model's tool calls until it calls submit_report.

    Shared by the Phase 3 agent (`investigate` above) and the Phase 4 workflow's
    analysis step, which uses it with fewer tools and a pre-filled evidence pack.
    """
    trail: list[ToolCallRecord] = []
    usage = {"turns": 0, "input": 0, "output": 0}

    def count(turn: LLMTurn) -> LLMTurn:
        usage["turns"] += 1
        usage["input"] += turn.input_tokens
        usage["output"] += turn.output_tokens
        return turn

    turn = count(conversation.send_user_message(opening_message))
    nudged = False

    while True:
        if turn.stop_reason == "refusal":
            raise InvestigationError("The model declined to answer this request.")
        if turn.stop_reason == "max_tokens":
            raise InvestigationError("The model ran out of output tokens; raise LLM_MAX_TOKENS.")

        if not turn.tool_calls:
            # The model answered in text instead of calling submit_report. Ask once more.
            if nudged:
                raise InvestigationError("The model finished without submitting a report.")
            nudged = True
            turn = count(conversation.send_user_message(NUDGE))
            continue

        results: list[ToolResult] = []
        report: InvestigationReport | None = None
        for call in turn.tool_calls:
            if call.name == SUBMIT_REPORT.name:
                try:
                    report = InvestigationReport.model_validate(call.arguments)
                    result = ToolResult(call.id, "Report received.")
                except ValidationError as exc:
                    result = ToolResult(call.id, f"The report is invalid, fix it and resubmit:\n{exc}", is_error=True)
            else:
                result = toolbox.run(call)
            trail.append(ToolCallRecord(name=call.name, arguments=call.arguments, is_error=result.is_error))
            results.append(result)

        if report is not None:
            return LoopOutcome(report, trail, usage["turns"], usage["input"], usage["output"])

        if usage["turns"] >= max_turns:
            raise InvestigationError(f"No report after {max_turns} model turns; giving up.")
        turn = count(conversation.send_tool_results(results))


def check_citations(report: InvestigationReport, transaction_id: str, toolbox: InvestigationToolbox) -> list[str]:
    """Flag citations that don't point at data the model actually received.

    A cheap guard against made-up sources ("hallucinated citations"). It
    doesn't prove the claim is *right*, only that the source exists.
    """
    warnings = []
    if report.transaction_id != transaction_id:
        warnings.append(f"Report is about {report.transaction_id}, but {transaction_id} was requested.")

    cited = [("fact", f.citation) for f in report.facts]
    cited += [("evidence", e.citation) for e in report.evidence]
    cited += [("action", a.citation) for a in report.recommended_actions if a.citation.strip()]

    for where, citation in cited:
        problem = _citation_problem(citation.strip(), transaction_id, toolbox)
        if problem:
            warnings.append(f"{where} citation {citation!r}: {problem}")
    if not report.evidence:
        warnings.append("The report has no evidence.")
    return warnings


def _citation_problem(citation: str, transaction_id: str, toolbox: InvestigationToolbox) -> str | None:
    match = CITATION.match(citation)
    if not match:
        return "not in the form transaction:<field>, log:<n> or doc:<chunk_id>"
    kind, ref = match.groups()
    if kind == "transaction":
        if transaction_id not in toolbox.seen_transactions:
            return "the transaction was never looked up"
        if ref.split(".")[0] not in TransactionOut.model_fields:
            return "no such transaction field"
    elif kind == "log":
        if not ref.isdigit() or int(ref) not in toolbox.seen_log_lines.get(transaction_id, set()):
            return "no such log line was returned"
    elif ref not in toolbox.seen_chunk_ids:
        return "that chunk was never returned by search_docs"
    return None
