import time
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import sanitize_log_text
from app.models.entities import APIKey, AuditLog, AgentConfig, ChatSession, ChatMessage, get_or_create_agent_config
from app.models.schema import (
    AskRequest,
    AskResponse,
    Citation,
    ChatMessageResponse,
    ChatSessionResponse,
    ChatSessionSummary,
    DocumentMetadata,
    DocumentSectionResponse,
    AuditLogResponse,
    IngestRequest,
    AgentConfigResponse,
    AgentConfigUpdate,
)
from app.api.auth import get_current_user_key
from app.rag.retriever import (
    list_accessible_sources,
    get_document_section_by_title,
)
from app.rag.embeddings import EmbeddingError
from app.rag.ingestion import ingest_document
from app.graph.workflow import run_knowledge_assistant

logger = logging.getLogger(__name__)
router = APIRouter()

CHAT_HISTORY_LIMIT = 6      # most recent messages sent to the agent (3 user/assistant turns)
CHAT_HISTORY_CHARS = 800    # per-message cap to keep prompts small
CHAT_LIST_LIMIT = 50        # most recent sessions returned by GET /sessions
CHAT_TITLE_CHARS = 60       # length of a session title shown in the history list


def _get_owned_session(db: Session, session_id: str, current_key: APIKey) -> Optional[ChatSession]:
    """Sessions are visible only to the API key that created them."""
    return (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.api_key_id == current_key.id)
        .first()
    )


def _resolve_session(db: Session, current_key: APIKey, session_id: Optional[str]) -> ChatSession:
    """Return the caller's session, or create a new one when no session_id is given."""
    if session_id:
        session = _get_owned_session(db, session_id, current_key)
        if not session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")
        return session

    session = ChatSession(id=str(uuid4()), api_key_id=current_key.id, team=current_key.team)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _load_recent_history(db: Session, session_id: str) -> List[Dict[str, str]]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(CHAT_HISTORY_LIMIT)
        .all()
    )
    return [{"role": r.role, "content": r.content[:CHAT_HISTORY_CHARS]} for r in reversed(rows)]


def _to_session_response(session: ChatSession) -> ChatSessionResponse:
    return ChatSessionResponse(
        session_id=session.id,
        messages=[
            ChatMessageResponse(
                role=m.role,
                content=m.content,
                citations=[Citation(**c) for c in (m.citations or [])],
                rewritten_query=m.rewritten_query,
                outcome=m.outcome,
                created_at=m.created_at,
            )
            for m in session.messages
        ],
    )


@router.get("/sessions", response_model=List[ChatSessionSummary], summary="List the caller's chat sessions")
def list_sessions(
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """Returns the caller's sessions that have at least one question, newest first."""
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.api_key_id == current_key.id, ChatSession.messages.any())
        .order_by(ChatSession.updated_at.desc())
        .limit(CHAT_LIST_LIMIT)
        .all()
    )
    summaries = []
    for s in sessions:
        first_question = (
            db.query(ChatMessage.content)
            .filter(ChatMessage.session_id == s.id, ChatMessage.role == "user")
            .order_by(ChatMessage.id.asc())
            .first()
        )
        title = first_question[0][:CHAT_TITLE_CHARS] if first_question else "Untitled chat"
        summaries.append(ChatSessionSummary(session_id=s.id, title=title, updated_at=s.updated_at))
    return summaries


