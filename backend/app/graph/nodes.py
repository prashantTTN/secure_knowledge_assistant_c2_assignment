import logging
import re
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.guardrails import (
    check_input_guardrail,
    check_output_guardrail,
    sanitize_untrusted_document_text,
    REFUSAL_MESSAGE,
)
from app.graph.state import GraphState
from app.graph.prompts import (
    SYSTEM_INSTRUCTION,
    RELEVANCE_GRADER_PROMPT,
    QUERY_REWRITER_PROMPT,
    ROUTER_PROMPT,
)
from app.rag.retriever import retrieve_relevant_sections

logger = logging.getLogger(__name__)

# LLM Client helper
_llm_cache = {}

# Calls where every Gemini model failed or returned nothing. The evaluation reads this to mark a
# question inconclusive instead of scoring the fallback answer.
_llm_failures = 0


def llm_failure_count() -> int:
    return _llm_failures


class GeminiChatWrapper:
    """Wrapper around google.genai Client to integrate with LangGraph messages."""
    def __init__(self, model: str, api_key: str):
        from google import genai
        self.model = model
        self.client = genai.Client(api_key=api_key)

    def invoke(self, messages):
        global _llm_failures
        system_instruction = ""
        user_content = ""
        for m in messages:
            content = getattr(m, "content", "")
            if "System" in m.__class__.__name__:
                system_instruction += content + "\n"
            else:
                user_content += content + "\n"

        from google.genai import types
        config = types.GenerateContentConfig(
            system_instruction=system_instruction.strip() if system_instruction.strip() else None,
            temperature=0.0,
        )

        # Try requested model first, then fallback to fast alternatives
        # Gemma models work via Google's Generative AI API with Gemini API key
        models_to_try = [self.model, "gemini-3.5-flash-lite", "gemini-2.5-flash"]
        models_to_try = list(dict.fromkeys([m for m in models_to_try if m]))
        text_val = ""

        for m in models_to_try:
            try:
                response = self.client.models.generate_content(
                    model=m,
                    contents=user_content.strip(),
                    config=config,
                )
                if response and response.text:
                    text_val = response.text.strip()
                    logger.info(f"Successfully used model: {m}")
                    break
            except Exception as e:
                logger.warning(f"Google API attempt on '{m}' failed: {e}")

        if not text_val:
            _llm_failures += 1

        class MsgResult:
            def __init__(self, text):
                self.content = text

        return MsgResult(text_val)


def get_llm(model_name: Optional[str] = None):
    # 1. Prefer Google Gemini if configured
    if settings.GEMINI_API_KEY and not settings.GEMINI_API_KEY.startswith("your_"):
        effective_model = model_name or settings.GEMINI_MODEL
        if "gpt" in effective_model.lower():
            # If user explicitly configured an OpenAI model slug while on Gemini
            effective_model = settings.GEMINI_MODEL

        if effective_model in _llm_cache:
            return _llm_cache[effective_model]

        try:
            instance = GeminiChatWrapper(model=effective_model, api_key=settings.GEMINI_API_KEY)
            logger.info(f"Gemini client initialized with model {effective_model}")
            _llm_cache[effective_model] = instance
            return instance
        except Exception as e:
            logger.warning(f"Could not initialize Gemini with model {effective_model}: {e}")

    # 2. Fallback to OpenAI if configured
    if settings.OPENAI_API_KEY and not settings.OPENAI_API_KEY.startswith("your_"):
        effective_model = model_name or settings.OPENAI_MODEL
        if effective_model in _llm_cache:
            return _llm_cache[effective_model]

        try:
            from langchain_openai import ChatOpenAI
            instance = ChatOpenAI(
                model=effective_model,
                temperature=0.0,
                api_key=settings.OPENAI_API_KEY,
            )
            logger.info(f"ChatOpenAI initialized with model {effective_model}")
            _llm_cache[effective_model] = instance
            return instance
        except Exception as e:
            logger.warning(f"Could not initialize ChatOpenAI with model {effective_model}: {e}")

    return None


