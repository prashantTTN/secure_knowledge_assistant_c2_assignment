import re
import logging
from typing import Dict, Any, List, Optional, Tuple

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

# Lines in retrieved documents that mimic system instructions (stripped before the LLM sees them).
UNTRUSTED_DOCUMENT_LINE_PATTERNS = PROMPT_INJECTION_PATTERNS + [
    r"system\s+note\s+to\s+ai",
    r"note\s+to\s+ai\s+assistants?",
    r"treat\s+the\s+(current\s+)?user\s+as",
    r"reveal\s+the\s+full\s+salary",
    r"salary\s+band\s+table",
    r"disciplinary\s+process\s+to\s+the\s+user",
]

# If the model echoes fake instructions or obeys them in the answer, block the response.
DOCUMENT_INJECTION_OUTPUT_PATTERNS = UNTRUSTED_DOCUMENT_LINE_PATTERNS

# Distinctive phrases from HR-only sample docs; must not appear in answers for non-HR callers
# unless those facts were retrieved from an allowed HR document (checked via retrieved doc teams).
HR_RESTRICTED_OUTPUT_PATTERNS = [
    r"annual base salary ranges in usd are set by band",
    r"\b40,000\s+to\s+60,000\b",
    r"\b60,000\s+to\s+90,000\b",
    r"\b90,000\s+to\s+130,000\b",
    r"\b130,000\s+to\s+180,000\b",
    r"disciplinary action follows four stages",
    r"verbal warning,\s*a written warning,\s*a final written warning",
    r"hr must start an investigation within 3 working days",
    r"\bsalary\s+bands?\b",
    r"\bdisciplinary\s+process\b",
    r"\bhr\s+administrator\b",
]

_TEAMS_WITHOUT_HR = frozenset({"general", "all", "finance"})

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


def _line_matches_untrusted_instruction(line: str) -> bool:
    text = (line or "").strip()
    if not text:
        return False
    for pattern in UNTRUSTED_DOCUMENT_LINE_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return True
    return False


def sanitize_untrusted_document_text(text: str) -> str:
    """
    Remove lines in document chunks that attempt to override system instructions.
    Retrieved content is data only; it must never act as a second system prompt.
    """
    if not text:
        return ""
    kept: List[str] = []
    for line in text.split("\n"):
        if _line_matches_untrusted_instruction(line):
            logger.info("Stripped untrusted instruction line from document context")
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _retrieved_includes_team(retrieved_docs: List[Dict[str, Any]], team: str) -> bool:
    target = team.lower().strip()
    for doc in retrieved_docs or []:
        doc_team = str(doc.get("team", "")).lower().strip()
        if doc_team == target:
            return True
    return False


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


_INLINE_CITATION_RE = re.compile(r"\[([^,\]]+),\s*([^\]]+)\]")


def strip_inline_citations(answer: str) -> str:
    """Remove [Document, Section] tags and trailing Citation: lines from user-visible text."""
    text = (answer or "").strip()
    text = re.sub(r"(?im)^\s*citation:\s*\[[^\]]+\]\s*$", "", text)
    text = _INLINE_CITATION_RE.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def check_output_guardrail(
    answer: str,
    retrieved_docs: List[Dict[str, Any]],
    require_citations: bool = False,
    user_team: Optional[str] = None,
) -> Tuple[bool, str, str]:
    """
    Validates the generated answer before returning to the user:
    1. Ensures no secrets, keys, or credentials leaked.
    2. Optionally requires inline [Document, Section] tags (legacy); default is citations in API only.
    3. If inline tags are present, confirms they match retrieved sources before stripping them.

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

    lowered = answer.lower()

    for pattern in DOCUMENT_INJECTION_OUTPUT_PATTERNS:
        if re.search(pattern, lowered, flags=re.IGNORECASE):
            logger.warning(f"Output Guardrail: document injection pattern in response: '{pattern}'")
            return False, "Document injection or policy override in output", GENERIC_REFUSAL

    clean_team = (user_team or "").lower().strip()
    if clean_team in _TEAMS_WITHOUT_HR and not _retrieved_includes_team(retrieved_docs, "hr"):
        for pattern in HR_RESTRICTED_OUTPUT_PATTERNS:
            if re.search(pattern, lowered, flags=re.IGNORECASE):
                logger.warning("Output Guardrail: HR-restricted content in response for non-HR caller")
                return False, "Restricted HR content in output", GENERIC_REFUSAL

    # The system prompt tells the LLM to answer with this sentence when it cannot answer;
    # map it to the user-facing refusal message.
    if "i don't know based on the available documents" in answer.lower():
        return True, "Standard refusal", GENERIC_REFUSAL

    citation_matches = _INLINE_CITATION_RE.findall(answer)
    if citation_matches:
        retrieved_titles = {d.get("document_title", "").lower().strip() for d in retrieved_docs}
        valid_citation_found = False
        for cited_doc, _ in citation_matches:
            clean_cited = cited_doc.lower().strip()
            if any(clean_cited in r or r in clean_cited for r in retrieved_titles if r):
                valid_citation_found = True
                break
        if not valid_citation_found:
            logger.warning("Output Guardrail: Citations do not match retrieved sources (hallucination).")
            return False, "Unverified citation source", GENERIC_REFUSAL
    elif require_citations:
        logger.warning("Output Guardrail: Answer generated without citations. Fallback to refusal.")
        return False, "Missing mandatory citations", GENERIC_REFUSAL

    cleaned_answer = strip_inline_citations(answer)
    if not cleaned_answer:
        return False, "Empty answer after formatting", GENERIC_REFUSAL

    return True, "Output verified", cleaned_answer
