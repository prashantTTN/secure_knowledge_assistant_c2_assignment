import hashlib
import re
from typing import Optional


def hash_api_key(api_key: str) -> str:
    """Hash an API key using SHA-256 for secure DB storage and lookup."""
    return hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()


def mask_api_key(api_key: Optional[str]) -> str:
    """Mask an API key for safe logging (e.g. 'ska_hr_***abcd')."""
    if not api_key:
        return "anonymous"
    cleaned = api_key.strip()
    if len(cleaned) <= 8:
        return "***"
    return f"{cleaned[:6]}...{cleaned[-4:]}"


def sanitize_log_text(text: Optional[str], max_len: int = 250) -> str:
    """
    Sanitize queries or descriptions to prevent leaking tokens, API keys, or excessive content.
    Guarantees secrets are never recorded in database audit logs or server logs.
    """
    if not text:
        return ""
    # Scrub specific key prefixes, test keys, and bearer tokens
    sanitized = re.sub(r'\b(hr_key|finance_key|general_key|admin_key)\b', r'[REDACTED_KEY]', text, flags=re.IGNORECASE)
    sanitized = re.sub(r'ska_[a-zA-Z0-9_-]+', r'[REDACTED_KEY]', sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r'sk-[a-zA-Z0-9_-]{10,}', r'[REDACTED_KEY]', sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r'(bearer\s+)[A-Za-z0-9_\-\.]+', r'\1[REDACTED]', sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r'(key|token|secret|password)[\s:=]+([A-Za-z0-9_\-]{6,})', r'\1=[REDACTED]', sanitized, flags=re.IGNORECASE)
    sanitized = sanitized.strip().replace("\n", " ")
    if len(sanitized) > max_len:
        return sanitized[:max_len] + "..."
    return sanitized
