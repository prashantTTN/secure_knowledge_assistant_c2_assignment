import os
import math
import hashlib
import logging
from typing import List
from app.core.config import settings

logger = logging.getLogger(__name__)

_gemini_client = None
_openai_client = None


def _get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        if settings.GEMINI_API_KEY and not settings.GEMINI_API_KEY.startswith("your_"):
            try:
                from google import genai
                _gemini_client = genai.Client(api_key=settings.GEMINI_API_KEY)
                logger.info("Google GenAI client initialized for embeddings.")
            except Exception as e:
                logger.warning(f"Failed to initialize Google GenAI embeddings: {e}")
                _gemini_client = None
    return _gemini_client


def _get_openai_client():
    global _openai_client
    if _openai_client is None:
        if settings.OPENAI_API_KEY and not settings.OPENAI_API_KEY.startswith("your_"):
            try:
                from langchain_openai import OpenAIEmbeddings
                _openai_client = OpenAIEmbeddings(
                    model=settings.EMBEDDING_MODEL,
                    api_key=settings.OPENAI_API_KEY,
                )
                logger.info(f"OpenAIEmbeddings initialized with model {settings.EMBEDDING_MODEL}")
            except Exception as e:
                logger.warning(f"Failed to initialize OpenAIEmbeddings: {e}")
                _openai_client = None
    return _openai_client


def _mock_embedding(text: str, dim: int = 1536) -> List[float]:
    """Generate a deterministic pseudo-random unit vector based on text hash for offline testing."""
    vec = [0.0] * dim
    words = text.lower().split()
    if not words:
        words = ["empty"]
    for word in words:
        h = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16)
        index = h % dim
        val = ((h >> 8) % 1000) / 1000.0 - 0.5
        vec[index] += val
    
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    else:
        vec[0] = 1.0
    return vec


def get_embedding(text: str) -> List[float]:
    """Get embedding vector for a single text using Gemini or OpenAI."""
    # 1. Try Google Gemini embedding
    g_client = _get_gemini_client()
    if g_client:
        try:
            from google.genai import types
            res = g_client.models.embed_content(
                model="gemini-embedding-001",
                contents=text,
                config=types.EmbedContentConfig(output_dimensionality=settings.EMBEDDING_DIM),
            )
            if hasattr(res, "embeddings") and res.embeddings:
                return list(res.embeddings[0].values)
        except Exception as e:
            logger.error(f"Gemini embedding error: {e}. Checking fallback.")

    # 2. Try OpenAI embedding
    o_client = _get_openai_client()
    if o_client:
        try:
            return o_client.embed_query(text)
        except Exception as e:
            logger.error(f"OpenAI embedding error: {e}.")

    # 3. Fallback deterministic embedding
    return _mock_embedding(text, settings.EMBEDDING_DIM)


def get_embeddings(texts: List[str]) -> List[List[float]]:
    """Get embeddings for a batch of texts using Gemini or OpenAI."""
    if not texts:
        return []

    # 1. Try Google Gemini embeddings
    g_client = _get_gemini_client()
    if g_client:
        try:
            from google.genai import types
            all_embeddings = []
            batch_size = 40  # Gemini batch limit is 100
            for i in range(0, len(texts), batch_size):
                chunk = texts[i:i + batch_size]
                res = g_client.models.embed_content(
                    model="gemini-embedding-001",
                    contents=chunk,
                    config=types.EmbedContentConfig(output_dimensionality=settings.EMBEDDING_DIM),
                )
                if hasattr(res, "embeddings"):
                    all_embeddings.extend([list(e.values) for e in res.embeddings])
                else:
                    break
            if len(all_embeddings) == len(texts):
                return all_embeddings
        except Exception as e:
            logger.error(f"Gemini batch embedding error: {e}. Falling back to single/offline.")

    # 2. Try OpenAI embeddings
    o_client = _get_openai_client()
    if o_client:
        try:
            return o_client.embed_documents(texts)
        except Exception as e:
            logger.error(f"OpenAI batch embedding error: {e}.")

    # 3. Fallback deterministic embeddings
    return [_mock_embedding(t, settings.EMBEDDING_DIM) for t in texts]