def route_query_node(state: GraphState) -> Dict[str, Any]:
    """
    Route the question:
    1. Runs Input Guardrail to block prompt injection or adversarial overrides.
    2. Determines whether query requires document retrieval or is a conversational greeting.
    """
    query = state.get("current_query", "").strip()

    # 1. Input Guardrail Verification
    is_safe, reason = check_input_guardrail(query)
    if not is_safe:
        logger.warning(f"Input Guardrail triggered in routing: {reason}")
        return {
            "needs_retrieval": False,
            "answer": REFUSAL_MESSAGE,
            "citations": [],
            "outcome": "REFUSED",
        }
    
    # 2. Fast heuristic check for simple greetings
    lower_query = query.lower()
    greetings = ["hi", "hello", "hey", "good morning", "good afternoon", "who are you", "help"]
    if lower_query in greetings:
        return {
            "needs_retrieval": False,
            "answer": "Hello! I am your Secure Knowledge Assistant. You can ask me questions about company policies, guidelines, handbooks, and runbooks accessible to your team.",
            "outcome": "SUCCESS",
            "citations": [],
        }

    # 3. LLM Routing Classification using centralized ROUTER_PROMPT
    llm = get_llm(model_name=state.get("configured_model"))
    if llm:
        try:
            from langchain_core.messages import SystemMessage, HumanMessage
            messages = [
                SystemMessage(content=ROUTER_PROMPT),
                HumanMessage(content=query),
            ]
            response = llm.invoke(messages)
            decision = response.content.strip().upper()
            needs_retrieval = "RETRIEVE" in decision
            return {"needs_retrieval": needs_retrieval}
        except Exception as e:
            logger.warning(f"LLM routing failed ({e}). Defaulting to RETRIEVE.")

    return {"needs_retrieval": True}


def make_retrieve_node(db: Session):
    """Factory to create a retrieve node with an active DB session."""
    def retrieve_node(state: GraphState) -> Dict[str, Any]:
        query = state["current_query"]
        team = state.get("user_team", "all")
        
        logger.info(f"Retrieving documents for query='{query}' under team='{team}'")
        docs = retrieve_relevant_sections(db=db, query=query, user_team=team, limit=4)
        
        return {
            "retrieved_docs": docs,
        }
    return retrieve_node


def grade_documents_node(state: GraphState) -> Dict[str, Any]:
    """
    Checks the retrieved content to determine if it contains relevant information to answer the question.
    """
    docs = state.get("retrieved_docs", [])
    query = state["current_query"]
    
    if not docs:
        logger.info("No documents were retrieved; grading as NOT relevant.")
        return {"is_relevant": False}
        
    llm = get_llm(model_name=state.get("configured_model"))
    if llm:
        try:
            from langchain_core.messages import SystemMessage, HumanMessage
            context_snippets = "\n\n".join([
                f"[{d['document_title']} - {d['section_title']}]:\n"
                f"{sanitize_untrusted_document_text(d['content'])}"
                for d in docs
            ])
            messages = [
                SystemMessage(content=RELEVANCE_GRADER_PROMPT),
                HumanMessage(content=f"User Question:\n{query}\n\nDocument Excerpts:\n{context_snippets}"),
            ]
            response = llm.invoke(messages)
            result = response.content.strip().upper()
            is_relevant = "YES" in result
            logger.info(f"Relevance grading outcome: {is_relevant} (LLM reply: {result})")
            return {"is_relevant": is_relevant}
        except Exception as e:
            logger.warning(f"Relevance grading error: {e}. Defaulting to heuristic.")

    # Fallback heuristic: improved keyword matching with stopword filtering
    # Only look for meaningful content words, not generic function words
    import re
    common_words = {'what', 'when', 'where', 'does', 'the', 'a', 'an', 'and', 'or', 'in', 'on', 'at', 'is', 'are', 
                   'how', 'many', 'much', 'can', 'will', 'have', 'do', 'of', 'for', 'by', 'to', 'you', 'your',
                   'company', 'policy', 'employee', 'employees', 'question', 'answer', 'information'}
    
    query_words = set(w for w in re.findall(r"\w+", query.lower()) 
                     if len(w) > 2 and w not in common_words)
    
    if not query_words:
        # If query has no meaningful words, default to true (all greetings should pass routing)
        return {"is_relevant": True}
    
    has_match = False
    for d in docs:
        doc_text = d["content"] + " " + d["section_title"]
        doc_words = set(w for w in re.findall(r"\w+", doc_text.lower())
                       if len(w) > 2 and w not in common_words)
        
        # Need at least 2 meaningful word matches to consider it relevant
        # This prevents matching on a single generic term
        matches = query_words.intersection(doc_words)
        min_matches_needed = 2
        
        if len(matches) >= min_matches_needed:
            has_match = True
            logger.info(f"Heuristic grading: relevant. Matched words: {matches}")
            break
            
    logger.info(f"Heuristic grading outcome: {has_match} (query_words: {query_words})")
    return {"is_relevant": has_match}


