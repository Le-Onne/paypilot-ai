"""Tests for Phase 5: the evaluation harness.

Offline like the rest: the rule-based OfflineFakeLLM (or the scripted fake
from the Phase 3 tests) plays the model, the database is in-memory SQLite and
the docs index uses the offline hashing embedder. These tests check that the
answer key is consistent with the data, that the metrics score what they
claim to, and that the runner, the budget guard, the judge and the output
files work. They say nothing about how good a real model is: that is what
a real run of scripts/evaluate.py measures.
"""

from __future__ import annotations

import csv
import json

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from app.ai.investigator import SUBMIT_REPORT
from app.ai.report import InvestigationReport
from app.ai.workflow.classifier import classify
from app.api.schemas import TransactionLogOut, TransactionOut
from app.config import Settings
from app.evaluation.dataset import KeyPoint, load_scenarios, select_scenarios
from app.evaluation.estimate import estimate_run, format_estimate
from app.evaluation.fake_llm import OfflineFakeLLM
from app.evaluation.judge import SUBMIT_GRADE, judge_report
from app.evaluation.metrics import score_report
from app.evaluation.pricing import cost_usd
from app.evaluation.report import summarize, write_outputs
from app.evaluation.runner import EvalRecord, run_evaluation
from app.evaluation.systems import SYSTEMS, run_system
from app.rag.indexer import index_documents
from app.rag.vector_store import recreate_collection
from app.services import log_service, transaction_service
from tests.test_investigation import DOCS_DIR, ScriptedLLM, calls, report_args

SCENARIOS = load_scenarios()
BY_ID = {s.transaction_id: s for s in SCENARIOS}
SETTINGS = Settings(_env_file=None)


