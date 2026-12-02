from datetime import datetime
from pydantic import BaseModel, Field
from typing import List, Optional


class AskRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000, description="The employee's question")
    session_id: Optional[str] = Field(None, max_length=36, description="Existing chat session; omit to start a new one")


class Citation(BaseModel):
    document_id: str
    document_title: str
    section_title: str
    version: str
    snippet: str


class AskResponse(BaseModel):
    query: str
    answer: str
    citations: List[Citation] = []
    rewritten_query: Optional[str] = None
    outcome: str = "SUCCESS"  # SUCCESS, REFUSED, NOT_FOUND
    team: str
    session_id: Optional[str] = None


class ChatMessageResponse(BaseModel):
    role: str  # user | assistant
    content: str
    citations: List[Citation] = []
    rewritten_query: Optional[str] = None
    outcome: Optional[str] = None
    created_at: datetime


class ChatSessionResponse(BaseModel):
    session_id: str
    messages: List[ChatMessageResponse] = []


class ChatSessionSummary(BaseModel):
    session_id: str
    title: str  # first question asked in the session
    updated_at: datetime


class DocumentMetadata(BaseModel):
    id: str
    title: str
    team: str
    version: str
    created_date: Optional[str] = None
    sections_count: int = 0


class DocumentSectionResponse(BaseModel):
    document_id: str
    document_title: str
    section_title: str
    content: str
    version: str


class AuditLogResponse(BaseModel):
    id: int
    timestamp: datetime
    team: str
    user_name: str
    tool: str
    query: str
    outcome: str
    execution_time_ms: float
    details: Optional[str] = None


class IngestRequest(BaseModel):
    title: str
    team: str
    version: str = "1.0"
    content: str  # Markdown text containing ## Sections
    created_date: Optional[str] = None
    description: Optional[str] = None


class AgentConfigResponse(BaseModel):
    title: str
    description: str
    model_name: str
    system_prompt: str
    updated_at: Optional[datetime] = None


class AgentConfigUpdate(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    description: str = Field(..., min_length=2, max_length=1000)
    model_name: str = Field(..., min_length=2, max_length=100)
    system_prompt: str = Field(..., min_length=10)
