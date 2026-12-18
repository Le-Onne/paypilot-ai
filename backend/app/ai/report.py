"""The structured investigation report, and the JSON Schema the model fills in.

Why structured? Free text is hard to check. A fixed shape (facts, probable
cause, evidence, actions, uncertainties) lets the API return clean JSON, lets
a UI render it, and lets us verify every citation in code (and, in Phase 5,
score reports automatically).

Citations use one of three formats, so each claim points at something real:
    transaction:<field>    a field of the transaction record, e.g. transaction:response_code
    log:<sequence>         a processing log line, e.g. log:8
    doc:<chunk_id>         a documentation chunk from search_docs, e.g. doc:rc-issuer-declines::001
"""

from __future__ import annotations

import copy
from typing import Literal

from pydantic import BaseModel, Field

CauseCategory = Literal[
    "ISSUER_DECLINE",
    "NETWORK_ERROR",
    "SYSTEM_ERROR",
    "GATEWAY_ERROR",
    "GATEWAY_REJECTED",
    "AUTHENTICATION_FAILED",
    "NO_FAILURE",  # the transaction was actually approved
    "UNKNOWN",
]
Confidence = Literal["high", "medium", "low"]
ActionOwner = Literal["merchant", "support", "acquirer_operations", "cardholder"]

CITATION_HELP = "One of transaction:<field>, log:<sequence> or doc:<chunk_id>."


class Fact(BaseModel):
    statement: str = Field(description="Something the data shows directly, e.g. 'Amount was MYR 250.00'.")
    citation: str = Field(description=CITATION_HELP)


class ProbableCause(BaseModel):
    category: CauseCategory
    summary: str = Field(description="One sentence: what went wrong.")
    explanation: str = Field(description="Why you believe it, in a few sentences of plain language.")
    confidence: Confidence


class Evidence(BaseModel):
    claim: str = Field(description="A point that supports (or weakens) the probable cause.")
    citation: str = Field(description=CITATION_HELP)


class RecommendedAction(BaseModel):
    action: str
    owner: ActionOwner
    citation: str = Field(description="The doc:<chunk_id> this advice comes from, or an empty string.")


class InvestigationReport(BaseModel):
    transaction_id: str
    summary: str = Field(description="Two or three sentences a support agent can read to a merchant.")
    facts: list[Fact]
    probable_cause: ProbableCause
    evidence: list[Evidence]
    recommended_actions: list[RecommendedAction]
    uncertainties: list[str] = Field(description="What the data cannot tell us. Empty list if none.")


def strict_json_schema(model: type[BaseModel]) -> dict:
    """Pydantic's JSON Schema, reshaped for strict tool use.

    Strict mode wants every object closed (`additionalProperties: false`). We
    also inline `$ref`s so the schema is one self-contained tree, which is
    easier to read and supported by every provider.
    """
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(copy.deepcopy(definitions[node["$ref"].split("/")[-1]]))
            node = {key: resolve(value) for key, value in node.items() if key != "title"}
            if node.get("type") == "object":
                node["additionalProperties"] = False
            return node
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)
