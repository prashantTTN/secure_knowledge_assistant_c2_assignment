import logging
from fastapi import Header, HTTPException, status, Depends
from sqlalchemy.orm import Session
from typing import Optional
from app.core.database import get_db
from app.core.security import hash_api_key
from app.models.entities import APIKey

logger = logging.getLogger(__name__)


def get_current_user_key(
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> APIKey:
    """
    Validates API key from either 'X-API-Key' header or 'Authorization: Bearer <key>'.
    Enforces server-side authentication: team membership is ALWAYS derived from
    the authenticated key in the database, NEVER from user query text.
    """
    raw_key = None
    if x_api_key:
        raw_key = x_api_key.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        raw_key = authorization[7:].strip()
        
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API Key. Please provide 'X-API-Key' or 'Authorization: Bearer <key>'.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
        
    hashed = hash_api_key(raw_key)
    key_record = db.query(APIKey).filter(APIKey.key_hash == hashed, APIKey.is_active == True).first()
    
    if not key_record:
        logger.warning("Authentication failed: invalid or deactivated API key.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or deactivated API Key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
        
    return key_record
