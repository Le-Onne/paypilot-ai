"""Tests for Phase 3: tool calling and the investigation loop.

No real LLM is called. `ScriptedLLM` plays the model's part from a script,
so each test controls exactly which tools "the model" calls and what report
it submits. This tests *our* code (tool execution, the loop, validation,
citation checks, the API) deterministically, for free, and offline.

Whether the real model investigates *well* is a different question, answered
by the evaluation in Phase 5.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from types import SimpleNamespace

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from app.ai import anthropic_client
from app.ai.anthropic_client import FALLBACK_BETA, AnthropicLLM
from app.ai.investigator import SUBMIT_REPORT, InvestigationError, investigate
from app.ai.llm import (
    LLMNotConfiguredError,
    LLMTurn,
    ToolCall,
    ToolResult,
    ToolSpec,
    create_llm_client,
    get_llm_client,
)
from app.ai.report import InvestigationReport, strict_json_schema
from app.ai.tools import InvestigationToolbox
from app.config import PROJECT_ROOT, Settings
from app.main import app
from app.rag.indexer import index_documents
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.rag.vector_store import get_docs_collection, get_or_create_collection, recreate_collection
from app.services.transaction_service import TransactionNotFoundError

DOCS_DIR = PROJECT_ROOT / "data" / "documentation"
TXN = "TXN-2026-001"


# ---------------------------------------------------------------------------
# A scripted stand-in for the LLM
# ---------------------------------------------------------------------------

# A script step is either a ready LLMTurn, or a function that builds one from
# the tool results the "model" just received (so it can cite real chunk ids).
Step = LLMTurn | Callable[[list[ToolResult]], LLMTurn]


class ScriptedConversation:
    def __init__(self, script: list[Step], log: dict):
        self.script = script  # shared with ScriptedLLM: a second conversation continues the same script
        self.log = log

    def send_user_message(self, text: str) -> LLMTurn:
        self.log["user_messages"].append(text)
        return self._next([])

    def send_tool_results(self, results: list[ToolResult]) -> LLMTurn:
        self.log["tool_results"].append(results)
        return self._next(results)

    def _next(self, results: list[ToolResult]) -> LLMTurn:
        if not self.script:
            raise AssertionError("The scripted LLM ran out of steps")
        step = self.script.pop(0)
        return step(results) if callable(step) else step


class ScriptedLLM:
    model = "scripted-test-model"

    def __init__(self, script: list[Step]):
        self.script = script
        self.log: dict = {"system": None, "tools": None, "user_messages": [], "tool_results": []}

    def start_conversation(self, system: str, tools: list[ToolSpec]) -> ScriptedConversation:
        self.log["system"] = system
        self.log["tools"] = tools
        return ScriptedConversation(self.script, self.log)


def calls(*specs: tuple[str, dict]) -> LLMTurn:
    return LLMTurn(
        text="",
        tool_calls=[ToolCall(id=f"call_{name}_{i}", name=name, arguments=args) for i, (name, args) in enumerate(specs)],
        stop_reason="tool_use",
        input_tokens=100,
        output_tokens=20,
    )


def report_args(doc_citation: str = "doc:none", **overrides) -> dict:
    report = {
        "transaction_id": TXN,
        "summary": "The cardholder's bank declined the RM250 Visa payment with code 05 (Do not honour).",
        "facts": [
            {"statement": "Amount was MYR 250.00.", "citation": "transaction:amount"},
            {"statement": "The issuer answered with response code 05.", "citation": "log:8"},
        ],
        "probable_cause": {
            "category": "ISSUER_DECLINE",
            "summary": "The issuer declined the authorization.",
            "explanation": "The request reached the issuer, which answered 05. No gateway or network errors.",
            "confidence": "high",
        },
        "evidence": [
            {"claim": "Response code is 05.", "citation": "transaction:response_code"},
            {"claim": "05 is a generic issuer decline.", "citation": doc_citation},
        ],
        "recommended_actions": [
            {"action": "Ask the cardholder to contact their bank.", "owner": "cardholder", "citation": doc_citation},
        ],
        "uncertainties": ["The issuer's internal reason for the decline is not visible to us."],
    }
    report.update(overrides)
    return report


def first_chunk_id(results: list[ToolResult]) -> str:
    match = re.search(r"^\[([^\]]+)\]", results[0].content, re.MULTILINE)
    assert match, results[0].content
    return match.group(1)


def happy_script() -> list[Step]:
    """Look up the transaction and logs, search the docs, submit a report citing the top chunk."""
    return [
        calls(("get_transaction", {"transaction_id": TXN}), ("get_transaction_logs", {"transaction_id": TXN})),
        calls(("search_docs", {"query": "response code 05 do not honour", "category": "any", "response_code": "05"})),
        lambda results: calls(("submit_report", report_args(f"doc:{first_chunk_id(results)}"))),
    ]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def chroma_client(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma_ai")
    return chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))


@pytest.fixture(scope="module")
def collection(chroma_client):
    col = recreate_collection(chroma_client, "test_ai_docs", "hashing")
    index_documents(DOCS_DIR, col)
    return col


# ---------------------------------------------------------------------------
# The investigation loop
# ---------------------------------------------------------------------------


def test_happy_path_investigation(db, collection):
    llm = ScriptedLLM(happy_script())

    result = investigate(TXN, llm, db, collection)

    assert result.transaction_id == TXN
    assert result.model == "scripted-test-model"
    assert result.report.probable_cause.category == "ISSUER_DECLINE"
    assert result.citation_warnings == []
    assert [c.name for c in result.tool_calls] == [
        "get_transaction", "get_transaction_logs", "search_docs", "submit_report",
    ]
    assert result.llm_turns == 3
    assert result.input_tokens == 300 and result.output_tokens == 60

    # The model was given the four tools and the transaction id to investigate.
    assert [t.name for t in llm.log["tools"]] == ["get_transaction", "get_transaction_logs", "search_docs", "submit_report"]
    assert TXN in llm.log["user_messages"][0]
    # Both parallel tool results went back together, with real data in them.
    first_results = llm.log["tool_results"][0]
    assert len(first_results) == 2 and not any(r.is_error for r in first_results)
    assert '"response_code": "05"' in first_results[0].content
    assert "Issuer response received: 05." in first_results[1].content


def test_unknown_transaction_fails_before_calling_the_llm(db, collection):
    llm = ScriptedLLM([])
    with pytest.raises(TransactionNotFoundError):
        investigate("TXN-NOPE", llm, db, collection)
    assert llm.log["system"] is None  # no conversation was started, no tokens spent


def test_empty_knowledge_base_fails_fast(db, chroma_client):
    empty = get_or_create_collection(chroma_client, "empty_docs", "hashing")
    with pytest.raises(KnowledgeBaseNotReadyError):
        investigate(TXN, ScriptedLLM([]), db, empty)


def test_tool_errors_are_sent_back_to_the_model(db, collection):
    script = [
        calls(("get_transaction", {"transaction_id": "TXN-TYPO"}), ("no_such_tool", {})),
        calls(("get_transaction", {"transaction_id": TXN}), ("get_transaction_logs", {"transaction_id": TXN})),
        calls(("submit_report", report_args(evidence=[{"claim": "Code 05", "citation": "transaction:response_code"}],
                                            recommended_actions=[]))),
    ]
    llm = ScriptedLLM(script)

    result = investigate(TXN, llm, db, collection)

    errors = llm.log["tool_results"][0]
    assert [r.is_error for r in errors] == [True, True]
    assert "TXN-TYPO not found" in errors[0].content
    assert "Unknown tool" in errors[1].content
    assert [c.is_error for c in result.tool_calls[:2]] == [True, True]
    assert result.citation_warnings == []


def test_invalid_report_is_rejected_and_resubmitted(db, collection):
    bad = report_args()
    bad["probable_cause"] = {**bad["probable_cause"], "category": "ALIENS"}
    script = [
        calls(("get_transaction", {"transaction_id": TXN}), ("get_transaction_logs", {"transaction_id": TXN})),
        calls(("submit_report", bad)),
        calls(("submit_report", report_args(evidence=[{"claim": "Code 05", "citation": "transaction:response_code"}],
                                            recommended_actions=[]))),
    ]
    llm = ScriptedLLM(script)

    result = investigate(TXN, llm, db, collection)

    rejection = llm.log["tool_results"][1][0]
    assert rejection.is_error and "invalid" in rejection.content
    assert result.report.probable_cause.category == "ISSUER_DECLINE"


def test_text_answer_gets_one_nudge(db, collection):
    script = [
        LLMTurn(text="It was declined by the issuer.", stop_reason="end_turn"),
        *happy_script(),
    ]
    llm = ScriptedLLM(script)

    result = investigate(TXN, llm, db, collection)

    assert "submit_report" in llm.log["user_messages"][1]
    assert result.report.transaction_id == TXN


def test_gives_up_if_the_model_never_submits(db, collection):
    script = [LLMTurn(text="Declined.", stop_reason="end_turn"), LLMTurn(text="Still declined.", stop_reason="end_turn")]
    with pytest.raises(InvestigationError, match="without submitting"):
        investigate(TXN, ScriptedLLM(script), db, collection)


def test_stops_after_max_turns(db, collection):
    looping = [calls(("get_transaction", {"transaction_id": TXN})) for _ in range(5)]
    with pytest.raises(InvestigationError, match="3 model turns"):
        investigate(TXN, ScriptedLLM(looping), db, collection, max_turns=3)


@pytest.mark.parametrize("stop_reason, message", [("refusal", "declined"), ("max_tokens", "LLM_MAX_TOKENS")])
def test_refusal_and_truncation_raise(db, collection, stop_reason, message):
    with pytest.raises(InvestigationError, match=message):
        investigate(TXN, ScriptedLLM([LLMTurn(text="", stop_reason=stop_reason)]), db, collection)


def test_made_up_citations_are_flagged(db, collection):
    script = [
        calls(("get_transaction", {"transaction_id": TXN}), ("get_transaction_logs", {"transaction_id": TXN})),
        calls(("submit_report", report_args(
            "doc:rc-invented::099",
            facts=[
                {"statement": "Log line 99 says so.", "citation": "log:99"},
                {"statement": "The CVV was wrong.", "citation": "transaction:cvv_result"},
                {"statement": "Trust me.", "citation": "my memory"},
            ],
        ))),
    ]

    warnings = investigate(TXN, ScriptedLLM(script), db, collection).citation_warnings

    assert any("log:99" in w and "no such log line" in w for w in warnings)
    assert any("cvv_result" in w and "no such transaction field" in w for w in warnings)
    assert any("my memory" in w and "not in the form" in w for w in warnings)
    assert any("rc-invented::099" in w and "never returned" in w for w in warnings)


def test_toolbox_search_docs_filters_and_tracks_chunks(db, collection):
    toolbox = InvestigationToolbox(db, collection)
    result = toolbox.run(ToolCall("c1", "search_docs", {"query": "what to check", "category": "runbook",
                                                       "response_code": "GW-TIMEOUT"}))
    assert not result.is_error
    assert toolbox.seen_chunk_ids and all(cid.startswith("runbook-") for cid in toolbox.seen_chunk_ids)


def test_toolbox_rejects_bad_arguments(db, collection):
    result = InvestigationToolbox(db, collection).run(ToolCall("c1", "get_transaction", {"txn": TXN}))
    assert result.is_error and "Invalid arguments" in result.content


# ---------------------------------------------------------------------------
# Report schema
# ---------------------------------------------------------------------------


def test_report_schema_is_strict_and_self_contained():
    schema = strict_json_schema(InvestigationReport)
    assert "$ref" not in str(schema) and "$defs" not in schema

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for value in node.values():
                yield from objects(value)
        elif isinstance(node, list):
            for item in node:
                yield from objects(item)

    for obj in objects(schema):
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    assert SUBMIT_REPORT.input_schema == schema


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def ai_client(client, collection):
    """The API client with the test docs collection; each test sets the LLM."""
    app.dependency_overrides[get_docs_collection] = lambda: collection
    yield client
    app.dependency_overrides.pop(get_docs_collection, None)
    app.dependency_overrides.pop(get_llm_client, None)


def test_api_investigation(ai_client):
    app.dependency_overrides[get_llm_client] = lambda: ScriptedLLM(happy_script())

    response = ai_client.post("/investigations", json={"transaction_id": TXN, "engine": "agent"})

    assert response.status_code == 200
    body = response.json()
    assert body["engine"] == "agent" and body["workflow"] is None
    assert body["report"]["probable_cause"]["category"] == "ISSUER_DECLINE"
    assert body["citation_warnings"] == []
    assert body["tool_calls"][0] == {"name": "get_transaction", "arguments": {"transaction_id": TXN}, "is_error": False}


def test_api_unknown_transaction_is_404(ai_client):
    app.dependency_overrides[get_llm_client] = lambda: ScriptedLLM([])
    assert ai_client.post("/investigations", json={"transaction_id": "TXN-NOPE"}).status_code == 404


def test_api_without_llm_credentials_is_503(ai_client):
    def not_configured():
        raise LLMNotConfiguredError("No Anthropic credentials.")

    app.dependency_overrides[get_llm_client] = not_configured
    response = ai_client.post("/investigations", json={"transaction_id": TXN})
    assert response.status_code == 503
    assert "credentials" in response.json()["detail"]


def test_api_model_failure_is_502(ai_client):
    app.dependency_overrides[get_llm_client] = lambda: ScriptedLLM([LLMTurn(text="", stop_reason="refusal")])
    assert ai_client.post("/investigations", json={"transaction_id": TXN}).status_code == 502


# ---------------------------------------------------------------------------
# Anthropic adapter (with a fake SDK client: no network)
# ---------------------------------------------------------------------------


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def create(self, **kwargs):
        # Copy the message list: the adapter appends to it after we return.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def fake_response(content, stop_reason):
    return SimpleNamespace(content=content, stop_reason=stop_reason,
                           usage=SimpleNamespace(input_tokens=50, output_tokens=10))


def test_anthropic_adapter_translates_requests_and_responses():
    tool_use = SimpleNamespace(type="tool_use", id="toolu_1", name="get_transaction", input={"transaction_id": TXN})
    thinking = SimpleNamespace(type="thinking", thinking="")
    text = SimpleNamespace(type="text", text="Done.")
    messages = FakeMessages([fake_response([thinking, tool_use], "tool_use"), fake_response([text], "end_turn")])
    sdk = SimpleNamespace(beta=SimpleNamespace(messages=messages), messages=None)
    llm = AnthropicLLM(sdk, model="claude-opus-5-5", effort="high", max_tokens=1234)
    spec = ToolSpec("get_transaction", "Look up a transaction", {"type": "object"})

    conversation = llm.start_conversation("system prompt", [spec])
    first = conversation.send_user_message("Investigate")
    second = conversation.send_tool_results([ToolResult("toolu_1", "{...}")])

    assert first.tool_calls == [ToolCall("toolu_1", "get_transaction", {"transaction_id": TXN})]
    assert first.stop_reason == "tool_use" and first.input_tokens == 50
    assert second.text == "Done." and second.tool_calls == []

    request = messages.requests[0]
    assert request["model"] == "claude-opus-5-5" and request["max_tokens"] == 1234
    assert request["system"] == "system prompt"
    assert request["output_config"] == {"effort": "high"}
    assert request["tools"] == [{"name": "get_transaction", "description": "Look up a transaction",
                                 "input_schema": {"type": "object"}, "strict": True}]
    assert request["betas"] == [FALLBACK_BETA] and request["fallbacks"] == "default"

    # Second request replays the assistant turn unchanged (thinking block included),
    # then the tool result quoting the tool_use id.
    history = messages.requests[1]["messages"]
    assert history[1] == {"role": "assistant", "content": [thinking, tool_use]}
    assert history[2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1",
                                        "content": "{...}", "is_error": False}


def test_anthropic_adapter_without_fallback_uses_plain_endpoint():
    messages = FakeMessages([fake_response([SimpleNamespace(type="text", text="hi")], "end_turn")])
    sdk = SimpleNamespace(messages=messages, beta=None)
    llm = AnthropicLLM(sdk, model="claude-opus-5-5", refusal_fallback=False)
    llm.start_conversation("s", []).send_user_message("hello")
    assert "betas" not in messages.requests[0] and "fallbacks" not in messages.requests[0]


def test_missing_credentials_become_not_configured(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    class NoCredentials:
        def create(self, **kwargs):
            raise TypeError("Could not resolve authentication method. Expected one of api_key...")

    sdk = SimpleNamespace(beta=SimpleNamespace(messages=NoCredentials()))
    llm = AnthropicLLM(sdk, model="claude-opus-5-5")
    with pytest.raises(LLMNotConfiguredError, match="ANTHROPIC_API_KEY"):
        llm.start_conversation("s", []).send_user_message("hi")


def test_create_llm_client_reads_settings():
    settings = Settings(_env_file=None, anthropic_api_key="sk-test", llm_model="claude-sonnet-5-5", llm_effort="low")
    llm = create_llm_client(settings)
    assert isinstance(llm, anthropic_client.AnthropicLLM)
    assert llm.model == "claude-sonnet-5-5" and llm.effort == "low"
    assert llm.client.api_key == "sk-test"

    with pytest.raises(LLMNotConfiguredError, match="Unknown LLM_PROVIDER"):
        create_llm_client(Settings(_env_file=None, llm_provider="nope"))
