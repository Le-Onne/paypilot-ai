"""Try the documentation search from the command line.

Usage (from the paypilot-ai/ folder, after build_index.py):
    python scripts/search_docs.py "what does response code 05 mean"
    python scripts/search_docs.py "customer charged but payment failed" --top-k 3
    python scripts/search_docs.py "what should I do" --code GW-TIMEOUT --category runbook
    python scripts/search_docs.py "why did 3DS fail" --llm   # show the text an LLM would get
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.rag.retriever import format_results_for_llm, search_docs  # noqa: E402
from app.rag.vector_store import get_docs_collection  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("query")
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument("--category", choices=["response_code", "concept", "runbook", "policy"])
    parser.add_argument("--code", dest="response_code", help="e.g. 05 or GW-TIMEOUT")
    parser.add_argument("--llm", action="store_true", help="print the LLM-ready context instead")
    args = parser.parse_args()

    results = search_docs(
        get_docs_collection(), args.query, top_k=args.top_k,
        category=args.category, response_code=args.response_code,
    )
    if args.llm:
        print(format_results_for_llm(results))
        return

    for rank, r in enumerate(results, start=1):
        print(f"{rank}. score {r.score:.3f}  [{r.chunk_id}]  {r.title} > {r.section}")
        print(f"   {r.source}")
    if not results:
        print("No results.")


if __name__ == "__main__":
    main()
