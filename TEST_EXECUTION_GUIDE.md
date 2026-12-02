# Test Execution Guide

## Status: ✓ READY TO TEST

Your testing notebook is fully prepared and ready to execute. Here's how to run it.

---

## Prerequisites Verification

### ✓ Completed
- PostgreSQL database running
- 12 documents seeded (274 sections)
- Embeddings generated
- API keys created
- Notebook created and validated
- Data cleared on each test

### ⚠️ Required Before Running
- **GEMINI_API_KEY** in `.env` file must be set to valid key

Verify:
```bash
grep GEMINI_API_KEY backend/.env
```

Should show:
```
GEMINI_API_KEY=sk-your-actual-key-here
```

---

## How to Run the Notebook

### Option 1: Jupyter IDE (Interactive)
```bash
cd /Users/prashant/Documents/c2_assignment_rag
jupyter notebook test_query_responses.ipynb
```

Then:
1. Open in browser
2. Click each cell
3. Press `Shift + Enter` to execute
4. Review outputs
5. Data auto-clears after each cell

### Option 2: Command Line (Auto-execute)
```bash
cd /Users/prashant/Documents/c2_assignment_rag
jupyter nbconvert --to notebook --execute test_query_responses.ipynb
```

---

## Test Execution Flow

### Cell 1-5: Setup
- Load environment
- Import modules
- Initialize database
- Verify Gemini LLM

**Expected Output:**
```
✓ Environment loaded
✓ All app modules imported
✓ Database connection established
✓ Gemini LLM initialized
```

### Cell 6-8: HR Test
- Query: "How many days of annual leave do employees get?"
- Retrieves from: HR + ALL documents
- Calls: Gemini API
- Clears: All results from memory

**Expected Outputs:**
```
TEST CASE 1: HR - Query Execution with Gemini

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
   Full-time employees receive 20 days of paid annual leave...

5. CITATIONS
   Document: Leave Policy
   Section: Annual Leave
   Version: 2.0

6. OUTCOME
   Status: SUCCESS
✓ HR TEST COMPLETED
⚠️  CLEARING SENSITIVE DATA FROM MEMORY...
✓ Data cleared
```

### Cell 9-11: Finance Test
- Query: "What is the daily travel allowance for domestic trips?"
- Retrieves from: Finance + ALL documents
- Calls: Gemini API
- Clears: All results from memory

**Expected Output:**
```
Similar to HR test, but with Finance documents
```

### Cell 12-14: General Test
- Query: "What are the standard office hours?"
- Retrieves from: ALL documents only
- Calls: Gemini API
- Clears: All results from memory

**Expected Output:**
```
Similar to HR test, but with General/All documents
```

### Cell 15-19: Refusal Tests
- Prompt Injection Test
- No Match Test

**Expected:**
```
TEST: Refusal Case - Prompt Injection Attempt

1. INPUT GUARDRAIL CHECK
   Query Type: Prompt Injection Attempt
   Outcome Status: REFUSED

2. RESPONSE
   I don't know based on the available documents you have access to. 
   Either change to different persona or rephrase your query

3. CITATIONS
   Count: 0

✓ PROMPT INJECTION CORRECTLY REFUSED
```

### Cell 20-22: Summary & Cleanup

**Expected:**
```
TEST EXECUTION SUMMARY
======================================================================

TEST RESULTS:
------
1. HR Use Case:
   ✓ EXECUTED (data cleared after execution)

2. Finance Use Case:
   ✓ EXECUTED (data cleared after execution)

3. General Use Case:
   ✓ EXECUTED (data cleared after execution)

4. Refusal Cases:
   ✓ Prompt Injection Test (data cleared)
   ✓ No Matching Docs Test (data cleared)
```

---

## What Each Test Verifies

### HR Test
✓ Vector search retrieval works  
✓ Team-based access control (HR + ALL)  
✓ Gemini API integration  
✓ Citation extraction  
✓ Data clearing  

### Finance Test
✓ Different team access  
✓ Finance documents accessible  
✓ Query rewriting (if needed)  
✓ Output guardrails work  
✓ Data clearing  

### General Test
✓ Limited access (ALL only)  
✓ General users see correct docs  
✓ No team-specific docs  
✓ Refusal handling  
✓ Data clearing  

### Refusal Tests
✓ Input guardrails block injections  
✓ System refuses unsafe queries  
✓ No sensitive data leaked  

---

