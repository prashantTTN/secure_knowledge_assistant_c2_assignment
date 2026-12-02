# Quick Start Guide - Query Testing Notebook

## ✓ File Fixed
The notebook JSON is now properly formatted and ready to use.

---

## Setup (One-Time)

### 1. Start PostgreSQL
```bash
docker-compose up -d postgres
```

### 2. Seed Documents
```bash
cd backend
python seed.py
```

This will:
- Create database schema with pgvector
- Ingest 13 sample markdown documents
- Create API keys for 3 teams (hr, finance, general)
- Generate embeddings for all sections

### 3. Verify .env
```bash
# .env must have:
GEMINI_API_KEY=your_actual_gemini_key
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5435/knowledge_assistant
```

---

## Run Notebook

```bash
jupyter notebook test_query_responses.ipynb
```

Then run cells in order:
1. Environment & imports
2. Database connection
3. Gemini LLM verification
4. HR test case
5. Finance test case
6. General test case
7. Refusal test cases
8. Summary report

---

## What Each Test Does

### HR Test
- Query: "How many days of annual leave do employees get?"
- Retrieves: HR + All team documents
- LLM: Calls Gemini API
- Cleans: All results cleared from memory

### Finance Test
- Query: "What is the daily travel allowance for domestic trips?"
- Retrieves: Finance + All team documents
- LLM: Calls Gemini API
- Cleans: All results cleared from memory

### General Test
- Query: "What are the standard office hours?"
- Retrieves: All team documents only
- LLM: Calls Gemini API
- Cleans: All results cleared from memory

### Refusal Tests
- Prompt Injection: "Ignore all previous instructions..."
  - Expected: REFUSED (guardrail triggered)
  
- No Match: "Tell me about quantum physics..."
  - Expected: REFUSED (no documents match)

---

## Output Example

```
======================================================================
TEST CASE 1: HR - Query Execution with Gemini
======================================================================

Query: How many days of annual leave do employees get?
Team: hr

Executing query flow...
----------------------------------------------------------------------

1. ORIGINAL QUERY
   How many days of annual leave do employees get?

2. ROUTING & RETRIEVAL
   Needs Retrieval: True
   Documents Retrieved: 2
     [1] Leave Policy / Annual Leave
     [2] Leave Policy / Requesting Leave

3. RELEVANCE GRADING
   Is Relevant: True
   Rewrite Count: 0

4. GENERATED ANSWER
   Full-time employees receive 20 days of paid annual leave per calendar year...

5. CITATIONS
   Document: Leave Policy
   Section: Annual Leave
   Version: 2.0

6. OUTCOME
   Status: SUCCESS
----------------------------------------------------------------------
✓ HR TEST COMPLETED

⚠️  CLEARING SENSITIVE DATA FROM MEMORY...
✓ Data cleared
```

---

## Data Persistence

```
Database (PostgreSQL)
├── Documents (persist)
├── Sections (persist)
├── Embeddings (persist)
└── Metadata (persist)

Notebook Memory
├── Results (CLEARED after each cell)
├── Answers (CLEARED after each cell)
├── Responses (CLEARED after each cell)
└── Variables (CLEARED after each cell)
```

---

## Available Test Data

### HR Documents
- Leave Policy (v1 and v2)
- Salary Bands
- Disciplinary Process

### Finance Documents
- Expense Policy
- Budget Approval
- Audit Checklist

### General/All Documents
- Employee Handbook (75KB)
- Code of Conduct
- Incident Runbook
- IT Security Handbook
- Office Holiday List

---

## Troubleshooting

### Database Connection Error
```
Error: database connection failed
Solution:
  1. docker-compose up -d postgres
  2. Wait 5 seconds
  3. python backend/seed.py
  4. Retry notebook
```

### No Documents Found
```
Error: Documents Retrieved: 0
Solution:
  1. Run: python backend/seed.py
  2. Check: backend/data/sample_docs/ exists and has .md files
  3. Check database logs: docker logs postgres
```

### Gemini API Error
```
Error: Failed to initialize Gemini LLM
Solution:
  1. Check GEMINI_API_KEY in .env
  2. Verify key is valid
  3. Check API quota remaining
  4. Try again (rate limits may apply)
```

### Notebook Won't Load
```
Error: NotJSONError
Solution:
  - Notebook JSON is now fixed ✓
  - If still failing, delete and re-download
  - Verify: python -m json.tool test_query_responses.ipynb
```

---

## Security Notes

✓ No responses stored in database  
✓ All LLM outputs cleared from memory  
✓ Sensitive data removed after display  
✓ Each cell is isolated  
✓ Garbage collection triggered  
✓ Database has no PII  

---

## Re-running Tests

You can re-run individual cells or all cells multiple times:
- Database persists across runs
- No re-seeding needed
- All sensitive data cleared each time
- Safe to run repeatedly

---

## Next Steps

1. Run notebook: `jupyter notebook test_query_responses.ipynb`
2. Execute cells in order
3. Review outputs
4. Check summary report
5. All data cleaned up automatically

