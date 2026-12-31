"""Ingestion Pipeline Orchestrator.

Handles:
- Website crawling with SHA-256 incremental page deduplication (skips unchanged pages)
- Document upload parsing, chunking, embedding, and pgvector upsert
- Golden Q&A high-priority vector indexing
- Versioned job tracking in training_jobs
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import format_pgvector
from app.core.security import sha256_text
from app.services.chunker import TextChunk, chunk_markdown, estimate_tokens
from app.services.crawler import crawl_website
from app.services.doc_parser import parse_document_bytes
from app.services.llm_router import LLMRouter

logger = logging.getLogger(__name__)


async def _create_training_job(
    db: AsyncSession,
    platform_id: str,
    job_type: str,
    source_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> str:
    res = await db.execute(
        text(
            """
            INSERT INTO public.training_jobs (platform_id, source_id, job_type, status, metadata, started_at)
            VALUES (:pid, :sid, :jtype, 'running', CAST(:meta AS JSONB), :started_at)
            RETURNING id
            """
        ),
        {
            "pid": platform_id,
            "sid": source_id,
            "jtype": job_type,
            "meta": json.dumps(metadata or {}),
            "started_at": datetime.now(timezone.utc),
        },
    )
    job_id = str(res.scalar_one())
    await db.commit()
    return job_id


async def _finish_training_job(
    db: AsyncSession,
    job_id: str,
    status: str,
    pages_processed: int = 0,
    pages_skipped: int = 0,
    chunks_created: int = 0,
    error_log: Optional[str] = None,
) -> None:
    await db.execute(
        text(
            """
            UPDATE public.training_jobs
            SET status = :status,
                pages_processed = :pp,
                pages_skipped = :ps,
                chunks_created = :cc,
                error_log = :err,
                completed_at = :completed_at
            WHERE id = :jid
            """
        ),
        {
            "jid": job_id,
            "status": status,
            "pp": pages_processed,
            "ps": pages_skipped,
            "cc": chunks_created,
            "err": error_log,
            "completed_at": datetime.now(timezone.utc),
        },
    )
    await db.commit()


async def _upsert_chunks(
    db: AsyncSession,
    router: LLMRouter,
    chunks: list[TextChunk],
    source_id: Optional[str] = None,
    golden_qa_id: Optional[str] = None,
) -> int:
    if not chunks:
        return 0

    embeddings = await router.embed_texts([c.content for c in chunks], task_type="RETRIEVAL_DOCUMENT")
    for chunk, vector in zip(chunks, embeddings):
        await db.execute(
            text(
                """
                INSERT INTO public.documents (
                    platform_id, source_id, golden_qa_id, source_type, source_url,
                    page_title, section_heading, content, content_hash, token_count,
                    metadata, embedding
                )
                VALUES (
                    :pid, :sid, :gqa_id, :stype, :surl,
                    :ptitle, :sheading, :content, :chash, :tcount,
                    CAST(:meta AS JSONB), CAST(:emb AS vector)
                )
                """
            ),
            {
                "pid": chunk.platform_id,
                "sid": source_id,
                "gqa_id": golden_qa_id,
                "stype": chunk.source_type,
                "surl": chunk.source_url,
                "ptitle": chunk.page_title,
                "sheading": chunk.section_heading,
                "content": chunk.content,
                "chash": chunk.content_hash,
                "tcount": chunk.token_count,
                "meta": json.dumps(chunk.metadata),
                "emb": format_pgvector(vector),
            },
        )
    return len(chunks)


async def ingest_website_source(
    db: AsyncSession,
    platform_id: str,
    source_id: str,
    root_url: str,
    max_pages: int = 25,
    use_playwright: Optional[bool] = None,
    is_recrawl: bool = False,
) -> dict:
    """Crawls a website source, skips unchanged pages by SHA-256 hash, embeds new/changed pages."""
    job_id = await _create_training_job(
        db,
        platform_id=platform_id,
        source_id=source_id,
        job_type="recrawl" if is_recrawl else "crawl",
        metadata={"root_url": root_url, "max_pages": max_pages},
    )

    await db.execute(
        text("UPDATE public.knowledge_sources SET status = 'processing', last_error = NULL WHERE id = :sid"),
        {"sid": source_id},
    )
    await db.commit()

    pages_processed = 0
    pages_skipped = 0
    chunks_created = 0

    try:
        router = await LLMRouter.for_platform(db, platform_id)
        crawled_pages = await crawl_website(root_url, max_pages=max_pages, use_playwright=use_playwright)

        if not crawled_pages:
            raise RuntimeError(f"No readable content could be extracted from {root_url}.")

        # Load existing page hashes for this source so we only re-embed changed pages
        existing_res = await db.execute(
            text(
                """
                SELECT DISTINCT source_url, metadata->>'page_hash' AS page_hash
                FROM public.documents
                WHERE source_id = :sid AND source_url IS NOT NULL
                """
            ),
            {"sid": source_id},
        )
        existing_hashes = {row["source_url"]: row["page_hash"] for row in existing_res.mappings().all()}

        for page in crawled_pages:
            if existing_hashes.get(page.url) == page.content_hash:
                pages_skipped += 1
                continue

            # Replace previous chunks only for this changed page URL
            await db.execute(
                text("DELETE FROM public.documents WHERE source_id = :sid AND source_url = :url"),
                {"sid": source_id, "url": page.url},
            )
            page_chunks = chunk_markdown(
                page.markdown,
                platform_id=platform_id,
                source_type="website",
                page_title=page.title,
                source_url=page.url,
                extra_metadata={"page_hash": page.content_hash, "used_playwright": page.used_playwright},
            )
            chunks_created += await _upsert_chunks(db, router, page_chunks, source_id=source_id)
            pages_processed += 1

        # Recompute aggregate chunk count and combined SHA-256 hash
        total_chunks_res = await db.execute(
            text("SELECT COUNT(*) FROM public.documents WHERE source_id = :sid"),
            {"sid": source_id},
        )
        total_chunks = int(total_chunks_res.scalar() or 0)
        combined_hash = sha256_text("|".join(sorted(f"{p.url}:{p.content_hash}" for p in crawled_pages)))

        await db.execute(
            text(
                """
                UPDATE public.knowledge_sources
                SET status = 'indexed',
                    chunk_count = :cc,
                    content_hash = :chash,
                    last_synced_at = :now,
                    last_error = NULL
                WHERE id = :sid
                """
            ),
            {
                "sid": source_id,
                "cc": total_chunks,
                "chash": combined_hash,
                "now": datetime.now(timezone.utc),
            },
        )
        await db.commit()
        await _finish_training_job(
            db,
            job_id,
            status="completed",
            pages_processed=pages_processed,
            pages_skipped=pages_skipped,
            chunks_created=chunks_created,
        )
        return {
            "job_id": job_id,
            "status": "completed",
            "pages_processed": pages_processed,
            "pages_skipped": pages_skipped,
            "chunks_created": chunks_created,
            "total_chunks": total_chunks,
        }
    except Exception as exc:
        logger.exception("Crawl failed for source %s (%s)", source_id, root_url)
        await db.rollback()
        err_msg = str(exc)[:2000]
        await db.execute(
            text("UPDATE public.knowledge_sources SET status = 'failed', last_error = :err WHERE id = :sid"),
            {"sid": source_id, "err": err_msg},
        )
        await db.commit()
        await _finish_training_job(
            db,
            job_id,
            status="failed",
            pages_processed=pages_processed,
            pages_skipped=pages_skipped,
            chunks_created=chunks_created,
            error_log=err_msg,
        )
        return {"job_id": job_id, "status": "failed", "error": err_msg}


async def ingest_uploaded_document(
    db: AsyncSession,
    platform_id: str,
    filename: str,
    file_bytes: bytes,
    title: Optional[str] = None,
) -> dict:
    """Parses PDF/DOCX/TXT/MD/CSV, chunks, embeds, and indexes into pgvector."""
    parsed = parse_document_bytes(filename, file_bytes)
    doc_title = (title or parsed.title).strip() or filename
    doc_hash = sha256_text(parsed.markdown)

    src_res = await db.execute(
        text(
            """
            INSERT INTO public.knowledge_sources (
                platform_id, source_type, title, source_uri, content_hash, status, metadata
            )
            VALUES (:pid, 'document', :title, :uri, :chash, 'processing', CAST(:meta AS JSONB))
            RETURNING id
            """
        ),
        {
            "pid": platform_id,
            "title": doc_title,
            "uri": filename,
            "chash": doc_hash,
            "meta": json.dumps({"file_type": parsed.file_type, "size_bytes": len(file_bytes)}),
        },
    )
    source_id = str(src_res.scalar_one())
    await db.commit()

    job_id = await _create_training_job(
        db,
        platform_id=platform_id,
        source_id=source_id,
        job_type="document_upload",
        metadata={"filename": filename, "file_type": parsed.file_type},
    )

    try:
        router = await LLMRouter.for_platform(db, platform_id)
        chunks = chunk_markdown(
            parsed.markdown,
            platform_id=platform_id,
            source_type="document",
            page_title=doc_title,
            source_url=f"doc://{filename}",
            extra_metadata={"file_type": parsed.file_type, "doc_hash": doc_hash},
        )
        chunks_created = await _upsert_chunks(db, router, chunks, source_id=source_id)

        await db.execute(
            text(
                """
                UPDATE public.knowledge_sources
                SET status = 'indexed', chunk_count = :cc, last_synced_at = :now
                WHERE id = :sid
                """
            ),
            {"sid": source_id, "cc": chunks_created, "now": datetime.now(timezone.utc)},
        )
        await db.commit()
        await _finish_training_job(
            db, job_id, status="completed", pages_processed=1, chunks_created=chunks_created
        )
        return {
            "source_id": source_id,
            "job_id": job_id,
            "status": "indexed",
            "chunk_count": chunks_created,
            "title": doc_title,
        }
    except Exception as exc:
        logger.exception("Document ingestion failed for %s", filename)
        await db.rollback()
        err_msg = str(exc)[:2000]
        await db.execute(
            text("UPDATE public.knowledge_sources SET status = 'failed', last_error = :err WHERE id = :sid"),
            {"sid": source_id, "err": err_msg},
        )
        await db.commit()
        await _finish_training_job(db, job_id, status="failed", error_log=err_msg)
        raise


async def index_golden_qa(
    db: AsyncSession,
    platform_id: str,
    golden_qa_id: str,
    question: str,
    answer: str,
    source_url: Optional[str] = None,
    priority: int = 20,
    log_job: bool = False,
) -> int:
    """Embeds a Golden Q&A pair as a high-priority vector chunk (replaces prior vector for same id)."""
    await db.execute(
        text("DELETE FROM public.documents WHERE golden_qa_id = :gqa_id"),
        {"gqa_id": golden_qa_id},
    )

    combined = f"Question: {question.strip()}\n\nVerified Answer: {answer.strip()}"
    chunk = TextChunk(
        content=combined,
        content_hash=sha256_text(combined),
        token_count=estimate_tokens(combined),
        page_title="Golden Q&A (Verified Answer)",
        section_heading=question.strip()[:140],
        source_url=source_url or "golden-qa://verified",
        source_type="golden_qa",
        platform_id=platform_id,
        metadata={"priority": priority, "golden_qa_id": golden_qa_id},
    )

    router = await LLMRouter.for_platform(db, platform_id)
    count = await _upsert_chunks(db, router, [chunk], golden_qa_id=golden_qa_id)
    await db.commit()

    if log_job:
        job_id = await _create_training_job(
            db,
            platform_id=platform_id,
            job_type="golden_qa_promotion",
            metadata={"golden_qa_id": golden_qa_id, "question": question[:160]},
        )
        await _finish_training_job(db, job_id, status="completed", pages_processed=1, chunks_created=count)

    return count
