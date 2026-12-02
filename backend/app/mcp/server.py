import os
import time
import logging
from typing import Any, Optional
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_api_key, sanitize_log_text
from app.models.entities import APIKey, AuditLog
from app.rag.embeddings import EmbeddingError
from app.rag.retriever import (
    retrieve_relevant_sections,
    get_document_section_by_title,
    list_accessible_sources,
)

logger = logging.getLogger(__name__)


AUTH_REQUIRED_MESSAGE = "Authentication failed: a valid API key is required."


def select_api_key(ctx: Any, tool_arg: Optional[str] = None) -> Optional[str]:
    """
    Picks the caller's API key. Over HTTP the key comes from the request headers
    (`X-API-Key`, or `Authorization: Bearer <key>`), so it never has to appear in tool arguments.
    Falls back to the tool argument; the SKA_API_KEY environment fallback (stdio) is applied
    in resolve_team_from_key. The key is validated there, never trusted here.
    """
    request = None
    try:
        request = ctx.request_context.request if ctx is not None else None
    except Exception:
        # No active request (for example stdio transport): use the tool argument instead.
        request = None

    if request is not None:
        header_key = (request.headers.get("x-api-key") or "").strip()
        if not header_key:
            authorization = request.headers.get("authorization") or ""
            if authorization.lower().startswith("bearer "):
                header_key = authorization[7:].strip()
        if header_key:
            return header_key

    return tool_arg


def resolve_team_from_key(db: Session, provided_key: Optional[str] = None) -> Optional[tuple[str, str]]:
    """
    Resolves the team and user_name from the provided API key or environment variable SKA_API_KEY.
    The team comes strictly from the validated API key, never from the question.
    Returns (team, user_name), or None when the key is missing, unknown, or deactivated.
    """
    key_to_check = (provided_key or os.getenv("SKA_API_KEY", "")).strip()
    if not key_to_check:
        return None

    hashed = hash_api_key(key_to_check)
    key_record = db.query(APIKey).filter(APIKey.key_hash == hashed, APIKey.is_active == True).first()
    if not key_record:
        return None

    return key_record.team, key_record.user_name


def record_mcp_audit(
    db: Session,
    team: str,
    user_name: str,
    tool: str,
    query: str,
    outcome: str,
    elapsed_ms: float,
    details: Optional[str] = None,
):
    """
    Record audit log for MCP tool calls according to the prompt rules:
    'Log every call: record the time, team, tool, query and outcome, but never raw API keys or restricted content.'
    """
    try:
        sanitized_query = sanitize_log_text(query)
        log = AuditLog(
            team=team,
            user_name=user_name,
            tool=tool,
            query=sanitized_query,
            outcome=outcome,
            execution_time_ms=round(elapsed_ms, 2),
            details=details,
        )
        db.add(log)
        db.commit()
    except Exception as e:
        logger.error(f"Failed to record audit log: {e}")
        db.rollback()


# Initialize FastMCP Server
MCP_AVAILABLE = True
try:
    from mcp.server.fastmcp import FastMCP, Context
    mcp_app = FastMCP(
        "Secure Knowledge Assistant",
        instructions=(
            "Provides secure, permission-controlled enterprise document search and retrieval. "
            "All content is strictly filtered by team permissions derived from the authenticated API key."
        ),
        host=settings.MCP_SERVER_HOST,
        port=settings.MCP_SERVER_PORT,
    )
except Exception as e:
    logger.warning(f"FastMCP import failed: {e}. Defining fallback mock wrapper.")
    MCP_AVAILABLE = False
    Context = Any
    class FallbackMCP:
        def __init__(self, name, instructions=""):
            self.name = name
            self.tools = {}
        def tool(self):
            def decorator(fn):
                self.tools[fn.__name__] = fn
                return fn
            return decorator
        def run(self, transport="stdio"):
            print(f"Fallback MCP server '{self.name}' running on {transport}")
    mcp_app = FallbackMCP("Secure Knowledge Assistant")


