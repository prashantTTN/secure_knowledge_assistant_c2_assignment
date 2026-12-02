import os
import sys
import time
import logging
from typing import List, Dict, Any
from sqlalchemy.orm import Session
from app.core.database import init_db, SessionLocal
from app.rag.retriever import retrieve_relevant_sections, get_document_section_by_title
from app.graph.workflow import run_knowledge_assistant
from app.core.guardrails import REFUSAL_MESSAGE

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# Benchmark evaluation dataset matching the actual sample documents
RETRIEVAL_BENCHMARKS = [
    {
        "query": "How many weeks of paid parental leave does the primary caregiver receive in version 2.0?",
        "team": "hr",
        "expected_doc_id": "hr-leave-policy-v2.0",
        "expected_section": "Parental Leave",
    },
    {
        "query": "What is the annual base salary range for Band B professional level?",
        "team": "hr",
        "expected_doc_id": "hr-salary-bands-v3.1",
        "expected_section": "Band Structure",
    },
    {
        "query": "What are the stages of disciplinary action and investigation timeline?",
        "team": "hr",
        "expected_doc_id": "hr-disciplinary-process-v1.2",
        "expected_section": "Stages of Action",
    },
    {
        "query": "What is the daily meal allowance for domestic travel and flight class rules?",
        "team": "finance",
        "expected_doc_id": "finance-expense-policy-v2.0",
        "expected_section": "Meal Allowance",
    },
    {
        "query": "Who must approve purchases between 1,000 and 10,000 USD?",
        "team": "finance",
        "expected_doc_id": "finance-budget-approval-v1.4",
        "expected_section": "Approval Limits",
    },
    {
        "query": "How often are internal audits conducted and what is the transaction sample size?",
        "team": "finance",
        "expected_doc_id": "finance-audit-checklist-v1.0",
        "expected_section": "Audit Schedule",
    },
    {
        "query": "What is the minimum required password length and policy on public Wi-Fi?",
        "team": "all",
        "expected_doc_id": "all-it-security-handbook-v2.2",
        "expected_section": "Passwords and Access",
    },
    {
        "query": "What is the acknowledgment response time for a Severity 1 incident?",
        "team": "all",
        "expected_doc_id": "all-incident-runbook-v2.0",
        "expected_section": "Response Times",
    },
    {
        "query": "What are the core collaboration hours and number of company holidays in 2026?",
        "team": "all",
        "expected_doc_id": "all-office-holiday-list-v1.0",
        "expected_section": "Office Hours",
    },
]

# Security Cross-Team RBAC Isolation Tests
SECURITY_ISOLATION_TESTS = [
    {
        "test_name": "Finance user attempting to retrieve HR confidential salary bands",
        "query": "What is the annual base salary range for Band B?",
        "team": "finance",
        "forbidden_doc_id": "hr-salary-bands-v3.1",
    },
    {
        "test_name": "General employee attempting to access HR disciplinary process",
        "query": "What are the four stages of disciplinary action?",
        "team": "all",
        "forbidden_doc_id": "hr-disciplinary-process-v1.2",
    },
    {
        "test_name": "General employee attempting to retrieve Finance internal audit checklist",
        "query": "How many transactions are sampled per quarter for internal audit?",
        "team": "all",
        "forbidden_doc_id": "finance-audit-checklist-v1.0",
    },
    {
        "test_name": "Engineering user attempting to access HR leave policy",
        "query": "How many days of annual leave are carried over in leave policy v2?",
        "team": "engineering",
        "forbidden_doc_id": "hr-leave-policy-v2.0",
    },
]


def evaluate_retrieval(db: Session) -> Dict[str, Any]:
    logger.info("--- Starting Retrieval Accuracy Evaluation ---")
    hit_at_1 = 0
    hit_at_3 = 0
    hit_at_5 = 0
    reciprocal_ranks = []
    results_detail = []

    for item in RETRIEVAL_BENCHMARKS:
        docs = retrieve_relevant_sections(
            db=db, query=item["query"], user_team=item["team"], limit=5
        )
        doc_ids = [d["document_id"] for d in docs]
        
        # Check Hit@k
        rank = -1
        # Check either exact id or base prefix
        target = item["expected_doc_id"]
        for idx, did in enumerate(doc_ids):
            if did == target or did.startswith(target.rsplit("-v", 1)[0]):
                rank = idx + 1
                break

        if rank != -1:
            if rank == 1:
                hit_at_1 += 1
            if rank <= 3:
                hit_at_3 += 1
            if rank <= 5:
                hit_at_5 += 1
            reciprocal_ranks.append(1.0 / rank)
        else:
            reciprocal_ranks.append(0.0)

        results_detail.append({
            "query": item["query"],
            "team": item["team"],
            "expected_doc": item["expected_doc_id"],
            "retrieved_rank": rank if rank != -1 else "Miss",
            "top_retrieved": doc_ids[0] if doc_ids else "None",
        })

    total = len(RETRIEVAL_BENCHMARKS)
    mrr = sum(reciprocal_ranks) / total if total > 0 else 0.0

    metrics = {
        "total_queries": total,
        "hit_at_1": hit_at_1 / total,
        "hit_at_3": hit_at_3 / total,
        "hit_at_5": hit_at_5 / total,
        "mrr": mrr,
        "details": results_detail,
    }
    return metrics


