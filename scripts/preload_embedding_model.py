"""Download the embedding model (all-MiniLM-L6-v2, ~80 MB) ahead of time, with retries.

ChromaDB downloads the model the first time it is used. On a slow or flaky
connection that first use can fail halfway. Run this once to fetch it with
retries; afterwards build_index.py and the API start instantly. The Docker
image runs it at build time, so containers never download anything.

Usage (from the paypilot-ai/ folder):
    python scripts/preload_embedding_model.py
    python scripts/preload_embedding_model.py --attempts 8
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--attempts", type=int, default=5, help="how many times to try (default 5)")
    args = parser.parse_args()

    from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

    target = ONNXMiniLM_L6_V2.DOWNLOAD_PATH
    print(f"Embedding model cache: {target}")
    for attempt in range(1, args.attempts + 1):
        try:
            started = time.perf_counter()
            vectors = ONNXMiniLM_L6_V2()(["payment declined by the issuer"])  # downloads on first use
            print(f"Model ready ({len(vectors[0])} dimensions) in {time.perf_counter() - started:.1f}s.")
            return 0
        except Exception as exc:  # noqa: BLE001 - network errors come in many types; retry them all
            print(f"Attempt {attempt}/{args.attempts} failed: {exc}", file=sys.stderr)
            shutil.rmtree(target, ignore_errors=True)  # a half-downloaded archive would fail its checksum
            if attempt < args.attempts:
                wait = min(60, 5 * 2 ** (attempt - 1))
                print(f"Retrying in {wait}s...", file=sys.stderr)
                time.sleep(wait)
    print("Could not download the model. Use EMBEDDING_MODEL=hashing to work offline.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
