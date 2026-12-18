"""A rule-based stand-in for the LLM, so the whole evaluation can run offline for free.

It reads what it is sent (transaction JSON, numbered log lines, [chunk_id]
doc results) with regular expressions and fills in a report: category from
the response code's category, evidence from the WARN/ERROR log lines,
citations from what it was shown. It follows the same protocol as a real
model: in the agent it first calls get_transaction, get_transaction_logs and
search_docs; everywhere else it submits straight away. It can also act as
the judge.

Use it to try the evaluation pipeline (`scripts/evaluate.py --offline`) and
in the tests. Its scores say nothing about how good a real model is: it is
simply a fast, deterministic "model" that never hallucinates.
"""

from __future__ import annotations

import re

from app.ai.llm import LLMTurn, ToolCall, ToolResult, ToolSpec

TXN_ID = re.compile(r"\bTXN-\d{4}-\d{3,}\b")
LOG_LINE = re.compile(r"^\s*(\d+)\s+\S+\s+(\S+)\s+(INFO|WARN|ERROR)\s+(\w+): (.*)$", re.MULTILINE)
CHUNK = re.compile(r"^\[([^\]]+)\]", re.MULTILINE)
KNOWN = {
    "ISSUER_DECLINE", "NETWORK_ERROR", "SYSTEM_ERROR", "GATEWAY_ERROR", "GATEWAY_REJECTED", "AUTHENTICATION_FAILED",
}


def _field(text: str, name: str) -> str | None:
    match = re.search(rf'"{name}":\s*"([^"]*)"', text)
    return match.group(1) if match else None


def _turn(*calls: tuple[str, dict], tokens_in: int = 0) -> LLMTurn:
    return LLMTurn(
        text="",
        tool_calls=[ToolCall(id=f"fake_{name}_{i}", name=name, arguments=args) for i, (name, args) in enumerate(calls)],
        stop_reason="tool_use",
        input_tokens=tokens_in,
        output_tokens=250,
    )


class OfflineFakeLLM:
    model = "offline-fake"

    def start_conversation(self, system: str, tools: list[ToolSpec]) -> "FakeConversation":
        return FakeConversation({t.name for t in tools})


class FakeConversation:
    def __init__(self, tools: set[str]):
        self.tools = tools
        self.seen = ""  # everything sent so far, as one text
        self.transaction_id: str | None = None
        self.step = 0

    def send_user_message(self, text: str) -> LLMTurn:
        if self.transaction_id is None:
            match = TXN_ID.search(text)
            self.transaction_id = match.group(0) if match else "UNKNOWN"
        return self._respond(text)

    def send_tool_results(self, results: list[ToolResult]) -> LLMTurn:
        return self._respond("\n".join(r.content for r in results))

    def _respond(self, text: str) -> LLMTurn:
        self.seen += "\n" + text
        tokens_in = len(self.seen) // 4  # roughly what a real model would be billed
        self.step += 1

        if "submit_grade" in self.tools:
            return self._grade(tokens_in)
        if "submit_answer" in self.tools:  # Phase 6 follow-up questions
            return _turn(("submit_answer", self._answer()), tokens_in=tokens_in)

        # Agent mode: nothing has been looked up yet, so look it up like a real model would.
        if "get_transaction_logs" in self.tools:
            if self.step == 1:
                args = {"transaction_id": self.transaction_id}
                return _turn(("get_transaction", args), ("get_transaction_logs", args), tokens_in=tokens_in)
            if self.step == 2:
                code = _field(self.seen, "response_code") or ""
                description = _field(self.seen, "description") or ""
                query = {"query": f"response code {code} {description}".strip(), "category": "any",
                         "response_code": "" if code == "00" else code}
                return _turn(("search_docs", query), tokens_in=tokens_in)

        return _turn(("submit_report", self._report()), tokens_in=tokens_in)

    def _report(self) -> dict:
        text = self.seen
        status = _field(text, "status") or "UNKNOWN"
        code = _field(text, "response_code") or "none"
        description = _field(text, "description") or "unknown code"
        category = _field(text, "category")
        if status == "APPROVED":
            category = "NO_FAILURE"
        elif category not in KNOWN:
            category = "UNKNOWN"

        lines = LOG_LINE.findall(text)
        flagged = [line for line in lines if line[2] in ("WARN", "ERROR")]
        if category == "NO_FAILURE":
            flagged += [line for line in lines if line[3] in ("AUTH_RESULT", "STAND_IN_APPROVED", "CHALLENGE_RESULT")]
        chunks = list(dict.fromkeys(CHUNK.findall(text)))
        doc = f"doc:{chunks[0]}" if chunks else ""

        where = flagged[0][1] if flagged and category != "NO_FAILURE" else "none"
        evidence = [{"claim": f"{component} {event}: {message}", "citation": f"log:{seq}"}
                    for seq, component, _level, event, message in flagged[:5]]
        if doc:
            evidence.append({"claim": f"Documentation for response code {code}.", "citation": doc})
        outcome = "was approved" if status == "APPROVED" else f"was {status.lower()}"
        return {
            "transaction_id": self.transaction_id,
            "summary": f"Transaction {self.transaction_id} {outcome} with response code {code} ({description}).",
            "facts": [
                {"statement": f"Status is {status}.", "citation": "transaction:status"},
                {"statement": f"Response code is {code} ({description}).", "citation": "transaction:response_code"},
            ],
            "probable_cause": {
                "category": category,
                "summary": f"{description} (stopped at {where}).",
                "explanation": " ".join(message for *_rest, message in flagged[:5]) or "No warnings in the log.",
                "confidence": "medium",
            },
            "evidence": evidence or [{"claim": "Response code recorded.", "citation": "transaction:response_code"}],
            "recommended_actions": [
                {"action": "Follow the documented guidance for this code.", "owner": "support", "citation": doc}
            ],
            "uncertainties": [],
        }

    def _answer(self) -> dict:
        """A canned, still-cited answer to a follow-up question: points at the key log line and doc."""
        question = re.findall(r"## New question from the support agent\n(.+)", self.seen)
        lines = LOG_LINE.findall(self.seen)
        flagged = [line for line in lines if line[2] in ("WARN", "ERROR")] or lines[-1:]
        chunks = list(dict.fromkeys(CHUNK.findall(self.seen)))
        parts = ["(Offline demo: a rule-based stand-in wrote this, not a real model.)"]
        if question:
            parts.append(f'You asked: "{question[-1].strip()}".')
        citations = []
        if flagged:
            seq, component, _level, event, message = flagged[0]
            parts.append(f"The key event in the log is {event} from {component}: {message} [log:{seq}]")
            citations.append(f"log:{seq}")
        if chunks:
            parts.append(f"The documentation for this case is here [doc:{chunks[0]}].")
            citations.append(f"doc:{chunks[0]}")
        return {"answer": " ".join(parts), "citations": citations}

    def _grade(self, tokens_in: int) -> LLMTurn:
        expected = re.search(r"Expected category: (\w+)", self.seen)
        reported = re.search(r"Report category: (\w+)", self.seen)
        same = bool(expected and reported and expected.group(1) == reported.group(1))
        verdict = {
            "root_cause_score": 2 if same else 0,
            "unsupported_claims": [],
            "reasoning": "Offline fake judge: compares the categories only.",
        }
        return _turn(("submit_grade", verdict), tokens_in=tokens_in)
