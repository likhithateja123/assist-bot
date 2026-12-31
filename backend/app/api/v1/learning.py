"""Admin Self-Learning Loop: Knowledge Gaps, AI Suggest, Promote, and Analytics."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_platform_or_404, require_admin
from app.core.db import get_db
from app.models.schemas import (
    GoldenQAResponse,
    KnowledgeGapPromote,
    KnowledgeGapResponse,
    PlatformAnalytics,
)
from app.services.self_learning import promote_gap_to_golden_qa, suggest_gap_answer

router = APIRouter(
    prefix="/platforms/{platform_id}",
    tags=["Self-Learning & Analytics"],
    dependencies=[Depends(require_admin)],
)


@router.get("/analytics", response_model=PlatformAnalytics)
async def get_platform_analytics(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> PlatformAnalytics:
    await get_platform_or_404(str(platform_id), db)
    res = await db.execute(
        text(
            """
            SELECT
                (SELECT COUNT(*) FROM public.conversations WHERE platform_id = CAST(:pid AS UUID)) AS total_conversations,
                (SELECT COUNT(*) FROM public.messages WHERE platform_id = CAST(:pid AS UUID)) AS total_messages,
                (SELECT COUNT(*) FROM public.documents WHERE platform_id = CAST(:pid AS UUID)) AS total_documents,
                (SELECT COUNT(*) FROM public.golden_qa WHERE platform_id = CAST(:pid AS UUID) AND is_active = TRUE) AS total_golden_qa,
                (SELECT COUNT(*) FROM public.knowledge_gaps WHERE platform_id = CAST(:pid AS UUID) AND status = 'open') AS open_knowledge_gaps,
                (SELECT COUNT(*) FROM public.message_feedback WHERE platform_id = CAST(:pid AS UUID) AND rating = 1) AS positive_feedback,
                (SELECT COUNT(*) FROM public.message_feedback WHERE platform_id = CAST(:pid AS UUID) AND rating = -1) AS negative_feedback,
                (SELECT COUNT(*) FROM public.messages WHERE platform_id = CAST(:pid AS UUID) AND role = 'assistant') AS assistant_msgs,
                (SELECT COUNT(*) FROM public.messages WHERE platform_id = CAST(:pid AS UUID) AND role = 'assistant' AND is_fallback = TRUE) AS fallback_msgs
            """
        ),
        {"pid": str(platform_id)},
    )
    row = res.mappings().one()
    assistant_msgs = int(row["assistant_msgs"] or 0)
    fallback_msgs = int(row["fallback_msgs"] or 0)
    fallback_rate = round(fallback_msgs / assistant_msgs, 4) if assistant_msgs > 0 else 0.0

    return PlatformAnalytics(
        total_conversations=int(row["total_conversations"] or 0),
        total_messages=int(row["total_messages"] or 0),
        total_documents=int(row["total_documents"] or 0),
        total_golden_qa=int(row["total_golden_qa"] or 0),
        open_knowledge_gaps=int(row["open_knowledge_gaps"] or 0),
        positive_feedback=int(row["positive_feedback"] or 0),
        negative_feedback=int(row["negative_feedback"] or 0),
        fallback_rate=fallback_rate,
    )


@router.get("/gaps", response_model=list[KnowledgeGapResponse])
async def list_knowledge_gaps(
    platform_id: UUID,
    gap_status: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeGapResponse]:
    if gap_status:
        res = await db.execute(
            text(
                """
                SELECT * FROM public.knowledge_gaps
                WHERE platform_id = CAST(:pid AS UUID) AND status = :st
                ORDER BY created_at DESC
                LIMIT 100
                """
            ),
            {"pid": str(platform_id), "st": gap_status},
        )
    else:
        res = await db.execute(
            text(
                """
                SELECT * FROM public.knowledge_gaps
                WHERE platform_id = CAST(:pid AS UUID)
                ORDER BY CASE WHEN status = 'open' THEN 0 ELSE 1 END, created_at DESC
                LIMIT 100
                """
            ),
            {"pid": str(platform_id)},
        )
    return [KnowledgeGapResponse(**dict(r)) for r in res.mappings().all()]


@router.post("/gaps/{gap_id}/suggest")
async def suggest_answer_for_gap(
    platform_id: UUID,
    gap_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        suggestion = await suggest_gap_answer(db, str(platform_id), str(gap_id))
        return {"gap_id": str(gap_id), "suggested_answer": suggestion}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/gaps/{gap_id}/promote", response_model=GoldenQAResponse)
async def promote_gap(
    platform_id: UUID,
    gap_id: UUID,
    payload: KnowledgeGapPromote,
    db: AsyncSession = Depends(get_db),
) -> GoldenQAResponse:
    try:
        qa = await promote_gap_to_golden_qa(
            db=db,
            platform_id=str(platform_id),
            gap_id=str(gap_id),
            answer=payload.answer,
            question=payload.question,
            source_url=payload.source_url,
            priority=payload.priority,
        )
        return GoldenQAResponse(**qa)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/gaps/{gap_id}/dismiss", response_model=KnowledgeGapResponse)
async def dismiss_gap(
    platform_id: UUID,
    gap_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> KnowledgeGapResponse:
    res = await db.execute(
        text(
            """
            UPDATE public.knowledge_gaps
            SET status = 'dismissed'
            WHERE id = CAST(:gid AS UUID) AND platform_id = CAST(:pid AS UUID)
            RETURNING *
            """
        ),
        {"gid": str(gap_id), "pid": str(platform_id)},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge gap not found.")
    await db.commit()
    return KnowledgeGapResponse(**dict(row))
