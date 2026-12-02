from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, Float, JSON
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from app.core.database import Base
from app.core.config import settings


class APIKey(Base):
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    key_hash = Column(String(64), unique=True, index=True, nullable=False)
    key_prefix = Column(String(16), nullable=False)
    team = Column(String(50), nullable=False, index=True)  # hr, finance, engineering, all
    user_name = Column(String(100), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(100), primary_key=True, index=True)  # slug/id
    title = Column(String(255), nullable=False)
    team = Column(String(50), nullable=False, index=True)  # hr, finance, engineering, all
    version = Column(String(20), default="1.0", nullable=False)
    created_date = Column(String(50), nullable=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    sections = relationship("DocumentSection", back_populates="document", cascade="all, delete-orphan")


class DocumentSection(Base):
    __tablename__ = "document_sections"

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(String(100), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    section_title = Column(String(255), nullable=False)
    section_index = Column(Integer, default=0, nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(settings.EMBEDDING_DIM), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document = relationship("Document", back_populates="sections")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    team = Column(String(50), nullable=False, index=True)
    user_name = Column(String(100), nullable=False)
    tool = Column(String(100), nullable=False, index=True)
    query = Column(Text, nullable=False)
    outcome = Column(String(50), nullable=False)  # SUCCESS, REFUSED, NOT_FOUND, ERROR, UNAUTHORIZED
    execution_time_ms = Column(Float, default=0.0)
    details = Column(Text, nullable=True)


class AgentConfig(Base):
    __tablename__ = "agent_configs"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False, default="Secure Knowledge Assistant")
    description = Column(Text, nullable=False, default="Server-side access control with pgvector & citation grounding")
    model_name = Column(String(100), nullable=False, default="gpt-4o-mini")
    system_prompt = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ChatSession(Base):
    """A conversation thread owned by exactly one API key (and therefore one team)."""
    __tablename__ = "chat_sessions"

    id = Column(String(36), primary_key=True)  # uuid4 string
    api_key_id = Column(Integer, ForeignKey("api_keys.id", ondelete="CASCADE"), nullable=False, index=True)
    team = Column(String(50), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    messages = relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(10), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    outcome = Column(String(50), nullable=True)  # assistant messages only
    citations = Column(JSON, nullable=True)  # assistant messages only
    rewritten_query = Column(Text, nullable=True)  # assistant messages only
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session = relationship("ChatSession", back_populates="messages")


def get_or_create_agent_config(db) -> AgentConfig:
    config = db.query(AgentConfig).filter(AgentConfig.id == 1).first()
    if not config:
        from app.graph.prompts import SYSTEM_INSTRUCTION
        active_model = settings.GEMINI_MODEL if settings.GEMINI_API_KEY else (settings.OPENAI_MODEL or "gpt-4o-mini")
        config = AgentConfig(
            id=1,
            title="Secure Knowledge Assistant",
            description="Server-side access control with pgvector & citation grounding",
            model_name=active_model,
            system_prompt=SYSTEM_INSTRUCTION,
        )
        db.add(config)
        db.commit()
        db.refresh(config)
    return config
