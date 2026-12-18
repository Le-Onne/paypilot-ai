"""Follow-up questions on a finished investigation (Phase 6).

    agent: "Can the merchant just retry?"
      -> us:    rebuild the evidence: transaction, log, the docs the report cited
      -> model: maybe search_docs("retry policy 05") or get_transaction(<original>)
      -> model: submit_answer({answer: "No. Code 05 ... [doc:...]", citations: [...]})
      -> us:    check every citation points at evidence the model was given

The server keeps no chat state: the browser sends the report and the
conversation so far with each question. That keeps the API simple and means
nothing is stored. The evidence is fetched again from the database each time,
so the answer can't drift away from the data.
"""

from __future__ import annotations

import re

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.ai.investigator import CITATION, InvestigationError, ToolCallRecord, _citation_problem
from app.ai.llm import LLMClient, ToolResult, ToolSpec
from app.ai.prompts import FOLLOWUP_SYSTEM_PROMPT, SUBMIT_ANSWER_DESCRIPTION, followup_request
from app.ai.report import InvestigationReport, strict_json_schema
from app.ai.tools import GET_TRANSACTION, SEARCH_DOCS, InvestigationToolbox
from app.rag import retriever
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.services import transaction_service

MAX_TURNS = 5
MAX_HISTORY = 12  # earlier messages kept in the prompt (the newest ones)
INLINE_CITATION = re.compile(r"\[((?:transaction|log|doc):[^\]\s]+)\]")
NUDGE = "Please call submit_answer with your answer now. Don't answer in plain text."


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class Answer(BaseModel):
    """What the model submits."""

    answer: str = Field(description="The answer, with citations in square brackets after each claim, e.g. [log:8].")
    citations: list[str] = Field(description="Every citation used in the answer, e.g. ['log:8', 'doc:rc-x::001'].")


SUBMIT_ANSWER = ToolSpec(
    name="submit_answer",
    description=SUBMIT_ANSWER_DESCRIPTION,
    input_schema=strict_json_schema(Answer),
)


class FollowUpResult(BaseModel):
    transaction_id: str
    model: str
    answer: str
    citations: list[str]  # every citation used, inline or listed, deduplicated
    citation_warnings: list[str]
    tool_calls: list[ToolCallRecord]
    llm_turns: int
    input_tokens: int
    output_tokens: int


def answer_followup(
    transaction_id: str,
    report: InvestigationReport,
    history: list[ChatMessage],
    question: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
) -> FollowUpResult:
    transaction_id = transaction_id.strip()
    transaction_service.get_transaction(db, transaction_id)  # 404 before spending tokens
    if collection.count() == 0:
        raise KnowledgeBaseNotReadyError()

    # Rebuild the evidence through the toolbox, so the citation check knows what was shown.
    toolbox = InvestigationToolbox(db, collection)
    transaction_text = toolbox.get_transaction(transaction_id)
    logs_text = toolbox.get_transaction_logs(transaction_id)
    docs_text = _cited_docs(report, toolbox, collection)

    request = followup_request(
        transaction_id,
        transaction_text,
        logs_text,
        docs_text,
        report.model_dump_json(indent=2),
        [(m.role, m.content) for m in history[-MAX_HISTORY:]],
        question.strip(),
    )
    conversation = llm.start_conversation(FOLLOWUP_SYSTEM_PROMPT, [SEARCH_DOCS, GET_TRANSACTION, SUBMIT_ANSWER])

    trail: list[ToolCallRecord] = []
    usage = {"turns": 0, "input": 0, "output": 0}

    def count(turn):
        usage["turns"] += 1
        usage["input"] += turn.input_tokens
        usage["output"] += turn.output_tokens
        return turn

    turn = count(conversation.send_user_message(request))
    nudged = False
    while True:
        if turn.stop_reason == "refusal":
            raise InvestigationError("The model declined to answer this question.")
        if turn.stop_reason == "max_tokens":
            raise InvestigationError("The model ran out of output tokens; raise LLM_MAX_TOKENS.")
        if not turn.tool_calls:
            if nudged:
                raise InvestigationError("The model finished without submitting an answer.")
            nudged = True
            turn = count(conversation.send_user_message(NUDGE))
            continue

        results: list[ToolResult] = []
        answer: Answer | None = None
        for call in turn.tool_calls:
            if call.name == SUBMIT_ANSWER.name:
                try:
                    answer = Answer.model_validate(call.arguments)
                    result = ToolResult(call.id, "Answer received.")
                except ValidationError as exc:
                    result = ToolResult(call.id, f"The answer is invalid, fix it and resubmit:\n{exc}", is_error=True)
            else:
                result = toolbox.run(call)
            trail.append(ToolCallRecord(name=call.name, arguments=call.arguments, is_error=result.is_error))
            results.append(result)

        if answer is not None:
            citations = _all_citations(answer)
            return FollowUpResult(
                transaction_id=transaction_id,
                model=llm.model,
                answer=answer.answer.strip(),
                citations=citations,
                citation_warnings=_check(citations, transaction_id, toolbox),
                tool_calls=trail,
                llm_turns=usage["turns"],
                input_tokens=usage["input"],
                output_tokens=usage["output"],
            )
        if usage["turns"] >= MAX_TURNS:
            raise InvestigationError(f"No answer after {MAX_TURNS} model turns; giving up.")
        turn = count(conversation.send_tool_results(results))


def _cited_docs(report: InvestigationReport, toolbox: InvestigationToolbox, collection: Collection) -> str:
    """The documentation chunks the report cited, as citable text."""
    cited = [a.citation for a in report.recommended_actions] + [e.citation for e in report.evidence]
    cited += [f.citation for f in report.facts]
    chunk_ids = list(dict.fromkeys(c.strip()[4:] for c in cited if c.strip().startswith("doc:")))
    blocks = []
    for chunk_id in chunk_ids:
        chunk = retriever.get_chunk(collection, chunk_id)
        if chunk is None:
            continue
        toolbox.seen_chunk_ids.add(chunk_id)
        blocks.append(f"[{chunk_id}] (source: {chunk.source})\n{chunk.text}")
    if not blocks:
        return "None. Use search_docs if you need documentation."
    return "\n\n---\n\n".join(blocks)


def _all_citations(answer: Answer) -> list[str]:
    inline = INLINE_CITATION.findall(answer.answer)
    listed = [c.strip() for c in answer.citations if c.strip()]
    return list(dict.fromkeys(inline + listed))


def _check(citations: list[str], transaction_id: str, toolbox: InvestigationToolbox) -> list[str]:
    warnings = []
    for citation in citations:
        problem = (
            "not in the form transaction:<field>, log:<n> or doc:<chunk_id>"
            if not CITATION.match(citation)
            else _citation_problem(citation, transaction_id, toolbox)
        )
        if problem:
            warnings.append(f"answer citation {citation!r}: {problem}")
    return warnings
