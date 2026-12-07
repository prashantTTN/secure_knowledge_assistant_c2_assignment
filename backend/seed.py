import os
import re
import sys
import glob
import logging
from sqlalchemy.orm import Session
from app.core.database import init_db, SessionLocal
from app.core.security import hash_api_key
from app.models.entities import APIKey, Document
from app.rag.embeddings import EmbeddingError
from app.rag.ingestion import ingest_document, extract_frontmatter

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# Test keys specification:
# hr_key      -> team: hr      -> sees hr and all documents
# finance_key -> team: finance -> sees finance and all documents
# general_key -> team: general -> sees all documents only
SEED_KEYS = [
    {
        "api_key": os.getenv("HR_KEY", "hr_key"),
        "team": "hr",
        "user_name": "HR Team User",
    },
    {
        "api_key": os.getenv("FINANCE_KEY", "finance_key"),
        "team": "finance",
        "user_name": "Finance Team User",
    },
    {
        "api_key": os.getenv("GENERAL_KEY", "general_key"),
        "team": "general",
        "user_name": "General Employee",
    },
]


def version_key(version: str) -> tuple:
    """'2.0' -> (2, 0); '10.1' -> (10, 1). Versions compare by number, not as text."""
    numbers = tuple(int(n) for n in re.findall(r"\d+", version or ""))
    return numbers or (0,)


def describe_document_file(file_path: str) -> dict:
    """Database identity of one sample file (same rules as the seeding loop)."""
    file_name = os.path.basename(file_path)
    with open(file_path, "r", encoding="utf-8") as f:
        fm_meta, _ = extract_frontmatter(f.read())
    base_doc_id = fm_meta.get("doc_id") or os.path.splitext(file_name)[0].replace("_", "-")
    version = fm_meta.get("version", "1.0")
    if f"-v{version}" in base_doc_id or f"-v{version.split('.')[0]}" in base_doc_id:
        doc_id = base_doc_id
    else:
        doc_id = f"{base_doc_id}-v{version}"
    return {"path": file_path, "base_doc_id": base_doc_id, "version": version, "doc_id": doc_id}


def select_latest(entries: list) -> tuple:
    """Split entries into (newest version per base_doc_id, superseded entries)."""
    newest = {}
    for entry in entries:
        current = newest.get(entry["base_doc_id"])
        if current is None or version_key(entry["version"]) > version_key(current["version"]):
            newest[entry["base_doc_id"]] = entry
    latest = [e for e in entries if newest[e["base_doc_id"]] is e]
    superseded = [e for e in entries if newest[e["base_doc_id"]] is not e]
    return latest, superseded


def seed_database(force: bool = False):
    """Seed keys and documents. Unchanged documents keep their embeddings unless `force` is set."""
    logger.info("Initializing database schema and pgvector extension...")
    init_db()
    
    db: Session = SessionLocal()
    try:
        # 1. Seed API Keys for each Persona and revoke every other key
        allowed_hashes = []
        for key_info in SEED_KEYS:
            raw_key = key_info["api_key"].strip()
            hashed = hash_api_key(raw_key)
            allowed_hashes.append(hashed)
            existing = db.query(APIKey).filter(APIKey.key_hash == hashed).first()
            if not existing:
                new_key = APIKey(
                    key_hash=hashed,
                    key_prefix=raw_key[:7],
                    team=key_info["team"].lower().strip(),
                    user_name=key_info["user_name"],
                    is_active=True,
                )
                db.add(new_key)
                logger.info(f"Initialized Persona API Key: team='{key_info['team']}', user='{key_info['user_name']}'")
            else:
                existing.is_active = True
                existing.team = key_info["team"].lower().strip()
                existing.user_name = key_info["user_name"]
        # Only the keys in SEED_KEYS may authenticate. Legacy or unknown keys are deactivated, not deleted.
        revoked = (
            db.query(APIKey)
            .filter(APIKey.is_active == True, ~APIKey.key_hash.in_(allowed_hashes))
            .update({APIKey.is_active: False}, synchronize_session=False)
        )
        logger.info(f"Deactivated {revoked} API key(s) that are not in the allowed key list.")
        db.commit()

        # 2. Ingest Sample Documents from data/sample_docs
        data_dir = os.path.join(os.path.dirname(__file__), "data", "sample_docs")
        logger.info(f"Scanning for documents in {data_dir}...")
        
        md_files = glob.glob(os.path.join(data_dir, "*.md"))
        logger.info(f"Found {len(md_files)} markdown document(s) to index.")

        # Index only the newest version of each document. Superseded versions are removed from the database.
        entries = [describe_document_file(p) for p in sorted(md_files)]
        latest, superseded = select_latest(entries)
        latest_ids = {entry["doc_id"] for entry in latest}
        for entry in superseded:
            if entry["doc_id"] in latest_ids:
                continue  # same id as a kept version: never delete the file we are indexing
            removed = db.query(Document).filter(Document.id == entry["doc_id"]).delete()
            if removed:
                logger.info(f"Removed superseded version {entry['doc_id']} from the database.")
        db.commit()
        md_files = [entry["path"] for entry in latest]

        for file_path in sorted(md_files):
            file_name = os.path.basename(file_path)
            with open(file_path, "r", encoding="utf-8") as f:
                raw_content = f.read()

            fm_meta, _ = extract_frontmatter(raw_content)

            # Determine doc_id (ensuring unique ID if multiple versions exist)
            base_doc_id = fm_meta.get("doc_id") or os.path.splitext(file_name)[0].replace("_", "-")
            version = fm_meta.get("version", "1.0")
            
            if f"-v{version}" in base_doc_id or f"-v{version.split('.')[0]}" in base_doc_id:
                doc_id = base_doc_id
            else:
                doc_id = f"{base_doc_id}-v{version}"

            # Determine title
            title = fm_meta.get("title")
            if not title:
                lines = raw_content.split("\n")
                for line in lines:
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
            if not title:
                title = os.path.splitext(file_name)[0].replace("_", " ").title()

            # Determine team
            team = fm_meta.get("team")
            if not team:
                if file_name.startswith("hr_"):
                    team = "hr"
                elif file_name.startswith("finance_") or file_name.startswith("fin_"):
                    team = "finance"
                elif file_name.startswith("eng_"):
                    team = "engineering"
                else:
                    team = "all"
            team = team.lower().strip()

            date_str = fm_meta.get("date", "2026-01-01")
            status_desc = fm_meta.get("status", "")
            confidentiality = fm_meta.get("confidentiality", "")
            description = f"Status: {status_desc}. {confidentiality}".strip(". ")

            try:
                ingest_document(
                    db=db,
                    doc_id=doc_id,
                    title=title,
                    team=team,
                    content=raw_content,
                    version=version,
                    created_date=date_str,
                    description=description or f"{title} for team {team}",
                    force=force,
                )
            except EmbeddingError as e:
                db.rollback()
                logger.error(
                    f"Seeding stopped at '{doc_id}': {e}. Documents indexed before this one are saved; "
                    "this one and the rest keep their previous content. Wait a minute, then run seed.py again."
                )
                raise SystemExit(1)

        logger.info("Database seeding completed successfully!")
    finally:
        db.close()


if __name__ == "__main__":
    # `python seed.py --force` re-embeds every document (use it to repair bad embeddings)
    seed_database(force="--force" in sys.argv[1:])
