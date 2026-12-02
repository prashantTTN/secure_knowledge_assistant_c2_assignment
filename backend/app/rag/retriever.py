import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_, true
from app.models.entities import Document, DocumentSection
from app.rag.embeddings import get_embedding
from app.rag.reranker import rerank

logger = logging.getLogger(__name__)


def retrieve_relevant_sections(
    db: Session,
    query: str,
    user_team: str,
    limit: int = 5,
    candidate_multiplier: int = 3,
) -> List[Dict[str, Any]]:
    """
    Retrieve top relevant sections for a query, strictly filtered by user_team.
    Access Control is strictly enforced in SQL:
      - Admin sees all documents
      - Specific team (e.g. 'hr') sees 'hr' and 'all' documents
      - 'all' or general employee sees only 'all' documents
    """
    clean_team = (user_team or "all").lower().strip()
    query_emb = get_embedding(query)
    
    # Define server-side security filter
    # hr -> hr and all documents
    # finance -> finance and all documents
    # general -> all documents only
    # admin -> all documents
    if clean_team == "admin":
        team_clause = true()
    elif clean_team in ("general", "all"):
        team_clause = (Document.team == "all")
    else:
        team_clause = or_(Document.team == clean_team, Document.team == "all")
        
    candidates_count = max(limit * candidate_multiplier, 10)
    
    # Query pgvector with cosine distance
    try:
        results = (
            db.query(
                DocumentSection,
                Document,
                DocumentSection.embedding.cosine_distance(query_emb).label("distance"),
            )
            .join(Document, DocumentSection.document_id == Document.id)
            .filter(team_clause)
            .order_by("distance")
            .limit(candidates_count)
            .all()
        )
    except Exception as e:
        logger.error(f"Vector search query failed: {e}")
        return []
        
    candidate_items = []
    for section, doc, distance in results:
        # Convert cosine distance to similarity score: 1 - distance
        cosine_sim = 1.0 - float(distance) if distance is not None else 0.5
        candidate_items.append({
            "section_id": section.id,
            "document_id": doc.id,
            "document_title": doc.title,
            "section_title": section.section_title,
            "section_index": section.section_index,
            "team": doc.team,
            "version": doc.version,
            "created_date": doc.created_date,
            "content": section.content,
            "similarity_score": cosine_sim,
        })
        
    # Apply local cross-encoder reranking
    reranked = rerank(query=query, items=candidate_items, top_n=limit)
    return reranked


def get_document_section_by_title(
    db: Session,
    document_id: str,
    section_title: str,
    user_team: str,
) -> Optional[Dict[str, Any]]:
    """
    Retrieve a specific section of a document.
    Enforces Server-Side Access Control:
    If the document does not exist, OR the user does not have access,
    returns None (Generic Not Found - zero existence leakage).
    """
    clean_team = (user_team or "all").lower().strip()
    
    # 1. Fetch document
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        return None
        
    # 2. Server-side permission check
    if clean_team == "admin":
        allowed = True
    elif clean_team in ("general", "all"):
        allowed = (doc.team == "all")
    else:
        allowed = (doc.team == clean_team or doc.team == "all")

    if not allowed:
        # Restricted document returns identical None as missing document
        logger.info(f"Access denied for team '{clean_team}' to doc '{document_id}' (team '{doc.team}')")
        return None
        
    # 3. Find matching section
    sec = (
        db.query(DocumentSection)
        .filter(
            DocumentSection.document_id == document_id,
            DocumentSection.section_title.ilike(f"%{section_title.strip()}%"),
        )
        .first()
    )
    if not sec:
        return None
        
    return {
        "document_id": doc.id,
        "document_title": doc.title,
        "section_title": sec.section_title,
        "section_index": sec.section_index,
        "team": doc.team,
        "version": doc.version,
        "content": sec.content,
    }


def list_accessible_sources(db: Session, user_team: str) -> List[Dict[str, Any]]:
    """
    List all documents and metadata accessible to the given user_team.
    """
    clean_team = (user_team or "all").lower().strip()
    
    if clean_team == "admin":
        team_clause = true()
    elif clean_team in ("general", "all"):
        team_clause = (Document.team == "all")
    else:
        team_clause = or_(Document.team == clean_team, Document.team == "all")
        
    docs = db.query(Document).filter(team_clause).order_by(Document.title).all()
    
    sources = []
    for doc in docs:
        sources.append({
            "id": doc.id,
            "title": doc.title,
            "team": doc.team,
            "version": doc.version,
            "created_date": doc.created_date,
            "description": doc.description,
            "sections_count": len(doc.sections),
        })
    return sources
