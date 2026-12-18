"""Tests for Phase 4: the LangGraph investigation workflow.

Same idea as test_investigation.py: no real LLM, no network. The scripted
fake LLM plays the `analyze` step; every other node is plain code, so most
of the workflow can be tested exactly. The classifier and retrieval plans
are checked against all 14 hand-written scenarios.
"""

from __future__ import annotations

import re

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from app.ai.investigator import InvestigationError
from app.ai.llm import LLMTurn, get_llm_client
from app.ai.workflow import build_graph, mermaid_diagram, run_workflow
from app.ai.workflow.classifier import classify
from app.ai.workflow.retrieval import BRANCH_FOR_FAILURE_TYPE, RETRIEVAL_PLANS, run_plan
from app.api.schemas import TransactionLogOut, TransactionOut
from app.main import app
from app.rag.indexer import index_documents
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.rag.vector_store import get_docs_collection, get_or_create_collection, recreate_collection
from app.services import log_service, transaction_service
from app.services.transaction_service import TransactionNotFoundError

# Reuse the scripted fake LLM and its helpers from the Phase 3 tests.
from tests.test_investigation import DOCS_DIR, ScriptedLLM, calls, report_args

TXN = "TXN-2026-001"
EXPECTED_PATH = ["fetch_transaction", "fetch_logs", "classify_failure", "issuer_decline_docs", "analyze", "check_report"]

# transaction -> (failure type, retrieval branch, where it stopped)
SCENARIOS = {
    "TXN-2026-001": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
    "TXN-2026-002": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
    "TXN-2026-003": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
    "TXN-2026-004": ("NETWORK_ERROR", "network_system_docs", "CARD_NETWORK"),
    "TXN-2026-005": ("GATEWAY_ERROR", "gateway_docs", "PAYMENT_GATEWAY"),
    "TXN-2026-006": ("AUTHENTICATION_FAILED", "authentication_docs", "3DS_SERVER"),
    "TXN-2026-007": ("NO_FAILURE", "approved_docs", None),
    "TXN-2026-008": ("GATEWAY_REJECTED", "gateway_docs", "PAYMENT_GATEWAY"),
    "TXN-2026-009": ("NO_FAILURE", "approved_docs", None),
    "TXN-2026-010": ("NO_FAILURE", "approved_docs", None),
    "TXN-2026-011": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
    "TXN-2026-012": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
    "TXN-2026-013": ("SYSTEM_ERROR", "network_system_docs", "ACQUIRER_HOST"),
    "TXN-2026-014": ("ISSUER_DECLINE", "issuer_decline_docs", "ISSUER"),
}

# A doc every branch's plan should surface for that kind of failure.
EXPECTED_DOCS = {
    "TXN-2026-001": {"rc-issuer-declines", "runbook-issuer-decline"},
    "TXN-2026-004": {"rc-network-system-errors", "runbook-system-error"},
    "TXN-2026-005": {"rc-gateway-errors", "runbook-gateway-timeout", "concept-timeouts-reversals"},
    "TXN-2026-006": {"rc-gateway-errors", "runbook-3ds-failure", "concept-3ds"},
    "TXN-2026-008": {"rc-gateway-errors", "runbook-duplicate"},
    "TXN-2026-013": {"rc-network-system-errors", "runbook-system-error"},
}


@pytest.fixture(scope="module")
def chroma_client(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma_workflow")
    return chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))


@pytest.fixture(scope="module")
def collection(chroma_client):
    col = recreate_collection(chroma_client, "test_workflow_docs", "hashing")
    index_documents(DOCS_DIR, col)
    return col


def load(db, transaction_id: str) -> tuple[dict, list[dict]]:
    transaction = TransactionOut.model_validate(transaction_service.get_transaction(db, transaction_id))
    logs = log_service.get_transaction_logs(db, transaction_id)
    return transaction.model_dump(mode="json"), [TransactionLogOut.model_validate(l).model_dump(mode="json") for l in logs]


def chunk_ids_in(text: str) -> list[str]:
    return re.findall(r"^\[([^\]]+)\]", text, re.MULTILINE)


def submit(llm: ScriptedLLM, **overrides):
    """A script step: submit a report citing the first doc chunk of the latest message."""

    def step(_results):
        doc = chunk_ids_in(llm.log["user_messages"][-1])[0]
        return calls(("submit_report", report_args(f"doc:{doc}", **overrides)))

    return step


def simple_report(transaction_id: str, category: str) -> dict:
    """A report that only cites the transaction record (valid for any transaction)."""
    return report_args(
        transaction_id=transaction_id,
        facts=[{"statement": "Amount recorded.", "citation": "transaction:amount"}],
        probable_cause={"category": category, "summary": "s", "explanation": "e", "confidence": "medium"},
        evidence=[{"claim": "Response code recorded.", "citation": "transaction:response_code"}],
        recommended_actions=[],
    )


