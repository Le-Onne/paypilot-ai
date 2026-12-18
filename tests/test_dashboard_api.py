"""Tests for the endpoints added for the Phase 6 dashboard.

Same setup as the other API tests: in-memory SQLite, the offline hashing
embedder, and the rule-based offline LLM. No network, no API key.
"""

import json
from pathlib import Path

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from app.ai.llm import create_llm_client, get_llm_client
from app.api import evaluations, system
from app.config import PROJECT_ROOT, Settings
from app.evaluation.fake_llm import OfflineFakeLLM
from app.main import app
from app.rag.indexer import index_documents
from app.rag.vector_store import get_docs_collection, recreate_collection

DOCS_DIR = PROJECT_ROOT / "data" / "documentation"


@pytest.fixture(scope="module")
def collection(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma_dashboard")
    client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
    col = recreate_collection(client, "test_dashboard_docs", "hashing")
    index_documents(DOCS_DIR, col)
    return col


@pytest.fixture
def dash_client(client, collection):
    app.dependency_overrides[get_docs_collection] = lambda: collection
    app.dependency_overrides[get_llm_client] = lambda: OfflineFakeLLM()
    app.dependency_overrides[system.knowledge_base_status] = lambda: system.ComponentStatus(
        ready=True, detail="test index"
    )
    yield client
    for dep in (get_docs_collection, get_llm_client, system.knowledge_base_status):
        app.dependency_overrides.pop(dep, None)


# --- transactions list -------------------------------------------------------


def test_list_transactions_first_page(client):
    body = client.get("/transactions", params={"limit": 5}).json()
    assert body["limit"] == 5 and body["offset"] == 0
    assert body["total"] >= 40
    assert len(body["items"]) == 5
    first = body["items"][0]
    assert first["transaction_id"] == "TXN-2026-001"
    assert first["response_code"] == "05"
    assert first["response_category"] == "ISSUER_DECLINE"
    assert first["merchant_name"]


def test_list_transactions_filters(client):
    failed = client.get("/transactions", params={"status": "FAILED", "limit": 200}).json()
    assert failed["total"] == len(failed["items"]) > 0
    assert {t["status"] for t in failed["items"]} == {"FAILED"}

    by_code = client.get("/transactions", params={"q": "GW-TIMEOUT", "limit": 200}).json()
    assert by_code["total"] > 0
    assert all(t["response_code"] == "GW-TIMEOUT" for t in by_code["items"])

    by_id = client.get("/transactions", params={"q": "txn-2026-001"}).json()
    assert by_id["items"][0]["transaction_id"] == "TXN-2026-001"


def test_list_transactions_paging(client):
    page1 = client.get("/transactions", params={"limit": 3}).json()["items"]
    page2 = client.get("/transactions", params={"limit": 3, "offset": 3}).json()["items"]
    assert not {t["transaction_id"] for t in page1} & {t["transaction_id"] for t in page2}


def test_list_transactions_rejects_bad_status(client):
    assert client.get("/transactions", params={"status": "LOST"}).status_code == 422


# --- knowledge chunks, graph, status ----------------------------------------


def test_get_chunk(dash_client, collection):
    chunk_id = collection.get(limit=1)["ids"][0]
    body = dash_client.get(f"/knowledge/chunks/{chunk_id}").json()
    assert body["chunk_id"] == chunk_id
    assert body["text"] and body["title"]


def test_get_unknown_chunk_is_404(dash_client):
    assert dash_client.get("/knowledge/chunks/nope::999").status_code == 404


def test_workflow_graph(client):
    body = client.get("/investigations/graph").json()
    kinds = {n["id"]: n["kind"] for n in body["nodes"]}
    assert kinds["__start__"] == "start" and kinds["__end__"] == "end"
    assert kinds["analyze"] == "llm"
    assert kinds["issuer_decline_docs"] == "retrieval"
    edges = {(e["source"], e["target"]): e["conditional"] for e in body["edges"]}
    assert edges[("fetch_transaction", "fetch_logs")] is False
    assert edges[("check_report", "analyze")] is True  # the retry loop


def test_system_status(dash_client):
    body = dash_client.get("/system/status").json()
    assert body["version"] == "0.6.0"
    assert body["database"]["ready"] is True
    assert body["knowledge_base"] == {"ready": True, "detail": "test index"}
    assert body["default_engine"] in ("workflow", "agent")


def test_cors_allows_the_vite_dev_server(client):
    response = client.options(
        "/transactions",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


# --- offline provider --------------------------------------------------------


def test_offline_provider_needs_no_key():
    llm = create_llm_client(Settings(_env_file=None, llm_provider="offline"))
    assert isinstance(llm, OfflineFakeLLM)


# (not called "engine": that name is the database fixture in conftest.py)
@pytest.mark.parametrize("engine_name", ["workflow", "agent"])
def test_offline_investigation_end_to_end(dash_client, engine_name):
    response = dash_client.post("/investigations", json={"transaction_id": "TXN-2026-001", "engine": engine_name})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == engine_name
    assert body["report"]["probable_cause"]["category"] == "ISSUER_DECLINE"
    if engine_name == "workflow":
        assert body["workflow"]["branch"] == "issuer_decline_docs"
        assert body["workflow"]["path"][0] == "fetch_transaction"


# --- evaluation results ------------------------------------------------------


@pytest.fixture
def runs_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluations, "_runs_dir", lambda: tmp_path)
    return tmp_path


def write_run(root: Path, name: str, started_at: str) -> Path:
    run = root / name
    run.mkdir()
    (run / "config.json").write_text(json.dumps({
        "started_at": started_at, "offline": True, "model": "offline-fake", "systems": ["workflow"],
        "scenario_count": 2, "spent_usd": 0.0,
    }))
    (run / "summary.csv").write_text("system,runs,cause_accuracy,citation_validity\nworkflow,2,0.5,\n")
    (run / "results.csv").write_text(
        "transaction_id,system,cause_correct,latency_s\nTXN-2026-001,workflow,True,0.1\n"
        "TXN-2026-002,workflow,False,0.2\n"
    )
    (run / "report.md").write_text("# PayPilot evaluation report\n")
    return run


def test_list_runs_empty(dash_client, runs_dir):
    assert dash_client.get("/evaluations/runs").json() == []


def test_list_and_read_runs(dash_client, runs_dir):
    write_run(runs_dir, "20261201-090000-offline", "2026-12-01T09:00:00")
    write_run(runs_dir, "20261202-090000-offline", "2026-12-02T09:00:00")

    runs = dash_client.get("/evaluations/runs").json()
    assert [r["run_id"] for r in runs] == ["20261202-090000-offline", "20261201-090000-offline"]
    assert runs[0]["offline"] is True and runs[0]["has_report"] is True

    detail = dash_client.get("/evaluations/runs/20261201-090000-offline").json()
    assert detail["summary"] == [{"system": "workflow", "runs": 2, "cause_accuracy": 0.5, "citation_validity": None}]
    assert detail["results"][0]["cause_correct"] is True
    assert detail["results"][1]["latency_s"] == 0.2
    assert detail["report_markdown"].startswith("# PayPilot")


def test_run_id_cannot_escape_the_runs_folder(dash_client, runs_dir):
    assert dash_client.get("/evaluations/runs/..").status_code in (400, 404)
    assert dash_client.get("/evaluations/runs/missing").status_code == 404


def test_scenario_answer_key(client):
    body = client.get("/evaluations/scenarios/TXN-2026-001").json()
    assert body["expected"]["category"] == "ISSUER_DECLINE"
    assert client.get("/evaluations/scenarios/TXN-NOPE").status_code == 404


# --- Phase 6 part 2: stats, search filters, follow-up chat, SQLite ------------

from app.ai.followup import answer_followup  # noqa: E402
from app.ai.llm import LLMTurn  # noqa: E402
from app.ai.report import InvestigationReport  # noqa: E402
from app.database.connection import resolve_database_url  # noqa: E402
from tests.test_investigation import ScriptedLLM, calls  # noqa: E402


def test_stats_overview(client):
    body = client.get("/stats/overview").json()
    assert body["total"] == body["approved"] + body["declined"] + body["failed"] >= 40
    assert 0 < body["approval_rate"] < 1
    assert body["currency"] == "MYR"
    assert sum(r["count"] for r in body["by_status"]) == body["total"]
    # categories and codes count failed payments only
    assert sum(r["count"] for r in body["by_category"]) == body["declined"] + body["failed"]
    assert "ISSUER_DECLINE" in {r["key"] for r in body["by_category"]}
    assert body["top_response_codes"][0]["count"] >= body["top_response_codes"][-1]["count"]
    assert sum(m["total"] for m in body["by_merchant"]) == body["total"]
    assert sum(d["approved"] + d["declined"] + d["failed"] for d in body["by_day"]) == body["total"]
    assert [d["date"] for d in body["by_day"]] == sorted(d["date"] for d in body["by_day"])
    assert float(body["failed_amount"]) < float(body["total_amount"])


def test_list_transactions_by_category(client):
    body = client.get("/transactions", params={"category": "AUTHENTICATION_FAILED", "limit": 200}).json()
    assert body["total"] > 0
    assert {t["response_category"] for t in body["items"]} == {"AUTHENTICATION_FAILED"}


def offline_report(dash_client) -> dict:
    return dash_client.post("/investigations", json={"transaction_id": "TXN-2026-005"}).json()["report"]


def test_followup_offline_end_to_end(dash_client):
    report = offline_report(dash_client)
    response = dash_client.post("/investigations/followup", json={
        "transaction_id": "TXN-2026-005",
        "report": report,
        "history": [{"role": "user", "content": "What happened?"}, {"role": "assistant", "content": "A timeout."}],
        "question": "Was the cardholder charged?",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Was the cardholder charged?" in body["answer"]
    assert any(c.startswith("log:") for c in body["citations"])
    assert any(c.startswith("doc:") for c in body["citations"])
    assert body["citation_warnings"] == []


def test_followup_flags_made_up_citations(db, collection):
    report = InvestigationReport.model_validate({
        "transaction_id": "TXN-2026-001", "summary": "Declined.", "facts": [],
        "probable_cause": {"category": "ISSUER_DECLINE", "summary": "s", "explanation": "e", "confidence": "high"},
        "evidence": [], "recommended_actions": [], "uncertainties": [],
    })
    llm = ScriptedLLM([
        LLMTurn(text="Let me just say it.", stop_reason="end_turn"),  # plain text first: gets one nudge
        calls(("submit_answer", {"answer": "The issuer said no [log:1]. See [doc:made-up::001].",
                                 "citations": ["transaction:response_code"]})),
    ])
    result = answer_followup("TXN-2026-001", report, [], "Why?", llm, db, collection)

    assert result.citations == ["log:1", "doc:made-up::001", "transaction:response_code"]
    assert len(result.citation_warnings) == 1 and "doc:made-up::001" in result.citation_warnings[0]
    assert result.llm_turns == 2
    # the evidence pack was rebuilt and the tools offered are the read-only ones + submit_answer
    assert "## Processing log" in llm.log["user_messages"][0]
    assert [t.name for t in llm.log["tools"]] == ["search_docs", "get_transaction", "submit_answer"]


def test_followup_unknown_transaction_is_404(dash_client):
    report = {"transaction_id": "TXN-NOPE", "summary": "", "facts": [], "evidence": [], "recommended_actions": [],
              "uncertainties": [], "probable_cause": {"category": "UNKNOWN", "summary": "", "explanation": "",
                                                       "confidence": "low"}}
    response = dash_client.post("/investigations/followup",
                                json={"transaction_id": "TXN-NOPE", "report": report, "question": "Why?"})
    assert response.status_code == 404


def test_sqlite_path_is_anchored_at_the_project_root():
    url = resolve_database_url("sqlite:///data/test-paypilot.db")
    assert url.database == str(PROJECT_ROOT / "data" / "test-paypilot.db")
    assert resolve_database_url("sqlite:///:memory:").database == ":memory:"
    pg = "postgresql+psycopg://u:p@localhost:5432/paypilot"
    assert resolve_database_url(pg).render_as_string(hide_password=False) == pg
