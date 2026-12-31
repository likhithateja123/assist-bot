"""Platforms & BYOK Provider Keys CRUD endpoints."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_platform_or_404, require_admin
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import EncryptionError, encrypt_secret, generate_widget_key, mask_api_key
from app.models.schemas import (
    PlatformCreate,
    PlatformResponse,
    PlatformUpdate,
    ProviderKeyResponse,
    ProviderKeyUpsert,
)

router = APIRouter(prefix="/platforms", tags=["Platforms"], dependencies=[Depends(require_admin)])


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "platform"


def _build_embed_snippet(widget_key: str) -> str:
    api_host = get_settings().api_host.rstrip("/")
    return (
        f'<script\n'
        f'  src="{api_host}/static/widget.js"\n'
        f'  data-platform-key="{widget_key}"\n'
        f'  async\n'
        f'></script>'
    )


def _format_platform(row: dict[str, Any]) -> PlatformResponse:
    return PlatformResponse(
        **row,
        embed_snippet=_build_embed_snippet(row["widget_key"]),
    )


@router.get("", response_model=list[PlatformResponse])
async def list_platforms(db: AsyncSession = Depends(get_db)) -> list[PlatformResponse]:
    res = await db.execute(text("SELECT * FROM public.platforms ORDER BY created_at DESC"))
    return [_format_platform(dict(r)) for r in res.mappings().all()]


@router.post("", response_model=PlatformResponse, status_code=status.HTTP_201_CREATED)
async def create_platform(payload: PlatformCreate, db: AsyncSession = Depends(get_db)) -> PlatformResponse:
    base_slug = _slugify(payload.slug or payload.name)
    slug = base_slug
    widget_key = generate_widget_key("pk_live_")

    # Ensure unique slug
    exists = await db.execute(text("SELECT 1 FROM public.platforms WHERE slug = :s"), {"s": slug})
    if exists.scalar_one_or_none():
        slug = f"{base_slug}-{widget_key[-6:].lower()}"

    res = await db.execute(
        text(
            """
            INSERT INTO public.platforms (
                name, slug, widget_key, allowed_origins, bot_name, welcome_message,
                primary_color, avatar_url, system_persona, fallback_message, similarity_threshold
            )
            VALUES (
                :name, :slug, :wkey, :origins, :bot_name, :welcome,
                :color, :avatar, :persona, :fallback, :threshold
            )
            RETURNING *
            """
        ),
        {
            "name": payload.name.strip(),
            "slug": slug,
            "wkey": widget_key,
            "origins": [o.strip() for o in payload.allowed_origins if o.strip()],
            "bot_name": payload.bot_name.strip(),
            "welcome": payload.welcome_message.strip(),
            "color": payload.primary_color,
            "avatar": payload.avatar_url,
            "persona": payload.system_persona.strip(),
            "fallback": payload.fallback_message.strip(),
            "threshold": payload.similarity_threshold,
        },
    )
    row = dict(res.mappings().one())
    await db.commit()
    return _format_platform(row)


@router.get("/{platform_id}", response_model=PlatformResponse)
async def get_platform(platform: dict[str, Any] = Depends(get_platform_or_404)) -> PlatformResponse:
    return _format_platform(platform)


@router.patch("/{platform_id}", response_model=PlatformResponse)
async def update_platform(
    platform_id: UUID,
    payload: PlatformUpdate,
    db: AsyncSession = Depends(get_db),
) -> PlatformResponse:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        row = await get_platform_or_404(str(platform_id), db)
        return _format_platform(row)

    allowed_cols = {
        "name", "allowed_origins", "bot_name", "welcome_message",
        "primary_color", "avatar_url", "system_persona", "fallback_message",
        "similarity_threshold", "is_active",
    }
    set_clauses = []
    params: dict[str, Any] = {"pid": str(platform_id)}
    for col, val in updates.items():
        if col not in allowed_cols:
            continue
        if col == "allowed_origins" and isinstance(val, list):
            val = [o.strip() for o in val if o.strip()]
        set_clauses.append(f"{col} = :{col}")
        params[col] = val

    res = await db.execute(
        text(f"UPDATE public.platforms SET {', '.join(set_clauses)} WHERE id = CAST(:pid AS UUID) RETURNING *"),
        params,
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Platform not found.")
    await db.commit()
    return _format_platform(dict(row))


@router.delete("/{platform_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_platform(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> None:
    res = await db.execute(
        text("DELETE FROM public.platforms WHERE id = CAST(:pid AS UUID) RETURNING id"),
        {"pid": str(platform_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Platform not found.")
    await db.commit()


# ---------------------------------------------------------------------------
# BYOK Provider Keys (Fernet Encrypted at Rest)
# ---------------------------------------------------------------------------
@router.get("/{platform_id}/providers", response_model=list[ProviderKeyResponse])
async def list_providers(platform_id: UUID, db: AsyncSession = Depends(get_db)) -> list[ProviderKeyResponse]:
    res = await db.execute(
        text(
            """
            SELECT id, platform_id, provider, key_hint, base_url, default_model,
                   embedding_model, is_primary, is_fallback, is_active, created_at, updated_at
            FROM public.platform_api_keys
            WHERE platform_id = CAST(:pid AS UUID)
            ORDER BY is_primary DESC, is_fallback DESC, provider ASC
            """
        ),
        {"pid": str(platform_id)},
    )
    return [ProviderKeyResponse(**dict(r)) for r in res.mappings().all()]


@router.put("/{platform_id}/providers", response_model=ProviderKeyResponse)
async def upsert_provider(
    platform_id: UUID,
    payload: ProviderKeyUpsert,
    db: AsyncSession = Depends(get_db),
) -> ProviderKeyResponse:
    await get_platform_or_404(str(platform_id), db)

    if payload.is_primary:
        await db.execute(
            text("UPDATE public.platform_api_keys SET is_primary = FALSE WHERE platform_id = CAST(:pid AS UUID)"),
            {"pid": str(platform_id)},
        )
    if payload.is_fallback:
        await db.execute(
            text("UPDATE public.platform_api_keys SET is_fallback = FALSE WHERE platform_id = CAST(:pid AS UUID)"),
            {"pid": str(platform_id)},
        )

    existing_res = await db.execute(
        text(
            """
            SELECT id, encrypted_api_key, key_hint
            FROM public.platform_api_keys
            WHERE platform_id = CAST(:pid AS UUID) AND provider = :prov
            """
        ),
        {"pid": str(platform_id), "prov": payload.provider},
    )
    existing = existing_res.mappings().first()

    if payload.api_key:
        try:
            encrypted = encrypt_secret(payload.api_key.strip())
        except EncryptionError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
        key_hint = mask_api_key(payload.api_key)
    elif existing:
        encrypted = existing["encrypted_api_key"]
        key_hint = existing["key_hint"]
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="api_key is required when creating a new provider configuration.",
        )

    res = await db.execute(
        text(
            """
            INSERT INTO public.platform_api_keys (
                platform_id, provider, encrypted_api_key, key_hint, base_url,
                default_model, embedding_model, is_primary, is_fallback, is_active
            )
            VALUES (
                CAST(:pid AS UUID), :prov, :enc, :hint, :base_url,
                :model, :emb_model, :is_primary, :is_fallback, :is_active
            )
            ON CONFLICT (platform_id, provider) DO UPDATE SET
                encrypted_api_key = EXCLUDED.encrypted_api_key,
                key_hint = EXCLUDED.key_hint,
                base_url = EXCLUDED.base_url,
                default_model = EXCLUDED.default_model,
                embedding_model = EXCLUDED.embedding_model,
                is_primary = EXCLUDED.is_primary,
                is_fallback = EXCLUDED.is_fallback,
                is_active = EXCLUDED.is_active
            RETURNING id, platform_id, provider, key_hint, base_url, default_model,
                      embedding_model, is_primary, is_fallback, is_active, created_at, updated_at
            """
        ),
        {
            "pid": str(platform_id),
            "prov": payload.provider,
            "enc": encrypted,
            "hint": key_hint,
            "base_url": payload.base_url,
            "model": payload.default_model,
            "emb_model": payload.embedding_model,
            "is_primary": payload.is_primary,
            "is_fallback": payload.is_fallback,
            "is_active": payload.is_active,
        },
    )
    row = dict(res.mappings().one())
    await db.commit()
    return ProviderKeyResponse(**row)


@router.delete("/{platform_id}/providers/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(platform_id: UUID, provider: str, db: AsyncSession = Depends(get_db)) -> None:
    res = await db.execute(
        text(
            """
            DELETE FROM public.platform_api_keys
            WHERE platform_id = CAST(:pid AS UUID) AND provider = :prov
            RETURNING id
            """
        ),
        {"pid": str(platform_id), "prov": provider},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider configuration not found.")
    await db.commit()
