"""Public Embeddable Widget & Chat API (SSE Streaming + REST + Feedback)."""

from __future__ import annotations

import json
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import resolve_widget_platform
from app.core.db import get_db
from app.models.schemas import ChatRequest, ChatResponse, FeedbackCreate, FeedbackResponse, WidgetPublicConfig
from app.services.llm_router import LLMRouterError
from app.services.rag_engine import stream_rag_chat
from app.services.self_learning import record_message_feedback

router = APIRouter(tags=["Chat & Widget"])


@router.get("/widget/config", response_model=WidgetPublicConfig)
async def get_widget_config(
    platform: dict[str, Any] = Depends(resolve_widget_platform),
) -> WidgetPublicConfig:
    return WidgetPublicConfig(
        widget_key=platform["widget_key"],
        platform_name=platform["name"],
        bot_name=platform["bot_name"],
        welcome_message=platform["welcome_message"],
        primary_color=platform["primary_color"],
        avatar_url=platform.get("avatar_url"),
        fallback_message=platform["fallback_message"],
    )


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    origin: Optional[str] = Header(None, alias="Origin"),
    platform: dict[str, Any] = Depends(resolve_widget_platform),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    async def event_generator():
        try:
            async for ev in stream_rag_chat(
                db=db,
                platform=platform,
                user_message=payload.message.strip(),
                conversation_id=str(payload.conversation_id) if payload.conversation_id else None,
                visitor_id=payload.visitor_id,
                origin=origin,
            ):
                yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'])}\n\n"
        except LLMRouterError as exc:
            yield f"event: error\ndata: {json.dumps({'detail': str(exc)})}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'detail': f'Chat error: {exc}'})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat", response_model=ChatResponse)
async def chat_sync(
    payload: ChatRequest,
    origin: Optional[str] = Header(None, alias="Origin"),
    platform: dict[str, Any] = Depends(resolve_widget_platform),
    db: AsyncSession = Depends(get_db),
) -> ChatResponse:
    final_data: Optional[dict[str, Any]] = None
    try:
        async for ev in stream_rag_chat(
            db=db,
            platform=platform,
            user_message=payload.message.strip(),
            conversation_id=str(payload.conversation_id) if payload.conversation_id else None,
            visitor_id=payload.visitor_id,
            origin=origin,
        ):
            if ev["event"] == "done":
                final_data = ev["data"]
    except LLMRouterError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not final_data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="No response generated.")
    return ChatResponse(**final_data)


@router.post("/messages/{message_id}/feedback", response_model=FeedbackResponse)
async def submit_widget_feedback(
    message_id: UUID,
    payload: FeedbackCreate,
    platform: dict[str, Any] = Depends(resolve_widget_platform),
    db: AsyncSession = Depends(get_db),
) -> FeedbackResponse:
    try:
        fb = await record_message_feedback(
            db=db,
            platform_id=str(platform["id"]),
            message_id=str(message_id),
            rating=payload.rating,
            correction_note=payload.correction_note,
        )
        return FeedbackResponse(**fb)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/conversations/{conversation_id}/messages")
async def get_conversation_messages(
    conversation_id: UUID,
    platform: dict[str, Any] = Depends(resolve_widget_platform),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        text(
            """
            SELECT id, role, content, citations, confidence_score, is_fallback, created_at
            FROM public.messages
            WHERE conversation_id = CAST(:cid AS UUID) AND platform_id = CAST(:pid AS UUID)
            ORDER BY created_at ASC
            """
        ),
        {"cid": str(conversation_id), "pid": str(platform["id"])},
    )
    return [dict(r) for r in res.mappings().all()]
