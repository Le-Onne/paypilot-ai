"""ChromaDB connection and collection helpers.

ChromaDB is a vector database: it stores each chunk's text, metadata and
embedding, and finds the chunks nearest to a query vector.

Two ways to run it:
- Local persistent mode (default): ChromaDB runs inside this Python process
  and saves to data/chroma/. Nothing to install or start. Like an embedded H2
  or SQLite database.
- Client/server mode: set CHROMA_HOST and CHROMA_PORT to talk to a ChromaDB
  server, e.g. `docker compose --profile chroma up -d`.

A "collection" is like a table. We use one, `payment_docs`.
"""

from functools import lru_cache

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import NotFoundError

from app.config import Settings, get_settings
from app.rag.embeddings import get_embedding_function


def collection_configuration() -> dict:
    """Cosine distance compares the *direction* of vectors, the usual choice for
    text embeddings. Similarity score = 1 - distance.

    A function (not a module constant) because ChromaDB writes into the dict
    it is given, so a shared dict would leak settings between collections.
    """
    return {"hnsw": {"space": "cosine"}}


def create_client(settings: Settings) -> ClientAPI:
    chroma_settings = ChromaSettings(anonymized_telemetry=False)
    if settings.chroma_host:
        return chromadb.HttpClient(
            host=settings.chroma_host, port=settings.chroma_port, settings=chroma_settings
        )
    settings.chroma_persist_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(settings.chroma_persist_dir), settings=chroma_settings)


def get_or_create_collection(client: ClientAPI, name: str, embedding_model: str) -> Collection:
    return client.get_or_create_collection(
        name=name,
        embedding_function=get_embedding_function(embedding_model),
        configuration=collection_configuration(),
    )


def recreate_collection(client: ClientAPI, name: str, embedding_model: str) -> Collection:
    """Delete the collection (if it exists) and create an empty one."""
    try:
        client.delete_collection(name)
    except (NotFoundError, ValueError):
        pass  # nothing to delete yet
    return get_or_create_collection(client, name, embedding_model)


@lru_cache
def get_docs_collection() -> Collection:
    """The collection the API and the AI tools search (opened once, then reused)."""
    settings = get_settings()
    return get_or_create_collection(
        create_client(settings), settings.chroma_collection, settings.embedding_model
    )
