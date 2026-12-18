"""The graph's nodes. Each one is a plain function: (state, runtime) -> state changes.

    fetch_transaction  code   look up the transaction (fails fast: 404 / empty index)
    fetch_logs         code   load its processing log
    classify_failure   code   response-code category + log warnings -> failure type
    <branch>_docs      code   run that failure type's search plan (see retrieval.py)
    analyze            LLM    read the evidence pack, maybe search more, submit a report
    check_report       code   citations real? category consistent? -> retry or finish

Only `analyze` calls the LLM. Everything else is deterministic, cheap and
easy to test, which is the main point of turning the Phase 3 loop into a workflow.
"""

from __future__ import annotations

from langgraph.runtime import Runtime

from app.ai.investigator import SUBMIT_REPORT, check_citations, run_until_report
from app.ai.prompts import WORKFLOW_SYSTEM_PROMPT, evidence_pack, revision_request
from app.ai.tools import GET_TRANSACTION, SEARCH_DOCS, InvestigationToolbox, format_logs, format_transaction
from app.ai.workflow.classifier import classify, describe
from app.ai.workflow.retrieval import BRANCH_FOR_FAILURE_TYPE, run_plan
from app.ai.workflow.state import InvestigationState, WorkflowDeps
from app.api.schemas import TransactionLogOut, TransactionOut
from app.rag import retriever
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.services import log_service, transaction_service

# The workflow already supplies the log, so the model gets fewer tools than in Phase 3.
ANALYSIS_TOOLS = [GET_TRANSACTION, SEARCH_DOCS, SUBMIT_REPORT]


def fetch_transaction(state: InvestigationState, runtime: Runtime[WorkflowDeps]) -> dict:
    deps = runtime.context
    transaction_id = state["transaction_id"].strip()
    # Fail fast, before spending any tokens: unknown id -> 404, empty index -> 503.
    transaction = transaction_service.get_transaction(deps.db, transaction_id)
    if deps.collection.count() == 0:
        raise KnowledgeBaseNotReadyError()
    return {
        "transaction_id": transaction_id,
        "transaction": TransactionOut.model_validate(transaction).model_dump(mode="json"),
        "transaction_text": format_transaction(transaction),
        "path": ["fetch_transaction"],
    }


def fetch_logs(state: InvestigationState, runtime: Runtime[WorkflowDeps]) -> dict:
    logs = log_service.get_transaction_logs(runtime.context.db, state["transaction_id"])
    return {
        "log_lines": [TransactionLogOut.model_validate(line).model_dump(mode="json") for line in logs],
        "logs_text": format_logs(state["transaction_id"], logs),
        "path": ["fetch_logs"],
    }


def classify_failure(state: InvestigationState) -> dict:
    classification = classify(state["transaction"], state["log_lines"])
    return {
        "classification": classification,
        "branch": BRANCH_FOR_FAILURE_TYPE[classification.failure_type],
        "path": ["classify_failure"],
    }


def make_retrieval_node(branch: str):
    """Build the node for one retrieval branch. All branches work the same; only the plan differs."""

    def retrieve(state: InvestigationState, runtime: Runtime[WorkflowDeps]) -> dict:
        results = run_plan(runtime.context.collection, branch, state["classification"])
        return {
            "docs_text": retriever.format_results_for_llm(results),
            "seen_chunk_ids": [r.chunk_id for r in results],
            "path": [branch],
        }

    retrieve.__name__ = branch
    return retrieve


def analyze(state: InvestigationState, runtime: Runtime[WorkflowDeps]) -> dict:
    """The one LLM step: write the report from the evidence pack (or revise the last draft)."""
    deps = runtime.context
    toolbox = _toolbox_with_seen(state, deps)
    already_seen = set(toolbox.seen_chunk_ids)

    pack = evidence_pack(
        state["transaction_id"],
        state["transaction_text"],
        state["logs_text"],
        describe(state["classification"]),
        state["docs_text"],
        state.get("extra_context", []),
    )
    if state.get("problems"):
        message = revision_request(pack, state["draft"].model_dump_json(indent=2), state["problems"])
    else:
        message = pack

    # A fresh conversation per attempt: everything the model needs is in the message,
    # so the state stays plain data (nothing tied to one LLM session).
    conversation = deps.llm.start_conversation(WORKFLOW_SYSTEM_PROMPT, ANALYSIS_TOOLS)
    outcome = run_until_report(conversation, toolbox, message, deps.max_turns)

    return {
        "draft": outcome.report,
        "attempts": state.get("attempts", 0) + 1,
        "seen_chunk_ids": sorted(toolbox.seen_chunk_ids - already_seen),
        "extra_context": toolbox.search_outputs,
        "tool_calls": outcome.trail,
        "llm_turns": outcome.turns,
        "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens,
        "path": ["analyze"],
    }


def check_report(state: InvestigationState, runtime: Runtime[WorkflowDeps]) -> dict:
    """Validate the draft. Problems found here send it back to `analyze` (see graph.py)."""
    draft = state["draft"]
    classification = state["classification"]
    citation_warnings = check_citations(draft, state["transaction_id"], _toolbox_with_seen(state, runtime.context))
    problems = list(citation_warnings)

    expected = classification.failure_type
    actual = draft.probable_cause.category
    if expected != "UNKNOWN" and actual != expected:
        problems.append(
            f"probable_cause.category is {actual}, but response code {classification.response_code} "
            f"belongs to category {expected}. Use {expected}, or explain in the probable cause why the "
            f"evidence points elsewhere."
        )
    return {"citation_warnings": citation_warnings, "problems": problems, "path": ["check_report"]}


def _toolbox_with_seen(state: InvestigationState, deps: WorkflowDeps) -> InvestigationToolbox:
    """A toolbox that already 'knows' everything the workflow showed the model, for citation checks."""
    toolbox = InvestigationToolbox(deps.db, deps.collection)
    transaction_id = state["transaction_id"]
    toolbox.seen_transactions.add(transaction_id)
    toolbox.seen_log_lines[transaction_id] = {line["sequence"] for line in state.get("log_lines", [])}
    toolbox.seen_chunk_ids.update(state.get("seen_chunk_ids", []))
    return toolbox
