import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

_ranker = None


def _get_ranker():
    global _ranker
    if _ranker is None:
        try:
            from flashrank import Ranker
            # Uses default lightweight model: ms-marco-TinyBERT-L-2-v2
            _ranker = Ranker()
            logger.info("FlashRank Ranker initialized successfully.")
        except Exception as e:
            logger.warning(f"FlashRank could not be initialized ({e}). Using cosine fallback.")
            _ranker = None
    return _ranker


def rerank(query: str, items: List[Dict[str, Any]], top_n: int = 5) -> List[Dict[str, Any]]:
    """
    Reranks a list of candidate chunks against the user query.
    Each item must contain 'content' and metadata fields.
    """
    if not items:
        return []
        
    ranker = _get_ranker()
    if ranker is None or len(items) <= 1:
        return items[:top_n]
        
    try:
        from flashrank import RerankRequest
        passages = [
            {"id": idx, "text": f"{item.get('section_title', '')}\n{item.get('content', '')}"}
            for idx, item in enumerate(items)
        ]
        
        rerank_request = RerankRequest(query=query, passages=passages)
        results = ranker.rerank(rerank_request)
        
        # Sort items based on reranker results
        reranked_items = []
        for r in results:
            orig_idx = r["id"]
            item = items[orig_idx].copy()
            item["rerank_score"] = float(r.get("score", 0.0))
            reranked_items.append(item)
            
        return reranked_items[:top_n]
    except Exception as e:
        logger.warning(f"Reranking failed: {e}. Returning original candidates.")
        return items[:top_n]