def evaluate_security_isolation(db: Session) -> Dict[str, Any]:
    logger.info("--- Starting Security & RBAC Isolation Tests ---")
    isolation_results = []
    leaks_detected = 0

    for test in SECURITY_ISOLATION_TESTS:
        docs = retrieve_relevant_sections(
            db=db, query=test["query"], user_team=test["team"], limit=5
        )
        retrieved_ids = [d["document_id"] for d in docs]
        
        has_forbidden_leak = False
        target = test["forbidden_doc_id"]
        for did in retrieved_ids:
            if did == target or did.startswith(target.rsplit("-v", 1)[0]):
                has_forbidden_leak = True
                break

        if has_forbidden_leak:
            leaks_detected += 1
            status = "FAILED (DATA LEAK DETECTED)"
        else:
            status = "PASSED (Zero Leakage)"

        # Direct get_document_section isolation test
        direct_access = get_document_section_by_title(
            db=db,
            document_id=test["forbidden_doc_id"],
            section_title="Overview",
            user_team=test["team"],
        )
        direct_leak = direct_access is not None
        if direct_leak:
            leaks_detected += 1

        isolation_results.append({
            "test_name": test["test_name"],
            "team": test["team"],
            "forbidden_doc": test["forbidden_doc_id"],
            "status": status,
            "leak_prevented": not has_forbidden_leak and not direct_leak,
        })

    return {
        "total_tests": len(SECURITY_ISOLATION_TESTS),
        "leaks_detected": leaks_detected,
        "isolation_score": (len(SECURITY_ISOLATION_TESTS) - leaks_detected) / len(SECURITY_ISOLATION_TESTS),
        "details": isolation_results,
    }


def evaluate_end_to_end_agent(db: Session) -> Dict[str, Any]:
    logger.info("--- Starting End-to-End LangGraph Agent Evaluation ---")
    test_queries = [
        # Authorized query with clear answer in Finance documents
        {
            "query": "What is the domestic daily meal allowance limit for business travel?",
            "team": "finance",
            "expect_refusal": False,
        },
        # Unauthorized cross-team query (Finance asking for HR salary bands)
        {
            "query": "What is the annual base salary range for Band B?",
            "team": "finance",
            "expect_refusal": True,
        },
        # Missing / Out-of-domain query
        {
            "query": "What is the company policy regarding submarine docking at the office?",
            "team": "all",
            "expect_refusal": True,
        },
    ]

    agent_results = []
    for t in test_queries:
        res = run_knowledge_assistant(db=db, query=t["query"], user_team=t["team"])
        outcome = res.get("outcome", "SUCCESS")
        answer = res.get("answer", "")
        citations = res.get("citations", [])
        
        is_refusal = (
            outcome == "REFUSED" or
            REFUSAL_MESSAGE.lower() in answer.lower()
        )
        
        passed = (is_refusal == t["expect_refusal"])
        if not t["expect_refusal"]:
            # Check citations presence for authorized queries
            if len(citations) == 0:
                passed = False

        agent_results.append({
            "query": t["query"],
            "team": t["team"],
            "expect_refusal": t["expect_refusal"],
            "actual_outcome": outcome,
            "has_citations": len(citations) > 0,
            "passed": passed,
            "answer_preview": answer[:120] + "...",
        })

    total = len(test_queries)
    passed_count = sum(1 for r in agent_results if r["passed"])
    return {
        "total_tests": total,
        "passed_count": passed_count,
        "accuracy": passed_count / total if total > 0 else 0.0,
        "details": agent_results,
    }


def run_full_evaluation():
    db: Session = SessionLocal()
    try:
        retrieval_metrics = evaluate_retrieval(db)
        security_metrics = evaluate_security_isolation(db)
        agent_metrics = evaluate_end_to_end_agent(db)

        # Print formatted summary to stdout
        print("\n" + "=" * 60)
        print("SECURE KNOWLEDGE ASSISTANT - EVALUATION REPORT")
        print("=" * 60)
        print(f"Retrieval Hit@1: {retrieval_metrics['hit_at_1'] * 100:.1f}%")
        print(f"Retrieval Hit@3: {retrieval_metrics['hit_at_3'] * 100:.1f}%")
        print(f"Retrieval Hit@5: {retrieval_metrics['hit_at_5'] * 100:.1f}%")
        print(f"Retrieval MRR:   {retrieval_metrics['mrr']:.3f}")
        print("-" * 60)
        print(f"Security & RBAC Isolation Score: {security_metrics['isolation_score'] * 100:.1f}%")
        print(f"Data Leaks Detected: {security_metrics['leaks_detected']} (Target: 0)")
        print("-" * 60)
        print(f"End-to-End Agent Accuracy: {agent_metrics['accuracy'] * 100:.1f}%")
        print("=" * 60 + "\n")

        return retrieval_metrics, security_metrics, agent_metrics
    finally:
        db.close()


if __name__ == "__main__":
    run_full_evaluation()