@router.post("/sessions", response_model=ChatSessionResponse, summary="Start a new chat session")
def create_session(
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    session = _resolve_session(db, current_key, None)
    return _to_session_response(session)


@router.get("/sessions/{session_id}", response_model=ChatSessionResponse, summary="Load a chat session's messages")
def get_session(
    session_id: str,
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    session = _get_owned_session(db, session_id, current_key)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")
    return _to_session_response(session)


@router.post("/ask", response_model=AskResponse, summary="Ask a question using LangGraph agent with citations")
def ask_question(
    payload: AskRequest,
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Submits a user question to the LangGraph agent.
    - Resolves user's team directly from the validated API key.
    - Pre-filters document vector retrieval strictly by the user's team.
    - Evaluates relevance and self-corrects / rewrites query once if needed.
    - Formulates answer strictly referencing retrieved citations or returns generic 'I don't know'.
    - Uses the recent turns of the caller's chat session as context (never as a retrieval source).
    - Persists the question and answer to the caller's chat session.
    - Records comprehensive audit log.
    """
    start_time = time.time()
    user_team = current_key.team
    user_name = current_key.user_name
    query = payload.query.strip()
    
    logger.info(f"Received /ask request from '{user_name}' (Team: '{user_team}'): '{query}'")

    session = _resolve_session(db, current_key, payload.session_id)
    history = _load_recent_history(db, session.id)

    try:
        # Execute LangGraph workflow
        graph_result = run_knowledge_assistant(db=db, query=query, user_team=user_team, history=history)
        elapsed_ms = (time.time() - start_time) * 1000
        
        outcome = graph_result.get("outcome", "SUCCESS")
        answer = graph_result.get("answer", "")
        citations_data = graph_result.get("citations", [])
        rewritten_query = graph_result.get("rewritten_query")
        
        # Log to audit table
        audit_entry = AuditLog(
            team=user_team,
            user_name=user_name,
            tool="POST /ask",
            query=sanitize_log_text(query),
            outcome=outcome,
            execution_time_ms=round(elapsed_ms, 2),
            details=f"Citations: {len(citations_data)}, Rewritten: {bool(rewritten_query)}",
        )
        db.add(audit_entry)
        db.commit()

        # Format citations
        formatted_citations = [
            Citation(
                document_id=c["document_id"],
                document_title=c["document_title"],
                section_title=c["section_title"],
                version=c.get("version", "1.0"),
                snippet=c["snippet"],
            )
            for c in citations_data
        ]

        # Persist the turn to the caller's chat session
        db.add(ChatMessage(session_id=session.id, role="user", content=query))
        db.add(ChatMessage(
            session_id=session.id,
            role="assistant",
            content=answer,
            outcome=outcome,
            citations=[c.model_dump() for c in formatted_citations],
            rewritten_query=rewritten_query,
        ))
        session.updated_at = datetime.utcnow()
        db.commit()

        return AskResponse(
            query=query,
            answer=answer,
            citations=formatted_citations,
            rewritten_query=rewritten_query,
            outcome=outcome,
            team=user_team,
            session_id=session.id,
        )
    except Exception as e:
        elapsed_ms = (time.time() - start_time) * 1000
        logger.error(f"Error during /ask execution: {e}", exc_info=True)
        
        audit_entry = AuditLog(
            team=user_team,
            user_name=user_name,
            tool="POST /ask",
            query=sanitize_log_text(query),
            outcome="ERROR",
            execution_time_ms=round(elapsed_ms, 2),
            details=str(e)[:200],
        )
        db.add(audit_entry)
        db.commit()

        if isinstance(e, EmbeddingError):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The search service is temporarily unavailable. Please try again in a minute.",
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while processing your request.",
        )


@router.get("/sources", response_model=List[DocumentMetadata], summary="List documents accessible to caller's team")
def get_sources(
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Returns only the documents and sections that the caller's team is permitted to see.
    Restricted team documents are omitted entirely.
    """
    start_time = time.time()
    sources = list_accessible_sources(db=db, user_team=current_key.team)
    elapsed_ms = (time.time() - start_time) * 1000
    
    audit_entry = AuditLog(
        team=current_key.team,
        user_name=current_key.user_name,
        tool="GET /sources",
        query="list_sources",
        outcome="SUCCESS",
        execution_time_ms=round(elapsed_ms, 2),
        details=f"{len(sources)} sources returned",
    )
    db.add(audit_entry)
    db.commit()
    
    return [
        DocumentMetadata(
            id=s["id"],
            title=s["title"],
            team=s["team"],
            version=s["version"],
            created_date=s.get("created_date"),
            sections_count=s["sections_count"],
        )
        for s in sources
    ]


@router.get("/document-section", response_model=DocumentSectionResponse, summary="Get full content of document section")
def get_section(
    document_id: str = Query(..., description="Document identifier"),
    section_title: str = Query(..., description="Section title to look up"),
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Fetches the full text of a specific section.
    Enforces Generic Not Found: If unauthorized or nonexistent, returns generic 404
    without revealing whether the document exists.
    """
    start_time = time.time()
    section = get_document_section_by_title(
        db=db,
        document_id=document_id,
        section_title=section_title,
        user_team=current_key.team,
    )
    elapsed_ms = (time.time() - start_time) * 1000
    
    query_desc = f"doc={document_id}, sec={section_title}"
    if not section:
        audit_entry = AuditLog(
            team=current_key.team,
            user_name=current_key.user_name,
            tool="GET /document-section",
            query=sanitize_log_text(query_desc),
            outcome="NOT_FOUND",
            execution_time_ms=round(elapsed_ms, 2),
        )
        db.add(audit_entry)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document or section not found.",
        )

    audit_entry = AuditLog(
        team=current_key.team,
        user_name=current_key.user_name,
        tool="GET /document-section",
        query=sanitize_log_text(query_desc),
        outcome="SUCCESS",
        execution_time_ms=round(elapsed_ms, 2),
    )
    db.add(audit_entry)
    db.commit()

    return DocumentSectionResponse(
        document_id=section["document_id"],
        document_title=section["document_title"],
        section_title=section["section_title"],
        content=section["content"],
        version=section["version"],
    )


@router.get("/audit-logs", response_model=List[AuditLogResponse], summary="View recent audit logs")
def get_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    hours: Optional[int] = Query(None, ge=1, le=8760, description="Only return logs from the last N hours"),
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Returns recent audit logs showing caller team, query, tool, outcome, and timestamp.
    Pass `hours` to limit the window (the UI uses 24); older rows stay in the database.
    Requires a valid API key. Raw keys and restricted document bodies are sanitized and never stored.
    """
    query = db.query(AuditLog)
    if hours is not None:
        query = query.filter(AuditLog.timestamp >= datetime.utcnow() - timedelta(hours=hours))
    logs = query.order_by(AuditLog.timestamp.desc()).limit(limit).all()
    return logs


@router.post("/ingest", summary="Ingest a new document into the knowledge base")
def ingest_new_document(
    payload: IngestRequest,
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Allows ingesting or updating a document into the system.
    Only users with 'admin' or team matching the document team can ingest.
    """
    if current_key.team != "admin" and current_key.team != payload.team.lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have permission to ingest documents for team '{payload.team}'.",
        )
        
    doc_id = f"doc-{payload.team.lower()}-{payload.title.lower().replace(' ', '-')[:30]}"
    try:
        doc = ingest_document(
            db=db,
            doc_id=doc_id,
            title=payload.title,
            team=payload.team,
            content=payload.content,
            version=payload.version,
            created_date=payload.created_date,
            description=payload.description,
        )
    except EmbeddingError as e:
        db.rollback()
        logger.error(f"Ingestion of '{doc_id}' stopped: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The document could not be indexed because the embedding service is unavailable. Nothing was changed; try again in a minute.",
        )
    return {"message": "Document ingested successfully", "document_id": doc.id, "sections": len(doc.sections)}


@router.get("/config", response_model=AgentConfigResponse, summary="Get active agent configuration")
def get_config(
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Returns the current customizable agent configuration (title, subtitle, model, system prompt).
    Requires a valid API key.
    """
    config = get_or_create_agent_config(db)
    return AgentConfigResponse(
        title=config.title,
        description=config.description,
        model_name=config.model_name,
        system_prompt=config.system_prompt,
        updated_at=config.updated_at,
    )


@router.put("/config", response_model=AgentConfigResponse, summary="Update active agent configuration")
def update_config(
    payload: AgentConfigUpdate,
    current_key: APIKey = Depends(get_current_user_key),
    db: Session = Depends(get_db),
):
    """
    Updates the agent title, description, model, and system prompt. Changes take effect immediately.
    Requires a valid API key.
    """
    from datetime import datetime
    config = get_or_create_agent_config(db)
    config.title = payload.title.strip()
    config.description = payload.description.strip()
    config.model_name = payload.model_name.strip()
    config.system_prompt = payload.system_prompt.strip()
    config.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(config)
    return AgentConfigResponse(
        title=config.title,
        description=config.description,
        model_name=config.model_name,
        system_prompt=config.system_prompt,
        updated_at=config.updated_at,
    )


@router.get("/health", summary="Health check endpoint")
def health_check(db: Session = Depends(get_db)):
    try:
        from sqlalchemy import text
        db.execute(text("SELECT 1;"))
        return {"status": "ok", "database": "connected"}
    except Exception as e:
        return {"status": "degraded", "database_error": str(e)}
