"""Recursive Markdown-header semantic chunker.

Splits Markdown text into ~600-token chunks with ~120-token overlap while preserving
section headings, page title, source URL, platform_id, and source_type metadata.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.security import sha256_text

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def estimate_tokens(text: str) -> int:
    """Fast token estimate (~4 characters per token for English prose)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


@dataclass
class TextChunk:
    content: str
    content_hash: str
    token_count: int
    page_title: Optional[str]
    section_heading: Optional[str]
    source_url: Optional[str]
    source_type: str
    platform_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


def _split_by_headings(markdown: str) -> list[tuple[Optional[str], str]]:
    """Splits markdown into (section_heading, body) tuples."""
    matches = list(_HEADING_RE.finditer(markdown))
    if not matches:
        return [(None, markdown.strip())] if markdown.strip() else []

    sections: list[tuple[Optional[str], str]] = []
    if matches[0].start() > 0:
        preamble = markdown[: matches[0].start()].strip()
        if preamble:
            sections.append((None, preamble))

    for idx, match in enumerate(matches):
        heading = match.group(2).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        body = markdown[start:end].strip()
        if body:
            sections.append((heading, body))
    return sections


def _recursive_split(text: str, target_chars: int, overlap_chars: int) -> list[str]:
    """Recursively splits text by paragraphs, lines, sentences, then hard character slice."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= target_chars:
        return [cleaned]

    separators = ["\n\n", "\n", ". ", " "]
    parts: list[str] = []
    for sep in separators:
        if sep in cleaned:
            raw_parts = cleaned.split(sep)
            parts = [p if sep.strip() == "" else (p + (sep if sep == ". " else "")).strip() for p in raw_parts if p.strip()]
            if len(parts) > 1:
                break

    if len(parts) <= 1:
        # Hard slice fallback for unbroken text
        slices: list[str] = []
        step = max(1, target_chars - overlap_chars)
        for i in range(0, len(cleaned), step):
            chunk = cleaned[i : i + target_chars].strip()
            if chunk:
                slices.append(chunk)
        return slices

    chunks: list[str] = []
    current = ""
    for part in parts:
        candidate = f"{current}\n\n{part}".strip() if current else part
        if len(candidate) <= target_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
                tail = current[-overlap_chars:].strip() if overlap_chars > 0 else ""
                # Avoid splitting mid-word in overlap
                if tail and " " in tail:
                    tail = tail[tail.index(" ") + 1 :]
                current = f"{tail}\n\n{part}".strip() if tail else part
            else:
                sub_chunks = _recursive_split(part, target_chars, overlap_chars)
                chunks.extend(sub_chunks[:-1])
                current = sub_chunks[-1] if sub_chunks else ""

            if len(current) > target_chars * 1.4:
                sub_chunks = _recursive_split(current, target_chars, overlap_chars)
                chunks.extend(sub_chunks[:-1])
                current = sub_chunks[-1] if sub_chunks else ""

    if current:
        chunks.append(current)
    return chunks


def chunk_markdown(
    markdown: str,
    *,
    platform_id: str,
    source_type: str,
    page_title: Optional[str] = None,
    source_url: Optional[str] = None,
    target_tokens: int = 600,
    overlap_tokens: int = 120,
    extra_metadata: Optional[dict[str, Any]] = None,
) -> list[TextChunk]:
    """Chunks markdown preserving header hierarchy and emitting structured TextChunk items."""
    if not markdown or not markdown.strip():
        return []

    target_chars = target_tokens * 4
    overlap_chars = overlap_tokens * 4
    sections = _split_by_headings(markdown)

    result: list[TextChunk] = []
    base_meta = dict(extra_metadata or {})
    chunk_index = 0

    for heading, body in sections:
        pieces = _recursive_split(body, target_chars=target_chars, overlap_chars=overlap_chars)
        for piece in pieces:
            prefix = f"## {heading}\n\n" if heading else ""
            full_text = f"{prefix}{piece}".strip()
            if not full_text:
                continue
            result.append(
                TextChunk(
                    content=full_text,
                    content_hash=sha256_text(full_text),
                    token_count=estimate_tokens(full_text),
                    page_title=page_title,
                    section_heading=heading,
                    source_url=source_url,
                    source_type=source_type,
                    platform_id=platform_id,
                    metadata={**base_meta, "chunk_index": chunk_index},
                )
            )
            chunk_index += 1

    return result
