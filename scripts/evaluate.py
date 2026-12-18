"""Evaluate the investigation systems on the labelled scenarios.

Compares four systems on the same scenarios, with the same model:
    no_rag     one LLM call with the transaction and log only
    rag_only   one LLM call plus one plain documentation search
    agent      Phase 3: the model calls the tools itself
    workflow   Phase 4: LangGraph workflow

A real run calls the Claude API and COSTS MONEY. It always prints a cost
estimate first and asks before spending, and it stops at a spending limit.

Usage (from the paypilot-ai/ folder):
    python scripts/evaluate.py --offline                     # free: fake LLM, no API key, no Docker
    python scripts/evaluate.py --estimate                    # print the cost estimate only
    python scripts/evaluate.py --sample 4 --systems workflow # small real run: 4 scenarios, 1 system
    python scripts/evaluate.py --sample 8                    # 8 scenarios x 4 systems
    python scripts/evaluate.py                               # everything: 40 scenarios x 4 systems
    python scripts/evaluate.py --scenarios TXN-2026-029,TXN-2026-038 --judge

Results go to data/evaluation/runs/<date-time>/ (report.md, results.csv, summary.csv, ...).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT))

from app.ai.llm import LLMNotConfiguredError  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.evaluation.dataset import load_scenarios, select_scenarios  # noqa: E402
from app.evaluation.systems import SYSTEMS  # noqa: E402

RUNS_DIR = PROJECT_ROOT / "data" / "evaluation" / "runs"
LIMIT_HEADROOM = 1.25  # default spending limit = high end of the estimate x this


def in_memory_database():
    """A fresh SQLite database in memory with the same synthetic data as seed_db.py. No Docker needed."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.database.models import Base
    from scripts.generate_data import build_dataset
    from scripts.seed_db import load_dataset

    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = Session(engine)
    load_dataset(session, build_dataset())
    return session


