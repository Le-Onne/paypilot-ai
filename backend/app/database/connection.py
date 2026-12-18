"""Database engine and session setup.

- `engine` is the connection pool (like a JDBC DataSource).
- `SessionLocal()` opens a unit of work (like a JPA EntityManager).
- `get_db()` is a FastAPI dependency: each HTTP request gets its own session,
  and the session is always closed afterwards.

PostgreSQL is the normal database. For local development without Docker,
DATABASE_URL can also point at a SQLite file, e.g. sqlite:///data/paypilot.db;
a relative path is taken from the paypilot-ai/ folder, so the scripts and the
API (started from backend/) use the same file.
"""

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import PROJECT_ROOT, get_settings


def resolve_database_url(url: str) -> URL:
    """Anchor a relative SQLite file path at the project root (other URLs pass through)."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in (None, "", ":memory:"):
        path = Path(parsed.database)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
            path.parent.mkdir(parents=True, exist_ok=True)
            parsed = parsed.set(database=str(path))
    return parsed


def _engine_options(url: URL) -> dict:
    if url.get_backend_name() == "sqlite":
        # FastAPI runs sync endpoints in a thread pool, so a connection may move between threads.
        return {"connect_args": {"check_same_thread": False}}
    return {"pool_pre_ping": True}


DATABASE_URL = resolve_database_url(get_settings().database_url)
engine = create_engine(DATABASE_URL, **_engine_options(DATABASE_URL))

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db  # the request handler runs here
    finally:
        db.close()
