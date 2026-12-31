"""APScheduler background job for automated periodic website re-crawls.

Checks `knowledge_sources` with `crawl_frequency` in ('daily', 'weekly') and runs
SHA-256 incremental re-crawling so only modified pages are re-embedded.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.services.ingestion import ingest_website_source

logger = logging.getLogger(__name__)
_scheduler: Optional[AsyncIOScheduler] = None


async def run_scheduled_recrawls() -> None:
    factory = get_session_factory()
    now = datetime.now(timezone.utc)
    daily_cutoff = now - timedelta(hours=24)
    weekly_cutoff = now - timedelta(days=7)

    async with factory() as db:
        try:
            res = await db.execute(
                text(
                    """
                    SELECT id, platform_id, source_uri, max_pages, crawl_frequency
                    FROM public.knowledge_sources
                    WHERE source_type = 'website'
                      AND status != 'processing'
                      AND source_uri IS NOT NULL
                      AND (
                          (crawl_frequency = 'daily' AND (last_synced_at IS NULL OR last_synced_at < :daily_cutoff))
                          OR (crawl_frequency = 'weekly' AND (last_synced_at IS NULL OR last_synced_at < :weekly_cutoff))
                      )
                    LIMIT 10
                    """
                ),
                {"daily_cutoff": daily_cutoff, "weekly_cutoff": weekly_cutoff},
            )
            sources = res.mappings().all()
        except Exception as exc:
            logger.debug("Scheduled recrawl query skipped: %s", exc)
            return

    for src in sources:
        logger.info("Running scheduled %s recrawl for source %s (%s)", src["crawl_frequency"], src["id"], src["source_uri"])
        async with factory() as db:
            await ingest_website_source(
                db=db,
                platform_id=str(src["platform_id"]),
                source_id=str(src["id"]),
                root_url=src["source_uri"],
                max_pages=int(src["max_pages"] or 25),
                is_recrawl=True,
            )


def start_scheduler() -> None:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler or _scheduler is not None:
        return
    _scheduler = AsyncIOScheduler(timezone="UTC")
    _scheduler.add_job(
        run_scheduled_recrawls,
        trigger="interval",
        minutes=max(1, settings.scheduler_poll_minutes),
        id="omniagent_scheduled_recrawls",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info("APScheduler started (poll interval: %d min).", settings.scheduler_poll_minutes)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
