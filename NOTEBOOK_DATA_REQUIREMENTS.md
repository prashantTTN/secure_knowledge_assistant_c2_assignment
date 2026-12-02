# Jupyter Notebook Data Requirements

## ✓ Short Answer: NO, You Don't Need to Provide Data After Cleaning

**The notebook clears only response data and variables from memory, NOT database data.**

The database persists independently. Once documents are seeded into PostgreSQL:
- They remain in the database across notebook runs
- Cleaning sensitive variables doesn't delete the database
- Each notebook cell re-runs the query flow against the persistent database

---

## What Gets Cleaned

### After Each Test Cell:
```
✗ CLEARED FROM MEMORY:
  - Query result objects (hr_result, finance_result, etc.)
  - Answers and responses
  - Generated text
  - LLM outputs
  - Variables
  
✓ REMAINS IN DATABASE:
  - Documents
  - Sections
  - Embeddings
  - API Keys
  - All indexed data
```

---

## One-Time Setup Required (Before Running Notebook)

### 1. Database Must Be Running
```bash
# Start PostgreSQL (if not running)
docker-compose up -d postgres
```

### 2. Documents Must Be Seeded
```bash
cd /Users/prashant/Documents/c2_assignment_rag/backend
python seed.py
```

This seeds:
- **13 sample markdown documents** already in `backend/data/sample_docs/`
- **API Keys** for 3 teams (hr, finance, general)
- **Embeddings** (vectors) for all sections

### 3. Environment Variables Must Be Set
```bash
# .env file must have:
GEMINI_API_KEY=your_actual_key
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5435/knowledge_assistant
```

---

## Data Available in Database (Persistent)

### Sample Documents (Already Provided):

**HR Documents:**
- `hr_leave_policy_v1.md` - Leave policies (Annual, Sick, Parental)
- `hr_leave_policy_v2.md` - Updated leave policies
- `hr_salary_bands.md` - Salary information
- `hr_disciplinary_process.md` - Discipline procedures

**Finance Documents:**
- `finance_expense_policy.md` - Expense reimbursement
- `finance_budget_approval.md` - Budget approval process
- `finance_audit_checklist.md` - Audit guidelines

**General/All Documents:**
- `employee_handbook.md` - Main handbook (75KB)
- `all_code_of_conduct.md` - Code of conduct
- `all_incident_runbook.md` - Incident procedures
- `all_it_security_handbook.md` - Security guidelines
- `all_office_holiday_list.md` - Holidays

### API Keys for Testing:

```
Team      | API Key     | Access
----------|-------------|------------------------------------------
hr        | hr_key      | HR docs + All docs
finance   | finance_key | Finance docs + All docs
general   | general_key | All docs only (no team-specific docs)
admin     | admin_key   | All documents (unrestricted)
```

---

## Workflow: Before Each Notebook Session

```
Session Start
    ↓
1. Verify PostgreSQL is running
    ↓
2. Run: python backend/seed.py (only if DB is empty)
    ↓
3. Verify .env has GEMINI_API_KEY
    ↓
4. Open and run: test_query_responses.ipynb
    ↓
Data cleared after each cell execution
    ↓
Next cell still has access to database
    ↓
Session End - Close notebook
```

---

## What Happens on Each Notebook Cell Run

```python
# Cell runs query
result = run_knowledge_assistant(
    db=db,                    # ← Still connected to PostgreSQL
    query="...",              # ← Your test query
    user_team="hr",           # ← Your test team
    history=[],
)

# Cell displays results
print(result['answer'])       # ← Shows on screen

# Cell clears memory
clear_sensitive_data('result')  # ← Deletes from RAM
                                # ← But data stays in DB

# Next cell can query again  # ← Fresh query to DB, finds same docs
```

---

## Example: Multiple Runs

### First Run:
```
Notebook Start
  ↓
HR Test Cell:
  - Queries DB for documents
  - Gets Embeddings (vectors)
  - Calls Gemini API
  - Shows answer
  - CLEARS result from memory
  ✓ Done (DB still has data)

General Test Cell:
  - Queries DB again (same documents)
  - Gets Embeddings (cached in DB)
  - Calls Gemini API
  - Shows answer
  - CLEARS result from memory
  ✓ Done (DB still has data)
```

### Second Run (Same Session, Re-run All Cells):
```
HR Test Cell Again:
  - Queries DB (documents STILL there)
  - Gets Embeddings (documents STILL there)
  - Calls Gemini API
  - Shows answer
  - CLEARS result from memory
  ✓ Done (DB still has data)
```

---

## If You Need Fresh Data

### Option 1: Clear Database (Rare)
```bash
docker-compose down -v postgres  # Removes data volume
docker-compose up -d postgres     # Creates fresh DB
python backend/seed.py            # Re-seed documents
```

### Option 2: Just Re-seed (Keep DB)
```bash
python backend/seed.py  # Idempotent - safe to run anytime
```

### Option 3: Add New Documents
```bash
# Add markdown file to backend/data/sample_docs/
# Then run:
python backend/seed.py  # Picks up new files
```

---

## Security Summary

```
Memory Cleanup (After Each Cell):
  ✓ Query results removed
  ✓ Answers cleared
  ✓ Responses wiped
  ✓ gc.collect() called
  
Database Persistence (Always):
  ✓ Documents stay
  ✓ Embeddings stay
  ✓ No sensitive responses stored in DB
  ✓ Only structured document data in DB
```

---

## Troubleshooting

### "Database connection failed"
```
Check:
1. Is PostgreSQL running?
2. Is DATABASE_URL in .env correct?
3. Have you run: python backend/seed.py?
```

### "No documents found"
```
Check:
1. Run: python backend/seed.py
2. Verify: backend/data/sample_docs/*.md files exist
3. Check DB logs for ingestion errors
```

### "Gemini API errors"
```
Check:
1. Is GEMINI_API_KEY set in .env?
2. Is API key valid?
3. Do you have quota remaining?
```

---

## Summary

| Question | Answer |
|----------|--------|
| Do I need to provide data after cleaning? | **NO** - Database persists |
| What data persists? | Documents, embeddings, metadata |
| What gets cleared? | Query results, responses, sensitive vars |
| Do I reseed after every notebook run? | **NO** - Only on first setup |
| Can I run cells multiple times? | **YES** - Database remains |
| Is sensitive data stored in DB? | **NO** - Only index metadata |

