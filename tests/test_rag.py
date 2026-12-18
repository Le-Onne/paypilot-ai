"""Tests for the Phase 2 RAG pieces: documents, chunking, indexing, search, API.

They use the offline "hashing" embedder and a temporary ChromaDB folder, so
they need no model download, no network and no Docker. One extra test uses
the real embedding model; it is skipped unless you opt in:
    $env:PAYPILOT_TEST_REAL_EMBEDDINGS = "1"; pytest tests/test_rag.py
"""

import os
from pathlib import Path

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT
from app.main import app
from app.rag.chunking import chunk_document, chunk_documents, split_long_text
from app.rag.documents import CATEGORIES, Document, load_documents, parse_front_matter
from app.rag.embeddings import HashingEmbeddingFunction
from app.rag.indexer import index_documents
from app.rag.retriever import KnowledgeBaseNotReadyError, format_results_for_llm, search_docs
from app.rag.vector_store import get_docs_collection, get_or_create_collection, recreate_collection

DOCS_DIR = PROJECT_ROOT / "data" / "documentation"
REFERENCE_CODES = {"05", "14", "51", "54", "55", "61", "91", "96", "GW-TIMEOUT", "GW-3DS-FAIL", "GW-DUPLICATE"}


@pytest.fixture(scope="module")
def chroma_client(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma")
    return chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))


@pytest.fixture(scope="module")
def collection(chroma_client):
    """A collection holding the whole knowledge base, embedded with the hashing embedder."""
    col = recreate_collection(chroma_client, "test_payment_docs", "hashing")
    index_documents(DOCS_DIR, col)
    return col


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def test_parse_front_matter():
    metadata, body = parse_front_matter("---\ndoc_id: a  # comment\ncodes: 05, 51\n---\n# Title\nText")
    assert metadata == {"doc_id": "a", "codes": "05, 51"}
    assert body == "# Title\nText"


def test_parse_front_matter_without_header_returns_text():
    assert parse_front_matter("# Just markdown") == ({}, "# Just markdown")


def test_knowledge_base_loads():
    documents = load_documents(DOCS_DIR)
    assert len(documents) >= 10
    assert all(doc.category in CATEGORIES for doc in documents)
    assert not any(doc.source.lower().endswith("readme.md") for doc in documents)
    assert len({doc.doc_id for doc in documents}) == len(documents)


def test_every_reference_response_code_is_documented():
    """Each failure code in the Phase 1 data has at least one doc about it."""
    documented = {code for doc in load_documents(DOCS_DIR) for code in doc.codes}
    assert REFERENCE_CODES <= documented


