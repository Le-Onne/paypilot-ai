"""The tools the model can call, and the code that runs them.

Each tool is a thin wrapper around a function we already have:
    get_transaction        -> services/transaction_service.py   (Phase 1)
    get_transaction_logs   -> services/log_service.py           (Phase 1)
    search_docs            -> rag/retriever.py                  (Phase 2)

Tool results are plain text, because that is what the model reads best. The
toolbox also remembers which log lines and doc chunks it handed out, so the
investigator can check later that every citation in the report points at
something the model actually saw.
"""

from __future__ import annotations

from typing import Callable

from chromadb.api.models.Collection import Collection
from sqlalchemy.orm import Session

from app.ai.llm import ToolCall, ToolResult, ToolSpec
from app.api.schemas import TransactionOut
from app.rag import retriever
from app.services import log_service, transaction_service
from app.services.transaction_service import TransactionNotFoundError

GET_TRANSACTION = ToolSpec(
    name="get_transaction",
    description=(
        "Look up one payment transaction by id. Returns amount, currency, card brand and last 4 digits, "
        "entry mode, status, response code (with its meaning, category and whether it is retryable), "
        "STAN, RRN, merchant and terminal."
    ),
    input_schema={
        "type": "object",
        "properties": {"transaction_id": {"type": "string", "description": "e.g. TXN-2026-001"}},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
)

GET_TRANSACTION_LOGS = ToolSpec(
    name="get_transaction_logs",
    description=(
        "Get the step-by-step processing log of a transaction, in order: terminal, payment gateway, "
        "acquirer host, card network, issuer. Each line starts with its sequence number, which you cite as log:<n>."
    ),
    input_schema=GET_TRANSACTION.input_schema,
)

SEARCH_DOCS = ToolSpec(
    name="search_docs",
    description=(
        "Semantic search over PayPilot's payment documentation: response code meanings, concepts "
        "(transaction flow, 3-D Secure, timeouts and reversals), investigation runbooks and policies "
        "(escalation, retries, merchant communication). Each result starts with a [chunk_id]; cite it as doc:<chunk_id>."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What you want to know, in plain language."},
            "category": {
                "type": "string",
                "enum": ["any", "response_code", "concept", "runbook", "policy"],
                "description": "Limit to one kind of document, or 'any'.",
            },
            "response_code": {
                "type": "string",
                "description": "Only docs about this response code, e.g. 05 or GW-TIMEOUT. Empty string for no filter.",
            },
        },
        "required": ["query", "category", "response_code"],
        "additionalProperties": False,
    },
)

SEARCH_TOP_K = 4


class InvestigationToolbox:
    """Runs tool calls against the database and the knowledge base."""

    specs = [GET_TRANSACTION, GET_TRANSACTION_LOGS, SEARCH_DOCS]

    def __init__(self, db: Session, collection: Collection):
        self.db = db
        self.collection = collection
        self.seen_transactions: set[str] = set()
        self.seen_log_lines: dict[str, set[int]] = {}  # transaction id -> sequences returned
        self.seen_chunk_ids: set[str] = set()
        self.search_outputs: list[str] = []  # every search_docs result text, in order (used by Phase 4)
        self._handlers: dict[str, Callable[..., str]] = {
            GET_TRANSACTION.name: self.get_transaction,
            GET_TRANSACTION_LOGS.name: self.get_transaction_logs,
            SEARCH_DOCS.name: self.search_docs,
        }

    def run(self, call: ToolCall) -> ToolResult:
        """Run one tool call. Errors go back to the model as text so it can adapt."""
        handler = self._handlers.get(call.name)
        if handler is None:
            return ToolResult(call.id, f"Unknown tool {call.name!r}.", is_error=True)
        try:
            return ToolResult(call.id, handler(**call.arguments))
        except TransactionNotFoundError as exc:
            return ToolResult(call.id, str(exc), is_error=True)
        except (TypeError, ValueError) as exc:  # bad or missing arguments
            return ToolResult(call.id, f"Invalid arguments for {call.name}: {exc}", is_error=True)

    # --- the tools ----------------------------------------------------------

    def get_transaction(self, transaction_id: str) -> str:
        transaction = transaction_service.get_transaction(self.db, transaction_id.strip())
        self.seen_transactions.add(transaction.transaction_id)
        return format_transaction(transaction)

    def get_transaction_logs(self, transaction_id: str) -> str:
        transaction_id = transaction_id.strip()
        logs = log_service.get_transaction_logs(self.db, transaction_id)
        self.seen_log_lines.setdefault(transaction_id, set()).update(line.sequence for line in logs)
        return format_logs(transaction_id, logs)

    def search_docs(self, query: str, category: str = "any", response_code: str = "") -> str:
        results = retriever.search_docs(
            self.collection,
            query,
            top_k=SEARCH_TOP_K,
            category=None if category in ("", "any") else category,
            response_code=response_code.strip() or None,
        )
        self.seen_chunk_ids.update(r.chunk_id for r in results)
        text = retriever.format_results_for_llm(results)
        self.search_outputs.append(f"search_docs({query!r}, category={category!r}, response_code={response_code!r}):\n{text}")
        return text


# --- formatting, shared with the Phase 4 workflow's fetch steps -------------


def format_transaction(transaction) -> str:
    """A transaction (ORM object) as the JSON text the model reads."""
    return TransactionOut.model_validate(transaction).model_dump_json(indent=2)


def format_logs(transaction_id: str, logs) -> str:
    """Log lines (ORM objects or TransactionLogOut) as numbered text, one line each."""
    if not logs:
        return f"No log lines recorded for {transaction_id}."
    lines = [
        f"{line.sequence:>2}  {line.logged_at.isoformat()}  {line.component:<16} {line.level:<5} "
        f"{line.event}: {line.message}"
        for line in logs
    ]
    return f"Processing log for {transaction_id} ({len(logs)} lines):\n" + "\n".join(lines)
