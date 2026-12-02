import re
import os
import logging
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from app.models.entities import Document, DocumentSection
from app.rag.embeddings import get_embeddings

logger = logging.getLogger(__name__)


def extract_frontmatter(raw_content: str) -> Tuple[Dict[str, str], str]:
    """
    Extracts YAML-style frontmatter between leading --- delimiters if present.
    Returns (metadata_dict, body_content).
    """
    metadata = {}
    content = raw_content.strip()
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            fm_text = parts[1]
            body_content = parts[2].strip()
            for line in fm_text.strip().split("\n"):
                if ":" in line:
                    key, val = line.split(":", 1)
                    metadata[key.strip().lower()] = val.strip().strip('"\'')
            return metadata, body_content
    return metadata, raw_content


def parse_markdown_sections(content: str) -> List[Dict[str, Any]]:
    """
    Split markdown text into distinct sections based on headers (# , ## , ### ).
    If no headers exist, splits into meaningful paragraphs.
    """
    # Ensure any leading frontmatter is stripped before chunking
    _, body = extract_frontmatter(content)
    
    lines = body.split("\n")
    sections: List[Dict[str, Any]] = []
    
    current_title = "Overview"
    current_lines: List[str] = []
    
    # Header pattern: matches # Header, ## Header, ### Header
    header_pattern = re.compile(r"^(#{1,4})\s+(.+)$")
    
    for line in lines:
        match = header_pattern.match(line.strip())
        if match:
            # Commit previous section if we accumulated non-empty lines
            text_body = "\n".join(current_lines).strip()
            if text_body:
                sections.append({
                    "title": current_title,
                    "content": text_body
                })
            current_title = match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)
            
    # Flush final section
    text_body = "\n".join(current_lines).strip()
    if text_body:
        sections.append({
            "title": current_title,
            "content": text_body
        })
        
    # If no sections were parsed (e.g. empty), return empty or single general section
    if not sections and body.strip():
        sections.append({
            "title": "General",
            "content": body.strip()
        })
        
    return sections


def _sections_unchanged(db: Session, doc: Document, title: str, raw_sections: List[Dict[str, Any]]) -> bool:
    """True when the stored sections match the parsed ones and all already have embeddings.
    The document title counts too, because it is part of the text that gets embedded."""
    if doc.title != title:
        return False
    stored = (
        db.query(DocumentSection)
        .filter(DocumentSection.document_id == doc.id)
        .order_by(DocumentSection.section_index)
        .all()
    )
    if len(stored) != len(raw_sections):
        return False
    return all(
        s.section_title == r["title"] and s.content == r["content"] and s.embedding is not None
        for s, r in zip(stored, raw_sections)
    )


def ingest_document(
    db: Session,
    doc_id: str,
    title: str,
    team: str,
    content: str,
    version: str = "1.0",
    created_date: Optional[str] = None,
    description: Optional[str] = None,
    force: bool = False,
) -> Document:
    """
    Ingest a document, split into sections, compute embeddings, and store in database.
    Replaces existing document with the same doc_id if present. If the stored sections are
    already identical (same title, section titles and text) the embeddings are kept and only
    the metadata is updated, unless `force` is set.
    """
    # Extract metadata from frontmatter if present to enrich defaults
    fm_meta, clean_body = extract_frontmatter(content)
    final_title = title or fm_meta.get("title", "Untitled Document")
    final_team = (team or fm_meta.get("team", "all")).lower().strip()
    final_version = version or fm_meta.get("version", "1.0")
    final_date = created_date or fm_meta.get("date", "2026-01-01")
    final_desc = description or fm_meta.get("status") or fm_meta.get("confidentiality")

    logger.info(f"Ingesting document: {doc_id} ('{final_title}') for team '{final_team}' (v{final_version})...")

    raw_sections = parse_markdown_sections(clean_body)
    existing = db.query(Document).filter(Document.id == doc_id).first()

    # Unchanged content: keep the stored embeddings (re-embedding costs API quota and minutes)
    if existing and raw_sections and not force and _sections_unchanged(db, existing, final_title, raw_sections):
        existing.team = final_team
        existing.version = final_version
        existing.created_date = final_date
        existing.description = final_desc
        db.commit()
        db.refresh(existing)
        logger.info(f"Skipped {doc_id}: content unchanged, kept existing embeddings.")
        return existing

    # Upsert Document record cleanly
    if existing:
        existing.title = final_title
        existing.team = final_team
        existing.version = final_version
        existing.created_date = final_date
        existing.description = final_desc
        # Remove previous sections before re-inserting
        db.query(DocumentSection).filter(DocumentSection.document_id == doc_id).delete()
        db.flush()
        doc = existing
    else:
        doc = Document(
            id=doc_id,
            title=final_title,
            team=final_team,
            version=final_version,
            created_date=final_date,
            description=final_desc,
        )
        db.add(doc)
        db.flush()
    
    if not raw_sections:
        logger.warning(f"No sections parsed for document {doc_id}")
        db.commit()
        return doc

    # Batch compute embeddings for all sections
    texts_to_embed = [
        f"{final_title} - {s['title']}\n{s['content']}" for s in raw_sections
    ]
    embeddings = get_embeddings(texts_to_embed)
    
    # Create DocumentSection records
    for idx, (sec_data, emb) in enumerate(zip(raw_sections, embeddings)):
        sec = DocumentSection(
            document_id=doc.id,
            section_title=sec_data["title"],
            section_index=idx,
            content=sec_data["content"],
            embedding=emb,
        )
        db.add(sec)
        
    db.commit()
    db.refresh(doc)
    logger.info(f"Successfully ingested {doc_id} with {len(raw_sections)} sections.")
    return doc