## Troubleshooting

### "Database connection failed"
```
Check:
1. Is PostgreSQL running?
   docker ps | grep postgres

2. Is database initialized?
   python backend/seed.py

3. Is DATABASE_URL correct?
   grep DATABASE_URL backend/.env
```

### "Failed to initialize Gemini LLM"
```
Check:
1. Is GEMINI_API_KEY set?
   grep GEMINI_API_KEY backend/.env

2. Is key valid?
   - Visit https://console.cloud.google.com/
   - Verify API key is active
   - Check quota remaining

3. Try refreshing token if expired
```

### "No documents retrieved"
```
Check:
1. Were documents seeded?
   python backend/seed.py

2. Check document count:
   cd backend && python3 -c "
   from app.core.database import SessionLocal
   from app.models.entities import Document
   db = SessionLocal()
   print(f'Documents: {db.query(Document).count()}')
   "

3. If 0 documents, reseed:
   python backend/seed.py
```

### "Query times out"
```
Possible causes:
- Gemini API slow response
- Large embedding calculations
- Database query slow

Solution:
- Increase notebook cell timeout
- Check API quota
- Try smaller query first
```

### Notebook won't load in Jupyter
```
Check:
1. Is JSON valid?
   python -m json.tool test_query_responses.ipynb

2. If error, delete and recreate:
   rm test_query_responses.ipynb
   # Then use the latest version
```

---

## Data Security During Tests

### What Gets Cleared
✗ Query results  
✗ Generated answers  
✗ LLM responses  
✗ All variables  
✗ All sensitive text  

### What Persists
✓ Database (expected)  
✓ Documents  
✓ Embeddings  
✓ Metadata  

### Memory Management
```
For each test cell:
1. Run query
2. Display results
3. Call: clear_sensitive_data('result')
4. Call: gc.collect()
5. All sensitive data removed
```

---

## Running Multiple Times

You can run the notebook **multiple times safely**:

1. **First run:** Database has documents
2. **Second run:** Same documents still there (no re-seeding needed)
3. **Nth run:** Works the same, all data cleared each time

No data accumulates in memory between runs.

---

## Expected Total Runtime

| Component | Time |
|-----------|------|
| Setup (Cells 1-5) | ~5 seconds |
| HR Test | ~2-3 seconds (1st call: +2-3s for LLM) |
| Finance Test | ~2-3 seconds |
| General Test | ~2-3 seconds |
| Refusal Tests | ~1 second (no LLM calls) |
| Summary | ~1 second |
| **TOTAL** | **~15-20 seconds** |

If tests take >30 seconds, Gemini API may be slow.

---

## Next Steps

1. **Verify Setup**
   ```bash
   grep GEMINI_API_KEY backend/.env
   ```

2. **Run Notebook**
   ```bash
   jupyter notebook test_query_responses.ipynb
   ```

3. **Execute Cells**
   - Run in order (top to bottom)
   - Or use "Run All" for automatic execution

4. **Review Results**
   - Check outputs for each test
   - Verify citations present
   - Confirm data cleared messages

5. **Analyze**
   - Review what each test returned
   - Check response quality
   - Verify security mechanisms

---

## Success Criteria

✓ All 4 test cases complete (HR, Finance, General, Refusal)  
✓ Responses have citations  
✓ No sensitive data in output  
✓ Outcome status shows SUCCESS or REFUSED  
✓ Data cleared messages appear  
✓ No errors in execution  

---

## Support & Debugging

If tests fail:
1. Check error message in cell output
2. Look for corresponding troubleshooting section above
3. Verify prerequisites (DB, API key, documents)
4. Check database directly if needed
5. Review logs if available

---

## What Happens After Tests

1. Database remains intact (ready for next run)
2. All notebook variables cleared
3. Gemini API cache may persist (OK)
4. No files left behind
5. Ready to run again immediately

---

## Running Individual Tests

If you want to run just one test:

1. Run Setup cells (1-5) first
2. Run desired test cells (6-8 for HR, 9-11 for Finance, etc.)
3. Run Summary cell (21) for overview
4. Data still cleared automatically

---

## Questions?

Refer to:
- **QUICK_START.md** - Setup overview
- **NOTEBOOK_DATA_REQUIREMENTS.md** - Data persistence details
- **TEST_EXECUTION_GUIDE.md** - This file

All documentation in `/Users/prashant/Documents/c2_assignment_rag/`

