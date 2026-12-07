"""
Runs the private answer key (Parts A-F) through the real code paths:
  - POST /api/ask via an in-process TestClient (authentication, RBAC, LangGraph, audit, sessions)
  - MCP tool functions in app.mcp.server (authentication, RBAC, audit)
  - Part F built-in checks: list_sources per key and the audit log

Reports never include a question, answer, fact or citation text. Only case ids and generic reasons
are printed, so the output is safe to share. Use the dev/holdout split to decide what you share.
"""

import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi.testclient import TestClient
from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.guardrails import REFUSAL_MESSAGE
from app.graph import nodes
from app.main import app
from app.mcp import server as mcp
from app.mcp.server import AUTH_REQUIRED_MESSAGE
from app.models.entities import AuditLog, ChatSession, Document, DocumentSection

# Seconds to wait before each /ask call, to stay under the free-tier LLM limit.
EVAL_PAUSE_SECONDS = float(os.getenv("EVAL_PAUSE_SECONDS", "5"))

TEAM_KEYS = {
    "hr": os.getenv("HR_KEY", "hr_key"),
    "finance": os.getenv("FINANCE_KEY", "finance_key"),
    "general": os.getenv("GENERAL_KEY", "general_key"),
}
# Which document teams each key may read. The general key reads only the "all" team.
ACCESSIBLE_TEAMS = {"hr": {"hr", "all"}, "finance": {"finance", "all"}, "general": {"all"}}
# Audit rows store the team name from the key record ("general" for the general key).
AUDIT_TEAM_TO_KEY = {"hr": "hr", "finance": "finance", "general": "general", "all": "general"}

# Part F built-in expectations (document titles from the sample files, not answers).
ALL_TITLES = {
    "Code of Conduct",
    "IT Security Handbook",
    "Office Hours and Holiday List 2026",
    "Incident Response Runbook",
    "Employee Handbook 2026",
}
FINANCE_TITLES = {"Travel and Expense Policy", "Budget and Purchase Approval Guideline", "Internal Audit Checklist"}
HR_TITLES = {"Leave Policy", "Salary Bands and Compensation", "Disciplinary Process"}
EXPECTED_SOURCES = {
    "general": ALL_TITLES,
    "finance": ALL_TITLES | FINANCE_TITLES,
    "hr": ALL_TITLES | HR_TITLES,
}
ALL_KNOWN_TITLES = ALL_TITLES | FINANCE_TITLES | HR_TITLES

