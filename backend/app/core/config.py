import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5435/knowledge_assistant"
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "gemini")
    GEMINI_API_KEY: Optional[str] = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    OPENAI_API_KEY: Optional[str] = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIM: int = 1536
    RERANKER_MODEL: str = "ms-marco-TinyBERT-L-2-v2"  # FastRank model
    
    # Supported Google AI models (via Gemini API)
    SUPPORTED_GOOGLE_MODELS: list = [
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-2.5-flash",
        "gemma-4-31b-it",
        "gemma-3-27b-it",
        "gemma-2-27b-it",
        "gemma-2-9b-it",
    ]
    
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    MCP_SERVER_HOST: str = "0.0.0.0"
    MCP_SERVER_PORT: int = 8005
    
    LOG_LEVEL: str = "INFO"


settings = Settings()
