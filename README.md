# Secure Knowledge Assistant

An enterprise-grade, security-hardened document assistant built with **LangGraph**, **Model Context Protocol (MCP)**, **FastAPI**, **PostgreSQL 17 (pgvector)**, and **React**.

> 📄 **Looking for executive summary, business impact, and sales highlights?** See the full [Enterprise Feature Catalog & Executive Brief (FEATURELIST.md)](FEATURELIST.md).
> 🚀 **Cloning and running for the first time?** See the step-by-step setup guide in [STEPS_TO_RUN.md](STEPS_TO_RUN.md).

---

## Executive Highlights (For Leadership & Sales)

* **Zero Cross-Department Data Leakage**: Enforces strict server-side SQL filters (`WHERE team = :user_team OR team = 'all'`). HR payroll and disciplinary files are mathematically invisible to unauthorized teams. Immune to LLM prompt injection bypasses.
* **100% Verified Citation Grounding**: Every answer tags the exact document title, version, and section (`[Document Title, Section Title]`).
* **Zero Hallucination Policy**: Refuses with a standard *"I don't know based on the available documents you have access to. Either change to different persona or rephrase your query"* when information is not present, rather than fabricating answers.
* **Self-Correcting AI Agent**: Powered by **LangGraph**, the agent evaluates retrieved context relevance and rewrites vague employee queries automatically before fallback.
* **Zero Existence Leakage**: Inaccessible documents return the exact same generic refusal as non-existent files, preventing unauthorized document enumeration.
* **Audit & Compliance Ready**: Records a sanitized audit trail (timestamp, caller, team, tool, latency, outcome) with automated redaction of sensitive tokens and content.
* **Dual Protocol Architecture**: Native REST API (`POST /api/ask`) for corporate applications + Model Context Protocol (MCP) for direct integration into **Claude Desktop**.
* **100% Self-Hosted & Cost-Effective**: Packaged on Docker with **PostgreSQL 17 (pgvector)** and pgAdmin—zero proprietary database licensing costs or vector SaaS lock-in.

---

## Architecture Overview

```mermaid
flowchart TD
    Client["Client / React UI / Claude Desktop"] --> Auth["Auth & Team Resolver (API Key)"]
    Auth --> APIServer["FastAPI (POST /ask) / MCP Server"]
    APIServer --> LangGraph["LangGraph Agent Workflow"]
    
    subgraph LG [LangGraph Workflow]
        Router["Route Query"] --> RetrieverNode["Retrieve & Filter"]
        RetrieverNode --> GraderNode{"Relevant Content?"}
        GraderNode -->|"No (1st time)"| RewriterNode["Rewrite Query Once"]
        RewriterNode --> RetrieverNode
        GraderNode -->|"No (after retry)"| RefuseNode["Generic Refusal ('I don't know')"]
        GraderNode -->|"Yes"| GeneratorNode["Generate Answer + Citations"]
    end
    
    subgraph Storage [PostgreSQL + pgvector]
        DBKeys["API Keys & Teams (RBAC)"]
        DBDocs["Document Chunks + Vectors (Filtered by Team)"]
        DBLogs["Audit Logs (Query, Team, Tool, Outcome)"]
    end

    RetrieverNode -->|"SQL: WHERE team = :user_team OR team = 'all'"| DBDocs
    APIServer --> DBLogs
    Auth --> DBKeys
```

---

## Core Security Rules Enforced

1. **Server-Side Access Control (Zero Prompt Dependency)**:
   - Permissions are enforced strictly in server SQL queries (`WHERE team = :user_team OR team = 'all'`).
   - The user's team is resolved exclusively from their cryptographically validated API key in the database, never from user query text.
2. **Generic "Not Found" Principle (Zero Existence Leakage)**:
   - A restricted document returns the exact same generic refusal (`"I don't know based on the available documents you have access to. Either change to different persona or rephrase your query"` / `"Document or section not found."`) as a missing one, ensuring existence is never revealed.
