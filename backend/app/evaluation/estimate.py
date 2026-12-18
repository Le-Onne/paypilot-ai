"""Estimate what a real evaluation run will cost, before spending anything.

How: build the actual prompt text each system would send for each scenario
(transaction, log, retrieved docs, system prompt, tool schemas), convert
characters to tokens (about 3.5 characters per token for this kind of text),
and multiply by how many model calls each system typically makes. Output
tokens (the report plus the model's thinking) are a fixed allowance.

It is a rough guide, shown as a range. Run a small subset first
(--sample 4) and look at the real cost per investigation in its report.
"""

from __future__ import annotations

import json

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.investigator import SUBMIT_REPORT
from app.ai.prompts import (
    SYSTEM_PROMPT,
    WORKFLOW_SYSTEM_PROMPT,
    baseline_request,
    baseline_system_prompt,
    evidence_pack,
)
from app.ai.tools import InvestigationToolbox, format_logs, format_transaction
from app.ai.workflow.classifier import classify, describe
from app.ai.workflow.nodes import ANALYSIS_TOOLS
from app.ai.workflow.retrieval import BRANCH_FOR_FAILURE_TYPE, run_plan
from app.api.schemas import TransactionLogOut, TransactionOut
from app.evaluation.dataset import EvalScenario
from app.evaluation.judge import JUDGE_SYSTEM_PROMPT, SUBMIT_GRADE
from app.evaluation.pricing import cost_usd
from app.evaluation.systems import NAIVE_TOP_K, naive_query
from app.rag import retriever
from app.services import log_service, transaction_service

CHARS_PER_TOKEN = 3.5
LOW, HIGH = 0.6, 1.6  # the range shown around the point estimate

# Typical shape of one investigation, per system: (model calls, output tokens in total).
# Output includes the model's thinking. Calls re-send the conversation, so they multiply input.
TYPICAL = {
    "no_rag": (1, 2500),
    "rag_only": (1, 2500),
    "workflow": (1.4, 3500),  # sometimes an extra search or a revision
    "agent": (4, 4000),  # look up, read logs, search (maybe twice), submit
}
JUDGE_OUTPUT_TOKENS = 700
REPORT_TOKENS = 1200  # a submitted report, as the judge reads it


class SystemEstimate(BaseModel):
    system: str
    investigations: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


class RunEstimate(BaseModel):
    model: str
    per_system: list[SystemEstimate]
    judge: SystemEstimate | None
    total_usd: float | None

    @property
    def low_usd(self) -> float | None:
        return None if self.total_usd is None else self.total_usd * LOW

    @property
    def high_usd(self) -> float | None:
        return None if self.total_usd is None else self.total_usd * HIGH


def _tokens(*texts: str) -> int:
    return int(sum(len(t) for t in texts) / CHARS_PER_TOKEN)


def _tools_text(tools) -> str:
    return json.dumps([{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools])


def estimate_run(
    scenarios: list[EvalScenario],
    systems: list[str],
    model: str,
    db: Session,
    collection: Collection,
    judge_model: str | None = None,
) -> RunEstimate:
    totals = {s: [0, 0] for s in systems}  # system -> [input, output]
    judge_totals = [0, 0]

    for scenario in scenarios:
        transaction = transaction_service.get_transaction(db, scenario.transaction_id)
        logs = log_service.get_transaction_logs(db, scenario.transaction_id)
        txn_text = format_transaction(transaction)
        logs_text = format_logs(scenario.transaction_id, logs)
        naive_docs = retriever.format_results_for_llm(
            retriever.search_docs(collection, naive_query(transaction), top_k=NAIVE_TOP_K)
        )

        for system in systems:
            calls, output = TYPICAL[system]
            if system in ("no_rag", "rag_only"):
                docs = naive_docs if system == "rag_only" else None
                prompt = _tokens(
                    baseline_system_prompt(docs is not None),
                    _tools_text([SUBMIT_REPORT]),
                    baseline_request(scenario.transaction_id, txn_text, logs_text, docs),
                )
                input_tokens = prompt * calls
            elif system == "workflow":
                classification = classify(
                    TransactionOut.model_validate(transaction).model_dump(mode="json"),
                    [TransactionLogOut.model_validate(line).model_dump(mode="json") for line in logs],
                )
                branch = BRANCH_FOR_FAILURE_TYPE[classification.failure_type]
                docs = retriever.format_results_for_llm(run_plan(collection, branch, classification))
                pack = evidence_pack(scenario.transaction_id, txn_text, logs_text, describe(classification), docs, [])
                input_tokens = int(_tokens(WORKFLOW_SYSTEM_PROMPT, _tools_text(ANALYSIS_TOOLS), pack) * calls)
            else:  # agent: each call re-sends the growing conversation
                fixed = _tokens(SYSTEM_PROMPT, _tools_text([*InvestigationToolbox.specs, SUBMIT_REPORT]))
                data = _tokens(txn_text, logs_text)
                docs = _tokens(naive_docs)
                input_tokens = int(fixed * calls + data * (calls - 1) + docs * (calls - 2) + 600 * calls)
            totals[system][0] += input_tokens
            totals[system][1] += output

            if judge_model:
                judge_totals[0] += _tokens(JUDGE_SYSTEM_PROMPT, _tools_text([SUBMIT_GRADE]), txn_text, logs_text)
                judge_totals[0] += REPORT_TOKENS
                judge_totals[1] += JUDGE_OUTPUT_TOKENS

    per_system = [
        SystemEstimate(
            system=s,
            investigations=len(scenarios),
            input_tokens=totals[s][0],
            output_tokens=totals[s][1],
            cost_usd=cost_usd(model, totals[s][0], totals[s][1]),
        )
        for s in systems
    ]
    judge = None
    if judge_model:
        judge = SystemEstimate(
            system=f"judge ({judge_model})",
            investigations=len(scenarios) * len(systems),
            input_tokens=judge_totals[0],
            output_tokens=judge_totals[1],
            cost_usd=cost_usd(judge_model, *judge_totals),
        )
    costs = [e.cost_usd for e in per_system] + ([judge.cost_usd] if judge else [])
    total = None if any(c is None for c in costs) else sum(costs)
    return RunEstimate(model=model, per_system=per_system, judge=judge, total_usd=total)


def format_estimate(estimate: RunEstimate) -> str:
    def money(value: float | None) -> str:
        return "n/a" if value is None else f"${value:,.2f}"

    lines = [f"Estimated cost with {estimate.model} (rough; see estimate.py):"]
    rows = estimate.per_system + ([estimate.judge] if estimate.judge else [])
    for row in rows:
        lines.append(
            f"  {row.system:<28} {row.investigations:>3} runs  ~{row.input_tokens:>9,} in + "
            f"{row.output_tokens:>8,} out tokens  ~{money(row.cost_usd)}"
        )
    if estimate.total_usd is None:
        lines.append("  Total: unknown (a model is not in the price table in pricing.py)")
    else:
        lines.append(
            f"  Total: ~{money(estimate.total_usd)} (likely between {money(estimate.low_usd)} "
            f"and {money(estimate.high_usd)})"
        )
    return "\n".join(lines)
