"""OmniAgent FastAPI Application Entrypoint."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.db import check_db_health, close_db
from app.services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("omniagent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Starting %s (%s)", settings.app_name, settings.app_env)
    start_scheduler()
    yield
    stop_scheduler()
    await close_db()
    logger.info("%s shut down cleanly.", settings.app_name)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OmniAgent API",
        description="Universal multi-tenant, embeddable AI Agent Platform with BYOK LLM routing, Hybrid RAG, and continuous self-learning.",
        version="1.0.0",
        lifespan=lifespan,
    )

    # Note: Per-tenant origin enforcement is strictly checked in `resolve_widget_platform`
    # against each platform's `allowed_origins`. Browser preflight allows headers cleanly.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*", "X-Admin-Key", "X-Platform-Key", "Content-Type", "Authorization"],
    )

    static_dir = os.path.join(os.path.dirname(__file__), "static")
    os.makedirs(static_dir, exist_ok=True)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    app.include_router(api_router)

    @app.get("/health", tags=["Health"])
    async def health() -> dict:
        db_ok = await check_db_health()
        return {
            "status": "ok" if db_ok else "degraded",
            "service": settings.app_name,
            "database": "connected" if db_ok else "unreachable",
        }

    return app


app = create_app()