def temporary_index(settings):
    """A throwaway docs index with the offline 'hashing' embedder (no model download)."""
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    from app.rag.indexer import index_documents
    from app.rag.vector_store import recreate_collection

    folder = tempfile.mkdtemp(prefix="paypilot-eval-chroma-")
    client = chromadb.PersistentClient(path=folder, settings=ChromaSettings(anonymized_telemetry=False))
    collection = recreate_collection(client, "eval_docs", "hashing")
    index_documents(settings.docs_dir, collection)
    return collection


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--systems", default=",".join(SYSTEMS),
                        help=f"comma-separated, from: {', '.join(SYSTEMS)} (default: all)")
    parser.add_argument("--scenarios", help="comma-separated transaction ids (default: all 40)")
    parser.add_argument("--sample", type=int, help="run only N scenarios, spread across the kinds of failure")
    parser.add_argument("--offline", action="store_true",
                        help="free dry run: fake LLM, in-memory database, temporary offline index")
    parser.add_argument("--estimate", action="store_true", help="print the cost estimate and exit")
    parser.add_argument("--yes", action="store_true", help="don't ask for confirmation before spending")
    parser.add_argument("--max-cost", type=float,
                        help="stop when this many USD have been spent (default: 1.25 x the high estimate)")
    parser.add_argument("--model", help="override LLM_MODEL for this run, e.g. claude-sonnet-5-5")
    parser.add_argument("--effort", help="override LLM_EFFORT for this run: low, medium, high, xhigh, max")
    parser.add_argument("--judge", action="store_true", help="also grade each report with an LLM judge (extra cost)")
    parser.add_argument("--judge-model", help="model for the judge (default: the same as --model)")
    parser.add_argument("--db", choices=["memory", "postgres"], default="memory",
                        help="memory: fresh in-memory copy of the synthetic data (default); "
                             "postgres: the database from DATABASE_URL (run seed_db.py first)")
    parser.add_argument("--out", type=Path, help="folder for the results (default: data/evaluation/runs/<date-time>)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    systems = [s.strip() for s in args.systems.split(",") if s.strip()]
    unknown = [s for s in systems if s not in SYSTEMS]
    if unknown:
        print(f"Unknown system(s): {', '.join(unknown)}. Choose from: {', '.join(SYSTEMS)}", file=sys.stderr)
        return 2

    ids = [i.strip() for i in args.scenarios.split(",")] if args.scenarios else None
    try:
        scenarios = select_scenarios(load_scenarios(), ids=ids, sample=args.sample)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    selection = f"ids {args.scenarios}" if ids else (f"spread sample of {args.sample}" if args.sample else "all")

    # Imported here so --help works without any setup.
    from app.ai.llm import LLMError, create_llm_client
    from app.evaluation.estimate import estimate_run, format_estimate
    from app.evaluation.fake_llm import OfflineFakeLLM
    from app.evaluation.report import write_outputs
    from app.evaluation.runner import run_evaluation
    from app.services.transaction_service import TransactionNotFoundError

    updates = {k: v for k, v in {"llm_model": args.model, "llm_effort": args.effort}.items() if v}
    settings = get_settings().model_copy(update=updates)
    judge_model = (args.judge_model or settings.llm_model) if args.judge else None

    # --- data: database + docs index ---------------------------------------
    if args.db == "memory":
        db = in_memory_database()
    else:
        from app.database.connection import SessionLocal

        db = SessionLocal()
    if args.offline:
        collection = temporary_index(settings)
    else:
        from app.rag.vector_store import get_docs_collection

        collection = get_docs_collection()
        if collection.count() == 0:
            print("The docs index is empty. Run: python scripts/build_index.py", file=sys.stderr)
            return 1

    try:
        # --- cost estimate and confirmation ----------------------------------
        max_cost = args.max_cost
        if args.offline:
            llm = judge_llm = OfflineFakeLLM()
            judge_llm = judge_llm if args.judge else None
            model_name, judge_model = llm.model, (llm.model if args.judge else None)
        else:
            estimate = estimate_run(scenarios, systems, settings.llm_model, db, collection, judge_model)
            print(format_estimate(estimate))
            if args.estimate:
                return 0
            if max_cost is None and estimate.high_usd is not None:
                max_cost = round(estimate.high_usd * LIMIT_HEADROOM, 2)
            limit = f"${max_cost:.2f}" if max_cost is not None else "none"
            print(f"Spending limit for this run: {limit} (change with --max-cost)")
            if not args.yes:
                answer = input(f"Run {len(scenarios)} scenario(s) x {len(systems)} system(s) on the real API? [y/N] ")
                if answer.strip().lower() not in ("y", "yes"):
                    print("Cancelled. Nothing was spent.")
                    return 0
            llm = create_llm_client(settings)
            judge_llm = None
            if judge_model:
                judge_llm = create_llm_client(settings.model_copy(update={"llm_model": judge_model}))
            model_name = settings.llm_model

        # --- the run --------------------------------------------------------
        started_at = datetime.now()
        print(f"\nEvaluating {len(scenarios)} scenario(s) x {len(systems)} system(s) with {model_name}...")

        def progress(record, done, total):
            if record.error:
                verdict = "ERROR"
            else:
                verdict = "ok   " if record.cause_correct else "WRONG"
            cost = f"${record.cost_usd:.3f}" if record.cost_usd is not None else "  -   "
            print(f"  [{done:>3}/{total}] {record.transaction_id} {record.system:<9} {verdict} "
                  f"{record.latency_s:6.1f}s {cost}")

        try:
            run = run_evaluation(scenarios, systems, llm, db, collection, settings,
                                 judge_llm=judge_llm, max_cost_usd=max_cost, on_record=progress)
        except LLMNotConfiguredError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except (TransactionNotFoundError, LLMError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            if isinstance(exc, TransactionNotFoundError) and args.db == "postgres":
                print("The database is out of date: run python scripts/seed_db.py", file=sys.stderr)
            return 1

        # --- results --------------------------------------------------------
        label = "offline" if args.offline else model_name
        run_dir = args.out or RUNS_DIR / f"{started_at:%Y%m%d-%H%M%S}-{label}"
        config = {
            "started_at": started_at.isoformat(timespec="seconds"),
            "offline": args.offline,
            "model": model_name,
            "effort": settings.llm_effort,
            "judge_model": judge_model,
            "systems": systems,
            "scenario_selection": selection,
            "scenario_count": len(scenarios),
            "scenario_ids": [s.transaction_id for s in scenarios],
            "database": args.db,
            "max_cost_usd": max_cost,
            "spent_usd": round(run.spent_usd, 4),
        }
        summaries = write_outputs(run_dir, config, run)
        if run.stopped_early:
            print(f"\n{run.stopped_early}")
        print("\nSystem       cause acc.  category  citations ok  median time  cost/run")
        for s in summaries:
            validity = "n/a" if s.citation_validity is None else f"{s.citation_validity:.0%}"
            per_run = "n/a" if s.cost_per_run_usd is None else f"${s.cost_per_run_usd:.3f}"
            print(f"{s.system:<12} {s.cause_accuracy:>9.0%}  {s.category_accuracy:>8.0%}  {validity:>12}  "
                  f"{s.latency_median_s:>10.1f}s  {per_run:>8}")
        print(f"\nSpent ${run.spent_usd:.2f}. Results in {run_dir}")
        print(f"Open {run_dir / 'report.md'} for the full report.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
