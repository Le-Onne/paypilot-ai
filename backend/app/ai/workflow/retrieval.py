"""Targeted document retrieval: one search plan per kind of failure.

In Phase 3 the model chose its own searches. That works, but it can forget
the runbook, or search for "55" when the code was "05". Here, once we know
the failure type, code runs the searches a human investigator would run for
that type: the code's meaning, the matching runbook, and the relevant policy.
Filters (category + response code) make each search precise; the model can
still search for more during analysis.
"""

from __future__ import annotations

from dataclasses import dataclass

from chromadb.api.models.Collection import Collection

from app.ai.workflow.state import FailureClassification
from app.rag import retriever
from app.rag.retriever import DocSearchResult

TOP_K_PER_SEARCH = 2


@dataclass(frozen=True)
class Search:
    query: str  # may use {code} and {description}
    category: str | None  # response_code, concept, runbook, policy, or None for any
    filter_by_code: bool = True  # only docs that list this response code


# branch name -> the searches to run. The branch names are also the graph's node names.
RETRIEVAL_PLANS: dict[str, list[Search]] = {
    "issuer_decline_docs": [
        Search("response code {code} {description} meaning", "response_code"),
        Search("how to investigate an issuer decline {code}", "runbook"),
        Search("can the merchant retry after decline {code} {description}", "policy"),
    ],
    "network_system_docs": [
        Search("response code {code} {description} meaning", "response_code"),
        Search("how to investigate {description} {code}", "runbook"),
        Search("retry and escalation for {code} {description}", "policy"),
        Search("timeouts, stand-in and reversals", "concept"),
    ],
    "gateway_docs": [
        Search("gateway error {code} {description}", "response_code"),
        Search("how to investigate {description} {code}", "runbook"),
        Search("timeouts and reversals: was the cardholder charged", "concept"),
        Search("retry and escalation for {code} {description}", "policy"),
    ],
    "authentication_docs": [
        Search("{code} {description}", "response_code"),
        Search("how to investigate a 3-D Secure authentication failure", "runbook"),
        Search("how 3-D Secure challenge and frictionless flows work", "concept"),
    ],
    "approved_docs": [
        Search("how a card payment flows from terminal to issuer", "concept", filter_by_code=False),
    ],
    "general_docs": [
        Search("{code} {description}", None, filter_by_code=False),
        Search("how a card payment flows from terminal to issuer", "concept", filter_by_code=False),
        Search("explaining a failed payment to the merchant", "policy", filter_by_code=False),
    ],
}

# failure type -> branch (used by the graph's conditional edge)
BRANCH_FOR_FAILURE_TYPE = {
    "ISSUER_DECLINE": "issuer_decline_docs",
    "NETWORK_ERROR": "network_system_docs",
    "SYSTEM_ERROR": "network_system_docs",
    "GATEWAY_ERROR": "gateway_docs",
    "GATEWAY_REJECTED": "gateway_docs",
    "AUTHENTICATION_FAILED": "authentication_docs",
    "NO_FAILURE": "approved_docs",
    "UNKNOWN": "general_docs",
}


def run_plan(collection: Collection, branch: str, classification: FailureClassification) -> list[DocSearchResult]:
    """Run every search of the branch's plan; return the unique chunks in order found."""
    code = classification.response_code or ""
    description = classification.description or ""
    found: dict[str, DocSearchResult] = {}
    for search in RETRIEVAL_PLANS[branch]:
        query = search.query.format(code=code, description=description).strip() or "payment failure"
        results = retriever.search_docs(
            collection,
            query,
            top_k=TOP_K_PER_SEARCH,
            category=search.category,
            response_code=code if (search.filter_by_code and code) else None,
        )
        for result in results:
            found.setdefault(result.chunk_id, result)
    return list(found.values())
