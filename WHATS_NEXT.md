# Secure Knowledge Assistant - Future Roadmap & What's Next

This document outlines planned enhancements, enterprise roadmap items, and future feature proposals for the Secure Knowledge Assistant.

---

## 1. Authentication & Session Management
- [ ] **Interactive API Key Login / Logout**:
  - Add a dedicated sign-in screen allowing users to input and validate their `X-API-Key`.
  - Add a "Disconnect / Log Out" button in the top navigation toolbar that clears the session and resets the chat.
- [ ] **Enterprise Single Sign-On (SSO / OIDC)**:
  - Integrate with Okta, Azure Active Directory (Entra ID), or Google Workspace via OAuth2/OIDC.
  - Automatically map employee Okta/AD groups (e.g. `engineering-team`, `finance-dept`) directly to document access teams, eliminating manual API key distribution.

---

## 2. Conversational Memory & Multi-Turn Interactions
- [x] **Stateful Multi-Turn Chat**: implemented with server-side `chat_sessions` / `chat_messages` tables (last 6 messages sent to the agent per question).
  - Natural follow-up questions (*"And what are the exceptions to that rule?"* or *"Who approves it?"*) are rewritten using the session history.
  - Future option: LangGraph's `PostgresSaver` checkpointer if the graph needs durable step-level state.
- [ ] **Chat Session History Sidebar**:
  - Store and resume past chat threads grouped by date.

---

## 3. Advanced Retrieval & Document Ingestion
- [ ] **Live Document Connectors**:
  - Direct connectors for Google Drive, Notion, Confluence, Jira, and Slack.
  - Automatic scheduled re-indexing when documents are edited at their source.
- [ ] **Hybrid Search (Sparse + Dense)**:
  - Combine PostgreSQL full-text search (`tsvector` with BM25 ranking) alongside `pgvector` cosine similarity for optimal keyword + semantic retrieval.
- [ ] **Multi-Format Ingestion**:
  - Native parsing for PDF, DOCX, CSV, and PPTX with optical character recognition (OCR) for scanned policies.

---

## 4. Guardrails & Compliance Auditing
- [ ] **Automated PII Masking**:
  - Real-time scrubbing of employee personal phone numbers, home addresses, and bank accounts in generated responses.
- [ ] **Admin Audit Dashboard**:
  - Visual charts showing query frequency by department, failed access attempts (security alerts), and average response latency.
- [ ] **Feedback & Thumbs Up/Down Rating**:
  - Allow employees to rate answer accuracy, recording feedback in the audit log for model alignment.
