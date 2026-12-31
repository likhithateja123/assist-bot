"""Hybrid RAG & Anti-Hallucination Grounding Engine.

Pipeline:
1. Embed user query via tenant's BYOK LLMRouter.
2. Call PostgreSQL RPC `hybrid_match_documents` (pgvector HNSW + tsvector RRF, golden_qa boost).
3. Evaluate retrieval confidence against tenant's `similarity_threshold`.
4. If below threshold: return platform's fallback refusal message & log to `knowledge_gaps`.
5. Otherwise: construct strict grounding system prompt requiring inline citations `(url)`,
   stream or generate response, persist message, and return citations + confidence score.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import format_pgvector
from app.services.llm_router import LLMRouter

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    id: str
    source_type: str
    source_url: Optional[str]
    page_title: Optional[str]
    section_heading: Optional[str]
    content: str
    semantic_score: float
    fts_score: float
    rrf_score: float


def build_strict_grounding_prompt(
    system_persona: str,
    fallback_message: str,
    chunks: list[RetrievedChunk],
) -> str:
    """Builds the anti-hallucination system prompt enforcing exclusive reliance on retrieved context."""
    context_blocks: list[str] = []
    for i, c in enumerate(chunks, start=1):
        label = "VERIFIED GOLDEN Q&A (HIGHEST PRIORITY)" if c.source_type == "golden_qa" else f"SOURCE [{i}]"
        title = c.page_title or "Untitled Source"
        url = c.source_url or "internal://knowledge-base"
        heading = f" — {c.section_heading}" if c.section_heading else ""
        context_blocks.append(
            f"<{label} title=\"{title}{heading}\" url=\"{url}\" score=\"{c.semantic_score:.3f}\">\n"
            f"{c.content}\n"
            f"</{label.split()[0]}>"
        )
    context_text = "\n\n".join(context_blocks)

    return f"""{system_persona}

### STRICT GROUNDING & ANTI-HALLUCINATION RULES
1. Answer the user's question **EXCLUSIVELY** using the facts inside the <CONTEXT> section below.
2. If a **VERIFIED GOLDEN Q&A** directly answers the question, treat it as the authoritative ground truth.
3. For every factual claim in your answer, include a clickable markdown source citation using the source URL in parentheses, for example: `([Source Title](https://example.com/page))` or `(https://example.com/page)`.
4. Do NOT fabricate URLs, prices, policies, steps, API names, or facts not explicitly supported by <CONTEXT>.
5. If <CONTEXT> does not contain enough verified information to accurately answer the question, respond **exactly** with this refusal message:
"{fallback_message}"

