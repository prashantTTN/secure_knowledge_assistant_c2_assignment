# Secure Knowledge Assistant - Steps to Run & Deployment Guide

This guide walks anyone through cloning, setting up, and running the Secure Knowledge Assistant from scratch using Docker.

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
