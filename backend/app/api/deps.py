"""FastAPI dependencies for Admin auth and public widget_key tenant resolution."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import Depends, Header, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import is_origin_allowed, verify_admin_key


async def require_admin(x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key")) -> None:
    if not verify_admin_key(x_admin_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header.",
        )


async def get_platform_or_404(platform_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    res = await db.execute(
        text("SELECT * FROM public.platforms WHERE id = CAST(:pid AS UUID)"),
        {"pid": platform_id},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Platform not found.")
    return dict(row)


async def resolve_widget_platform(
    platform_key: Optional[str] = Query(None, alias="platform_key"),
    x_platform_key: Optional[str] = Header(None, alias="X-Platform-Key"),
    origin: Optional[str] = Header(None, alias="Origin"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    key = (x_platform_key or platform_key or "").strip()
    if not key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing platform widget key (X-Platform-Key header or platform_key query parameter).",
        )

    res = await db.execute(
        text("SELECT * FROM public.platforms WHERE widget_key = :wk AND is_active = TRUE"),
        {"wk": key},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid or inactive platform widget key.")

    platform = dict(row)
    allowed = list(platform.get("allowed_origins") or [])
    if not is_origin_allowed(origin, allowed):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Origin '{origin}' is not permitted for this platform.",
        )
    return platform
