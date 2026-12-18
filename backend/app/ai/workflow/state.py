"""What flows through the graph: the shared state, and the dependencies.

LangGraph in two sentences: a *graph* is a set of *nodes* (plain Python
functions) joined by *edges*. Every node reads the shared *state* and returns
a dict of the keys it wants to change; LangGraph merges that into the state
and follows the edges to the next node.

Two kinds of data, kept apart on purpose:
- InvestigationState: plain data that changes as the investigation goes
  (what we fetched, what we found). Like a request-scoped DTO that each step
  enriches.
- WorkflowDeps: the things nodes *use* but never change: the database session,
  the vector store, the LLM client. LangGraph passes them to every node as
  `runtime.context` (think: constructor injection in Spring), so they stay
  out of the state.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, TypedDict

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.investigator import ToolCallRecord
from app.ai.llm import LLMClient
from app.ai.report import InvestigationReport


class FailureClassification(BaseModel):
    """The rule-based verdict of the classify step (no LLM involved)."""

    failure_type: str  # a report CauseCategory, e.g. ISSUER_DECLINE or NO_FAILURE
    response_code: str | None
    description: str | None  # e.g. "Do not honour"
    is_retryable: bool | None
    failure_point: str | None  # component of the first WARN/ERROR log line, e.g. ISSUER
    signals: list[str]  # the WARN/ERROR log lines, e.g. "log:8 ISSUER WARN ISSUER_RESPONSE: ..."
    related_transaction_ids: list[str]  # other transactions the logs mention (e.g. the original of a duplicate)


class InvestigationState(TypedDict, total=False):
    # Input
    transaction_id: str

    # Filled by fetch_transaction / fetch_logs
    transaction: dict  # TransactionOut as JSON-friendly data
    transaction_text: str  # the same, as the text the model reads
    log_lines: list[dict]  # TransactionLogOut rows
    logs_text: str

    # Filled by classify_failure
    classification: FailureClassification

    # Filled by the retrieval branch that ran
    branch: str
    docs_text: str  # the retrieved chunks, formatted with their [chunk_id]s

    # Filled by analyze / check_report (they can run more than once)
    draft: InvestigationReport
    attempts: int
    problems: list[str]  # what check_report found wrong with the draft
    citation_warnings: list[str]

    # `Annotated[..., operator.add]` sets a *reducer*: when a node returns this
    # key, LangGraph ADDS the value to what is there instead of replacing it.
    # That is how the trail and token counts accumulate across nodes and retries.
    seen_chunk_ids: Annotated[list[str], operator.add]  # every chunk shown to the model (for citation checks)
    extra_context: Annotated[list[str], operator.add]  # extra searches the model ran during analysis
    tool_calls: Annotated[list[ToolCallRecord], operator.add]
    llm_turns: Annotated[int, operator.add]
    input_tokens: Annotated[int, operator.add]
    output_tokens: Annotated[int, operator.add]
    path: Annotated[list[str], operator.add]  # nodes visited, in order


@dataclass
class WorkflowDeps:
    """Passed to every node as `runtime.context`. Not part of the state."""

    llm: LLMClient
    db: Session
    collection: Collection
    max_turns: int = 6  # model turns per analysis attempt
    max_attempts: int = 2  # analysis attempts in total (1 = no revision)
