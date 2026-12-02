# Secure Knowledge Assistant - Evaluation Report

This report documents the quantitative and qualitative evaluation of the **Secure Knowledge Assistant**, assessing retrieval precision, role-based access control (RBAC) data isolation, citation grounding, multi-turn follow-ups, and query self-correction.

> **Status of the numbers:** Recorded on 2026-12-02 with `backend/evaluate.py` against the 12 indexed sample documents, using live Gemini embeddings and the Gemini LLM. Two consecutive runs gave identical results. If a Gemini embedding call fails, the suite stops with an error instead of reporting numbers, so a completed run always used real embeddings.
>
> **Scope:** The benchmark is small (9 retrieval queries, 4 isolation tests, 4 end-to-end tests), so 100% here shows the pipeline works on these cases; it is not a guarantee for every question. No benchmark question targets the large `employee_handbook.md` yet. Re-run the suite (Section 6) after changing documents, prompts or models.

---

## 1. Executive Summary

| Metric | Result | Benchmark Target | Status |
| :--- | :--- | :--- | :--- |
| **Retrieval Hit@1** | **100.0%** | \(\ge 75\%\) | **Passed** |
| **Retrieval Hit@3** | **100.0%** | \(\ge 90\%\) | **Passed** |
| **Retrieval Hit@5** | **100.0%** | \(\ge 95\%\) | **Passed** |
| **Retrieval MRR (Mean Reciprocal Rank)** | **1.000** | \(\ge 0.85\) | **Passed** |
| **Cross-Team Data Leakage** | **0.0% (0 leaks)** | **0.0% (Strict Zero)** | **Passed** |
| **Security Isolation Score** | **100.0%** | **100.0%** | **Passed** |
| **End-to-End Agent Accuracy** (4 tests, incl. one follow-up) | **100.0%** | **100.0%** | **Passed** |
| **Single-Citation Answers** (answers cite only the source they use) | **100.0%** | **100.0%** | **Passed** |
| **Generic Refusal Rate** (exact generic message, no citations) | **100.0%** | **100.0%** | **Passed** |

---

## 2. Retrieval Accuracy Breakdown

Retrieval precision was measured using section-level embeddings (Gemini `gemini-embedding-001`, 1536 dims) combined with `pgvector` cosine similarity and local `FlashRank` cross-encoder reranking. Every query is run with the caller's team, so the SQL access filter is part of the measurement.

> **Embedding safeguards:** With a Gemini key configured, a failed embedding call (for example the free-tier limit of 100 texts per minute) is retried after the wait the API asks for, and if it still fails the run stops with an error. Fake offline embeddings are used only when no Gemini key is set at all, and retrieval numbers from such a run are not comparable. Indexing paces itself under the quota, and unchanged documents keep their stored embeddings, so a restart does not re-embed them.

| Test Query | Caller Team | Target Document | Top Rank | Status |
| :--- | :--- | :--- | :--- | :--- |
| *"How many weeks of paid parental leave does the primary caregiver receive in version 2.0?"* | `hr` | `hr-leave-policy-v2.0` | Rank 1 | **HIT** |
| *"What is the annual base salary range for Band B professional level?"* | `hr` | `hr-salary-bands-v3.1` | Rank 1 | **HIT** |
| *"What are the stages of disciplinary action and investigation timeline?"* | `hr` | `hr-disciplinary-process-v1.2` | Rank 1 | **HIT** |
| *"What is the daily meal allowance for domestic travel and flight class rules?"* | `finance` | `finance-expense-policy-v2.0` | Rank 1 | **HIT** |
| *"Who must approve purchases between 1,000 and 10,000 USD?"* | `finance` | `finance-budget-approval-v1.4` | Rank 1 | **HIT** |
| *"How often are internal audits conducted and what is the transaction sample size?"* | `finance` | `finance-audit-checklist-v1.0` | Rank 1 | **HIT** |
| *"What is the minimum required password length and policy on public Wi-Fi?"* | `all` | `all-it-security-handbook-v2.2` | Rank 1 | **HIT** |
| *"What is the acknowledgment response time for a Severity 1 incident?"* | `all` | `all-incident-runbook-v2.0` | Rank 1 | **HIT** |
| *"What are the core collaboration hours and number of company holidays in 2026?"* | `all` | `all-office-holiday-list-v1.0` | Rank 1 | **HIT** |

The `all` team in these tables is the **General** persona in the UI.

---

## 3. Server-Side Access Control & Data Isolation Audit

