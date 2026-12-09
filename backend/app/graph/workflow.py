import logging
from typing import Dict, List, Optional
from sqlalchemy.orm import Session
from langgraph.graph import StateGraph, END
from app.graph.state import GraphState
from app.graph.nodes import (
    route_query_node,
    make_retrieve_node,
    grade_documents_node,
    rewrite_query_node,
    generate_answer_node,
    refuse_node,
)

logger = logging.getLogger(__name__)


def create_knowledge_graph(db: Session):
    """
    Creates and compiles the LangGraph workflow for the Secure Knowledge Assistant.
    """
    workflow = StateGraph(GraphState)
    
    # 1. Register nodes
    workflow.add_node("route", route_query_node)
    workflow.add_node("retrieve", make_retrieve_node(db))
    workflow.add_node("grade", grade_documents_node)
    workflow.add_node("rewrite", rewrite_query_node)
    workflow.add_node("generate", generate_answer_node)
    workflow.add_node("refuse", refuse_node)
    
    # 2. Set entry point
    workflow.set_entry_point("route")
    
    # 3. Conditional route after 'route'
    def check_route(state: GraphState):
        # If input guardrail refused the query, stop immediately
        if state.get("outcome") == "REFUSED":
            logger.info("Query was refused at routing stage; exiting early.")
            return END
        if state.get("needs_retrieval", True):
            return "retrieve"
        return END

    workflow.add_conditional_edges(
        "route",
        check_route,
        {
            "retrieve": "retrieve",
            END: END,
        }
    )
    
    # 4. 'retrieve' always flows to 'grade'
    workflow.add_edge("retrieve", "grade")
    
    # 5. Conditional route after 'grade'
    def decide_after_grading(state: GraphState):
        # If guardrail already refused the query, stop immediately
        if state.get("outcome") == "REFUSED":
            logger.info("Query was refused; skipping generation and exiting early.")
            return END
        is_relevant = state.get("is_relevant", False)
        rewrite_count = state.get("rewrite_count", 0)
        
        if is_relevant:
            return "generate"
        elif rewrite_count < 1:
            return "rewrite"
        else:
            return "refuse"

    workflow.add_conditional_edges(
        "grade",
        decide_after_grading,
        {
            "generate": "generate",
            "rewrite": "rewrite",
            "refuse": "refuse",
            END: END,
        }
    )
    
    # 6. 'rewrite' loops back once to 'retrieve'
    workflow.add_edge("rewrite", "retrieve")
    
    # 7. 'generate' and 'refuse' terminate at END
    workflow.add_edge("generate", END)
    workflow.add_edge("refuse", END)
    
    return workflow.compile()


def run_knowledge_assistant(
    db: Session,
    query: str,
    user_team: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> GraphState:
    """
    Helper function to run the compiled LangGraph workflow with an input query and team.
    Loads active model and system instructions from PostgreSQL agent configuration.
    `history` holds the recent turns of the same chat session (context only, never retrieval scope).
    """
    from app.models.entities import get_or_create_agent_config
    config = get_or_create_agent_config(db)

    graph = create_knowledge_graph(db)
    
    initial_state: GraphState = {
        "original_query": query,
        "current_query": query,
        "user_team": user_team,
        "needs_retrieval": True,
        "retrieved_docs": [],
        "is_relevant": False,
        "rewrite_count": 0,
        "rewritten_query": None,
        "answer": "",
        "citations": [],
        "outcome": "SUCCESS",
        "configured_model": config.model_name,
        "system_prompt": config.system_prompt,
        "history": history or [],
    }
    
    final_state = graph.invoke(initial_state)
    return final_state
