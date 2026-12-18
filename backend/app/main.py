"""FastAPI application entry point.

Run from the paypilot-ai/backend folder:
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000/docs for the interactive API page.
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.investigator import InvestigationError
from app.ai.llm import LLMError, LLMNotConfiguredError
from app.api import evaluations, investigations, knowledge, stats, system, transactions
from app.config import get_settings
from app.rag.retriever import KnowledgeBaseNotReadyError
from app.services.transaction_service import TransactionNotFoundError

app = FastAPI(
    title="PayPilot AI",
    description=(
        "Payment Failure Investigation Copilot. "
        "Phase 1: transaction and log data API. Phase 2: documentation search (RAG). "
        "Phase 3: AI investigations with LLM tool calling. "
        "Phase 4: investigations as a LangGraph workflow. "
        "Phase 5: evaluation harness. Phase 6: React dashboard (see frontend/)."
    ),
    version="0.6.0",
)

# Let the React dev server (another origin: http://localhost:5173) call this API from the browser.
# Like Spring's @CrossOrigin / CorsRegistry. Origins come from the CORS_ORIGINS setting.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(transactions.router)
app.include_router(knowledge.router)
app.include_router(investigations.router)
app.include_router(evaluations.router)
app.include_router(system.router)
app.include_router(stats.router)


# Turn the service-layer "not found" error into an HTTP 404
# (like a Spring @ControllerAdvice / @ExceptionHandler).
@app.exception_handler(TransactionNotFoundError)
def handle_not_found(request: Request, exc: TransactionNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


# The docs index hasn't been built yet: 503 Service Unavailable, with the fix in the message.
@app.exception_handler(KnowledgeBaseNotReadyError)
def handle_kb_not_ready(request: Request, exc: KnowledgeBaseNotReadyError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# No API key / unknown provider: 503, with the fix in the message.
@app.exception_handler(LLMNotConfiguredError)
def handle_llm_not_configured(request: Request, exc: LLMNotConfiguredError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# The LLM provider failed, or the model didn't produce a usable report: 502 Bad Gateway
# (an upstream service we depend on let us down).
@app.exception_handler(LLMError)
@app.exception_handler(InvestigationError)
def handle_llm_failure(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "ok"}
