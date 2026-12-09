import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_, true
from app.models.entities import Document, DocumentSection
from app.rag.embeddings import get_embedding
from app.rag.reranker import rerank

logger = logging.getLogger(__name__)


def judge_relevance(query: str, doc_title: str, section: str, snippet: str) -> float:
    """
    Quick LLM-based relevance judge to refine retrieval results.
    Returns a relevance score 0.0-1.0 where 1.0 is highly relevant.
    Uses fast reasoning without detailed analysis to stay practical.
    """
    try:
        from app.graph.nodes import get_llm
        
        llm = get_llm()
        if not llm:
            return 0.5  # Neutral score if LLM unavailable
        
        from langchain_core.messages import SystemMessage, HumanMessage
        
        judge_prompt = (
            "You are a relevance judge. Rate how relevant this document section is to the user's query.\n"
            "Respond with ONLY a number 0-10 (where 0=not relevant, 10=very relevant).\n"
            "Be practical: some partial matches are acceptable if they address the query topic."
        )
        
        judge_input = (
            f"Query: {query}\n\n"
            f"Document: {doc_title}\n"
            f"Section: {section}\n\n"
            f"Content snippet: {snippet[:300]}"
        )
        
        messages = [
            SystemMessage(content=judge_prompt),
            HumanMessage(content=judge_input),
        ]
        
        response = llm.invoke(messages)
        result_text = response.content.strip()
        
        # Extract numeric score
        import re
        scores = re.findall(r'\d+', result_text)
        if scores:
            score = int(scores[0])
            normalized = min(10, max(0, score)) / 10.0
            logger.debug(f"Judge score for '{doc_title}/{section}': {score}/10 -> {normalized}")
            return normalized
        
        return 0.5  # Default if parsing fails
    except Exception as e:
        logger.debug(f"Judge relevance call failed: {e}")
        return 0.5  # Default neutral score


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
    
    Retrieval pipeline:
    1. Vector search gets candidates
    2. FlashRank reranks based on cross-encoder
    3. LLM judge refines top results for better accuracy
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
        
    # Apply local cross-encoder reranking (FlashRank)
    reranked = rerank(query=query, items=candidate_items, top_n=limit)
    
    # Apply LLM-based judge to refine top results (practical filtering, not perfect)
    # Only judge the top candidates to keep processing fast
    refined = []
    for item in reranked[:min(len(reranked), 15)]:  # Judge top 15 candidates max
        judge_score = judge_relevance(
            query=query,
            doc_title=item["document_title"],
            section=item["section_title"],
            snippet=item["content"]
        )
        item["judge_score"] = judge_score
        # Keep items with reasonable relevance (> 0.4 threshold)
        if judge_score > 0.4:
            refined.append(item)
    
    # If judge filtered out too much, fall back to reranked results
    if not refined:
        logger.debug("LLM judge filtered all results; using reranked results instead.")
        return reranked[:limit]
    
    # Sort refined results by judge score, then rerank score
    refined.sort(key=lambda x: (x.get("judge_score", 0.5), x.get("rerank_score", 0.0)), reverse=True)
    return refined[:limit]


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
