# Secure Knowledge Assistant

A self-hosted document assistant for company policies and handbooks. It answers questions with citations, enforces team-based access on the server (not in the prompt), and logs each request for audit. Built with **LangGraph**, **FastAPI**, **PostgreSQL 17 (pgvector)**, and **React**.

---

## Capabilities

- Natural-language Q&A over ingested Markdown documents with section-level citations
- Three personas (HR, Finance, General) via API keys, each with a fixed document scope
- LangGraph workflow: route → retrieve → grade → optional query rewrite → answer or generic refusal
- Vector search with pgvector, optional reranking, and SQL filters by team before results leave the database
- Web UI: chat, persona switching, settings, audit viewer (24h window), chat history per persona, light/dark theme
- REST API for integrations; documents ingested from `backend/data/sample_docs/` on startup

---

## Highlights

- **Server-side RBAC** — Retrieval uses `team = caller OR team = 'all'` in SQL; the model never chooses who can see what.
- **Citation grounding** — Answers reference document title and section; refusal when context does not support a claim.
- **Generic refusals** — Missing and forbidden documents get the same user-facing message (no enumeration).
- **Audit trail** — Timestamp, team, tool, sanitized query, and outcome for each call.
- **Self-correcting retrieval** — One query rewrite when graded context is weak, then refuse if still insufficient.
- **Docker Compose stack** — Postgres + pgvector, API, frontend, and pgAdmin in one `./start.sh` flow.

---

## Architecture Overview

```mermaid
flowchart TD
    Client["React Web UI / API clients"] --> Auth["API key → team resolution"]
    Auth --> API["FastAPI"]
    API --> LangGraph["LangGraph agent"]
    
    subgraph LG [Agent workflow]
        Router["Route"] --> Retrieve["Retrieve filtered chunks"]
        Retrieve --> Grade{"Relevant?"}
        Grade -->|"No (first time)"| Rewrite["Rewrite query once"]
        Rewrite --> Retrieve
        Grade -->|"No (after retry)"| Refuse["Generic refusal"]
        Grade -->|"Yes"| Generate["Answer + citations"]
    end
    
    subgraph Storage [PostgreSQL + pgvector]
        Keys["API keys & teams"]
        Docs["Sections + embeddings"]
        Logs["Audit logs"]
    end

    Retrieve --> Docs
    API --> Logs
    Auth --> Keys
```

---

## Core Security Rules Enforced

- Permissions enforced in SQL (`WHERE team = :user_team OR team = 'all'`), not via LLM instructions.
- Caller team comes only from a validated API key in the database, never from user text.
- Restricted or missing content returns the same generic refusal; existence of hidden documents is not revealed.
- Audit rows record tool, team, sanitized query, and outcome; raw keys and restricted bodies are not logged.
- Positive answers are tied to retrieved chunks with explicit document and section citations.
- Weak retrieval triggers at most one rewrite, then refusal if still not answerable.

---

## Test Keys & Access

| Key | Team | Visible documents |
| :--- | :--- | :--- |
| `hr_key` | `hr` | HR + company-wide (`all`) |
| `finance_key` | `finance` | Finance + company-wide |
| `general_key` | `general` | Company-wide only |

---

## Quickstart

```bash
cp .env.example .env   # set GEMINI_API_KEY (and optional model vars) for live LLM/embeddings
./start.sh             # or: docker compose up --build -d
```

| Service | URL |
| :--- | :--- |
| Web UI | [http://localhost:3000](http://localhost:3000) |
| API docs | [http://localhost:8000/docs](http://localhost:8000/docs) |
| pgAdmin | [http://localhost:5055](http://localhost:5055) (`admin@admin.com` / `admin`) |
| Postgres | `localhost:5435` — DB `knowledge_assistant`, user/password `postgres` |

---

## API Endpoints Reference

Send `X-API-Key: hr_key`, `finance_key`, or `general_key` on protected routes. Unknown or missing keys return **401**.

### `POST /api/ask`

LangGraph Q&A with citations and optional chat memory.

**Request body:**

```json
{
  "query": "Your question here",
  "session_id": "optional-existing-session-uuid"
}
```

Other routes are documented in [Swagger UI](http://localhost:8000/docs).