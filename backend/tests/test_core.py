"""Unit tests for OmniAgent core security, chunking, parsing, crawling, and LLMRouter fallback."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import AsyncGenerator

import pytest
from cryptography.fernet import Fernet

# Ensure backend package is importable when run from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.security import (
    EncryptionError,
    decrypt_secret,
    encrypt_secret,
    generate_widget_key,
    is_origin_allowed,
    mask_api_key,
)
from app.services.chunker import chunk_markdown
from app.services.crawler import html_to_markdown
from app.services.doc_parser import DocumentParseError, parse_document_bytes
from app.services.llm_router import LLMRouter, ProviderConfig, RateLimitError
from app.services.rag_engine import RetrievedChunk, build_strict_grounding_prompt


def test_fernet_roundtrip_and_invalid_key():
    key = Fernet.generate_key().decode()
    secret = "AIzaSyTestSecretKey_1234567890"
    enc = encrypt_secret(secret, key=key)
    assert enc != secret
    assert decrypt_secret(enc, key=key) == secret

    other_key = Fernet.generate_key().decode()
    with pytest.raises(EncryptionError):
        decrypt_secret(enc, key=other_key)


def test_mask_and_widget_key():
    assert mask_api_key("AIzaSy1234567890abcd") == "AIza...abcd"
    assert mask_api_key("short") == "*****"
    wk = generate_widget_key()
    assert wk.startswith("pk_live_")
    assert len(wk) > 20


def test_origin_allowlist():
    assert is_origin_allowed("https://app.example.com", ["https://*.example.com"])
    assert is_origin_allowed("https://example.com", ["https://example.com"])
    assert not is_origin_allowed("https://evil.com", ["https://example.com"])
    assert is_origin_allowed(None, ["https://example.com"])  # Mobile / non-browser client
    assert is_origin_allowed("https://anything.com", [])


def test_markdown_chunker_preserves_headers_and_overlap():
    md = (
        "# Pricing\n\n"
        + ("OmniAgent supports unlimited platforms with BYOK keys. " * 90)
        + "\n\n## Enterprise\n\n"
        + "Custom SLAs and dedicated VPC deployments are available."
    )
    chunks = chunk_markdown(
        md,
        platform_id="00000000-0000-0000-0000-000000000001",
        source_type="website",
        page_title="Pricing Page",
        source_url="https://example.com/pricing",
        target_tokens=300,
        overlap_tokens=60,
    )
    assert len(chunks) >= 3
    assert any(c.section_heading == "Pricing" for c in chunks)
    assert any(c.section_heading == "Enterprise" for c in chunks)
    assert all(c.source_url == "https://example.com/pricing" for c in chunks)
    assert all(c.content_hash for c in chunks)


def test_doc_parser_csv_and_reject_unknown():
    csv_data = b"plan,price\nStarter,$0\nPro,$49\n"
    parsed = parse_document_bytes("plans.csv", csv_data)
    assert parsed.file_type == "csv"
    assert "| plan | price |" in parsed.markdown
    assert "| Pro | $49 |" in parsed.markdown

    with pytest.raises(DocumentParseError):
        parse_document_bytes("malware.exe", b"nope")


def test_html_to_markdown_strips_noise():
    html = """
    <html>
      <head><title>Docs Home</title></head>
      <body>
        <nav><a href="/home">NavLink</a></nav>
        <div class="cookie-banner">Accept cookies!</div>
        <main>
          <h1>Getting Started</h1>
          <p>Install the widget script tag and pass your platform key.</p>
          <a href="/guide">Read guide</a>
        </main>
        <footer>Copyright 2026</footer>
      </body>
    </html>
    """
    title, md, links = html_to_markdown(html)
    assert title == "Docs Home"
    assert "Getting Started" in md
    assert "Install the widget" in md
    assert "Accept cookies" not in md
    assert "Copyright 2026" not in md
    assert "/guide" in links


def test_strict_grounding_prompt_contains_fallback_and_golden():
    chunks = [
        RetrievedChunk(
            id="1",
            source_type="golden_qa",
            source_url="https://example.com/refunds",
            page_title="Golden Q&A",
            section_heading="Refund Policy",
            content="Refunds are processed within 14 days.",
            semantic_score=0.92,
            fts_score=0.8,
            rrf_score=0.05,
        )
    ]
    prompt = build_strict_grounding_prompt("Be concise.", "Sorry, I don't know.", chunks)
    assert "VERIFIED GOLDEN Q&A" in prompt
    assert "Sorry, I don't know." in prompt
    assert "https://example.com/refunds" in prompt


def test_llm_router_fallback_on_429():
    primary = ProviderConfig(provider="gemini", api_key="k1", model="gemini-2.5-flash", is_primary=True)
    fallback = ProviderConfig(provider="openrouter", api_key="k2", model="openai/gpt-4o-mini", is_fallback=True)
    router = LLMRouter([primary, fallback])

    async def fake_stream_single(cfg, system_prompt, messages, temperature, max_tokens) -> AsyncGenerator[str, None]:
        if cfg.provider == "gemini":
            raise RateLimitError("HTTP 429 quota exceeded")
        yield "Hello "
        yield "from fallback!"

    router._stream_single = fake_stream_single  # type: ignore[method-assign]

    text, prov, model = asyncio.run(router.generate("sys", [{"role": "user", "content": "hi"}]))
    assert text == "Hello from fallback!"
    assert prov == "openrouter"
    assert model == "openai/gpt-4o-mini"
