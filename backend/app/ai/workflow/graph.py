"""Wire the nodes into a graph, and run it.

                 fetch_transaction -> fetch_logs -> classify_failure
                                                         |
           (conditional edge: one retrieval branch per failure type)
     issuer_decline_docs | network_system_docs | gateway_docs | authentication_docs | approved_docs | general_docs
                                                         |
                                                      analyze  <-----------+
                                                         |                 | problems found and
                                                    check_report ----------+ attempts left
                                                         |
                                                        END

Print the real diagram (Mermaid) with: python scripts/investigate.py --graph
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from chromadb.api.models.Collection import Collection
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.ai.investigator import InvestigationError, InvestigationResult, WorkflowTrace
from app.ai.llm import LLMClient
from app.ai.workflow import nodes
from app.ai.workflow.retrieval import RETRIEVAL_PLANS
from app.ai.workflow.state import InvestigationState, WorkflowDeps


def route_to_retrieval(state: InvestigationState) -> str:
    """Conditional edge after classify_failure: the branch name is the next node's name."""
    return state["branch"]


def route_after_check(state: InvestigationState, runtime) -> str:
    """Conditional edge after check_report: retry the analysis, or finish."""
    if state["problems"] and state["attempts"] < runtime.context.max_attempts:
        return "analyze"
    return END


def build_graph():
    graph = StateGraph(InvestigationState, context_schema=WorkflowDeps)

    graph.add_node("fetch_transaction", nodes.fetch_transaction)
    graph.add_node("fetch_logs", nodes.fetch_logs)
    graph.add_node("classify_failure", nodes.classify_failure)
    for branch in RETRIEVAL_PLANS:
        graph.add_node(branch, nodes.make_retrieval_node(branch))
    graph.add_node("analyze", nodes.analyze)
    graph.add_node("check_report", nodes.check_report)

    graph.add_edge(START, "fetch_transaction")
    graph.add_edge("fetch_transaction", "fetch_logs")
    graph.add_edge("fetch_logs", "classify_failure")
    # path_map lists every possible target, so the diagram can draw each branch.
    graph.add_conditional_edges("classify_failure", route_to_retrieval, list(RETRIEVAL_PLANS))
    for branch in RETRIEVAL_PLANS:
        graph.add_edge(branch, "analyze")
    graph.add_edge("analyze", "check_report")
    graph.add_conditional_edges("check_report", route_after_check, ["analyze", END])

    # compile() checks the wiring (no dangling edges) and returns a runnable object.
    return graph.compile()


@lru_cache
def get_graph():
    """The compiled graph is stateless, so build it once and reuse it for every run."""
    return build_graph()


def mermaid_diagram() -> str:
    return get_graph().get_graph().draw_mermaid()


def run_workflow(
    transaction_id: str,
    llm: LLMClient,
    db: Session,
    collection: Collection,
    max_turns: int = 6,
    max_attempts: int = 2,
    on_step: Callable[[str, dict], None] | None = None,
) -> InvestigationResult:
    """Run the investigation graph and return the same result shape as the Phase 3 agent.

    `on_step(node_name, changes)` is called after each node finishes (the CLI uses it to show progress).
    """
    deps = WorkflowDeps(llm=llm, db=db, collection=collection, max_turns=max_turns, max_attempts=max_attempts)
    final: InvestigationState = {}
    # stream() runs the graph step by step. "updates" yields what each node changed,
    # "values" yields the whole state after each step (the last one is the final state).
    for mode, chunk in get_graph().stream(
        {"transaction_id": transaction_id}, context=deps, stream_mode=["updates", "values"]
    ):
        if mode == "values":
            final = chunk
        elif on_step:
            for node_name, changes in chunk.items():
                on_step(node_name, changes or {})

    if "draft" not in final:  # can't happen with the edges above, but fail loudly if it does
        raise InvestigationError("The workflow finished without a report.")

    classification = final["classification"]
    return InvestigationResult(
        transaction_id=final["transaction_id"],
        engine="workflow",
        model=llm.model,
        report=final["draft"],
        citation_warnings=final["citation_warnings"],
        tool_calls=final.get("tool_calls", []),
        llm_turns=final.get("llm_turns", 0),
        input_tokens=final.get("input_tokens", 0),
        output_tokens=final.get("output_tokens", 0),
        workflow=WorkflowTrace(
            failure_type=classification.failure_type,
            failure_point=classification.failure_point,
            branch=final["branch"],
            path=final["path"],
            attempts=final["attempts"],
            unresolved_issues=final["problems"],
        ),
    )
