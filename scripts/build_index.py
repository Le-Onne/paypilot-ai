"""Build (or rebuild) the ChromaDB index of the payment documentation.

Usage (from the paypilot-ai/ folder):
    python scripts/build_index.py
    python scripts/build_index.py --if-empty   # only build if the index is empty (Docker start-up)

It deletes and recreates the collection each time, so the index always
matches data/documentation/ exactly. The first run downloads the embedding
model (~80 MB) to your user cache folder.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Make `import app...` work when this file is run as a script.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.config import get_settings  # noqa: E402
from app.rag.indexer import index_documents  # noqa: E402
from app.rag.vector_store import create_client, get_or_create_collection, recreate_collection  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--if-empty", action="store_true", help="keep an existing, non-empty index")
    args = parser.parse_args()

    settings = get_settings()
    where = (
        f"ChromaDB server {settings.chroma_host}:{settings.chroma_port}"
        if settings.chroma_host
        else f"local folder {settings.chroma_persist_dir}"
    )
    print(f"Indexing {settings.docs_dir}")
    print(f"  into collection '{settings.chroma_collection}' in {where}")
    print(f"  embedding model: {settings.embedding_model}")

    started = time.perf_counter()
    client = create_client(settings)
    if args.if_empty:
        existing = get_or_create_collection(client, settings.chroma_collection, settings.embedding_model).count()
        if existing:
            print(f"Index already has {existing} chunks; leaving it as it is.")
            return
    collection = recreate_collection(client, settings.chroma_collection, settings.embedding_model)
    stats = index_documents(settings.docs_dir, collection)

    print(f"Done in {time.perf_counter() - started:.1f}s: "
          f"{stats.documents} documents -> {stats.chunks} chunks.")


if __name__ == "__main__":
    main()