# ---------------------------------------------------------------------------
# classify_failure (pure code)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("transaction_id", sorted(SCENARIOS))
def test_classifier_matches_every_scenario(db, transaction_id):
    failure_type, branch, failure_point = SCENARIOS[transaction_id]
    result = classify(*load(db, transaction_id))
    assert result.failure_type == failure_type
    assert BRANCH_FOR_FAILURE_TYPE[result.failure_type] == branch
    assert result.failure_point == failure_point
    if failure_type == "NO_FAILURE":
        assert result.signals == []


def test_classifier_collects_signals_and_related_transactions(db):
    timeout = classify(*load(db, "TXN-2026-005"))
    assert timeout.response_code == "GW-TIMEOUT" and timeout.is_retryable is True
    assert any(s.startswith("log:8 PAYMENT_GATEWAY ERROR ACQUIRER_TIMEOUT") for s in timeout.signals)
    assert any("REVERSAL_SENT" in s for s in timeout.signals)

    duplicate = classify(*load(db, "TXN-2026-008"))
    assert duplicate.related_transaction_ids == ["TXN-2026-007"]


def test_unknown_response_code_goes_to_the_general_branch(db):
    transaction, logs = load(db, TXN)
    transaction["response"] = None
    transaction["response_code"] = None
    assert classify(transaction, logs).failure_type == "UNKNOWN"


# ---------------------------------------------------------------------------
# Retrieval branches (real searches over the test index)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("transaction_id", sorted(EXPECTED_DOCS))
def test_retrieval_plan_finds_the_right_docs(db, collection, transaction_id):
    classification = classify(*load(db, transaction_id))
    branch = BRANCH_FOR_FAILURE_TYPE[classification.failure_type]
    results = run_plan(collection, branch, classification)
    doc_ids = {r.doc_id for r in results}
    assert EXPECTED_DOCS[transaction_id] <= doc_ids
    assert len({r.chunk_id for r in results}) == len(results)  # no duplicates


def test_every_branch_has_a_plan_and_a_node():
    assert set(BRANCH_FOR_FAILURE_TYPE.values()) == set(RETRIEVAL_PLANS)
    diagram = mermaid_diagram()
    for node in [*RETRIEVAL_PLANS, "fetch_transaction", "fetch_logs", "classify_failure", "analyze", "check_report"]:
        assert node in diagram
    assert build_graph() is not None


# ---------------------------------------------------------------------------
# The whole workflow
# ---------------------------------------------------------------------------


def test_happy_path_workflow(db, collection):
    llm = ScriptedLLM([])
    llm.script.append(submit(llm))
    steps = []

    result = run_workflow(TXN, llm, db, collection, on_step=lambda node, changes: steps.append(node))

    assert result.engine == "workflow" and result.model == "scripted-test-model"
    assert result.report.probable_cause.category == "ISSUER_DECLINE"
    assert result.citation_warnings == []
    w = result.workflow
    assert (w.failure_type, w.failure_point, w.branch, w.attempts) == ("ISSUER_DECLINE", "ISSUER", "issuer_decline_docs", 1)
    assert w.path == EXPECTED_PATH and steps == EXPECTED_PATH
    assert w.unresolved_issues == []
    # Only one LLM turn: the data was gathered by code, the model just wrote the report.
    assert result.llm_turns == 1 and [c.name for c in result.tool_calls] == ["submit_report"]

    # The model got fewer tools than in Phase 3, and a complete evidence pack.
    assert [t.name for t in llm.log["tools"]] == ["get_transaction", "search_docs", "submit_report"]
    pack = llm.log["user_messages"][0]
    assert '"response_code": "05"' in pack
    assert "Issuer response received: 05." in pack
    assert "Failure type (from the response code's category): ISSUER_DECLINE" in pack
    assert "runbook-issuer-decline::" in pack


@pytest.mark.parametrize("transaction_id", ["TXN-2026-004", "TXN-2026-005", "TXN-2026-006", "TXN-2026-007", "TXN-2026-008"])
def test_each_failure_type_takes_its_branch(db, collection, transaction_id):
    failure_type, branch, _ = SCENARIOS[transaction_id]
    llm = ScriptedLLM([calls(("submit_report", simple_report(transaction_id, failure_type)))])

    result = run_workflow(transaction_id, llm, db, collection)

    assert result.workflow.branch == branch
    assert result.workflow.path[3] == branch
    assert result.citation_warnings == [] and result.workflow.attempts == 1


def test_model_can_look_up_a_related_transaction(db, collection):
    script = [
        calls(("get_transaction", {"transaction_id": "TXN-2026-007"})),
        calls(("submit_report", simple_report("TXN-2026-008", "GATEWAY_REJECTED"))),
    ]
    llm = ScriptedLLM(script)

    result = run_workflow("TXN-2026-008", llm, db, collection)

    assert "Other transactions mentioned in the log: TXN-2026-007" in llm.log["user_messages"][0]
    assert '"status": "APPROVED"' in llm.log["tool_results"][0][0].content
    assert [c.name for c in result.tool_calls] == ["get_transaction", "submit_report"]
    assert result.llm_turns == 2


