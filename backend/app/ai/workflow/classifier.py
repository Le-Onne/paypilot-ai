"""Classify the failure with plain rules, before any LLM call.

Why not ask the LLM? Because the answer is already in the data: every
response code has a category in the reference table (05 -> ISSUER_DECLINE,
GW-TIMEOUT -> GATEWAY_ERROR, ...). Code that looks it up is instant, free,
and always gives the same answer. A good rule of thumb for AI systems:
use deterministic code for what it can do, and the LLM for what it can't
(here: reading the logs and explaining *why* in plain language).

The classification decides which branch of the graph runs next.
"""

from __future__ import annotations

import re
from typing import get_args

from app.ai.report import CauseCategory
from app.ai.workflow.state import FailureClassification

KNOWN_CATEGORIES = set(get_args(CauseCategory)) - {"NO_FAILURE", "UNKNOWN"}
TRANSACTION_ID = re.compile(r"\bTXN-\d{4}-\d{3,}\b")


def classify(transaction: dict, log_lines: list[dict]) -> FailureClassification:
    response = transaction.get("response") or {}
    category = response.get("category")

    if transaction.get("status") == "APPROVED" and category == "APPROVED":
        failure_type = "NO_FAILURE"
    elif category in KNOWN_CATEGORIES:
        failure_type = category
    else:
        # No response code, or one we don't know: let the LLM work it out from the logs.
        failure_type = "UNKNOWN"

    flagged = [line for line in log_lines if line["level"] in ("WARN", "ERROR")]
    signals = [
        f"log:{line['sequence']} {line['component']} {line['level']} {line['event']}: {line['message']}"
        for line in flagged
    ]
    # Where did it go wrong? The component that logged the first warning or error.
    failure_point = flagged[0]["component"] if flagged and failure_type != "NO_FAILURE" else None

    own_id = transaction["transaction_id"]
    related = sorted(
        {match for line in log_lines for match in TRANSACTION_ID.findall(line["message"]) if match != own_id}
    )

    return FailureClassification(
        failure_type=failure_type,
        response_code=transaction.get("response_code"),
        description=response.get("description"),
        is_retryable=response.get("is_retryable"),
        failure_point=failure_point,
        signals=signals,
        related_transaction_ids=related,
    )


def describe(classification: FailureClassification) -> str:
    """The classification as a short text block for the analysis prompt."""
    c = classification
    lines = [
        f"Failure type (from the response code's category): {c.failure_type}",
        f"Response code: {c.response_code or 'none'}"
        + (f" ({c.description}, retryable: {'yes' if c.is_retryable else 'no'})" if c.description else ""),
        f"Stopped at: {c.failure_point or 'n/a'}",
    ]
    if c.signals:
        lines.append("Warnings and errors in the log:")
        lines += [f"  - {s}" for s in c.signals]
    if c.related_transaction_ids:
        lines.append(f"Other transactions mentioned in the log: {', '.join(c.related_transaction_ids)}")
    return "\n".join(lines)
