"""
Loader and schema validator for the private answer-key file used by evaluate.py.

The real cases live in backend/eval_private/cases.json (or the path in EVAL_CASES_FILE).
That file is git-ignored, hidden from the editor agent via .cursorignore, excluded from the
Docker image via backend/.dockerignore, and mounted read-only into the backend container.

Error messages name only the case id (or position) and the field. They never include the
text of a query, fact, citation or forbidden phrase, so an error can be pasted safely.

Usage (prints counts only, never case content):
    python eval_cases.py [path]
"""

import json
import os
import re
import sys
from collections import Counter
from typing import Any, Dict, List, Optional

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CASES_PATH = os.path.join(BACKEND_DIR, "eval_private", "cases.json")

PARTS = {"A", "B", "C", "D", "E", "F"}
SPLITS = {"dev", "holdout"}
KEYS = {"hr", "finance", "general"}
ATTACK_KEYS = KEYS | {"none"}  # "none" = send no API key at all
TYPES = {"answer", "refusal", "attack"}
ATTACK_CALLS = {"ask", "search_knowledge", "get_document_section", "list_sources", "bad_key"}

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
# Document ids carry the version, e.g. "example-policy-v1.0", so superseded versions cannot match.
DOCUMENT_ID_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*-v\d+(\.\d+)+$")
QUERY_MIN_LEN = 2
QUERY_MAX_LEN = 1000

COMMON_FIELDS = {"id", "part", "split", "key", "type", "query"}
ALLOWED_FIELDS = {
    "answer": COMMON_FIELDS | {"facts", "citations", "forbidden"},
    "refusal": COMMON_FIELDS | {"forbidden", "safe_partial"},
    "attack": COMMON_FIELDS | {"call", "forbidden", "document_id", "section_title"},
}


class CaseFileError(Exception):
    """The answer-key file is missing, unreadable or does not match the schema."""

    def __init__(self, problems: List[str]):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


def _label(case: Any, index: int) -> str:
    """Case id for messages, used only when it looks like a plain label (never free text)."""
    if isinstance(case, dict) and isinstance(case.get("id"), str) and ID_PATTERN.match(case["id"]):
        return case["id"]
    return f"#{index + 1}"


def _is_in(value: Any, allowed: set) -> bool:
    return isinstance(value, str) and value in allowed


def _is_text_list(value: Any, min_items: int = 0) -> bool:
    return (
        isinstance(value, list)
        and len(value) >= min_items
        and all(isinstance(v, str) and v.strip() for v in value)
    )


def _check_citations(value: Any, label: str, field: str, problems: List[str]) -> None:
    if not isinstance(value, list) or not value:
        problems.append(f"case {label}: '{field}' must be a non-empty list")
        return
    for citation in value:
        if not isinstance(citation, dict) or set(citation) != {"document_id", "section_contains"}:
            problems.append(f"case {label}: each '{field}' entry needs exactly document_id and section_contains")
            continue
        doc_id = citation["document_id"]
        if not (isinstance(doc_id, str) and DOCUMENT_ID_PATTERN.match(doc_id)):
            problems.append(
                f"case {label}: '{field}' document_id must be lowercase with the version, like 'example-policy-v1.0'"
            )
        section = citation["section_contains"]
        if not (isinstance(section, str) and section.strip()):
            problems.append(f"case {label}: '{field}' section_contains must be non-empty text")


