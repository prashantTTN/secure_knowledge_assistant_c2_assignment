import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.database import init_db
from app.api.routes import router

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("secure_knowledge_assistant")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing Secure Knowledge Assistant database and models...")
    try:
        init_db()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.warning(f"Database initialization warning (will retry on connection): {e}")
    yield
    logger.info("Shutting down Secure Knowledge Assistant...")


app = FastAPI(
    title="Secure Knowledge Assistant API",
    description=(
        "Enterprise document assistant with strict server-side RBAC access control, "
        "LangGraph query routing and self-correction, pgvector similarity search, and MCP integration."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Enable CORS for frontend applications
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


@app.get("/")
def root():
    return {
        "service": "Secure Knowledge Assistant API",
        "docs_url": "/docs",
        "endpoints": {
            "ask": "POST /api/ask",
            "sources": "GET /api/sources",
            "audit_logs": "GET /api/audit-logs",
            "config": "GET /api/config",
        },
    }