<CONTEXT>
{context_text}
</CONTEXT>"""


def format_citations(chunks: list[RetrievedChunk], max_citations: int = 4) -> list[dict[str, Any]]:
    seen: set[str] = set()
    citations: list[dict[str, Any]] = []
    for c in chunks:
        key = f"{c.source_url or ''}|{c.page_title or ''}"
        if key in seen:
            continue
        seen.add(key)
        snippet = c.content.replace("\n", " ")[:180].strip()
        citations.append(
            {
                "url": c.source_url,
                "title": c.page_title or c.section_heading or "Knowledge Source",
                "section_heading": c.section_heading,
                "source_type": c.source_type,
                "score": round(max(0.0, min(1.0, c.semantic_score)), 4),
                "snippet": snippet,
            }
        )
        if len(citations) >= max_citations:
            break
    return citations


async def retrieve_hybrid_context(
    db: AsyncSession,
    router: LLMRouter,
    platform_id: str,
    query: str,
    match_count: int = 8,
) -> list[RetrievedChunk]:
    query_vec = (await router.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]
    vec_literal = format_pgvector(query_vec)

    res = await db.execute(
        text(
            """
            SELECT id, source_type, source_url, page_title, section_heading,
                   content, semantic_score, fts_score, rrf_score
            FROM public.hybrid_match_documents(
                CAST(:pid AS UUID),
                :qtext,
                CAST(:qemb AS vector),
                :mcount
            )
            """
        ),
        {
            "pid": platform_id,
            "qtext": query,
            "qemb": vec_literal,
            "mcount": match_count,
        },
    )
    rows = res.mappings().all()
    return [
        RetrievedChunk(
            id=str(r["id"]),
            source_type=r["source_type"],
            source_url=r["source_url"],
            page_title=r["page_title"],
            section_heading=r["section_heading"],
            content=r["content"],
            semantic_score=float(r["semantic_score"] or 0.0),
            fts_score=float(r["fts_score"] or 0.0),
            rrf_score=float(r["rrf_score"] or 0.0),
        )
        for r in rows
    ]


async def _ensure_conversation(
    db: AsyncSession,
    platform_id: str,
    conversation_id: Optional[str],
    visitor_id: Optional[str],
    origin: Optional[str],
) -> str:
    if conversation_id:
        res = await db.execute(
            text("SELECT id FROM public.conversations WHERE id = :cid AND platform_id = :pid"),
            {"cid": conversation_id, "pid": platform_id},
        )
        found = res.scalar_one_or_none()
        if found:
            return str(found)

    res = await db.execute(
        text(
            """
            INSERT INTO public.conversations (platform_id, visitor_id, origin)
            VALUES (:pid, :vid, :origin)
            RETURNING id
            """
        ),
        {"pid": platform_id, "vid": visitor_id, "origin": origin},
    )
    cid = str(res.scalar_one())
    await db.commit()
    return cid


async def _load_recent_history(db: AsyncSession, conversation_id: str, limit: int = 8) -> list[dict[str, str]]:
    res = await db.execute(
        text(
            """
            SELECT role, content
            FROM public.messages
            WHERE conversation_id = :cid AND role IN ('user', 'assistant')
            ORDER BY created_at DESC
            LIMIT :lim
            """
        ),
        {"cid": conversation_id, "lim": limit},
    )
    rows = list(reversed(res.mappings().all()))
    return [{"role": r["role"], "content": r["content"]} for r in rows]


async def _log_knowledge_gap(
    db: AsyncSession,
    platform_id: str,
    message_id: str,
    query_text: str,
    reason: str,
    top_score: Optional[float],
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO public.knowledge_gaps (platform_id, message_id, query_text, reason, top_score, status)
            VALUES (:pid, :mid, :qtext, :reason, :tscore, 'open')
            """
        ),
        {
            "pid": platform_id,
            "mid": message_id,
            "qtext": query_text,
            "reason": reason,
            "tscore": top_score,
        },
    )


