"""Search the knowledge base: the "retrieval" in Retrieval-Augmented Generation.

`search_docs` is a plain function on purpose. The API calls it today, and in
Phase 3 the LLM will call it as a tool, the same way it will call
`get_transaction` and `get_transaction_logs`.
"""

import re

from chromadb.api.models.Collection import Collection
from pydantic import BaseModel

MAX_TOP_K = 10

# Small embedding models are good at meaning but weak at exact codes: to them
# "05" and "55" look alike. So we fetch extra candidates and give a small
# bonus to chunks whose section heading names a code that appears in the
# query. Mixing a keyword signal into vector search like this is a simple
# form of "hybrid search".
CODE_PATTERN = re.compile(r"\b(GW-[A-Z0-9-]+|\d{2})\b", re.IGNORECASE)
CODE_BOOST = 0.15
CANDIDATE_MULTIPLIER = 3


class KnowledgeBaseNotReadyError(Exception):
    """The collection is empty: run `python scripts/build_index.py` first."""

    def __init__(self) -> None:
        super().__init__("Knowledge base is empty. Run `python scripts/build_index.py` first.")


class DocSearchResult(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    section: str
    category: str
    source: str
    codes: list[str]
    score: float  # cosine similarity (+ CODE_BOOST for an exact code match); higher is more relevant
    text: str


def search_docs(
    collection: Collection,
    query: str,
    top_k: int = 4,
    category: str | None = None,
    response_code: str | None = None,
) -> list[DocSearchResult]:
    """Return the `top_k` chunks most similar in meaning to `query`.

    Optional filters narrow the search before ranking:
    - category: "response_code", "concept", "runbook" or "policy"
    - response_code: only docs that list this code in their front matter, e.g. "05"
    """
    query = query.strip()
    if not query:
        raise ValueError("query must not be empty")
    top_k = max(1, min(top_k, MAX_TOP_K))

    if collection.count() == 0:
        raise KnowledgeBaseNotReadyError()

    filters = []
    if category:
        filters.append({"category": category})
    if response_code:
        filters.append({"codes": {"$contains": response_code}})
    where = filters[0] if len(filters) == 1 else ({"$and": filters} if filters else None)

    result = collection.query(
        query_texts=[query],  # Chroma embeds the query with the collection's embedding function
        n_results=top_k * CANDIDATE_MULTIPLIER,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    # Chroma returns one list per query text; we sent one query, so take [0].
    hits = zip(result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0])
    query_codes = {code.upper() for code in CODE_PATTERN.findall(query)}
    if response_code:
        query_codes.add(response_code.upper())

    results = [
        DocSearchResult(
            chunk_id=chunk_id,
            doc_id=metadata["doc_id"],
            title=metadata["title"],
            section=metadata["section"],
            category=metadata["category"],
            source=metadata["source"],
            codes=list(metadata.get("codes") or []),
            score=round(1.0 - distance + _code_boost(metadata["section"], query_codes), 4),
            text=text,
        )
        for chunk_id, text, metadata, distance in hits
    ]
    results.sort(key=lambda r: r.score, reverse=True)
    return results[:top_k]


def _code_boost(section: str, query_codes: set[str]) -> float:
    """CODE_BOOST if the section heading starts with a code from the query, e.g. "05 Do not honour"."""
    first_word = section.split(" ", 1)[0].upper()
    return CODE_BOOST if first_word in query_codes else 0.0


def format_results_for_llm(results: list[DocSearchResult]) -> str:
    """Render results as plain text with citation labels, ready to put in a prompt.

    Phase 3 will pass this to the LLM so it can quote `[rc-issuer-declines::001]`
    style citations in its report.
    """
    if not results:
        return "No relevant documentation found."
    return "\n\n---\n\n".join(
        f"[{r.chunk_id}] (source: {r.source}, score {r.score:.2f})\n{r.text}" for r in results
    )


class DocChunk(BaseModel):
    """One stored chunk, looked up by id (the dashboard opens doc:<chunk_id> citations with it)."""

    chunk_id: str
    doc_id: str
    title: str
    section: str
    category: str
    source: str
    codes: list[str]
    text: str


def get_chunk(collection: Collection, chunk_id: str) -> DocChunk | None:
    """Return the chunk with this id, or None if the index doesn't have it."""
    result = collection.get(ids=[chunk_id], include=["documents", "metadatas"])
    if not result["ids"]:
        return None
    metadata, text = result["metadatas"][0], result["documents"][0]
    return DocChunk(
        chunk_id=chunk_id,
        doc_id=metadata["doc_id"],
        title=metadata["title"],
        section=metadata["section"],
        category=metadata["category"],
        source=metadata["source"],
        codes=list(metadata.get("codes") or []),
        text=text,
    )
