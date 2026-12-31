"""Knowledge Sources, Website Crawler, Document Upload, Golden Q&A, and Training Jobs."""

from __future__ import annotations

import json
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_platform_or_404, require_admin
from app.core.config import get_settings
from app.core.db import get_db, get_session_factory
from app.models.schemas import (
    GoldenQACreate,
    GoldenQAResponse,
    GoldenQAUpdate,
    KnowledgeSourceResponse,
    TrainingJobResponse,
    WebsiteSourceCreate,
)
from app.services.doc_parser import DocumentParseError
from app.services.ingestion import index_golden_qa, ingest_uploaded_document, ingest_website_source

router = APIRouter(
    prefix="/platforms/{platform_id}",
    tags=["Knowledge & Training"],
    dependencies=[Depends(require_admin)],
)


async def _bg_crawl(
    platform_id: str,
    source_id: str,
    root_url: str,
    max_pages: int,
    use_playwright: Optional[bool],
    is_recrawl: bool,
) -> None:
    factory = get_session_factory()
    async with factory() as db:
        await ingest_website_source(
            db=db,
            platform_id=platform_id,
            source_id=source_id,
            root_url=root_url,
            max_pages=max_pages,
            use_playwright=use_playwright,
            is_recrawl=is_recrawl,
        )


