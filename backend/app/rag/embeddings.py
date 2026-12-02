import os
import re
import time
import math
import hashlib
import logging
import threading
from collections import deque
from typing import List
from app.core.config import settings

logger = logging.getLogger(__name__)

EMBED_ITEMS_PER_MINUTE = 90      # texts embedded per rolling 60s; the free tier allows 100
_embed_recent = deque()          # (monotonic time, number of texts) for calls in the last 60s
_embed_lock = threading.Lock()

class EmbeddingError(RuntimeError):
    """Gemini is configured but embeddings could not be computed (for example the quota is still exhausted)."""


EMBED_MAX_RETRIES = 3            # extra attempts after a rate-limit (429) response
EMBED_DEFAULT_WAIT_SECONDS = 40  # used when the error does not say how long to wait
EMBED_MAX_WAIT_SECONDS = 90      # never sleep longer than this between attempts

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


def _wait_for_quota(items: int) -> None:
    """Pause until embedding `items` more texts keeps this process under the per-minute quota."""
    with _embed_lock:
        while True:
            now = time.monotonic()
            while _embed_recent and now - _embed_recent[0][0] >= 60:
                _embed_recent.popleft()
            used = sum(n for _, n in _embed_recent)
            if used + items <= EMBED_ITEMS_PER_MINUTE or not _embed_recent:
                break
            wait = 60 - (now - _embed_recent[0][0])
            logger.info(
                f"Embedding quota: {used}/{EMBED_ITEMS_PER_MINUTE} texts used in the last minute. "
                f"Waiting {wait:.0f}s before embedding {items} more."
            )
            time.sleep(wait)
        _embed_recent.append((time.monotonic(), items))


def _is_rate_limited(error: Exception) -> bool:
    """True when the Gemini API rejected the call because the per-minute quota was exceeded."""
    return getattr(error, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(error)


def _retry_delay_seconds(error: Exception) -> float:
    """Seconds the API asked us to wait (for example 'Please retry in 39.1s'), else a default."""
    match = re.search(r"retry in ([\d.]+)s", str(error)) or re.search(r"'retryDelay': '(\d+)s'", str(error))
    wait = float(match.group(1)) + 1 if match else EMBED_DEFAULT_WAIT_SECONDS
    return min(wait, EMBED_MAX_WAIT_SECONDS)


def _embed_with_retry(client, **kwargs):
    """Call embed_content, waiting and retrying when the per-minute quota is exceeded (429)."""
    for attempt in range(EMBED_MAX_RETRIES + 1):
        try:
            return client.models.embed_content(**kwargs)
        except Exception as e:
            if not _is_rate_limited(e) or attempt == EMBED_MAX_RETRIES:
                raise
            wait = _retry_delay_seconds(e)
            logger.warning(
                f"Gemini embedding rate limit hit (attempt {attempt + 1}/{EMBED_MAX_RETRIES + 1}). "
                f"Waiting {wait:.0f}s before retrying."
            )
            time.sleep(wait)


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
            _wait_for_quota(1)
            res = _embed_with_retry(
                g_client,
                model="gemini-embedding-001",
                contents=text,
                config=types.EmbedContentConfig(output_dimensionality=settings.EMBEDDING_DIM),
            )
            if hasattr(res, "embeddings") and res.embeddings:
                return list(res.embeddings[0].values)
            raise EmbeddingError("Gemini returned no embedding for the query.")
        except EmbeddingError:
            raise
        except Exception as e:
            # A Gemini key is configured, so never substitute fake vectors: they match nothing.
            logger.error(f"Gemini embedding error: {e}")
            raise EmbeddingError(f"Gemini could not embed the query: {e}") from e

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
                _wait_for_quota(len(chunk))
                res = _embed_with_retry(
                    g_client,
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
            raise EmbeddingError(
                f"Gemini returned {len(all_embeddings)} embeddings for {len(texts)} texts."
            )
        except EmbeddingError:
            raise
        except Exception as e:
            # A Gemini key is configured, so never store fake vectors: they would make these texts unsearchable.
            logger.error(f"Gemini batch embedding error: {e}")
            raise EmbeddingError(f"Gemini could not embed {len(texts)} texts: {e}") from e

    # 2. Try OpenAI embeddings
    o_client = _get_openai_client()
    if o_client:
        try:
            return o_client.embed_documents(texts)
        except Exception as e:
            logger.error(f"OpenAI batch embedding error: {e}.")

    # 3. Fallback deterministic embeddings
    return [_mock_embedding(t, settings.EMBEDDING_DIM) for t in texts]