@mcp_app.tool()
def search_knowledge(ctx: Context, query: str, limit: int = 5, api_key: Optional[str] = None) -> str:
    """
    Searches enterprise documentation. Only returns sections permitted for the caller's team.
    
    Args:
        query: The search question or topic.
        limit: Maximum number of relevant sections to return.
        api_key: Optional. Prefer the X-API-Key header (HTTP) or SKA_API_KEY environment variable (stdio).
    """
    start_time = time.time()
    db: Session = SessionLocal()
    try:
        auth = resolve_team_from_key(db, select_api_key(ctx, api_key))
        if auth is None:
            record_mcp_audit(
                db, "unauthenticated", "Unknown Caller", "mcp:search_knowledge", query, "UNAUTHORIZED",
                (time.time() - start_time) * 1000, "missing or invalid API key",
            )
            return AUTH_REQUIRED_MESSAGE
        team, user_name = auth
        try:
            results = retrieve_relevant_sections(db=db, query=query, user_team=team, limit=limit)
        except EmbeddingError as e:
            logger.error(f"search_knowledge stopped: {e}")
            record_mcp_audit(
                db, team, user_name, "mcp:search_knowledge", query, "ERROR",
                (time.time() - start_time) * 1000, "embedding service unavailable",
            )
            return "The search service is temporarily unavailable. Please try again in a minute."
        elapsed_ms = (time.time() - start_time) * 1000
        
        if not results:
            record_mcp_audit(
                db, team, user_name, "mcp:search_knowledge", query, "NOT_FOUND", elapsed_ms, "0 sections matched"
            )
            return "No relevant documents found."
            
        record_mcp_audit(
            db, team, user_name, "mcp:search_knowledge", query, "SUCCESS", elapsed_ms, f"{len(results)} sections retrieved"
        )
        
        output_blocks = []
        for r in results:
            output_blocks.append(
                f"### [{r['document_title']}] - Section: {r['section_title']} (v{r['version']})\n"
                f"{r['content']}\n"
                f"*Citation Tag*: `[{r['document_title']}, {r['section_title']}]`"
            )
        return "\n\n---\n\n".join(output_blocks)
    finally:
        db.close()


@mcp_app.tool()
def get_document_section(ctx: Context, document_id: str, section_title: str, api_key: Optional[str] = None) -> str:
    """
    Retrieves the full content of a specific document section if permitted.
    If the document does not exist or the user lacks permission, returns a generic 'not found' message.
    
    Args:
        document_id: The document identifier (e.g. 'doc-fin-travel-expense-v2.0').
        section_title: Title of the section to retrieve.
        api_key: Optional. Prefer the X-API-Key header (HTTP) or SKA_API_KEY environment variable (stdio).
    """
    start_time = time.time()
    db: Session = SessionLocal()
    try:
        auth = resolve_team_from_key(db, select_api_key(ctx, api_key))
        if auth is None:
            record_mcp_audit(
                db, "unauthenticated", "Unknown Caller", "mcp:get_document_section",
                f"doc_id={document_id}, section={section_title}", "UNAUTHORIZED",
                (time.time() - start_time) * 1000, "missing or invalid API key",
            )
            return AUTH_REQUIRED_MESSAGE
        team, user_name = auth
        section = get_document_section_by_title(
            db=db, document_id=document_id, section_title=section_title, user_team=team
        )
        elapsed_ms = (time.time() - start_time) * 1000
        
        query_desc = f"doc_id={document_id}, section={section_title}"
        if not section:
            # Generic not found response to prevent revealing existence of restricted documents
            record_mcp_audit(
                db, team, user_name, "mcp:get_document_section", query_desc, "NOT_FOUND", elapsed_ms
            )
            return "Document or section not found."
            
        record_mcp_audit(
            db, team, user_name, "mcp:get_document_section", query_desc, "SUCCESS", elapsed_ms
        )
        return (
            f"### {section['document_title']} - {section['section_title']} (v{section['version']})\n\n"
            f"{section['content']}\n\n"
            f"*Citation*: [{section['document_title']}, {section['section_title']}]"
        )
    finally:
        db.close()


@mcp_app.tool()
def list_sources(ctx: Context, api_key: Optional[str] = None) -> str:
    """
    Lists all documents, versions, and categories currently accessible to the caller's team.
    
    Args:
        api_key: Optional. Prefer the X-API-Key header (HTTP) or SKA_API_KEY environment variable (stdio).
    """
    start_time = time.time()
    db: Session = SessionLocal()
    try:
        auth = resolve_team_from_key(db, select_api_key(ctx, api_key))
        if auth is None:
            record_mcp_audit(
                db, "unauthenticated", "Unknown Caller", "mcp:list_sources", "list_all", "UNAUTHORIZED",
                (time.time() - start_time) * 1000, "missing or invalid API key",
            )
            return AUTH_REQUIRED_MESSAGE
        team, user_name = auth
        sources = list_accessible_sources(db=db, user_team=team)
        elapsed_ms = (time.time() - start_time) * 1000
        
        record_mcp_audit(
            db, team, user_name, "mcp:list_sources", "list_all", "SUCCESS", elapsed_ms, f"{len(sources)} sources listed"
        )
        
        if not sources:
            return "No documents accessible."
            
        lines = [f"Found {len(sources)} document(s) accessible to team '{team}':"]
        for s in sources:
            lines.append(
                f"- **{s['title']}** (ID: `{s['id']}`, Version: {s['version']}, Team: `{s['team']}`, Sections: {s['sections_count']})\n"
                f"  {s.get('description', '')}"
            )
        return "\n".join(lines)
    finally:
        db.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Secure Knowledge Assistant MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="stdio for Claude Desktop (default); streamable-http serves /mcp on MCP_SERVER_PORT for Docker",
    )
    args = parser.parse_args()

    if not MCP_AVAILABLE:
        raise SystemExit(
            "The 'mcp' 1.x package (mcp.server.fastmcp) is not available; refusing to start a stub MCP server."
        )
    mcp_app.run(transport=args.transport)