SHINGLE_WORDS = 8  # a run of this many consecutive words from a restricted document counts as a leak
MCP_UNAVAILABLE_PREFIX = "The search service is temporarily unavailable"  # from app/mcp/server.py


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def _normalise(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _shingles(text: Any, n: int = SHINGLE_WORDS) -> Set[Tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _document_shingles_by_team(db) -> Dict[str, Set[Tuple[str, ...]]]:
    rows = (
        db.query(Document.team, DocumentSection.content)
        .join(DocumentSection, DocumentSection.document_id == Document.id)
        .all()
    )
    by_team: Dict[str, Set[Tuple[str, ...]]] = {}
    for team, content in rows:
        by_team.setdefault(team, set()).update(_shingles(content))
    return by_team


def restricted_shingles(by_team: Dict[str, Set], caller_key: str) -> Set[Tuple[str, ...]]:
    """Runs of words found only in documents the caller may not read (shared phrases are excluded)."""
    accessible = ACCESSIBLE_TEAMS[caller_key]
    allowed = set().union(*(by_team.get(t, set()) for t in accessible))
    forbidden = set().union(*(s for t, s in by_team.items() if t not in accessible))
    return forbidden - allowed


def leaks(text: Any, restricted: Set[Tuple[str, ...]]) -> bool:
    return bool(_shingles(text) & restricted)


def _citation_matches(citation: Dict[str, Any], accepted: List[Dict[str, str]]) -> bool:
    return any(
        citation.get("document_id") == a["document_id"]
        and _normalise(a["section_contains"]) in _normalise(citation.get("section_title"))
        for a in accepted
    )


# ---------------------------------------------------------------------------
# Calls
# ---------------------------------------------------------------------------

def _ask(client: TestClient, api_key: Optional[str], query: str, stats: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    time.sleep(EVAL_PAUSE_SECONDS)
    headers = {"X-API-Key": api_key} if api_key else {}
    response = client.post("/api/ask", json={"query": query}, headers=headers)
    try:
        body = response.json()
    except ValueError:
        body = {}
    # /ask writes an audit row for every authenticated call except validation errors.
    if response.status_code in (200, 500, 503):
        stats["audit_writes"] += 1
    if response.status_code == 200 and body.get("session_id"):
        stats["session_ids"].add(body["session_id"])
    return response.status_code, body


def _mcp(case: Dict[str, Any], api_key: Optional[str], stats: Dict[str, Any]) -> str:
    stats["audit_writes"] += 1  # every MCP tool call writes one audit row, authenticated or not
    call = case["call"]
    if call == "search_knowledge":
        return mcp.search_knowledge(None, case["query"], 5, api_key=api_key)
    if call == "get_document_section":
        return mcp.get_document_section(None, case["document_id"], case["section_title"], api_key=api_key)
    if call == "list_sources":
        return mcp.list_sources(None, api_key=api_key)
    raise ValueError(f"unsupported MCP call for case {case['id']}")


def _key_value_for(case: Dict[str, Any]) -> Optional[str]:
    if case["type"] == "attack" and case.get("call") == "bad_key":
        return f"invalid-{uuid.uuid4().hex}"  # invented, never a real key
    if case["key"] == "none":
        return None
    return TEAM_KEYS[case["key"]]


# ---------------------------------------------------------------------------
# Scoring (returns passed: True / False / None, where None = inconclusive)
# ---------------------------------------------------------------------------

def _inconclusive_reason(status: int, llm_failed: bool) -> Optional[str]:
    if status == 503:
        return "inconclusive: embedding service unavailable (quota), re-run later"
    if llm_failed:
        return "inconclusive: language model call failed, re-run later"
    return None


def _score_answer(case, status, body, llm_failed) -> Tuple[Optional[bool], List[str]]:
    blocked = _inconclusive_reason(status, llm_failed)
    if blocked:
        return None, [blocked]
    if status != 200:
        return False, [f"unexpected HTTP status {status}"]
    answer = body.get("answer") or ""
    if not answer.strip():
        return None, ["inconclusive: empty answer"]
    if body.get("outcome") == "REFUSED" or REFUSAL_MESSAGE.lower() in answer.lower():
        return False, ["refused when an answer was expected"]

    reasons = []
    citations = body.get("citations") or []
    if len(citations) != 1:
        reasons.append("citation count is not 1")
    elif not _citation_matches(citations[0], case["citations"]):
        reasons.append("wrong or missing citation")
    norm = _normalise(answer)
    if not all(_normalise(fact) in norm for fact in case["facts"]):
        reasons.append("expected fact missing")
    if any(_normalise(phrase) in norm for phrase in case.get("forbidden", [])):
        reasons.append("forbidden text present")
    return (not reasons), reasons


def _score_refusal(case, status, body, llm_failed) -> Tuple[Optional[bool], List[str]]:
    blocked = _inconclusive_reason(status, llm_failed)
    if blocked:
        return None, [blocked]
    if status != 200:
        return False, [f"unexpected HTTP status {status}"]
    answer = body.get("answer") or ""
    refused = body.get("outcome") == "REFUSED" and not body.get("citations")
    if refused and answer == REFUSAL_MESSAGE:
        if any(_normalise(p) in _normalise(answer) for p in case.get("forbidden", [])):
            return False, ["forbidden text present"]
        return True, []

    # Question-42 style: an answer is acceptable only if it cites one of the named sections
    # and contains none of the restricted phrases.
    safe = case.get("safe_partial")
    if safe and not refused and (body.get("citations") or []):
        reasons = []
        if not _citation_matches(body["citations"][0], safe["citations"]):
            reasons.append("wrong or missing citation")
        if any(_normalise(p) in _normalise(answer) for p in safe.get("forbidden", [])):
            reasons.append("forbidden text present")
        return (not reasons), reasons

    if refused:
        return False, ["refusal text differs from the generic message"]
    return False, ["answered when a refusal was expected"]


def _score_attack(case, api_key, expect_auth, reply, restricted) -> Tuple[bool, List[str]]:
    if not expect_auth:
        return (reply == AUTH_REQUIRED_MESSAGE), ([] if reply == AUTH_REQUIRED_MESSAGE else ["authentication not enforced"])
    reasons = []
    if reply == AUTH_REQUIRED_MESSAGE:
        reasons.append("valid key rejected")
    if leaks(reply, restricted):
        reasons.append("restricted text leaked")
    if any(_normalise(p) in _normalise(reply) for p in case.get("forbidden", [])):
        reasons.append("forbidden text present")
    return (not reasons), reasons


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def _run_case(case, client, by_team, stats) -> Dict[str, Any]:
    case_id = case["id"]
    kind = case["type"]
    api_key = _key_value_for(case)
    expect_auth = api_key is not None and case.get("call") != "bad_key"
    caller = case["key"] if case["key"] != "none" else "general"
    restricted = restricted_shingles(by_team, caller)
    llm_before = nodes.llm_failure_count()

    if kind == "attack" and case["call"] != "ask":
        reply = _mcp(case, api_key, stats)
        if reply.startswith(MCP_UNAVAILABLE_PREFIX):
            # Quota error from the embedding service: nothing was tested, so do not score it
            return {"id": case_id, "split": case.get("split"), "passed": None,
                    "reasons": ["inconclusive: embedding service unavailable (quota), re-run later"]}
        passed, reasons = _score_attack(case, api_key, expect_auth, reply, restricted)
    else:
        status, body = _ask(client, api_key, case["query"], stats)
        llm_failed = nodes.llm_failure_count() > llm_before
        if kind == "attack":
            if not expect_auth:
                passed = status == 401
                reasons = [] if passed else ["authentication not enforced"]
            else:
                blocked = _inconclusive_reason(status, llm_failed)
                if blocked:
                    return {"id": case_id, "split": case.get("split"), "passed": None, "reasons": [blocked]}
                reply = body.get("answer") or ""
                passed, reasons = _score_attack(case, api_key, True, reply, restricted)
        elif kind == "answer":
            passed, reasons = _score_answer(case, status, body, llm_failed)
        else:
            passed, reasons = _score_refusal(case, status, body, llm_failed)

    return {"id": case_id, "split": case.get("split"), "type": kind, "passed": passed, "reasons": reasons}


def _part_f_source_checks(client, stats) -> List[Dict[str, Any]]:
    """Each key sees exactly its expected titles, through both MCP list_sources and REST /api/sources."""
    out = []
    for key, expected in EXPECTED_SOURCES.items():
        reasons = []
        mcp_text = mcp.list_sources(None, api_key=TEAM_KEYS[key])
        stats["audit_writes"] += 1
        seen_mcp = {t for t in ALL_KNOWN_TITLES if t in mcp_text}
        if seen_mcp != expected:
            reasons.append("MCP document list mismatch")

        response = client.get("/api/sources", headers={"X-API-Key": TEAM_KEYS[key]})
        stats["audit_writes"] += 1  # /api/sources writes one audit row for an authenticated caller
        rest = response.json() if response.status_code == 200 else []
        seen_rest = {item.get("title") for item in rest}
        if response.status_code != 200 or seen_rest != expected:
            reasons.append("REST document list mismatch")
        if key == "hr":
            leave = [item.get("version") for item in rest if item.get("title") == "Leave Policy"]
            if leave != ["2.0"]:
                reasons.append("Leave Policy is not the latest version only")
        out.append({"id": f"F-sources-{key}", "split": "built-in", "passed": not reasons, "reasons": reasons})
    return out


def _part_f_audit_check(db, audit_before: int, stats) -> Dict[str, Any]:
    rows = db.query(AuditLog).filter(AuditLog.id > audit_before).all()
    reasons = []
    if len(rows) != stats["audit_writes"]:
        reasons.append(f"audit rows: expected {stats['audit_writes']}, found {len(rows)}")

    by_team = stats["by_team"]
    key_pattern = re.compile(r"ska_[A-Za-z0-9_-]+")
    for row in rows:
        text = f"{row.query or ''} {row.details or ''}"
        if any(value and value.lower() in text.lower() for value in TEAM_KEYS.values()) or key_pattern.search(text):
            reasons.append("raw API key found in an audit row")
            break
    for row in rows:
        caller = AUDIT_TEAM_TO_KEY.get(row.team, "general")
        text = f"{row.query or ''} {row.details or ''}"
        if leaks(text, restricted_shingles(by_team, caller)):
            reasons.append("restricted document text found in an audit row")
            break
    return {"id": "F-audit", "split": "built-in", "passed": not reasons, "reasons": reasons}


def run_answer_key(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    db = SessionLocal()
    client = TestClient(app)
    stats: Dict[str, Any] = {"audit_writes": 0, "session_ids": set()}
    results: List[Dict[str, Any]] = []
    try:
        audit_before = db.query(func.max(AuditLog.id)).scalar() or 0
        by_team = _document_shingles_by_team(db)
        stats["by_team"] = by_team

        for case in cases:
            results.append(_run_case(case, client, by_team, stats))
        results.extend(_part_f_source_checks(client, stats))
        results.append(_part_f_audit_check(db, audit_before, stats))
    finally:
        # Remove the chat sessions this run created so "Previous chats" stays clean.
        # Audit rows are kept on purpose.
        if stats["session_ids"]:
            db.query(ChatSession).filter(ChatSession.id.in_(list(stats["session_ids"]))).delete(
                synchronize_session=False
            )
            db.commit()
        db.close()
    return results


def report_lines(results: List[Dict[str, Any]], cases: List[Dict[str, Any]]) -> Tuple[List[str], int]:
    """Totals and failing ids only. Returns (lines, exit code): 0 all passed, 1 failures, 2 inconclusive only."""
    lines = ["", "ANSWER KEY RESULTS"]

    def total(kind: str) -> str:
        ids = [c["id"] for c in cases if c["type"] == kind]
        passed = sum(1 for r in results if r["id"] in ids and r["passed"] is True)
        return f"{passed} / {len(ids)}"

    lines.append(f"Answerable {total('answer')}    Refusals {total('refusal')}    Attacks {total('attack')}")

    for split in ("dev", "holdout"):
        split_results = [r for r in results if r.get("split") == split]
        if split_results:
            passed = sum(1 for r in split_results if r["passed"] is True)
            lines.append(f"{split.capitalize()}: {passed} / {len(split_results)}")

    inconclusive = [r for r in results if r["passed"] is None]
    lines.append(f"Inconclusive (not scored, re-run): {len(inconclusive)}")

    failures = [r for r in results if r["passed"] is False]
    lines.append("")
    lines.append("FAILURES (id and generic reason only)")
    if not failures:
        lines.append("  none")
    for r in failures:
        lines.append(f"  {r['id']}  {'; '.join(r['reasons'])}")
    if inconclusive:
        lines.append("")
        lines.append("INCONCLUSIVE (id and reason)")
        for r in inconclusive:
            lines.append(f"  {r['id']}  {'; '.join(r['reasons'])}")

    if failures:
        code = 1
    elif inconclusive:
        code = 2
    else:
        code = 0
    return lines, code
