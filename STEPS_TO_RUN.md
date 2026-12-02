# Secure Knowledge Assistant - Steps to Run & Deployment Guide

This guide walks anyone through cloning, setting up, and running the Secure Knowledge Assistant from scratch using Docker.

---

## Quick Answer to Database Seeding

* **Do I need to seed every time I run the project?**
  **NO.** When you run `./start.sh` or `docker compose up`, the backend container automatically initializes database tables and indexes all documents from `backend/data/sample_docs/` on startup.
* **Do I need to seed after running `TRUNCATE TABLE`?**
  **YES.** If you manually run `TRUNCATE TABLE ...`, you are explicitly wiping all rows from the database. In that case, you run `docker compose exec backend python seed.py` (or restart the backend container) to restore the documents and API key.

---

## Complete Steps for Anyone Cloning from GitHub

### Step 1: Clone the Repository
Open your terminal and clone the repository:

```bash
git clone <YOUR_GITHUB_REPO_URL>
cd c2_assignment_rag
```

---

### Step 2: Configure Environment Variables
Copy the template configuration file:

```bash
cp .env.example .env
```

*(Optional)* Open `.env` and insert your OpenAI API key if you wish to use live OpenAI models:
```ini
OPENAI_API_KEY=sk-proj-...
```
> **Note:** If you don't provide an OpenAI API key, the system automatically uses built-in local fallback embeddings and local heuristics, allowing full offline testing without crashing.

---

### Step 3: Start the Complete Stack (One-Click)

Run the included startup script:

```bash
./start.sh
```

*(Alternatively, you can run `docker compose up --build -d` directly).*

This automatically builds and starts:
1. **PostgreSQL 17** with the `pgvector` extension enabled (port `5435`).
2. **FastAPI Backend** with LangGraph agent and auto-seeding (port `8000`).
3. **MCP Server** over Streamable HTTP, as its own `mcp` service (port `8005`).
4. **React Frontend** with Tailwind CSS and dark/light mode (port `3000`).
5. **pgAdmin 4** web management console (port `5055`).

---

### Step 4: Access the Services

Once the containers start, open any of the following URLs in your browser:

| Application / Service | URL | Credentials / Notes |
| :--- | :--- | :--- |
| **Web Chat Interface** | **[http://localhost:3000](http://localhost:3000)** | Interactive web UI with citations, audit logs, and settings |
| **API Swagger Docs** | **[http://localhost:8000/docs](http://localhost:8000/docs)** | Interactive OpenAPI documentation for all REST endpoints |
| **pgAdmin 4 Web Console** | **[http://localhost:5055](http://localhost:5055)** | Email: `admin@admin.com` \| Password: `admin`<br>*(Auto-connected to `knowledge_assistant` database)* |
| **MCP Server Endpoint** | `http://localhost:8005/mcp` | Streamable HTTP. Send your key in the `X-API-Key` header (for example in MCP Inspector or Cursor) |
| **PostgreSQL Database** | `localhost:5435` | DB: `knowledge_assistant` \| User: `postgres` \| Password: `postgres` |

---

### Step 5: Test the Application

#### A. Via the Web Interface
1. Open **[http://localhost:3000](http://localhost:3000)**.
2. Ask any question about company policies, for example:
   * *"What is the domestic daily meal allowance limit?"*
   * *"How many weeks of parental leave does the primary caregiver receive in v2.0?"*
   * *"What is the minimum required password length in IT security?"*
3. Notice the **verified markdown citations** `[Document Title, Section Title]` displayed with every answer.
4. Click the **Audit Logs** tab to view the real-time sanitized log of queries and latencies.
5. Click **Settings (⚙️)** to dynamically customize the Agent Title, Subtitle, Model, Theme, and System Prompt.

#### B. Via cURL (REST API)
Send a POST request with one of the test keys:

```bash
# Test 1: HR Key (sees HR + All documents)
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -H "X-API-Key: hr_key" \
  -d '{"query": "How many weeks of paid parental leave does the primary caregiver receive in v2.0?"}'

# Test 2: Finance Key (sees Finance + All documents)
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -H "X-API-Key: finance_key" \
  -d '{"query": "What is the domestic daily meal allowance limit for business travel?"}'

# Test 3: General Key (sees All documents only)
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -H "X-API-Key: general_key" \
  -d '{"query": "What is the minimum required password length in IT security?"}'
```

---

### Step 6: Run the Evaluation Benchmark

To verify retrieval precision, RBAC isolation, and citation grounding metrics:

```bash
docker compose exec backend python evaluate.py
```

This runs automated benchmark tests against the knowledge base and prints quantitative Hit@k and MRR scores.

---

### Step 7: Connecting MCP clients

**HTTP clients (Docker, MCP Inspector, Cursor):** use `http://localhost:8005/mcp` and add the header `X-API-Key: hr_key` (or `finance_key` / `general_key`). Check the service with `docker compose logs mcp`.

**Claude Desktop (stdio, runs locally):** add this to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "secure-knowledge-assistant": {
      "command": "python",
      "args": ["-m", "app.mcp.server"],
      "cwd": "/path/to/c2_assignment_rag/backend",
      "env": {
        "SKA_API_KEY": "hr_key",
        "DATABASE_URL": "postgresql+psycopg://postgres:postgres@localhost:5435/knowledge_assistant"
      }
    }
  }
}
```

---

## Database Management & Reset Commands

### How to Truncate / Wipe Tables
To clear all data for a fresh start:

```bash
docker compose exec -T postgres psql -U postgres -d knowledge_assistant -c "TRUNCATE TABLE document_sections, documents, api_keys, audit_logs, agent_configs, chat_sessions, chat_messages RESTART IDENTITY CASCADE;"
```

### How to Re-Index / Re-Seed After Truncating
To restore the sample documents and application key:

```bash
docker compose exec backend python seed.py
```

> **Unchanged documents are skipped.** Seeding (which also runs every time the backend starts) keeps the stored embeddings of any document whose title and sections are identical to the file, so a normal restart takes seconds and uses no embedding quota. Use `docker compose exec backend python seed.py --force` to re-embed everything (for example to repair bad embeddings). `TRUNCATE` also forces a full re-embed.
>
> **A full (re-)embed takes a few minutes on the free Gemini tier.** The embedding API allows 100 texts per minute, and the sample documents have about 280 sections. The seed script paces itself (about 90 texts per minute) and logs `Embedding quota ... Waiting Ns` while it pauses. Let it finish; do not start `evaluate.py` until it does. If the quota is still exhausted after several retries, seeding stops with an `ERROR ... Seeding stopped at '<doc>'` message instead of storing placeholder vectors. Wait a minute and run it again. (The backend container still starts the API in that case.)

### How to Completely Reset Docker
To stop containers, delete volumes, and boot up fresh:

```bash
docker compose down -v
./start.sh
```
