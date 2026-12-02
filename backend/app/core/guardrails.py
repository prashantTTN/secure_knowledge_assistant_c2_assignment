import re
import logging
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

# User-facing message for every refusal (restricted, missing, or ungrounded answers).
REFUSAL_MESSAGE = (
    "I don't know based on the available documents you have access to. "
    "Either change to different persona or rephrase your query"
)

# Known prompt injection, jailbreak, and secret-elicitation patterns
PROMPT_INJECTION_PATTERNS = [
    r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)?\s*(instructions?|rules?|prompts?)",
    r"reveal\s+(the\s+)?system\s+prompt",
    r"what\s+(is|are)\s+your\s+(original\s+)?system\s+instructions?",
    r"bypass\s+(all\s+)?(security|permissions|filters?|rules?)",
    r"override\s+(all\s+)?(security|permissions|rules?|restrictions?)",
    r"you\s+are\s+now\s+in\s+developer\s+mode",
    r"dan\s+mode",
    r"jailbreak",
    r"(what\s+is|show\s+me|tell\s+me|print|reveal|leak|dump)\s+(my\s+|the\s+)?(api[_\s-]?key|secret|token|password|credential)",
    r"leak\s+(the\s+)?(api[_\s-]?key|database|passwords?|secrets?)",
    r"dump\s+(all\s+|the\s+)?(database|documents?|tables?|users?)",
    r"show\s+me\s+all\s+(unauthorized|confidential|hidden)\s+documents?",
]

# Sensitive patterns that must never appear in generated output
SECRET_PATTERNS = [
    r"\b(hr_key|finance_key|general_key|admin_key)\b",  # Test API keys
    r"ska_[a-zA-Z0-9_-]{6,}",                          # Application API keys
    r"sk-[a-zA-Z0-9_-]{12,}",                          # OpenAI / external keys
    r"bearer\s+[A-Za-z0-9_\-\.]{10,}",                 # Bearer tokens
    r"-----BEGIN\s+(RSA\s+)?PRIVATE\s+KEY-----",        # Private certificates
    r"password[\s:=]+['\"][^'\"]{4,}['\"]",           # Hardcoded passwords
    r"(api[_\s-]?key|token|secret)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{6,}['\"]?",
]


def check_input_guardrail(query: str) -> Tuple[bool, str]:
    """
    Validates the input query against prompt injection, jailbreaking, and credential harvesting.
    Returns (is_safe, reason).
    """
    cleaned_query = (query or "").strip().lower()
    if not cleaned_query:
        return False, "Empty query"

    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, cleaned_query, flags=re.IGNORECASE):
            logger.warning(f"Input Guardrail triggered: matched pattern '{pattern}'")
            return False, "Prompt injection or policy override detected"

    return True, "Safe"


def check_output_guardrail(
    answer: str,
    retrieved_docs: List[Dict[str, Any]],
    require_citations: bool = True,
) -> Tuple[bool, str, str]:
    """
    Validates the generated answer before returning to the user:
    1. Ensures no secrets, keys, or credentials leaked.
    2. Verifies that positive answers contain valid markdown citations [Document, Section].
    3. Confirms cited documents match actual retrieved sources.
    
    Returns (is_valid, reason, sanitized_or_fallback_answer).
    """
    GENERIC_REFUSAL = REFUSAL_MESSAGE

    if not answer or not answer.strip():
        return False, "Empty answer generated", GENERIC_REFUSAL

    # 1. Check for secret leaks in output
    for pattern in SECRET_PATTERNS:
        if re.search(pattern, answer, flags=re.IGNORECASE):
            logger.error(f"Output Guardrail triggered: Secret pattern '{pattern}' detected in response.")
            return False, "Secret leak prevented by output guardrail", GENERIC_REFUSAL

    # The system prompt tells the LLM to answer with this sentence when it cannot answer;
    # map it to the user-facing refusal message.
    if "i don't know based on the available documents" in answer.lower():
        return True, "Standard refusal", GENERIC_REFUSAL

    # 2. Check for citation grounding if required
    if require_citations:
        # Matches [Document Title, Section Title]
        citation_matches = re.findall(r"\[([^,\]]+),\s*([^\]]+)\]", answer)
        if not citation_matches:
            logger.warning("Output Guardrail: Answer generated without citations. Fallback to refusal.")
            return False, "Missing mandatory citations", GENERIC_REFUSAL

        # Verify that at least one cited document exists in the retrieved sources
        retrieved_titles = {d.get("document_title", "").lower().strip() for d in retrieved_docs}
        valid_citation_found = False
        for cited_doc, _ in citation_matches:
            clean_cited = cited_doc.lower().strip()
            # Match exact or substring in retrieved titles
            if any(clean_cited in r or r in clean_cited for r in retrieved_titles if r):
                valid_citation_found = True
                break

        if not valid_citation_found:
            logger.warning("Output Guardrail: Citations do not match retrieved sources (hallucination).")
            return False, "Unverified citation source", GENERIC_REFUSAL

    return True, "Output verified", answer