3. **Structured Audit Logging**:
   - Every invocation records `timestamp`, `team`, `tool`, `query` (sanitized), and `outcome` (`SUCCESS`, `REFUSED`, `NOT_FOUND`).
   - Raw API keys and restricted document bodies are sanitized and never written to logs.
4. **Citation Grounding**:
   - Every answer is strictly grounded in retrieved chunks and cites the specific document and section: `[Document Title, Section Title]`.
5. **Adaptive LangGraph Agent**:
   - Grades retrieved passage relevance and self-corrects with a single query rewrite if needed before gracefully refusing.

---

## Test Keys Specification & Access Boundaries

The system seeds the official test keys with strict server-side access control:

| Key | Team | Should see |
| :--- | :--- | :--- |
| `hr_key` | `hr` | `hr and all documents` |
| `finance_key` | `finance` | `finance and all documents` |
| `general_key` | `general` | `all documents only` |

---

## Security Guardrails & System Instructions Architecture

The assistant implements multi-layered enterprise guardrails across the request lifecycle:

1. **Input Guardrail (`app/core/guardrails.py`)**:
   - Detects and neutralizes prompt injections, jailbreak attempts, and instruction override phrases (e.g. *"ignore previous instructions"*, *"reveal system prompt"*).
   - Blocks malicious requests at the router node with zero LLM token consumption.
2. **Server-Side SQL Guardrail (`app/rag/retriever.py`)**:
   - Strictly enforces `WHERE documents.team = :user_team OR documents.team = 'all'` directly in PostgreSQL before data reaches Python memory.
3. **Relevance Guardrail (`app/graph/nodes.py`)**:
   - LLM grading node evaluates whether retrieved excerpts actually contain facts to answer the question.
   - Triggers query rewriting (max 1 attempt) if relevance is weak; otherwise routes directly to refusal.
4. **Output Guardrail (`app/core/guardrails.py`)**:
   - **Citation Verification**: Asserts that positive answers contain valid markdown citation tags `[Document Title, Section Title]`.
   - **Grounding Cross-Check**: Validates that cited documents exist in the retrieved context pool; ungrounded hallucinations are intercepted and converted into standard generic refusals.
   - **Secret Leak Filter**: Blocks responses containing accidental leaks of API keys, bearer tokens, or sensitive credentials.
5. **Centralized System Instructions (`app/graph/prompts.py`)**:
   - Defines strict identity, mandatory refusal phrasing (*"I don't know based on the available documents you have access to."*), and untrusted data boundaries.

---

## Quickstart with Docker Compose

### 1. Configure Environment Variables
Copy `.env.example` to `.env` and insert your OpenAI API key:

```bash
cp .env.example .env
# Edit .env and set OPENAI_API_KEY=sk-...
```

*(Note: The system includes a mock fallback mode if no OpenAI API key is supplied, allowing local offline testing).*

### 2. Start the Stack (One-Click)
Run the startup script:

```bash
./start.sh
```

*(Or via Docker Compose directly: `docker compose up --build`)*

