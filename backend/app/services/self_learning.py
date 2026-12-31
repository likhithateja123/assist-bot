"""Continuous RAG Self-Learning Pipeline.

1. Capture user feedback (thumbs up/down + correction note) in `message_feedback`.
2. Automatically enqueue negative feedback into `knowledge_gaps`.
3. Optionally draft an AI-suggested answer for admin review.
4. Promote approved answers immediately to `golden_qa` and index as high-priority vectors.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ingestion import index_golden_qa
from app.services.llm_router import LLMRouter


async def record_message_feedback(
    db: AsyncSession,
    platform_id: str,
    message_id: str,
    rating: int,
    correction_note: Optional[str] = None,
) -> dict[str, Any]:
    msg_res = await db.execute(
        text(
            """
            SELECT id, conversation_id, role, confidence_score, created_at
            FROM public.messages
            WHERE id = :mid AND platform_id = :pid
            """
        ),
        {"mid": message_id, "pid": platform_id},
    )
    msg = msg_res.mappings().first()
    if not msg:
        raise ValueError("Message not found for this platform.")

    fb_res = await db.execute(
        text(
            """
            INSERT INTO public.message_feedback (platform_id, message_id, rating, correction_note)
            VALUES (:pid, :mid, :rating, :note)
            ON CONFLICT (message_id) DO UPDATE
            SET rating = EXCLUDED.rating,
                correction_note = COALESCE(EXCLUDED.correction_note, public.message_feedback.correction_note)
            RETURNING id, platform_id, message_id, rating, correction_note, created_at
            """
        ),
        {"pid": platform_id, "mid": message_id, "rating": rating, "note": correction_note},
    )
    feedback = dict(fb_res.mappings().one())

    # On thumbs-down, find the preceding user query and log it in knowledge_gaps
    if rating == -1:
        q_res = await db.execute(
            text(
                """
                SELECT content FROM public.messages
                WHERE conversation_id = :cid AND role = 'user' AND created_at <= :ts
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"cid": str(msg["conversation_id"]), "ts": msg["created_at"]},
        )
        user_query = q_res.scalar_one_or_none() or "(Unknown user query)"
        note_suffix = f" [User note: {correction_note.strip()}]" if correction_note and correction_note.strip() else ""

        exists_res = await db.execute(
            text("SELECT id FROM public.knowledge_gaps WHERE message_id = :mid AND status = 'open'"),
            {"mid": message_id},
        )
        if not exists_res.scalar_one_or_none():
            await db.execute(
                text(
                    """
                    INSERT INTO public.knowledge_gaps (platform_id, message_id, query_text, reason, top_score, status)
                    VALUES (:pid, :mid, :qtext, 'negative_feedback', :score, 'open')
                    """
                ),
                {
                    "pid": platform_id,
                    "mid": message_id,
                    "qtext": f"{user_query}{note_suffix}",
                    "score": msg["confidence_score"],
                },
            )

    await db.commit()
    return feedback


async def suggest_gap_answer(db: AsyncSession, platform_id: str, gap_id: str) -> str:
    """Uses the tenant's BYOK LLM to draft a suggested answer for human-in-the-loop review."""
    gap_res = await db.execute(
        text("SELECT id, query_text FROM public.knowledge_gaps WHERE id = :gid AND platform_id = :pid"),
        {"gid": gap_id, "pid": platform_id},
    )
    gap = gap_res.mappings().first()
    if not gap:
        raise ValueError("Knowledge gap not found.")

    router = await LLMRouter.for_platform(db, platform_id)
    draft, _, _ = await router.generate(
        system_prompt=(
            "You are helping a platform administrator draft a clear, polite, accurate knowledge base answer "
            "for a user question that the chatbot previously couldn't answer. Mark any platform-specific details "
            "that the admin must verify with `[VERIFY: ...]`. Keep it concise (2-4 sentences)."
        ),
        messages=[{"role": "user", "content": f"Draft a Golden Q&A answer for: {gap['query_text']}"}],
        temperature=0.2,
        max_tokens=400,
    )
    draft = draft.strip()
    await db.execute(
        text("UPDATE public.knowledge_gaps SET suggested_answer = :ans WHERE id = :gid"),
        {"gid": gap_id, "ans": draft},
    )
    await db.commit()
    return draft


async def promote_gap_to_golden_qa(
    db: AsyncSession,
    platform_id: str,
    gap_id: str,
    answer: str,
    question: Optional[str] = None,
    source_url: Optional[str] = None,
    priority: int = 30,
) -> dict[str, Any]:
    """Promotes a flagged knowledge gap to an authoritative Golden Q&A vector immediately."""
    gap_res = await db.execute(
        text("SELECT id, query_text FROM public.knowledge_gaps WHERE id = :gid AND platform_id = :pid"),
        {"gid": gap_id, "pid": platform_id},
    )
    gap = gap_res.mappings().first()
    if not gap:
        raise ValueError("Knowledge gap not found.")

    final_q = (question or gap["query_text"]).strip()
    final_a = answer.strip()

    qa_res = await db.execute(
        text(
            """
            INSERT INTO public.golden_qa (platform_id, question, answer, source_url, priority, is_active)
            VALUES (:pid, :q, :a, :url, :prio, TRUE)
            RETURNING id, platform_id, source_id, question, answer, source_url, priority, is_active, created_at, updated_at
            """
        ),
        {"pid": platform_id, "q": final_q, "a": final_a, "url": source_url, "prio": priority},
    )
    qa_row = dict(qa_res.mappings().one())

    await db.execute(
        text(
            """
            UPDATE public.knowledge_gaps
            SET status = 'promoted',
                final_answer = :ans,
                promoted_qa_id = :qa_id
            WHERE id = :gid
            """
        ),
        {"gid": gap_id, "ans": final_a, "qa_id": str(qa_row["id"])},
    )
    await db.commit()

    # Immediately embed and insert high-priority Golden Q&A vector into pgvector
    await index_golden_qa(
        db,
        platform_id=platform_id,
        golden_qa_id=str(qa_row["id"]),
        question=final_q,
        answer=final_a,
        source_url=source_url,
        priority=priority,
        log_job=True,
    )
    return qa_row