async def stream_rag_chat(
    db: AsyncSession,
    platform: dict[str, Any],
    user_message: str,
    conversation_id: Optional[str] = None,
    visitor_id: Optional[str] = None,
    origin: Optional[str] = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Executes the full Hybrid RAG pipeline and yields SSE-ready dict events.

    Events emitted:
      - {"event": "start", "data": {"conversation_id": ...}}
      - {"event": "token", "data": {"text": ...}}
      - {"event": "done", "data": {"conversation_id", "message_id", "citations", "confidence_score", "is_fallback", ...}}
    """
    t0 = time.perf_counter()
    platform_id = str(platform["id"])
    threshold = float(platform.get("similarity_threshold") or 0.35)
    fallback_msg = platform.get("fallback_message") or (
        "I don't have enough verified information from this platform to answer that. Would you like to contact support?"
    )

    conv_id = await _ensure_conversation(db, platform_id, conversation_id, visitor_id, origin)
    yield {"event": "start", "data": {"conversation_id": conv_id}}

    # Save user message
    await db.execute(
        text(
            """
            INSERT INTO public.messages (conversation_id, platform_id, role, content)
            VALUES (:cid, :pid, 'user', :content)
            """
        ),
        {"cid": conv_id, "pid": platform_id, "content": user_message},
    )
    await db.commit()

    router = await LLMRouter.for_platform(db, platform_id)

    # Retrieve hybrid context
    chunks = await retrieve_hybrid_context(db, router, platform_id, user_message, match_count=8)
    top_score = max((c.semantic_score for c in chunks), default=0.0)
    # Keep chunks above threshold or golden_qa with reasonable score
    relevant_chunks = [
        c for c in chunks if c.semantic_score >= threshold or (c.source_type == "golden_qa" and c.semantic_score >= threshold * 0.75)
    ]

    # Case 1: Insufficient confidence -> Refuse & auto-log knowledge gap
    if not relevant_chunks:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        yield {"event": "token", "data": {"text": fallback_msg}}

        msg_res = await db.execute(
            text(
                """
                INSERT INTO public.messages (
                    conversation_id, platform_id, role, content, citations,
                    confidence_score, is_fallback, latency_ms
                )
                VALUES (:cid, :pid, 'assistant', :content, '[]'::JSONB, :score, TRUE, :lat)
                RETURNING id
                """
            ),
            {
                "cid": conv_id,
                "pid": platform_id,
                "content": fallback_msg,
                "score": round(top_score, 4),
                "lat": latency_ms,
            },
        )
        msg_id = str(msg_res.scalar_one())
        await _log_knowledge_gap(db, platform_id, msg_id, user_message, "low_confidence", round(top_score, 4))
        await db.commit()

        yield {
            "event": "done",
            "data": {
                "conversation_id": conv_id,
                "message_id": msg_id,
                "answer": fallback_msg,
                "citations": [],
                "confidence_score": round(top_score, 4),
                "is_fallback": True,
                "provider_used": None,
                "model_used": None,
                "latency_ms": latency_ms,
            },
        }
        return

    # Case 2: Grounded generation with streaming + citations
    history = await _load_recent_history(db, conv_id, limit=8)
    system_prompt = build_strict_grounding_prompt(
        system_persona=platform.get("system_persona") or "You are a helpful assistant.",
        fallback_message=fallback_msg,
        chunks=relevant_chunks[:6],
    )
    citations = format_citations(relevant_chunks[:6])

    answer_parts: list[str] = []
    provider_used: Optional[str] = None
    model_used: Optional[str] = None

    async for ev in router.stream(system_prompt, history, temperature=0.1, max_tokens=1024):
        if ev["type"] == "meta":
            provider_used = ev["provider"]
            model_used = ev["model"]
        elif ev["type"] == "token":
            tok = ev["text"]
            answer_parts.append(tok)
            yield {"event": "token", "data": {"text": tok}}

    final_answer = "".join(answer_parts).strip()
    is_fallback = fallback_msg.strip().lower()[:60] in final_answer.lower()
    latency_ms = int((time.perf_counter() - t0) * 1000)

    msg_res = await db.execute(
        text(
            """
            INSERT INTO public.messages (
                conversation_id, platform_id, role, content, citations,
                confidence_score, is_fallback, provider_used, model_used, latency_ms
            )
            VALUES (
                :cid, :pid, 'assistant', :content, CAST(:cits AS JSONB),
                :score, :is_fb, :prov, :model, :lat
            )
            RETURNING id
            """
        ),
        {
            "cid": conv_id,
            "pid": platform_id,
            "content": final_answer,
            "cits": json.dumps([] if is_fallback else citations),
            "score": round(top_score, 4),
            "is_fb": is_fallback,
            "prov": provider_used,
            "model": model_used,
            "lat": latency_ms,
        },
    )
    msg_id = str(msg_res.scalar_one())

    if is_fallback:
        await _log_knowledge_gap(db, platform_id, msg_id, user_message, "fallback_refusal", round(top_score, 4))

    await db.commit()

    yield {
        "event": "done",
        "data": {
            "conversation_id": conv_id,
            "message_id": msg_id,
            "answer": final_answer,
            "citations": [] if is_fallback else citations,
            "confidence_score": round(top_score, 4),
            "is_fallback": is_fallback,
            "provider_used": provider_used,
            "model_used": model_used,
            "latency_ms": latency_ms,
        },
    }
