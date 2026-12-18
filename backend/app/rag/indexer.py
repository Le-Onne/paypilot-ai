"""Build the search index: load docs -> chunk -> embed -> store in ChromaDB.

This is the "ingestion" half of RAG. It runs offline (a script), not on every
request. Run it again whenever the documentation changes:
    python scripts/build_index.py
"""

from dataclasses import dataclass
from pathlib import Path

from chromadb.api.models.Collection import Collection

from app.rag.chunking import Chunk, chunk_documents
from app.rag.documents import load_documents


@dataclass(frozen=True)
class IndexStats:
    documents: int
    chunks: int
    collection: str


def chunk_metadata(chunk: Chunk) -> dict:
    """Metadata stored with each chunk. Used for citations and filters."""
    metadata = {
        "doc_id": chunk.doc_id,
        "title": chunk.title,
        "section": chunk.section,
        "category": chunk.category,
        "source": chunk.source,
        "chunk_index": chunk.chunk_index,
    }
    if chunk.codes:  # ChromaDB does not accept empty lists
        metadata["codes"] = chunk.codes
    return metadata


def index_documents(docs_dir: Path, collection: Collection, batch_size: int = 64) -> IndexStats:
    """Embed every chunk under docs_dir into `collection`.

    `upsert` (insert or update by id) plus stable chunk ids means running this
    twice does not create duplicates. Pass a freshly recreated collection to
    also drop chunks from deleted documents.
    """
    documents = load_documents(docs_dir)
    chunks = chunk_documents(documents)

    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        collection.upsert(
            ids=[chunk.chunk_id for chunk in batch],
            documents=[chunk.text for chunk in batch],  # Chroma embeds these for us
            metadatas=[chunk_metadata(chunk) for chunk in batch],
        )

    return IndexStats(documents=len(documents), chunks=len(chunks), collection=collection.name)
