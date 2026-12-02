from typing import TypedDict, List, Dict, Any, Optional


class GraphState(TypedDict):
    original_query: str
    current_query: str
    user_team: str
    needs_retrieval: bool
    retrieved_docs: List[Dict[str, Any]]
    is_relevant: bool
    rewrite_count: int
    rewritten_query: Optional[str]
    answer: str
    citations: List[Dict[str, Any]]
    outcome: str
    configured_model: Optional[str]
    system_prompt: Optional[str]
    history: List[Dict[str, str]]  # recent turns in this chat session: {"role", "content"}
