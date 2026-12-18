"""Investigate a transaction with the AI from the command line.

Needs: PostgreSQL seeded (scripts/seed_db.py), the docs index built
(scripts/build_index.py), and ANTHROPIC_API_KEY in .env.

Usage (from the paypilot-ai/ folder):
    python scripts/investigate.py TXN-2026-001
    python scripts/investigate.py TXN-2026-005 --json            # the raw JSON the API returns
    python scripts/investigate.py TXN-2026-001 --trace           # also show each tool call
    python scripts/investigate.py TXN-2026-001 --engine agent    # the Phase 3 loop instead of the workflow
    python scripts/investigate.py --graph                        # print the workflow diagram (Mermaid)
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.ai.investigator import InvestigationError, InvestigationResult  # noqa: E402
from app.ai.llm import LLMError, LLMNotConfiguredError, get_llm_client  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.rag.retriever import KnowledgeBaseNotReadyError  # noqa: E402
from app.services.transaction_service import TransactionNotFoundError  # noqa: E402


def print_report(result: InvestigationResult, trace: bool) -> None:
    r = result.report
    cause = r.probable_cause
    print(f"\n=== Investigation: {r.transaction_id} ===\n")
    print(r.summary)
    print(f"\nProbable cause [{cause.category}, confidence {cause.confidence}]")
    print(f"  {cause.summary}")
    print(f"  {cause.explanation}")
    print("\nFacts")
    for fact in r.facts:
        print(f"  - {fact.statement}  [{fact.citation}]")
    print("\nEvidence")
    for item in r.evidence:
        print(f"  - {item.claim}  [{item.citation}]")
    print("\nRecommended actions")
    for action in r.recommended_actions:
        cite = f"  [{action.citation}]" if action.citation else ""
        print(f"  - ({action.owner}) {action.action}{cite}")
    print("\nUncertainties")
    for item in r.uncertainties or ["None stated."]:
        print(f"  - {item}")
    if result.citation_warnings:
        print("\nCitation warnings (check these claims)")
        for warning in result.citation_warnings:
            print(f"  ! {warning}")
    if result.workflow:
        w = result.workflow
        print(f"\nWorkflow: {w.failure_type} -> {w.branch}, {w.attempts} analysis attempt(s)")
        if trace:
            print(f"  path: {' -> '.join(w.path)}")
        if w.unresolved_issues:
            print("  Checks still failing after the last attempt:")
            for issue in w.unresolved_issues:
                print(f"  ! {issue}")
    if trace:
        print("\nTool calls")
        for i, call in enumerate(result.tool_calls, start=1):
            flag = "  (error)" if call.is_error else ""
            args = "" if call.name == "submit_report" else str(call.arguments)
            print(f"  {i}. {call.name} {args}{flag}")
    print(
        f"\n{result.model}: {result.llm_turns} model turns, "
        f"{result.input_tokens:,} input + {result.output_tokens:,} output tokens"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("transaction_id", nargs="?")
    parser.add_argument("--engine", choices=["workflow", "agent"],
                        help="workflow (Phase 4 graph) or agent (Phase 3 loop); default: INVESTIGATION_ENGINE")
    parser.add_argument("--graph", action="store_true", help="print the workflow diagram as Mermaid and exit")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    parser.add_argument("--trace", action="store_true", help="list the tool calls the model made")
    args = parser.parse_args()

    if args.graph:
        from app.ai.workflow import mermaid_diagram

        print(mermaid_diagram())
        return 0
    if not args.transaction_id:
        parser.error("transaction_id is required (unless you use --graph)")

    # Imported here so --help works even if the database isn't configured.
    from app.api.investigations import run_investigation
    from app.database.connection import SessionLocal
    from app.rag.vector_store import get_docs_collection

    settings = get_settings()
    engine = args.engine or settings.investigation_engine
    print(f"Investigating {args.transaction_id} with {settings.llm_model} ({engine})...", file=sys.stderr)
    started = time.perf_counter()

    def show_step(node: str, changes: dict) -> None:
        """Live progress: one line per workflow node as it finishes."""
        detail = ""
        if node == "classify_failure":
            detail = f" -> {changes['classification'].failure_type}"
        elif node == "analyze":
            detail = f" (attempt {changes['attempts']})"
        elif node == "check_report":
            problems = changes["problems"]
            detail = f" -> {len(problems)} problem(s)" if problems else " -> ok"
        print(f"  [{time.perf_counter() - started:5.1f}s] {node}{detail}", file=sys.stderr)

    try:
        with SessionLocal() as db:
            result = run_investigation(
                args.transaction_id, engine, get_llm_client(), db, get_docs_collection(), settings,
                on_step=show_step,
            )
    except (TransactionNotFoundError, KnowledgeBaseNotReadyError, LLMNotConfiguredError,
            LLMError, InvestigationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Done in {time.perf_counter() - started:.1f}s.", file=sys.stderr)

    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print_report(result, args.trace)
    return 0


if __name__ == "__main__":
    sys.exit(main())
