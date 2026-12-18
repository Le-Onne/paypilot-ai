"""Application settings.

Values come from environment variables first, then from paypilot-ai/.env.
This is similar to Spring's application.properties + @Value injection.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> parents[2] is the paypilot-ai/ project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://paypilot:paypilot@localhost:5432/paypilot"

    # --- Phase 2: RAG -------------------------------------------------------
    # Markdown knowledge base that gets indexed.
    docs_dir: Path = PROJECT_ROOT / "data" / "documentation"
    # Where ChromaDB keeps its files in local (persistent) mode. No server needed.
    chroma_persist_dir: Path = PROJECT_ROOT / "data" / "chroma"
    # Set CHROMA_HOST (e.g. localhost) to use a ChromaDB server instead,
    # such as the optional one in docker-compose.yml.
    chroma_host: str | None = None
    chroma_port: int = 8001
    chroma_collection: str = "payment_docs"
    # "default" = all-MiniLM-L6-v2 run locally by ChromaDB (no API key).
    # "hashing" = tiny offline keyword embedder, used by the tests.
    embedding_model: str = "default"

    # --- Phase 3: LLM investigation ----------------------------------------
    # "anthropic" = Claude via the API (needs ANTHROPIC_API_KEY).
    # "offline"   = the rule-based fake from Phase 5: free, no key, good for demos of the dashboard.
    llm_provider: str = "anthropic"
    llm_model: str = "claude-opus-5-5"
    # SecretStr hides the value in logs and error messages (prints as **********).
    anthropic_api_key: SecretStr | None = None
    # How hard the model thinks: low, medium, high, xhigh, max. Higher = slower, more tokens.
    llm_effort: str = "medium"
    llm_max_tokens: int = 16000  # cap on the model's output per turn
    llm_refusal_fallback: bool = True
    investigation_max_turns: int = 10  # safety stop for the tool-calling loop

    # --- Phase 4: LangGraph workflow ----------------------------------------
    # Which engine POST /investigations and the CLI use by default:
    # "workflow" (Phase 4 graph) or "agent" (Phase 3 tool-calling loop).
    investigation_engine: str = "workflow"
    workflow_max_turns: int = 6  # model turns per analysis attempt
    workflow_max_attempts: int = 2  # analysis attempts in total; 2 = one revision after failed checks


    # --- Phase 6: dashboard -------------------------------------------------
    # Browser origins allowed to call the API (the Vite dev server runs on port 5173).
    # In .env, write it as JSON: CORS_ORIGINS=["http://localhost:5173"]
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    # Where scripts/evaluate.py writes its runs; the dashboard reads them from here.
    eval_runs_dir: Path = PROJECT_ROOT / "data" / "evaluation" / "runs"


@lru_cache  # build the Settings object once and reuse it (a simple singleton)
def get_settings() -> Settings:
    return Settings()