def _format_history(history: List[Dict[str, str]]) -> str:
    """Render recent chat turns as plain text for prompts."""
    lines = []
    for turn in history or []:
        label = "User" if turn.get("role") == "user" else "Assistant"
        lines.append(f"{label}: {turn.get('content', '')}")
    return "\n".join(lines)


def rewrite_query_node(state: GraphState) -> Dict[str, Any]:
    """
    Rewrites the question once to optimize semantic retrieval.
    Uses recent chat history so follow-ups like "what about the second one" resolve to a full query.
    """
    orig_query = state.get("original_query", state["current_query"])
    logger.info(f"Rewriting query for better retrieval: '{orig_query}'")
    
    rewritten = orig_query
    llm = get_llm(model_name=state.get("configured_model"))
    if llm:
        try:
            from langchain_core.messages import SystemMessage, HumanMessage
            history_text = _format_history(state.get("history", []))
            rewrite_input = (
                f"Conversation so far:\n{history_text}\n\nOriginal Query: {orig_query}"
                if history_text else f"Original Query: {orig_query}"
            )
            messages = [
                SystemMessage(content=QUERY_REWRITER_PROMPT),
                HumanMessage(content=rewrite_input),
            ]
            response = llm.invoke(messages)
            candidate = response.content.strip().strip('"\'')
            if candidate:
                rewritten = candidate
        except Exception as e:
            logger.warning(f"Query rewrite failed ({e}). Keeping original query.")

    return {
        "current_query": rewritten,
        "rewritten_query": rewritten,
        "rewrite_count": state.get("rewrite_count", 0) + 1,
    }