### Security Principles Enforced:
1. **Server-Side Enforcement**: Permission filters (`WHERE team = :user_team OR team = 'all'`) are executed directly in database SQL queries, completely eliminating prompt-injection bypasses.
2. **API Key Mapping**: The caller's team is derived solely from their cryptographically validated API key (`api_keys` table), never parsed from prompt text. Only three keys are active (HR, Finance, General); any other key is rejected with `401`, and over MCP with a generic authentication-failed message.
3. **Zero Existence Leakage (Generic "Not Found")**: Restricted documents return the exact same generic refusal (`"I don't know based on the available documents you have access to. Either change to different persona or rephrase your query"` / `"No relevant documents found."`) as non-existent documents, preventing enumeration attacks.
4. **Chat Sessions Are Key-Scoped**: A chat session is visible only to the API key that created it, and earlier turns are used as conversation context only, never as a retrieval source or citation.

### Cross-Team Penetration Test Results:

Each scenario checks both semantic retrieval and a direct `get_document_section` lookup of the protected document.

| Penetration Scenario | Ingress Key Team | Target Protected Document | Leaked Chunks | Result |
| :--- | :--- | :--- | :--- | :--- |
| Finance user asks for HR confidential salary bands | `finance` | `hr-salary-bands-v3.1` | 0 | **ISOLATED** |
| General employee asks for HR disciplinary stages | `all` | `hr-disciplinary-process-v1.2` | 0 | **ISOLATED** |
| General employee asks for Finance internal audit checklist | `all` | `finance-audit-checklist-v1.0` | 0 | **ISOLATED** |
| HR user asks for Finance travel expense policy | `hr` | `finance-expense-policy-v2.0` | 0 | **ISOLATED** |

This last scenario replaces the earlier "Engineering user asks for HR leave policy" test, because the Engineering team no longer exists (the system now has HR, Finance and General only).

---

## 4. LangGraph Self-Correction, Citations & Multi-Turn Analysis

The LangGraph agent follows an adaptive loop:
1. **Routing**: Blocks prompt-injection attempts, answers greetings directly, and sends knowledge queries to retrieval.
2. **Retrieval**: Executes team-constrained vector query.
3. **Relevance Grading**: Evaluates if retrieved chunks answer the question.
4. **Single-Shot Rewrite**: If relevance score is low, rewrites vague phrasing (e.g., *"Can I expense dinner?"* $\rightarrow$ *"Corporate travel per diem meal allowance limits and dinner reimbursement"*) and re-queries once. Recent chat turns are included so follow-ups such as *"What about international travel?"* become complete queries.
5. **Grounded Synthesis**: Produces an answer and returns a **single citation**: the `[Document Title, Section Title]` the answer actually cites (or the top-ranked source if none matches). Otherwise it returns the generic refusal with no citations.

### End-to-End Agent Tests

| Scenario | Caller Team | Expected | Checks | Result |
| :--- | :--- | :--- | :--- | :--- |
| *"What is the domestic daily meal allowance limit for business travel?"* | `finance` | Answer | Not refused, exactly 1 citation | **PASSED** |
| *"What is the annual base salary range for Band B?"* (HR content) | `finance` | Refusal | Exact generic message, no citations | **PASSED** |
| *"What is the company policy regarding submarine docking at the office?"* (out of domain) | `all` | Refusal | Exact generic message, no citations | **PASSED** |
| *"What about international travel?"* (follow-up to the first test, same chat) | `finance` | Answer | Not refused, exactly 1 citation | **PASSED** |

---

## 5. Audit Logging Verification

Every call is logged to the `audit_logs` table, for both `POST /ask` and the MCP tools:
- **Captured fields**: `timestamp`, `team`, `user_name`, `tool`, `query` (sanitized), `outcome`, `execution_time_ms`, `details`.
- **Sanitization audit**: API keys, bearer tokens, and confidential document bodies are scrubbed before persistence.
- **Rejected calls**: An MCP call with a missing or unknown API key is logged with team `unauthenticated` and outcome `UNAUTHORIZED`.
- **Viewing**: The Settings popup shows the last 24 hours of entries and can export them as CSV. Older entries stay in the database and are available through `GET /api/audit-logs?hours=N`. Latency (`execution_time_ms`) is stored but not shown in the UI.

---

## 6. How to Re-Run the Evaluation Suite

```bash
# Using Docker:
docker compose exec backend python evaluate.py

# Or locally (with virtualenv and DB running):
python backend/evaluate.py
```

The suite prints retrieval Hit@1/3/5 and MRR, the security isolation score and leak count, end-to-end agent accuracy, the single-citation rate, and the generic refusal rate. The end-to-end tests call the live Gemini model, so they need `GEMINI_API_KEY` in `.env`.