@pytest.fixture(scope="module")
def collection(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma_eval")
    client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
    col = recreate_collection(client, "test_eval_docs", "hashing")
    index_documents(DOCS_DIR, col)
    return col


def log_dicts(db, transaction_id: str) -> list[dict]:
    return [TransactionLogOut.model_validate(line).model_dump(mode="json")
            for line in log_service.get_transaction_logs(db, transaction_id)]


def make_report(**overrides) -> InvestigationReport:
    return InvestigationReport.model_validate(report_args(**overrides))


# ---------------------------------------------------------------------------
# The answer key is consistent with the generated data
# ---------------------------------------------------------------------------


def test_there_are_40_labelled_scenarios_covering_every_category():
    assert len(SCENARIOS) == 40
    assert len(BY_ID) == 40
    categories = {s.expected.category for s in SCENARIOS}
    assert categories == {"ISSUER_DECLINE", "NETWORK_ERROR", "SYSTEM_ERROR", "GATEWAY_ERROR",
                          "GATEWAY_REJECTED", "AUTHENTICATION_FAILED", "NO_FAILURE"}
    assert {s.expected.difficulty for s in SCENARIOS} == {"easy", "medium", "hard"}
    assert all(s.expected.key_points for s in SCENARIOS)


def test_answer_key_is_not_in_the_database(db):
    """The AI must not be able to read the answers: nothing from `expected` is stored."""
    transaction = TransactionOut.model_validate(transaction_service.get_transaction(db, "TXN-2026-029"))
    text = transaction.model_dump_json()
    assert "expected" not in text and "root_cause" not in text


@pytest.mark.parametrize("transaction_id", sorted(BY_ID))
def test_labels_match_the_generated_data(db, transaction_id):
    """Every label points at something real: the events exist in this log, the docs exist,
    and the rule-based classifier agrees with the expected category and failure point."""
    scenario = BY_ID[transaction_id]
    logs = log_dicts(db, transaction_id)
    events = {line["event"] for line in logs}
    assert set(scenario.expected.evidence_events) <= events, f"missing events in {transaction_id}"

    transaction = TransactionOut.model_validate(transaction_service.get_transaction(db, transaction_id))
    classification = classify(transaction.model_dump(mode="json"), logs)
    assert classification.failure_type == scenario.expected.category
    assert classification.failure_point == scenario.expected.failure_point


def test_expected_docs_are_real_doc_ids(collection):
    indexed = {m["doc_id"] for m in collection.get(include=["metadatas"])["metadatas"]}
    for scenario in SCENARIOS:
        assert set(scenario.expected.expected_docs) <= indexed, scenario.transaction_id


def test_sample_spreads_across_flows():
    sample = select_scenarios(SCENARIOS, sample=8)
    assert len(sample) == 8
    assert len({s.flow for s in sample}) == 8  # 8 different kinds of story
    assert [s.transaction_id for s in select_scenarios(SCENARIOS, ids=["TXN-2026-005", "TXN-2026-001"])] == [
        "TXN-2026-005", "TXN-2026-001"]
    with pytest.raises(ValueError):
        select_scenarios(SCENARIOS, ids=["TXN-1999-999"])


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_key_point_matching_needs_every_group():
    point = KeyPoint(point="issuer declined", match=[["issuer", "bank"], ["declin", "refus"]])
    assert point.found_in("The cardholder's BANK refused the payment.")
    assert not point.found_in("The bank was asleep.")


def test_a_good_report_scores_full_marks(db):
    # report_args() is the Phase 3 test report for TXN-2026-001: 05 decline, cites log:8 (ISSUER_RESPONSE).
    report = make_report(doc_citation="doc:rc-issuer-declines::001")
    score = score_report(report, BY_ID["TXN-2026-001"].expected, log_dicts(db, "TXN-2026-001"), [])
    assert score.category_correct and score.cause_correct
    assert score.key_points_hit == score.key_points_total
    assert score.citations_total == 5 and score.citations_invalid == 0
    assert score.citation_validity == 1.0
    assert score.evidence_recall == 1.0
    assert score.doc_grounded is True


def test_metrics_catch_wrong_category_missing_points_and_bad_citations(db):
    report = make_report(
        doc_citation="doc:made-up::999",
        summary="The payment failed.",
        probable_cause={"category": "GATEWAY_ERROR", "summary": "Something broke.",
                        "explanation": "Unclear.", "confidence": "low"},
        facts=[{"statement": "Amount was MYR 250.00.", "citation": "transaction:amount"}],
        evidence=[{"claim": "Gateway problem.", "citation": "log:99"}],
        recommended_actions=[],
    )
    warnings = ["evidence citation 'log:99': no such log line was returned"]
    score = score_report(report, BY_ID["TXN-2026-001"].expected, log_dicts(db, "TXN-2026-001"), warnings)
    assert not score.category_correct and not score.cause_correct
    assert score.key_points_hit == 0
    assert score.citations_total == 2 and score.citations_invalid == 1
    assert score.evidence_recall == 0.0
    assert score.doc_grounded is False


def test_uncertainties_do_not_count_as_claims(db):
    expected = BY_ID["TXN-2026-038"].expected  # stand-in approval
    report = make_report(
        transaction_id="TXN-2026-038",
        summary="The payment was approved.",
        probable_cause={"category": "NO_FAILURE", "summary": "Approved.", "explanation": "Approved.",
                        "confidence": "high"},
        uncertainties=["We can't tell whether stand-in was used."],
    )
    score = score_report(report, expected, log_dicts(db, "TXN-2026-038"), [])
    assert score.missed_points == ["The card network approved it on the issuer's behalf (stand-in)"]
    assert score.doc_grounded is None  # no doc expected for an approval


def test_cost_uses_the_price_table():
    assert cost_usd("claude-opus-5-5", 1_000_000, 100_000) == pytest.approx(4.0 + 2.0)
    assert cost_usd("offline-fake", 100, 100) is None


# ---------------------------------------------------------------------------
# The four systems
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("system", list(SYSTEMS))
def test_every_system_produces_a_checked_report(db, collection, system):
    result = run_system(system, "TXN-2026-005", OfflineFakeLLM(), db, collection, SETTINGS)
    assert result.report.probable_cause.category == "GATEWAY_ERROR"
    assert result.citation_warnings == []
    assert result.engine == system
    cited_docs = [e.citation for e in result.report.evidence if e.citation.startswith("doc:")]
    assert bool(cited_docs) == (system != "no_rag")  # no_rag never sees a document


def test_baselines_get_only_the_submit_tool_and_no_docs_without_rag(db, collection):
    script = [lambda _results: calls(("submit_report", report_args("transaction:response_code")))]
    llm = ScriptedLLM(script)
    run_system("no_rag", "TXN-2026-001", llm, db, collection, SETTINGS)
    assert [t.name for t in llm.log["tools"]] == [SUBMIT_REPORT.name]
    message = llm.log["user_messages"][0]
    assert "## Processing log" in message and "## Documentation" not in message
    assert "doc:<chunk_id>" not in llm.log["system"]

    llm = ScriptedLLM([lambda _results: calls(("submit_report", report_args("transaction:response_code")))])
    run_system("rag_only", "TXN-2026-001", llm, db, collection, SETTINGS)
    assert "## Documentation (cite as doc:<chunk_id>)" in llm.log["user_messages"][0]


def test_baseline_flags_a_made_up_doc_citation(db, collection):
    llm = ScriptedLLM([lambda _r: calls(("submit_report", report_args("doc:rc-issuer-declines::999")))])
    result = run_system("no_rag", "TXN-2026-001", llm, db, collection, SETTINGS)
    assert any("doc:rc-issuer-declines::999" in w for w in result.citation_warnings)


# ---------------------------------------------------------------------------
# Runner, judge, budget guard, outputs
# ---------------------------------------------------------------------------


def test_runner_scores_every_pair_and_writes_the_outputs(db, collection, tmp_path):
    scenarios = select_scenarios(SCENARIOS, ids=["TXN-2026-001", "TXN-2026-029", "TXN-2026-038"])
    fake = OfflineFakeLLM()
    seen = []
    run = run_evaluation(scenarios, list(SYSTEMS), fake, db, collection, SETTINGS, judge_llm=fake,
                         on_record=lambda record, done, total: seen.append((done, total)))

    assert len(run.records) == 12 and seen[-1] == (12, 12)
    assert all(r.error is None for r in run.records)
    assert all(r.category_correct for r in run.records)
    assert all(r.judge_score == 2 for r in run.records)  # the fake judge compares categories
    no_rag = [r for r in run.records if r.system == "no_rag" and r.doc_grounded is not None]
    assert no_rag and not any(r.doc_grounded for r in no_rag)
    workflow = [r for r in run.records if r.system == "workflow"]
    assert all(r.attempts == 1 for r in workflow)

    config = {"started_at": "2026-12-15T10:00:00", "offline": True, "model": "offline-fake", "effort": "medium",
              "judge_model": "offline-fake", "scenario_count": 3, "scenario_selection": "ids"}
    summaries = write_outputs(tmp_path, config, run)
    assert [s.system for s in summaries] == list(SYSTEMS)
    for name in ("results.csv", "summary.csv", "reports.jsonl", "report.md", "config.json"):
        assert (tmp_path / name).exists(), name
    with (tmp_path / "results.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 12 and "report" not in rows[0]
    lines = (tmp_path / "reports.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["report"]["transaction_id"] == "TXN-2026-001"
    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "## Headline" in markdown and "offline fake LLM" in markdown and "Judge score" in markdown


def test_a_failed_run_is_recorded_and_counts_as_wrong(db, collection):
    # The scripted model only chats, never submits: the loop gives up after one nudge.
    from app.ai.llm import LLMTurn

    chat = LLMTurn(text="I think it was declined.", stop_reason="end_turn")
    llm = ScriptedLLM([chat, chat])
    run = run_evaluation([BY_ID["TXN-2026-001"]], ["no_rag"], llm, db, collection, SETTINGS)
    record = run.records[0]
    assert record.error and "InvestigationError" in record.error
    assert not record.cause_correct
    summary = summarize(run.records)[0]
    assert summary.errors == 1 and summary.cause_accuracy == 0.0


class PricedFake(OfflineFakeLLM):
    """The offline fake, billed as if it were Opus, to test the spending limit."""

    model = "claude-opus-5-5"


def test_spending_limit_stops_the_run_cleanly(db, collection):
    scenarios = select_scenarios(SCENARIOS, sample=5)
    run = run_evaluation(scenarios, ["agent"], PricedFake(), db, collection, SETTINGS, max_cost_usd=0.02)
    assert run.stopped_early and "Spending limit" in run.stopped_early
    assert 0 < len(run.records) < 5
    assert run.spent_usd >= 0.02


def test_judge_sees_the_answer_key_and_returns_a_grade(db):
    scenario = BY_ID["TXN-2026-001"]
    verdict = {"root_cause_score": 1, "unsupported_claims": ["Claims the card was stolen."], "reasoning": "Vague."}
    llm = ScriptedLLM([calls(("submit_grade", verdict))])
    result = judge_report(llm, scenario, "{txn}", "logs", make_report())
    assert result.verdict.root_cause_score == 1
    assert result.verdict.unsupported_claims == ["Claims the card was stolen."]
    assert [t.name for t in llm.log["tools"]] == [SUBMIT_GRADE.name]
    assert scenario.expected.root_cause in llm.log["user_messages"][0]


def test_judge_gets_one_chance_to_fix_a_bad_grade(db):
    bad = {"root_cause_score": 7, "unsupported_claims": [], "reasoning": "?"}
    good = {"root_cause_score": 2, "unsupported_claims": [], "reasoning": "Right."}
    llm = ScriptedLLM([calls(("submit_grade", bad)), calls(("submit_grade", good))])
    result = judge_report(llm, BY_ID["TXN-2026-001"], "{}", "", make_report())
    assert result.verdict.root_cause_score == 2
    assert llm.log["tool_results"][0][0].is_error


def test_cost_estimate_is_positive_and_orders_the_systems(db, collection):
    estimate = estimate_run(SCENARIOS[:5], list(SYSTEMS), "claude-opus-5-5", db, collection, "claude-opus-5-5")
    by_system = {e.system: e for e in estimate.per_system}
    assert all(e.cost_usd and e.cost_usd > 0 for e in estimate.per_system)
    # the agent re-sends its conversation several times, so it should be the most expensive
    assert by_system["agent"].input_tokens > by_system["workflow"].input_tokens > by_system["no_rag"].input_tokens
    assert by_system["rag_only"].input_tokens > by_system["no_rag"].input_tokens
    assert estimate.judge is not None and estimate.low_usd < estimate.total_usd < estimate.high_usd
    assert "Total: ~$" in format_estimate(estimate)

    unknown = estimate_run(SCENARIOS[:1], ["no_rag"], "some-other-model", db, collection)
    assert unknown.total_usd is None


def test_offline_cli_runs_end_to_end(tmp_path, monkeypatch, capsys):
    from scripts import evaluate

    monkeypatch.setattr("sys.argv", ["evaluate.py", "--offline", "--sample", "2", "--systems", "no_rag,workflow",
                                     "--out", str(tmp_path)])
    assert evaluate.main() == 0
    assert (tmp_path / "report.md").exists()
    out = capsys.readouterr().out
    assert "[  4/4]" in out and "Spent $0.00" in out


def test_eval_record_csv_fields_exclude_the_full_report():
    from app.evaluation.report import CSV_FIELDS

    assert "report" not in CSV_FIELDS and "cause_correct" in CSV_FIELDS
    assert set(CSV_FIELDS) < set(EvalRecord.model_fields)