def test_duplicate_doc_ids_are_rejected(tmp_path: Path):
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text("---\ndoc_id: same\ntitle: T\ncategory: policy\n---\nBody", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate doc_id"):
        load_documents(tmp_path)


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def _doc(body: str) -> Document:
    return Document(doc_id="d", title="Title", category="concept", source="d.md", body=body, codes=["05"])


def test_chunks_follow_sections_and_carry_context():
    chunks = chunk_document(_doc("# Title\n\nIntro text.\n\n## 05 Do not honour\n\nGeneric decline.\n\n## 51 Funds\n\nNo money."))

    assert [c.section for c in chunks] == ["Overview", "05 Do not honour", "51 Funds"]
    assert [c.chunk_id for c in chunks] == ["d::000", "d::001", "d::002"]
    assert chunks[1].text == "Title > 05 Do not honour\n\nGeneric decline."
    assert all(c.codes == ["05"] for c in chunks)


def test_long_sections_are_split_with_overlap():
    paragraphs = [f"Paragraph {i} " + "x" * 80 for i in range(10)]
    pieces = split_long_text("\n\n".join(paragraphs), max_chars=300, overlap_chars=150)

    assert len(pieces) > 1
    assert all(len(piece) <= 300 for piece in pieces)
    for previous, current in zip(pieces, pieces[1:]):
        last_paragraph = previous.split("\n\n")[-1]
        assert current.startswith(last_paragraph)  # the overlap


def test_real_docs_chunk_sizes():
    chunks = chunk_documents(load_documents(DOCS_DIR))
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert all(50 < len(c.text) < 2200 for c in chunks)


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------


def test_hashing_embedder_is_deterministic_and_normalised():
    ef = HashingEmbeddingFunction(dimensions=64)
    first, second = ef(["issuer declined 05", "issuer declined 05"])
    assert list(first) == list(second)
    assert abs(sum(v * v for v in first) - 1.0) < 1e-5


# ---------------------------------------------------------------------------
# Indexing and search
# ---------------------------------------------------------------------------


def test_index_contains_every_chunk(collection):
    assert collection.count() == len(chunk_documents(load_documents(DOCS_DIR)))


def test_reindexing_does_not_duplicate(collection):
    before = collection.count()
    index_documents(DOCS_DIR, collection)
    assert collection.count() == before


def test_search_finds_the_response_code_section(collection):
    results = search_docs(collection, "response code 05 do not honour", top_k=3)

    assert results[0].doc_id == "rc-issuer-declines"
    assert results[0].section.startswith("05")
    assert results[0].source == "response_codes/issuer_declines.md"
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


@pytest.mark.parametrize(
    ("query", "expected_doc"),
    [
        ("gateway timeout reversal sent was the customer charged", "concept-timeouts-reversals"),
        ("cardholder failed the 3DS OTP challenge", "rc-gateway-errors"),
        ("duplicate merchant reference rejected", "rc-gateway-errors"),
        ("HSM error auth not sent system malfunction 96", "rc-network-system-errors"),
    ],
)
def test_search_scenarios(collection, query, expected_doc):
    doc_ids = [r.doc_id for r in search_docs(collection, query, top_k=5)]
    assert expected_doc in doc_ids


def test_search_filters(collection):
    runbooks = search_docs(collection, "what should I do next", top_k=5, category="runbook")
    assert runbooks and all(r.category == "runbook" for r in runbooks)

    timeouts = search_docs(collection, "what should I do next", top_k=5, response_code="GW-TIMEOUT")
    assert timeouts and all("GW-TIMEOUT" in r.codes for r in timeouts)

    both = search_docs(collection, "steps", top_k=5, category="runbook", response_code="05")
    assert both and all(r.doc_id == "runbook-issuer-decline" for r in both)


def test_top_k_is_respected(collection):
    assert len(search_docs(collection, "decline", top_k=2)) == 2


def test_empty_query_is_rejected(collection):
    with pytest.raises(ValueError):
        search_docs(collection, "   ")


def test_empty_index_raises_not_ready(chroma_client):
    empty = recreate_collection(chroma_client, "empty_docs", "hashing")
    with pytest.raises(KnowledgeBaseNotReadyError):
        search_docs(empty, "anything")


def test_format_results_for_llm_includes_citations(collection):
    text = format_results_for_llm(search_docs(collection, "05 do not honour", top_k=2))
    assert "[rc-issuer-declines::" in text
    assert "source: response_codes/issuer_declines.md" in text
    assert format_results_for_llm([]) == "No relevant documentation found."


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def knowledge_client(collection):
    app.dependency_overrides[get_docs_collection] = lambda: collection
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_search_endpoint(knowledge_client):
    response = knowledge_client.get("/knowledge/search", params={"q": "05 do not honour", "top_k": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "05 do not honour"
    assert body["count"] == 2
    top = body["results"][0]
    assert top["doc_id"] == "rc-issuer-declines"
    assert set(top) >= {"chunk_id", "title", "section", "source", "score", "text"}


def test_search_endpoint_validation(knowledge_client):
    assert knowledge_client.get("/knowledge/search", params={"q": ""}).status_code == 422
    assert knowledge_client.get("/knowledge/search", params={"q": "decline", "top_k": 50}).status_code == 422
    assert knowledge_client.get("/knowledge/search", params={"q": "x y", "category": "nope"}).status_code == 422


def test_search_endpoint_returns_503_before_indexing(chroma_client):
    empty = get_or_create_collection(chroma_client, "never_indexed", "hashing")
    app.dependency_overrides[get_docs_collection] = lambda: empty
    try:
        with TestClient(app) as test_client:
            response = test_client.get("/knowledge/search", params={"q": "decline"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert "build_index.py" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Optional: the real embedding model (downloads ~80 MB the first time)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.getenv("PAYPILOT_TEST_REAL_EMBEDDINGS") != "1",
    reason="set PAYPILOT_TEST_REAL_EMBEDDINGS=1 to test with the real embedding model",
)
def test_semantic_search_with_real_model(chroma_client):
    col = recreate_collection(chroma_client, "real_model_docs", "default")
    index_documents(DOCS_DIR, col)

    # Questions phrased differently from the docs: only meaning can match them.
    cases = {
        "customer says they were charged but the payment failed": {"concept-timeouts-reversals"},
        "customer clicked the pay button twice": {"runbook-duplicate", "rc-gateway-errors"},
        "the SMS code never arrived on the shopper's phone": {"concept-3ds", "runbook-3ds-failure", "rc-gateway-errors"},
        "what does response code 05 mean": {"rc-issuer-declines"},
    }
    for query, acceptable in cases.items():
        results = search_docs(col, query, top_k=3)
        hits = [(r.doc_id, r.section) for r in results]
        assert acceptable & {r.doc_id for r in results}, f"{query!r} -> {hits}"
    # 3DS question should land on a 3DS section, whichever doc it is in.
    top = search_docs(col, "the SMS code never arrived on the shopper's phone", top_k=3)
    assert any("3DS" in r.section or "3-D Secure" in r.section or "3-D Secure" in r.title for r in top)
