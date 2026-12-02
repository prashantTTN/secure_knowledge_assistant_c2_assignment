#!/usr/bin/env bash
# ==============================================================================
# Secure Knowledge Assistant - Startup Script
# ==============================================================================

set -e

# Change directory to project root
cd "$(dirname "$0")"

echo "============================================================"
echo "🛡️  Secure Knowledge Assistant - Starting Up"
echo "============================================================"

# 1. Check Docker installation
if ! command -v docker &> /dev/null; then
    echo "❌ Error: Docker is not installed or not in PATH."
    echo "Please install Docker from https://www.docker.com and try again."
    exit 1
fi

# 2. Check Docker daemon running
if ! docker info &> /dev/null; then
    echo "❌ Error: Docker daemon is not running."
    echo "Please start Docker Desktop and run ./start.sh again."
    exit 1
fi

# 3. Ensure .env exists
if [ ! -f ".env" ]; then
    echo "📝 .env not found. Creating from .env.example..."
    cp .env.example .env
    echo "⚠️  Please remember to add your OPENAI_API_KEY to .env if you wish to use cloud models."
else
    echo "✅ .env file detected."
fi

# 4. Optional: Install local dependencies if running inside a virtualenv
if [ -n "$VIRTUAL_ENV" ]; then
    echo "📦 Virtual environment detected ($VIRTUAL_ENV). Installing/verifying local requirements..."
    pip install -q -r requirements.txt || true
fi

# 5. Build and launch Docker Compose services
echo ""
echo "🚀 Building and starting Docker services (Postgres + pgvector, Backend, Frontend, pgAdmin)..."
docker compose up --build -d

echo ""
echo "⏳ Waiting for database and services to become healthy..."
sleep 4

echo ""
echo "============================================================"
echo "🎉 Secure Knowledge Assistant is LIVE!"
echo "============================================================"
echo ""
echo "  🌐 React Web UI:           http://localhost:3000"
echo "  📑 API & Swagger Docs:      http://localhost:8000/docs"
echo "  🐘 pgAdmin Web Console:     http://localhost:5055"
echo "     ↳ Email:    admin@admin.com"
echo "     ↳ Password: admin"
echo "     ↳ Auto-connected to 'knowledge_assistant' DB"
echo "  🛠️  MCP Server Endpoint:    http://localhost:8005/mcp"
echo "  🗄️  PostgreSQL 17 Direct:   localhost:5435 (DB: knowledge_assistant)"
echo ""
echo "============================================================"
echo "📋 Test API Keys (Switch in UI or via X-API-Key header):"
echo "  • HR:       hr_key       (hr + all documents)"
echo "  • Finance:  finance_key  (finance + all documents)"
echo "  • General:  general_key  (all documents only)"
echo "============================================================"
echo ""
echo "💡 To view container logs in real-time:"
echo "   docker compose logs -f"
echo ""
echo "💡 To stop all services:"
echo "   docker compose down"
echo "============================================================"