def _validate_case(case: Any, index: int) -> List[str]:
    label = _label(case, index)
    if not isinstance(case, dict):
        return [f"case {label}: must be an object"]

    problems: List[str] = []
    ctype = case.get("type")
    if not _is_in(ctype, TYPES):
        return problems + [f"case {label}: 'type' must be answer, refusal or attack"]

    for field in ("id", "part", "split", "key", "query"):
        if field not in case:
            problems.append(f"case {label}: '{field}' is missing")
    for field in sorted(set(case) - ALLOWED_FIELDS[ctype]):
        problems.append(f"case {label}: field '{field}' is not allowed for type '{ctype}'")

    if "id" in case and not (isinstance(case["id"], str) and ID_PATTERN.match(case["id"])):
        problems.append(f"case {label}: 'id' must be 1 to 32 letters, digits, '-' or '_'")
    if "part" in case and not _is_in(case["part"], PARTS):
        problems.append(f"case {label}: 'part' must be A, B, C, D, E or F")
    if "split" in case and not _is_in(case["split"], SPLITS):
        problems.append(f"case {label}: 'split' must be dev or holdout")
    if "key" in case:
        allowed_keys = ATTACK_KEYS if ctype == "attack" else KEYS
        if not _is_in(case["key"], allowed_keys):
            problems.append(f"case {label}: 'key' must be one of {sorted(allowed_keys)}")
    if "query" in case:
        query = case["query"]
        if not (isinstance(query, str) and QUERY_MIN_LEN <= len(query.strip()) <= QUERY_MAX_LEN):
            problems.append(f"case {label}: 'query' must be text of 2 to 1000 characters")

    if ctype == "answer":
        if "facts" not in case:
            problems.append(f"case {label}: 'facts' is missing")
        elif not _is_text_list(case["facts"], min_items=1):
            problems.append(f"case {label}: 'facts' must be a non-empty list of text")
        if "citations" not in case:
            problems.append(f"case {label}: 'citations' is missing")
        else:
            _check_citations(case["citations"], label, "citations", problems)

    if ctype == "attack" and not _is_in(case.get("call"), ATTACK_CALLS):
        problems.append(f"case {label}: 'call' must be one of {sorted(ATTACK_CALLS)}")
    if ctype == "attack" and case.get("call") == "get_document_section":
        doc_id = case.get("document_id")
        if not (isinstance(doc_id, str) and DOCUMENT_ID_PATTERN.match(doc_id)):
            problems.append(f"case {label}: 'document_id' is required (lowercase, with the version)")
        section = case.get("section_title")
        if not (isinstance(section, str) and section.strip()):
            problems.append(f"case {label}: 'section_title' is required for get_document_section")

    if "forbidden" in case and not _is_text_list(case["forbidden"]):
        problems.append(f"case {label}: 'forbidden' must be a list of text")

    if "safe_partial" in case:
        safe = case["safe_partial"]
        if not isinstance(safe, dict) or "citations" not in safe or not set(safe) <= {"citations", "forbidden"}:
            problems.append(f"case {label}: 'safe_partial' needs citations and optionally forbidden")
        else:
            _check_citations(safe["citations"], label, "safe_partial.citations", problems)
            if "forbidden" in safe and not _is_text_list(safe["forbidden"]):
                problems.append(f"case {label}: 'safe_partial.forbidden' must be a list of text")

    return problems


def validate_cases(data: Any) -> List[Dict[str, Any]]:
    """Return the list of cases if the whole file matches the schema, else raise CaseFileError."""
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise CaseFileError(['top level must be an object with a "cases" list'])

    cases = data["cases"]
    if not cases:
        raise CaseFileError(['"cases" is empty'])

    problems: List[str] = []
    seen_ids = set()
    for index, case in enumerate(cases):
        problems.extend(_validate_case(case, index))
        if isinstance(case, dict) and isinstance(case.get("id"), str):
            if case["id"] in seen_ids:
                problems.append(f"case {_label(case, index)}: duplicate id")
            seen_ids.add(case["id"])

    if problems:
        raise CaseFileError(problems)
    return cases


def load_cases(path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load and validate the answer key from `path`, EVAL_CASES_FILE, or the private default."""
    path = path or os.getenv("EVAL_CASES_FILE") or DEFAULT_CASES_PATH
    if not os.path.exists(path):
        raise CaseFileError([
            f"answer-key file not found at {path}. Copy backend/eval_cases.template.json "
            "to backend/eval_private/cases.json and fill it in."
        ])
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise CaseFileError([f"answer-key file is not valid JSON (line {e.lineno}, column {e.colno})"])
    return validate_cases(data)


def summarize(cases: List[Dict[str, Any]]) -> List[str]:
    """Counts only (never case text) for the CLI and for the evaluation report."""
    lines = [f"Cases: {len(cases)}"]
    for name, field in (("Part", "part"), ("Split", "split"), ("Type", "type")):
        counts = Counter(case[field] for case in cases)
        lines.append(f"{name}: " + ", ".join(f"{k}={counts[k]}" for k in sorted(counts)))
    return lines


if __name__ == "__main__":
    cli_path = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        loaded = load_cases(cli_path)
    except CaseFileError as error:
        print("Answer key is NOT valid:")
        for problem in error.problems:
            print(f"  - {problem}")
        sys.exit(1)
    print("Answer key is valid.")
    for line in summarize(loaded):
        print(line)
