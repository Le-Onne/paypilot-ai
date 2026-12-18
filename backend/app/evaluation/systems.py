"""The four systems the evaluation compares, from simplest to most structured.

    no_rag     one LLM call; the transaction and its log are pasted in. No docs, no tools.
    rag_only   the same, plus the top chunks of ONE plain doc search ("naive RAG").
    agent      Phase 3: the model calls get_transaction / get_transaction_logs /
               search_docs itself, as often as it likes, then submits.
    workflow   Phase 4: code fetches, classifies and retrieves per failure type;
               the model analyses; a check sends bad reports back once.

All four use the same model, the same report schema and the same citation
check, so differences in the scores come from the system design, not the
model. The two baselines are deliberately simple: they answer "how much do
the docs add?" (no_rag vs rag_only) and "how much does letting the model, or
code, drive the investigation add?" (rag_only vs agent vs workflow).
"""

from __future__ import annotations

from chromadb.api.models.Collection import Collection
from sqlalchemy.orm import Session

from app.ai.investigator import (
    SUBMIT_REPORT,
    InvestigationResult,
    check_citations,
    run_until_report,
)
from app.ai.llm import LLMClient
from app.ai.prompts import baseline_request, baseline_system_prompt
from app.ai.tools import InvestigationToolbox, format_logs, format_transaction
from app.api.investigations import run_investigation
from app.config import Settings
from app.rag import retriever
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.services import log_service, transaction_service

SYSTEMS: dict[str, str] = {
    "no_rag": "One LLM call with the transaction and log; no documentation, no tools",
    "rag_only": "One LLM call with the transaction, log and one plain doc search (top 4 chunks); no tools",
    "agent": "Phase 3 agent: the model calls the tools itself (transaction, logs, doc search)",
    "workflow": "Phase 4 LangGraph workflow: rules + targeted retrieval + LLM analysis + check/retry",
}

NAIVE_TOP_K = 4
BASELINE_MAX_TURNS = 3  # one answer, plus room for one fix if the report fails validation


def run_system(
    system: str,
    transaction_id: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
    settings: Settings,
) -> InvestigationResult:
    """Investigate one transaction with the named system."""
    if system in ("agent", "workflow"):
        return run_investigation(transaction_id, system, llm, db, collection, settings)
    if system in ("no_rag", "rag_only"):
        return run_single_shot(transaction_id, llm, db, collection, with_docs=system == "rag_only")
    raise ValueError(f"Unknown system {system!r}. Choose from: {', '.join(SYSTEMS)}")


def naive_query(transaction) -> str:
    """The one search rag_only runs: built from the response code, as a person might type it."""
    response = transaction.response
    if response is None:
        return f"payment failed with response code {transaction.response_code or 'unknown'}"
    return f"response code {response.code} {response.description} meaning and what to do"


def run_single_shot(
    transaction_id: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
    with_docs: bool,
) -> InvestigationResult:
    """The no_rag and rag_only baselines: everything in one message, the model only writes the report."""
    transaction = transaction_service.get_transaction(db, transaction_id)
    logs = log_service.get_transaction_logs(db, transaction_id)

    # The toolbox isn't offered to the model here; it only records what the model
    # was shown, so check_citations can verify the report like in the other systems.
    toolbox = InvestigationToolbox(db, collection)
    toolbox.seen_transactions.add(transaction_id)
    toolbox.seen_log_lines[transaction_id] = {line.sequence for line in logs}

    docs_text = None
    if with_docs:
        if collection.count() == 0:
            raise KnowledgeBaseNotReadyError()
        results = retriever.search_docs(collection, naive_query(transaction), top_k=NAIVE_TOP_K)
        toolbox.seen_chunk_ids.update(r.chunk_id for r in results)
        docs_text = retriever.format_results_for_llm(results)

    message = baseline_request(
        transaction_id, format_transaction(transaction), format_logs(transaction_id, logs), docs_text
    )
    conversation = llm.start_conversation(baseline_system_prompt(with_docs), [SUBMIT_REPORT])
    outcome = run_until_report(conversation, toolbox, message, BASELINE_MAX_TURNS)

    return InvestigationResult(
        transaction_id=transaction_id,
        engine="rag_only" if with_docs else "no_rag",
        model=llm.model,
        report=outcome.report,
        citation_warnings=check_citations(outcome.report, transaction_id, toolbox),
        tool_calls=outcome.trail,
        llm_turns=outcome.turns,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
    )
