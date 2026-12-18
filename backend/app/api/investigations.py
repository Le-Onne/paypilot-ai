"""HTTP endpoint for AI investigations (Phase 3 agent, Phase 4 workflow)."""

from typing import Literal

from chromadb.api.models.Collection import Collection
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.followup import ChatMessage, FollowUpResult, answer_followup
from app.ai.investigator import InvestigationResult, investigate
from app.ai.report import InvestigationReport
from app.ai.llm import LLMClient, get_llm_client
from app.ai.workflow import run_workflow
from app.config import Settings, get_settings
from app.database.connection import get_db
from app.rag.vector_store import get_docs_collection

router = APIRouter(prefix="/investigations", tags=["investigations"])

Engine = Literal["workflow", "agent"]


class InvestigationRequest(BaseModel):
    transaction_id: str = Field(min_length=3, examples=["TXN-2026-001"])
    engine: Engine | None = Field(
        default=None,
        description="'workflow' (Phase 4 LangGraph graph) or 'agent' (Phase 3 tool-calling loop). "
        "Defaults to the INVESTIGATION_ENGINE setting.",
    )


def run_investigation(
    transaction_id: str,
    engine: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
    settings: Settings,
    on_step=None,
) -> InvestigationResult:
    """Run one investigation with the chosen engine (shared by the API and the CLI)."""
    if engine == "agent":
        return investigate(transaction_id, llm, db, collection, max_turns=settings.investigation_max_turns)
    if engine == "workflow":
        return run_workflow(
            transaction_id, llm, db, collection,
            max_turns=settings.workflow_max_turns,
            max_attempts=settings.workflow_max_attempts,
            on_step=on_step,
        )
    raise ValueError(f"Unknown investigation engine {engine!r}: use 'workflow' or 'agent'.")


@router.post("", response_model=InvestigationResult)
def create_investigation(
    request: InvestigationRequest,
    db: Session = Depends(get_db),
    collection: Collection = Depends(get_docs_collection),
    llm: LLMClient = Depends(get_llm_client),
) -> InvestigationResult:
    """Ask the AI to investigate a transaction. Calls a real LLM, so it takes a while and costs a little."""
    settings = get_settings()
    return run_investigation(
        request.transaction_id, request.engine or settings.investigation_engine, llm, db, collection, settings
    )


class FollowUpRequest(BaseModel):
    transaction_id: str = Field(min_length=3, examples=["TXN-2026-001"])
    report: InvestigationReport = Field(description="The report the question is about (from POST /investigations).")
    history: list[ChatMessage] = Field(default=[], max_length=40, description="Earlier questions and answers, oldest first.")
    question: str = Field(min_length=2, max_length=2000, examples=["Can the merchant retry this payment?"])


@router.post("/followup", response_model=FollowUpResult)
def follow_up(
    request: FollowUpRequest,
    db: Session = Depends(get_db),
    collection: Collection = Depends(get_docs_collection),
    llm: LLMClient = Depends(get_llm_client),
) -> FollowUpResult:
    """Ask a follow-up question about a report. Answered from the same evidence, with checked citations.

    Calls the LLM (a few cents). Stateless: send the conversation so far in `history`.
    """
    return answer_followup(
        request.transaction_id, request.report, request.history, request.question, llm, db, collection
    )


class GraphNode(BaseModel):
    id: str
    kind: Literal["start", "end", "step", "retrieval", "llm"]


class GraphEdge(BaseModel):
    source: str
    target: str
    conditional: bool  # chosen at run time (branch or retry loop)


class WorkflowGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


@router.get("/graph", response_model=WorkflowGraph)
def workflow_graph() -> WorkflowGraph:
    """The Phase 4 LangGraph workflow's nodes and edges, read from the compiled graph itself."""
    from app.ai.workflow.graph import get_graph
    from app.ai.workflow.retrieval import RETRIEVAL_PLANS

    def kind(node_id: str) -> str:
        if node_id == "__start__":
            return "start"
        if node_id == "__end__":
            return "end"
        if node_id in RETRIEVAL_PLANS:
            return "retrieval"
        if node_id == "analyze":
            return "llm"
        return "step"

    graph = get_graph().get_graph()
    return WorkflowGraph(
        nodes=[GraphNode(id=n, kind=kind(n)) for n in graph.nodes],
        edges=[GraphEdge(source=e.source, target=e.target, conditional=e.conditional) for e in graph.edges],
    )
