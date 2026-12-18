"""What the backend is configured to do, so the dashboard can show it (and warn early)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.connection import get_db
from app.database.models import Transaction

router = APIRouter(prefix="/system", tags=["system"])


class ComponentStatus(BaseModel):
    ready: bool
    detail: str


class SystemStatus(BaseModel):
    version: str
    llm_provider: str
    llm_model: str
    llm_configured: bool  # a key is set, or the provider needs none
    offline_mode: bool  # LLM_PROVIDER=offline: rule-based fake, not a real model
    default_engine: str
    embedding_model: str
    database: ComponentStatus
    knowledge_base: ComponentStatus


def _knowledge_base_status() -> ComponentStatus:
    # Imported here so a broken Chroma install shows up as "not ready", not as a crash.
    try:
        from app.rag.vector_store import get_docs_collection

        count = get_docs_collection().count()
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"; say why
        return ComponentStatus(ready=False, detail=f"Can't open the index: {exc}")
    if count == 0:
        return ComponentStatus(ready=False, detail="Index is empty. Run scripts/build_index.py")
    return ComponentStatus(ready=True, detail=f"{count} chunks indexed")


def knowledge_base_status() -> ComponentStatus:
    """FastAPI dependency (tests override it)."""
    return _knowledge_base_status()


@router.get("/status", response_model=SystemStatus)
def system_status(
    db: Session = Depends(get_db),
    knowledge_base: ComponentStatus = Depends(knowledge_base_status),
) -> SystemStatus:
    settings = get_settings()
    try:
        count = db.scalar(select(func.count()).select_from(Transaction)) or 0
        database = ComponentStatus(
            ready=count > 0,
            detail=f"{count} transactions" if count else "No transactions. Run scripts/seed_db.py",
        )
    except Exception as exc:  # noqa: BLE001
        database = ComponentStatus(ready=False, detail=f"Can't reach the database: {exc.__class__.__name__}")

    offline = settings.llm_provider == "offline"
    return SystemStatus(
        version="0.6.0",
        llm_provider=settings.llm_provider,
        llm_model="offline-fake" if offline else settings.llm_model,
        llm_configured=offline or settings.anthropic_api_key is not None,
        offline_mode=offline,
        default_engine=settings.investigation_engine,
        embedding_model=settings.embedding_model,
        database=database,
        knowledge_base=knowledge_base,
    )
