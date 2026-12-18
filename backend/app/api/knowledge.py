"""HTTP endpoint for searching the payment documentation (Phase 2: RAG).

Not under /docs, because FastAPI already uses /docs for the Swagger UI page.
"""

from typing import Literal

from chromadb.api.models.Collection import Collection
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.rag import retriever
from app.rag.retriever import MAX_TOP_K, DocChunk, DocSearchResult
from app.rag.vector_store import get_docs_collection

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

Category = Literal["response_code", "concept", "runbook", "policy"]


class DocSearchResponse(BaseModel):
    query: str
    count: int
    results: list[DocSearchResult]


@router.get("/search", response_model=DocSearchResponse)
def search_docs(
    q: str = Query(min_length=2, description="What to look for, in plain language"),
    top_k: int = Query(4, ge=1, le=MAX_TOP_K),
    category: Category | None = None,
    response_code: str | None = Query(None, description="Only docs about this code, e.g. 05 or GW-TIMEOUT"),
    collection: Collection = Depends(get_docs_collection),
) -> DocSearchResponse:
    """Semantic search over the payment knowledge base."""
    results = retriever.search_docs(
        collection, q, top_k=top_k, category=category, response_code=response_code
    )
    return DocSearchResponse(query=q, count=len(results), results=results)


# `:path` because chunk ids contain "::" (e.g. rc-issuer-declines::001), which is fine, but be lenient.
@router.get("/chunks/{chunk_id:path}", response_model=DocChunk)
def get_chunk(chunk_id: str, collection: Collection = Depends(get_docs_collection)) -> DocChunk:
    """One documentation chunk by id: what a doc:<chunk_id> citation points at."""
    chunk = retriever.get_chunk(collection, chunk_id)
    if chunk is None:
        raise HTTPException(status_code=404, detail=f"Chunk {chunk_id} not found in the index")
    return chunk
