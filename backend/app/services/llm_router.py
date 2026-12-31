"""Unified BYOK LLM & Embedding Router.

Supports:
- Google Gemini (google-genai SDK with httpx REST fallback)
- OpenRouter (OpenAI-compatible SSE streaming)
- OpenAI (OpenAI API)
- OpenAI-compatible custom endpoints
- Anthropic (Messages API SSE streaming)

Features:
- Per-tenant encrypted API keys decrypted at call time
- Automatic fallback to secondary configured provider/model on HTTP 429 or transient errors
- Streaming text generation (async generator)
- Unified 768-dim embedding generation aligned with pgvector HNSW column
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decrypt_secret

logger = logging.getLogger(__name__)


class LLMRouterError(RuntimeError):
    """Raised when no LLM provider is configured or all providers fail."""


class RateLimitError(LLMRouterError):
    """Raised when a provider returns HTTP 429 / rate limit."""


DEFAULT_MODELS: dict[str, str] = {
    "gemini": "gemini-2.5-flash",
    "openrouter": "google/gemini-2.0-flash-001",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-haiku-latest",
    "openai_compatible": "gpt-4o-mini",
}

DEFAULT_EMBEDDING_MODELS: dict[str, str] = {
    "gemini": "text-embedding-004",
    "openai": "text-embedding-3-small",
    "openrouter": "openai/text-embedding-3-small",
    "openai_compatible": "text-embedding-3-small",
}

DEFAULT_BASE_URLS: dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}


@dataclass
class ProviderConfig:
    provider: str
    api_key: str
    model: str
    embedding_model: Optional[str] = None
    base_url: Optional[str] = None
    is_primary: bool = False
    is_fallback: bool = False


class LLMRouter:
    def __init__(
        self,
        providers: list[ProviderConfig],
        embedding_dimensions: int = 768,
        timeout: float = 60.0,
    ) -> None:
        self.providers = providers
        self.embedding_dimensions = embedding_dimensions
        self.timeout = timeout

    @classmethod
    async def for_platform(cls, db: AsyncSession, platform_id: str) -> "LLMRouter":
        """Loads decrypted BYOK keys for a tenant, appending global env defaults as fallback."""
        settings = get_settings()
        result = await db.execute(
            text(
                """
                SELECT provider, encrypted_api_key, base_url, default_model, embedding_model,
                       is_primary, is_fallback, is_active
                FROM public.platform_api_keys
                WHERE platform_id = :pid AND is_active = TRUE
                ORDER BY is_primary DESC, is_fallback DESC, created_at ASC
                """
            ),
            {"pid": str(platform_id)},
        )
        rows = result.mappings().all()

        configs: list[ProviderConfig] = []
        seen_providers: set[str] = set()
        for row in rows:
            try:
                api_key = decrypt_secret(row["encrypted_api_key"])
            except Exception as exc:
                logger.error("Could not decrypt key for platform %s provider %s: %s", platform_id, row["provider"], exc)
                continue
            provider = row["provider"]
            configs.append(
                ProviderConfig(
                    provider=provider,
                    api_key=api_key,
                    model=row["default_model"] or DEFAULT_MODELS.get(provider, "gpt-4o-mini"),
                    embedding_model=row["embedding_model"] or DEFAULT_EMBEDDING_MODELS.get(provider),
                    base_url=row["base_url"] or DEFAULT_BASE_URLS.get(provider),
                    is_primary=bool(row["is_primary"]),
                    is_fallback=bool(row["is_fallback"]),
                )
            )
            seen_providers.add(provider)

        # Append optional global environment defaults only if not overridden by tenant
        env_fallbacks = [
            ("gemini", settings.default_gemini_api_key, settings.default_chat_model if settings.default_chat_provider == "gemini" else None),
            ("openrouter", settings.default_openrouter_api_key, None),
            ("openai", settings.default_openai_api_key, None),
            ("anthropic", settings.default_anthropic_api_key, None),
        ]
        for prov, key, model in env_fallbacks:
            if key and prov not in seen_providers:
                configs.append(
                    ProviderConfig(
                        provider=prov,
                        api_key=key.strip(),
                        model=model or DEFAULT_MODELS[prov],
                        embedding_model=DEFAULT_EMBEDDING_MODELS.get(prov),
                        base_url=DEFAULT_BASE_URLS.get(prov),
                    )
                )

        return cls(configs, embedding_dimensions=settings.embedding_dimensions)

    def _ordered_chat_providers(self) -> list[ProviderConfig]:
        if not self.providers:
            raise LLMRouterError(
                "No LLM provider API key configured for this platform. Add a BYOK key in Settings → Providers."
            )
        return sorted(
            self.providers,
            key=lambda p: (0 if p.is_primary else (1 if p.is_fallback else 2)),
        )

    def _ordered_embedding_providers(self) -> list[ProviderConfig]:
        embed_capable = [p for p in self.providers if p.provider in ("gemini", "openai", "openrouter", "openai_compatible")]
        if not embed_capable:
            raise LLMRouterError(
                "No embedding-capable provider configured (Gemini, OpenAI, OpenRouter, or OpenAI-compatible)."
            )
        return sorted(
            embed_capable,
            key=lambda p: (
                0 if p.provider == "gemini" and p.is_primary else
                1 if p.provider == "gemini" else
                2 if p.is_primary else 3
            ),
        )

    # -----------------------------------------------------------------------
    # Chat (Non-streaming & SSE Streaming) with HTTP 429 Fallback
    # -----------------------------------------------------------------------
    async def generate(
        self,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> tuple[str, str, str]:
        """Returns (text, provider_name, model_name)."""
        chunks: list[str] = []
        provider_used = ""
        model_used = ""
        async for event in self.stream(system_prompt, messages, temperature=temperature, max_tokens=max_tokens):
            if event["type"] == "token":
                chunks.append(event["text"])
            elif event["type"] == "meta":
                provider_used = event["provider"]
                model_used = event["model"]
        return "".join(chunks), provider_used, model_used

    async def stream(
        self,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Streams events: {'type': 'meta', 'provider': ..., 'model': ...} and {'type': 'token', 'text': ...}.

        Automatically falls back to secondary provider if HTTP 429 or upstream failure happens
        before any tokens have been emitted.
        """
        candidates = self._ordered_chat_providers()
        last_error: Optional[Exception] = None

        for idx, cfg in enumerate(candidates):
            emitted_any = False
            try:
                yield {"type": "meta", "provider": cfg.provider, "model": cfg.model}
                async for token in self._stream_single(cfg, system_prompt, messages, temperature, max_tokens):
                    if token:
                        emitted_any = True
                        yield {"type": "token", "text": token}
                return
            except RateLimitError as exc:
                last_error = exc
                logger.warning(
                    "Provider %s (%s) hit rate limit (429). %s",
                    cfg.provider,
                    cfg.model,
                    "Switching to fallback provider." if idx + 1 < len(candidates) else "No fallback left.",
                )
                if emitted_any:
                    raise
                continue
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Provider %s (%s) failed: %s. %s",
                    cfg.provider,
                    cfg.model,
                    exc,
                    "Switching to fallback provider." if idx + 1 < len(candidates) else "No fallback left.",
                )
                if emitted_any:
                    raise
                continue

        raise LLMRouterError(f"All configured LLM providers failed. Last error: {last_error}")

    async def _stream_single(
        self,
        cfg: ProviderConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        if cfg.provider == "gemini":
            async for tok in self._stream_gemini(cfg, system_prompt, messages, temperature, max_tokens):
                yield tok
        elif cfg.provider == "anthropic":
            async for tok in self._stream_anthropic(cfg, system_prompt, messages, temperature, max_tokens):
                yield tok
        else:
            async for tok in self._stream_openai_compatible(cfg, system_prompt, messages, temperature, max_tokens):
                yield tok

    async def _stream_gemini(
        self,
        cfg: ProviderConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        """Streams from Google Gemini via google-genai SDK (falls back to REST SSE)."""
        contents = [
            {
                "role": "model" if m["role"] == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
            if m["role"] in ("user", "assistant")
        ]
        model = cfg.model or DEFAULT_MODELS["gemini"]

        # Prefer official google-genai SDK if available
        try:
            from google import genai  # type: ignore
            from google.genai import types  # type: ignore

            client = genai.Client(api_key=cfg.api_key)
            gen_config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
                max_output_tokens=max_tokens,
            )

            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[Optional[str] | Exception] = asyncio.Queue()

            def _produce() -> None:
                try:
                    for chunk in client.models.generate_content_stream(
                        model=model,
                        contents=contents,
                        config=gen_config,
                    ):
                        txt = getattr(chunk, "text", None)
                        if txt:
                            loop.call_soon_threadsafe(queue.put_nowait, txt)
                    loop.call_soon_threadsafe(queue.put_nowait, None)
                except Exception as exc:
                    msg = str(exc)
                    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
                        loop.call_soon_threadsafe(queue.put_nowait, RateLimitError(msg))
                    else:
                        loop.call_soon_threadsafe(queue.put_nowait, exc)

            producer_task = loop.run_in_executor(None, _produce)
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        raise item
                    yield item
            finally:
                await producer_task
            return
        except ImportError:
            logger.debug("google-genai not installed; using Gemini REST SSE endpoint.")

        # Direct REST SSE fallback
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
            f":streamGenerateContent?alt=sse&key={cfg.api_key}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, json=payload) as resp:
                if resp.status_code == 429:
                    body = await resp.aread()
                    raise RateLimitError(f"Gemini 429: {body.decode('utf-8', 'ignore')[:300]}")
                if resp.status_code >= 400:
                    body = await resp.aread()
                    raise LLMRouterError(f"Gemini HTTP {resp.status_code}: {body.decode('utf-8', 'ignore')[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    for cand in data.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            text_chunk = part.get("text")
                            if text_chunk:
                                yield text_chunk

    async def _stream_openai_compatible(
        self,
        cfg: ProviderConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        base_url = (cfg.base_url or DEFAULT_BASE_URLS.get(cfg.provider) or "https://api.openai.com/v1").rstrip("/")
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {cfg.api_key}",
            "Content-Type": "application/json",
        }
        if cfg.provider == "openrouter":
            headers["HTTP-Referer"] = get_settings().api_host
            headers["X-Title"] = "OmniAgent"

        api_messages = [{"role": "system", "content": system_prompt}] + [
            {"role": m["role"], "content": m["content"]} for m in messages if m["role"] in ("user", "assistant")
        ]
        payload = {
            "model": cfg.model,
            "messages": api_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code == 429:
                    body = await resp.aread()
                    raise RateLimitError(f"{cfg.provider} 429: {body.decode('utf-8', 'ignore')[:300]}")
                if resp.status_code >= 400:
                    body = await resp.aread()
                    raise LLMRouterError(f"{cfg.provider} HTTP {resp.status_code}: {body.decode('utf-8', 'ignore')[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    choices = data.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta", {})
                        content = delta.get("content")
                        if content:
                            yield content

    async def _stream_anthropic(
        self,
        cfg: ProviderConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        url = f"{(cfg.base_url or DEFAULT_BASE_URLS['anthropic']).rstrip('/')}/messages"
        headers = {
            "x-api-key": cfg.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        api_messages = [
            {"role": m["role"], "content": m["content"]} for m in messages if m["role"] in ("user", "assistant")
        ]
        payload = {
            "model": cfg.model,
            "system": system_prompt,
            "messages": api_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code == 429:
                    body = await resp.aread()
                    raise RateLimitError(f"Anthropic 429: {body.decode('utf-8', 'ignore')[:300]}")
                if resp.status_code >= 400:
                    body = await resp.aread()
                    raise LLMRouterError(f"Anthropic HTTP {resp.status_code}: {body.decode('utf-8', 'ignore')[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    try:
                        data = json.loads(line[6:].strip())
                    except json.JSONDecodeError:
                        continue
                    if data.get("type") == "content_block_delta":
                        delta = data.get("delta", {})
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield delta["text"]

    # -----------------------------------------------------------------------
    # Embeddings (768-dim normalized for pgvector HNSW)
    # -----------------------------------------------------------------------
    async def embed_texts(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        if not texts:
            return []
        candidates = self._ordered_embedding_providers()
        last_error: Optional[Exception] = None

        for cfg in candidates:
            try:
                if cfg.provider == "gemini":
                    return await self._embed_gemini(cfg, texts, task_type=task_type)
                return await self._embed_openai_compatible(cfg, texts)
            except Exception as exc:
                last_error = exc
                logger.warning("Embedding provider %s failed: %s", cfg.provider, exc)
                continue

        raise LLMRouterError(f"All embedding providers failed. Last error: {last_error}")

    async def _embed_gemini(self, cfg: ProviderConfig, texts: list[str], task_type: str) -> list[list[float]]:
        model = cfg.embedding_model or DEFAULT_EMBEDDING_MODELS["gemini"]
        if not model.startswith("models/"):
            model_path = f"models/{model}"
        else:
            model_path = model

        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:batchEmbedContents?key={cfg.api_key}"
        vectors: list[list[float]] = []

        # Batch in chunks of 50 to respect API request limits
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for i in range(0, len(texts), 50):
                batch = texts[i : i + 50]
                payload = {
                    "requests": [
                        {
                            "model": model_path,
                            "content": {"parts": [{"text": t[:12000]}]},
                            "taskType": task_type,
                            "outputDimensionality": self.embedding_dimensions,
                        }
                        for t in batch
                    ]
                }
                resp = await client.post(url, json=payload)
                if resp.status_code == 429:
                    raise RateLimitError(f"Gemini embeddings 429: {resp.text[:250]}")
                if resp.status_code >= 400:
                    raise LLMRouterError(f"Gemini embeddings HTTP {resp.status_code}: {resp.text[:250]}")
                data = resp.json()
                for emb in data.get("embeddings", []):
                    vectors.append(self._fit_dimensions(emb.get("values", [])))
        return vectors

    async def _embed_openai_compatible(self, cfg: ProviderConfig, texts: list[str]) -> list[list[float]]:
        base_url = (cfg.base_url or DEFAULT_BASE_URLS.get(cfg.provider) or "https://api.openai.com/v1").rstrip("/")
        url = f"{base_url}/embeddings"
        model = cfg.embedding_model or DEFAULT_EMBEDDING_MODELS.get(cfg.provider, "text-embedding-3-small")
        headers = {
            "Authorization": f"Bearer {cfg.api_key}",
            "Content-Type": "application/json",
        }
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for i in range(0, len(texts), 64):
                batch = [t[:12000] for t in texts[i : i + 64]]
                payload: dict[str, Any] = {"model": model, "input": batch}
                if "embedding-3" in model:
                    payload["dimensions"] = self.embedding_dimensions
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 429:
                    raise RateLimitError(f"{cfg.provider} embeddings 429: {resp.text[:250]}")
                if resp.status_code >= 400:
                    raise LLMRouterError(f"{cfg.provider} embeddings HTTP {resp.status_code}: {resp.text[:250]}")
                data = resp.json()
                for item in sorted(data.get("data", []), key=lambda x: x.get("index", 0)):
                    vectors.append(self._fit_dimensions(item.get("embedding", [])))
        return vectors

    def _fit_dimensions(self, vec: list[float]) -> list[float]:
        target = self.embedding_dimensions
        if len(vec) == target:
            return vec
        if len(vec) > target:
            return vec[:target]
        return vec + [0.0] * (target - len(vec))