# ---------------------------------------------------------------------------
# Knowledge Sources & Crawling
# ---------------------------------------------------------------------------
@router.get("/sources", response_model=list[KnowledgeSourceResponse])
async def list_sources(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> list[KnowledgeSourceResponse]:
    res = await db.execute(
        text("SELECT * FROM public.knowledge_sources WHERE platform_id = CAST(:pid AS UUID) ORDER BY created_at DESC"),
        {"pid": str(platform_id)},
    )
    return [KnowledgeSourceResponse(**dict(r)) for r in res.mappings().all()]


@router.post("/sources/website", response_model=KnowledgeSourceResponse, status_code=status.HTTP_201_CREATED)
async def add_website_source(
    platform_id: UUID,
    payload: WebsiteSourceCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> KnowledgeSourceResponse:
    await get_platform_or_404(str(platform_id), db)
    url = payload.url.strip()
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    res = await db.execute(
        text(
            """
            INSERT INTO public.knowledge_sources (
                platform_id, source_type, title, source_uri, crawl_frequency, max_pages, status, metadata
            )
            VALUES (
                CAST(:pid AS UUID), 'website', :title, :uri, :freq, :max_pages, 'pending', CAST(:meta AS JSONB)
            )
            RETURNING *
            """
        ),
        {
            "pid": str(platform_id),
            "title": payload.title.strip(),
            "uri": url,
            "freq": payload.crawl_frequency,
            "max_pages": payload.max_pages,
            "meta": json.dumps({"use_playwright": payload.use_playwright}),
        },
    )
    row = dict(res.mappings().one())
    await db.commit()

    if payload.trigger_crawl:
        background_tasks.add_task(
            _bg_crawl,
            str(platform_id),
            str(row["id"]),
            url,
            payload.max_pages,
            payload.use_playwright,
            False,
        )

    return KnowledgeSourceResponse(**row)


@router.post("/sources/{source_id}/crawl", status_code=status.HTTP_202_ACCEPTED)
async def trigger_source_crawl(
    platform_id: UUID,
    source_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> dict:
    res = await db.execute(
        text(
            """
            SELECT id, source_uri, max_pages, metadata
            FROM public.knowledge_sources
            WHERE id = CAST(:sid AS UUID) AND platform_id = CAST(:pid AS UUID)
            """
        ),
        {"sid": str(source_id), "pid": str(platform_id)},
    )
    src = res.mappings().first()
    if not src or not src["source_uri"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Website source not found.")

    meta = src["metadata"] or {}
    background_tasks.add_task(
        _bg_crawl,
        str(platform_id),
        str(source_id),
        src["source_uri"],
        int(src["max_pages"] or 25),
        meta.get("use_playwright"),
        True,
    )
    return {"status": "queued", "source_id": str(source_id)}


@router.post("/sources/upload")
async def upload_document_source(
    platform_id: UUID,
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_platform_or_404(str(platform_id), db)
    content = await file.read()
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {get_settings().max_upload_mb} MB limit.",
        )

    try:
        return await ingest_uploaded_document(
            db=db,
            platform_id=str(platform_id),
            filename=file.filename or "uploaded.txt",
            file_bytes=content,
            title=title,
        )
    except DocumentParseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(platform_id: UUID, source_id: UUID, db: AsyncSession = Depends(get_db)) -> None:
    res = await db.execute(
        text(
            """
            DELETE FROM public.knowledge_sources
            WHERE id = CAST(:sid AS UUID) AND platform_id = CAST(:pid AS UUID)
            RETURNING id
            """
        ),
        {"sid": str(source_id), "pid": str(platform_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge source not found.")
    await db.commit()


# ---------------------------------------------------------------------------
# Golden Q&A (Authoritative Highest-Priority Pairs)
# ---------------------------------------------------------------------------
@router.get("/golden-qa", response_model=list[GoldenQAResponse])
async def list_golden_qa(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> list[GoldenQAResponse]:
    res = await db.execute(
        text(
            """
            SELECT * FROM public.golden_qa
            WHERE platform_id = CAST(:pid AS UUID)
            ORDER BY priority DESC, updated_at DESC
            """
        ),
        {"pid": str(platform_id)},
    )
    return [GoldenQAResponse(**dict(r)) for r in res.mappings().all()]


@router.post("/golden-qa", response_model=GoldenQAResponse, status_code=status.HTTP_201_CREATED)
async def create_golden_qa(
    platform_id: UUID,
    payload: GoldenQACreate,
    db: AsyncSession = Depends(get_db),
) -> GoldenQAResponse:
    await get_platform_or_404(str(platform_id), db)
    res = await db.execute(
        text(
            """
            INSERT INTO public.golden_qa (platform_id, question, answer, source_url, priority, is_active)
            VALUES (CAST(:pid AS UUID), :q, :a, :url, :prio, TRUE)
            RETURNING *
            """
        ),
        {
            "pid": str(platform_id),
            "q": payload.question.strip(),
            "a": payload.answer.strip(),
            "url": payload.source_url,
            "prio": payload.priority,
        },
    )
    row = dict(res.mappings().one())
    await db.commit()

    await index_golden_qa(
        db=db,
        platform_id=str(platform_id),
        golden_qa_id=str(row["id"]),
        question=row["question"],
        answer=row["answer"],
        source_url=row["source_url"],
        priority=row["priority"],
        log_job=True,
    )
    return GoldenQAResponse(**row)


@router.patch("/golden-qa/{qa_id}", response_model=GoldenQAResponse)
async def update_golden_qa(
    platform_id: UUID,
    qa_id: UUID,
    payload: GoldenQAUpdate,
    db: AsyncSession = Depends(get_db),
) -> GoldenQAResponse:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        res = await db.execute(
            text("SELECT * FROM public.golden_qa WHERE id = CAST(:qid AS UUID) AND platform_id = CAST(:pid AS UUID)"),
            {"qid": str(qa_id), "pid": str(platform_id)},
        )
        row = res.mappings().first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Golden Q&A not found.")
        return GoldenQAResponse(**dict(row))

    clauses = [f"{k} = :{k}" for k in updates.keys()]
    params = {**updates, "qid": str(qa_id), "pid": str(platform_id)}
    res = await db.execute(
        text(
            f"""
            UPDATE public.golden_qa
            SET {', '.join(clauses)}
            WHERE id = CAST(:qid AS UUID) AND platform_id = CAST(:pid AS UUID)
            RETURNING *
            """
        ),
        params,
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Golden Q&A not found.")
    row_dict = dict(row)
    await db.commit()

    if row_dict["is_active"]:
        await index_golden_qa(
            db=db,
            platform_id=str(platform_id),
            golden_qa_id=str(row_dict["id"]),
            question=row_dict["question"],
            answer=row_dict["answer"],
            source_url=row_dict["source_url"],
            priority=row_dict["priority"],
        )
    else:
        await db.execute(text("DELETE FROM public.documents WHERE golden_qa_id = CAST(:qid AS UUID)"), {"qid": str(qa_id)})
        await db.commit()

    return GoldenQAResponse(**row_dict)


@router.delete("/golden-qa/{qa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_golden_qa(platform_id: UUID, qa_id: UUID, db: AsyncSession = Depends(get_db)) -> None:
    res = await db.execute(
        text(
            """
            DELETE FROM public.golden_qa
            WHERE id = CAST(:qid AS UUID) AND platform_id = CAST(:pid AS UUID)
            RETURNING id
            """
        ),
        {"qid": str(qa_id), "pid": str(platform_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Golden Q&A not found.")
    await db.commit()


# ---------------------------------------------------------------------------
# Training Jobs History
# ---------------------------------------------------------------------------
@router.get("/training-jobs", response_model=list[TrainingJobResponse])
async def list_training_jobs(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> list[TrainingJobResponse]:
    res = await db.execute(
        text(
            """
            SELECT * FROM public.training_jobs
            WHERE platform_id = CAST(:pid AS UUID)
            ORDER BY created_at DESC
            LIMIT 100
            """
        ),
        {"pid": str(platform_id)},
    )
    return [TrainingJobResponse(**dict(r)) for r in res.mappings().all()]