def test_bad_citations_trigger_one_revision(db, collection):
    llm = ScriptedLLM([])
    llm.script += [
        # Attempt 1: an extra search, then a made-up doc citation and log line.
        calls(("search_docs", {"query": "merchant communication", "category": "policy", "response_code": ""})),
        calls(("submit_report", report_args("doc:rc-invented::099",
                                            facts=[{"statement": "x", "citation": "log:99"}]))),
        # Attempt 2: fixed.
        submit(llm),
    ]

    result = run_workflow(TXN, llm, db, collection)

    w = result.workflow
    assert w.attempts == 2
    assert w.path == [*EXPECTED_PATH, "analyze", "check_report"]
    assert result.citation_warnings == [] and w.unresolved_issues == []
    # The revision request carried the draft, the problems and the earlier search.
    revision = llm.log["user_messages"][-1]
    assert "## Your previous draft" in revision and "rc-invented::099" in revision
    assert "## Problems found by the automatic checks" in revision and "log:99" in revision
    assert "## Earlier extra searches" in revision and "search_docs('merchant communication'" in revision
    assert result.llm_turns == 3  # 2 in attempt 1 + 1 in attempt 2


def test_chunks_from_extra_searches_count_as_seen(db, collection):
    def cite_searched(results):
        return calls(("submit_report", report_args(f"doc:{chunk_ids_in(results[0].content)[0]}")))

    llm = ScriptedLLM([
        calls(("search_docs", {"query": "explain the decline to the merchant", "category": "policy", "response_code": ""})),
        cite_searched,
    ])

    result = run_workflow(TXN, llm, db, collection)

    assert result.citation_warnings == [] and result.workflow.attempts == 1


def test_gives_up_after_max_attempts_but_returns_the_report(db, collection):
    bad = report_args("doc:rc-invented::099")
    llm = ScriptedLLM([calls(("submit_report", bad)), calls(("submit_report", bad)), calls(("submit_report", bad))])

    result = run_workflow(TXN, llm, db, collection, max_attempts=2)

    assert result.workflow.attempts == 2
    assert result.citation_warnings and result.workflow.unresolved_issues
    assert any("rc-invented::099" in w for w in result.citation_warnings)
    assert len(llm.script) == 1  # the third draft was never requested


def test_category_disagreement_is_challenged_once(db, collection):
    llm = ScriptedLLM([])
    disagree = {"category": "NETWORK_ERROR", "summary": "s", "explanation": "e", "confidence": "low"}
    llm.script += [submit(llm, probable_cause=disagree), submit(llm, probable_cause=disagree)]

    result = run_workflow(TXN, llm, db, collection)

    assert result.workflow.attempts == 2
    assert result.citation_warnings == []
    assert any("belongs to category ISSUER_DECLINE" in issue for issue in result.workflow.unresolved_issues)
    assert result.report.probable_cause.category == "NETWORK_ERROR"  # the model's answer is kept, but flagged


def test_unknown_transaction_fails_before_calling_the_llm(db, collection):
    llm = ScriptedLLM([])
    with pytest.raises(TransactionNotFoundError):
        run_workflow("TXN-NOPE", llm, db, collection)
    assert llm.log["system"] is None


def test_empty_knowledge_base_fails_fast(db, chroma_client):
    empty = get_or_create_collection(chroma_client, "empty_workflow_docs", "hashing")
    with pytest.raises(KnowledgeBaseNotReadyError):
        run_workflow(TXN, ScriptedLLM([]), db, empty)


def test_refusal_in_analysis_raises(db, collection):
    with pytest.raises(InvestigationError, match="declined"):
        run_workflow(TXN, ScriptedLLM([LLMTurn(text="", stop_reason="refusal")]), db, collection)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def ai_client(client, collection):
    app.dependency_overrides[get_docs_collection] = lambda: collection
    yield client
    app.dependency_overrides.pop(get_docs_collection, None)
    app.dependency_overrides.pop(get_llm_client, None)


def test_api_uses_the_workflow_by_default(ai_client):
    llm = ScriptedLLM([])
    llm.script.append(submit(llm))
    app.dependency_overrides[get_llm_client] = lambda: llm

    response = ai_client.post("/investigations", json={"transaction_id": TXN})

    assert response.status_code == 200
    body = response.json()
    assert body["engine"] == "workflow"
    assert body["workflow"]["path"] == EXPECTED_PATH
    assert body["workflow"]["failure_type"] == "ISSUER_DECLINE"
    assert body["report"]["probable_cause"]["category"] == "ISSUER_DECLINE"


def test_api_rejects_an_unknown_engine(ai_client):
    app.dependency_overrides[get_llm_client] = lambda: ScriptedLLM([])
    response = ai_client.post("/investigations", json={"transaction_id": TXN, "engine": "magic"})
    assert response.status_code == 422


def test_api_workflow_unknown_transaction_is_404(ai_client):
    app.dependency_overrides[get_llm_client] = lambda: ScriptedLLM([])
    assert ai_client.post("/investigations", json={"transaction_id": "TXN-NOPE"}).status_code == 404