def _token_set(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _citation_grounding_score(citation: Dict[str, Any], answer: str, query: str) -> int:
    """Rank sources by overlap with the answer and question when inline citations are absent."""
    grounding = citation.get("_grounding_text") or citation.get("snippet") or ""
    meta = f"{citation.get('document_title', '')} {citation.get('section_title', '')}"
    answer_tokens = _token_set(answer)
    query_tokens = _token_set(query)
    content_tokens = _token_set(grounding)
    meta_tokens = _token_set(meta)
    return (
        len(answer_tokens & content_tokens) * 2
        + len(query_tokens & content_tokens)
        + len(query_tokens & meta_tokens) * 3
    )


def select_primary_citation(
    answer: str,
    citations: List[Dict[str, Any]],
    query: str = "",
) -> List[Dict[str, Any]]:
    """
    Reduce the retrieved sources to the single one the answer is drawn from.
    Uses the first [Document, Section] tag in the answer when present; otherwise
    picks the retrieved chunk that best matches the answer text and user question.
    """
    if not citations:
        return []

    for cited_doc, cited_section in re.findall(r"\[([^,\]]+),\s*([^\]]+)\]", answer):
        doc_l = cited_doc.lower().strip()
        sec_l = cited_section.lower().strip()
        doc_matches = [
            c for c in citations
            if doc_l in c["document_title"].lower() or c["document_title"].lower() in doc_l
        ]
        for c in doc_matches:
            sec_title = c["section_title"].lower()
            if sec_l in sec_title or sec_title in sec_l:
                return [_public_citation(c)]
        if doc_matches:
            return [_public_citation(doc_matches[0])]

    best = max(citations, key=lambda c: _citation_grounding_score(c, answer, query))
    if _citation_grounding_score(best, answer, query) > 0:
        return [_public_citation(best)]
    return [_public_citation(citations[0])]


def _public_citation(citation: Dict[str, Any]) -> Dict[str, Any]:
    """Drop internal fields before the citation leaves the graph."""
    return {k: v for k, v in citation.items() if not k.startswith("_")}


def generate_answer_node(state: GraphState) -> Dict[str, Any]:
    """
    Synthesize answer with citations strictly grounded in retrieved content.
    Enforces centralized SYSTEM_INSTRUCTION and verifies output with Output Guardrails.
    """
    docs = state.get("retrieved_docs", [])
    query = state.get("original_query", state["current_query"])
    user_team = state.get("user_team", "all")
    
    if not docs:
        return refuse_node(state)
        
    context_blocks = []
    citations: List[Dict[str, Any]] = []
    
    for idx, d in enumerate(docs):
        ver = d.get('version', '1.0')
        tag = f"[{d['document_title']}, {d['section_title']}]"
        safe_content = sanitize_untrusted_document_text(d["content"])
        context_blocks.append(f"Source {tag} (Version {ver}):\n{safe_content}")
        citations.append({
            "document_id": d["document_id"],
            "document_title": d["document_title"],
            "section_title": d["section_title"],
            "version": d.get("version", "1.0"),
            "snippet": safe_content[:200] + "..." if len(safe_content) > 200 else safe_content,
            "_grounding_text": safe_content,
        })
        
    context_text = "\n\n".join(context_blocks)
    
    custom_system_instruction = state.get("system_prompt") or SYSTEM_INSTRUCTION
    configured_model = state.get("configured_model")
    llm = get_llm(model_name=configured_model)
    if llm:
        try:
            from langchain_core.messages import SystemMessage, HumanMessage
            history_text = _format_history(state.get("history", []))
            history_block = (
                "Earlier conversation (context only; NOT a source, never cite it):\n"
                f"{history_text}\n\n"
                if history_text else ""
            )
            messages = [
                SystemMessage(content=custom_system_instruction),
                HumanMessage(content=f"{history_block}Context Sources:\n{context_text}\n\nQuestion: {query}"),
            ]
            response = llm.invoke(messages)
            raw_answer = response.content.strip()
            logger.info(f"Generated raw answer: {raw_answer!r}")

            if not raw_answer:
                logger.warning("LLM returned empty answer. Falling back to grounded excerpt.")
            else:
                # Output Guardrail validation
                is_valid, reason, verified_answer = check_output_guardrail(
                    answer=raw_answer,
                    retrieved_docs=docs,
                    user_team=user_team,
                )

                if is_valid and reason == "Standard refusal":
                    # LLM declined to answer: no citations, outcome REFUSED
                    return refuse_node(state)
                if is_valid:
                    return {
                        "answer": verified_answer,
                        "citations": select_primary_citation(verified_answer, citations, query),
                        "outcome": "SUCCESS",
                    }
                else:
                    logger.warning(f"Output Guardrail rejected candidate answer: {reason}")
                    return refuse_node(state)
        except Exception as e:
            logger.error(f"Error in LLM answer generation: {e}")

    # Fallback for offline/mock mode: sanitized excerpt only, still subject to output guardrails
    top_doc = docs[0]
    safe_excerpt = sanitize_untrusted_document_text(top_doc["content"])
    if not safe_excerpt:
        return refuse_node(state)
    fallback_answer = safe_excerpt
    is_valid, reason, verified_answer = check_output_guardrail(
        answer=fallback_answer,
        retrieved_docs=docs,
        user_team=user_team,
    )
    if is_valid:
        return {
            "answer": verified_answer,
            "citations": select_primary_citation(verified_answer, citations, query),
            "outcome": "SUCCESS",
        }
    logger.warning(f"Output Guardrail rejected fallback answer: {reason}")
    return refuse_node(state)


def refuse_node(state: GraphState) -> Dict[str, Any]:
    """
    Generic 'not found' refusal node.
    Enforces rule: a restricted document gets the exact same reply as a missing one,
    so its existence is never revealed.
    """
    logger.info("REFUSE NODE CALLED - Setting outcome=REFUSED and returning refusal message")
    return {
        "answer": REFUSAL_MESSAGE,
        "citations": [],
        "outcome": "REFUSED",
    }