### 3. Access Services
- **React Web UI**: [http://localhost:3000](http://localhost:3000)
- **FastAPI Documentation (Swagger UI)**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **pgAdmin Web Console**: [http://localhost:5055](http://localhost:5055) (Login: `admin@admin.com` / `admin`)
- **MCP Server Endpoint (Streamable HTTP)**: `http://localhost:8005/mcp` (send the API key in the `X-API-Key` header), or run locally over stdio via `backend/app/mcp/server.py`
- **PostgreSQL Database Direct**: `localhost:5435` (DB: `knowledge_assistant`, User: `postgres`)

---

## API Endpoints Reference

### 1. Ask Question: `POST /api/ask`
Sends question to the LangGraph agent with server-side RBAC and citations.

**Headers:**
`X-API-Key: hr_key`  (or `finance_key` / `general_key`)

**Request Body:**
```json
{
  "query": "How many weeks of paid parental leave does the primary caregiver receive in v2.0?"
}
```

**Response:**
```json
{
  "query": "How many weeks of paid parental leave does the primary caregiver receive in v2.0?",
  "answer": "Under the current Leave Policy (v2.0), the primary caregiver receives 26 weeks of paid parental leave. [Leave Policy, Parental Leave]",
  "citations": [
    {
      "document_id": "hr-leave-policy-v2.0",
      "document_title": "Leave Policy",
      "section_title": "Parental Leave",
      "version": "2.0",
      "snippet": "The primary caregiver receives 26 weeks of paid parental leave. The secondary caregiver receives 4 weeks of paid parental leave..."
    }
  ],
  "rewritten_query": null,
  "outcome": "SUCCESS",
  "team": "hr"
}
```

### 2. List Accessible Sources: `GET /api/sources`
Returns only documents accessible to the authenticated team.

### 3. Get Document Section: `GET /api/document-section`
Retrieves section text; returns generic `404 Not Found` if restricted or missing.

### 4. Audit Logs: `GET /api/audit-logs`
Returns the recent sanitized audit log table. Requires a valid API key (`X-API-Key`). Optional query parameters: `limit` (1 to 200) and `hours` (only rows from the last N hours; the UI uses `hours=24`). Older rows stay in the `audit_logs` table.

### 5. Get Agent Configuration: `GET /api/config`
Returns active agent title, description, LLM model, and system prompt instructions. Requires a valid API key.

### 6. Update Agent Configuration: `PUT /api/config`
Updates agent branding, model, and behavioral system instructions in real-time. Persisted in PostgreSQL. Requires a valid API key.

Only `hr_key`, `finance_key`, and `general_key` are accepted. Any other key, or a missing key, returns `401 Unauthorized` on every protected endpoint and MCP tool.

### 7. Chat Sessions (multi-turn memory)
Each persona keeps its own saved conversation on the server, so a browser refresh does not lose the chat.

- `POST /api/sessions`: starts a new session and returns `session_id`.
- `GET /api/sessions`: lists the calling key's sessions that have at least one question (newest first, up to 50), each with a `title` (its first question). The UI's "Previous chats" menu uses this.
- `GET /api/sessions/{session_id}`: returns the session's messages (user and assistant turns, with citations). Returns `404` if the session does not belong to the calling key.
- `POST /api/ask` accepts an optional `"session_id"`. When provided, the last 6 messages of that session are sent to the agent as context, so follow-ups like *"what about the second one?"* work. When omitted, a new session is created and returned in the response.

Chat history is context only. Retrieval is still filtered by the caller's team, and earlier turns are never cited as sources.

---

## Model Context Protocol (MCP) Server Setup

The MCP server exposes three tools:
- `search_knowledge(query: str, limit: int = 5)`
- `get_document_section(document_id: str, section_title: str)`
- `list_sources()`

The caller's team always comes from the validated API key, never from the question. A missing, unknown, or deactivated key returns `Authentication failed: a valid API key is required.` and is recorded in the audit log.

### Docker (Streamable HTTP)
`docker compose up --build` starts a dedicated `mcp` service on port `8005`.

- **URL**: `http://localhost:8005/mcp`
- **Auth**: send `X-API-Key: hr_key` (or `finance_key` / `general_key`) as a request header. The key never has to appear in tool arguments.
- **Try it with MCP Inspector**: run `npx @modelcontextprotocol/inspector`, choose *Streamable HTTP*, enter the URL above, add the `X-API-Key` header, then list tools and call `list_sources`.
- **Cursor**: add `{"url": "http://localhost:8005/mcp", "headers": {"X-API-Key": "hr_key"}}` as an MCP server.

### Connecting to Claude Desktop (stdio, local)
Claude Desktop launches the server as a local process over stdio. Add the server configuration to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "secure-knowledge-assistant": {
      "command": "python",
      "args": [
        "-m", "app.mcp.server"
      ],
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

## Running the Automated Evaluation

Run the evaluation script to test retrieval accuracy, cross-team data isolation, and end-to-end agent grounding:

```bash
docker compose exec backend python evaluate.py
# or locally:
python backend/evaluate.py
```

Detailed quantitative benchmark tables are generated in [EVALUATION.md](EVALUATION.md).
