"""Automated website crawler and semantic Markdown extractor.

Features:
- sitemap.xml & RSS feed discovery
- Internal link BFS traversal scoped to same domain
- BeautifulSoup4 semantic HTML -> clean Markdown (strips nav, footer, scripts, cookie banners)
- Optional Playwright fallback for JS-rendered SPAs when static text is too thin
- SHA-256 content hashing for incremental change detection
"""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin, urldefrag, urlparse
from xml.etree import ElementTree as ET

import httpx
from bs4 import BeautifulSoup, NavigableString, Tag

from app.core.config import get_settings
from app.core.security import sha256_text

logger = logging.getLogger(__name__)

_NOISE_TAGS = {"script", "style", "noscript", "svg", "canvas", "iframe", "header", "footer", "nav", "aside", "form"}
_NOISE_CLASS_KEYWORDS = (
    "cookie", "consent", "banner", "popup", "modal", "navbar", "nav-bar",
    "footer", "sidebar", "breadcrumb", "newsletter", "advertisement", "ads-",
)
_SKIP_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".pdf", ".zip",
    ".tar", ".gz", ".mp4", ".mp3", ".woff", ".woff2", ".css", ".js", ".json",
)


@dataclass
class CrawledPage:
    url: str
    title: str
    markdown: str
    content_hash: str
    used_playwright: bool = False


def _normalize_url(url: str) -> str:
    clean, _ = urldefrag(url.strip())
    return clean.rstrip("/") if clean.endswith("/") and urlparse(clean).path not in ("", "/") else clean


def _is_same_domain(url: str, root_netloc: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    return parsed.netloc.lower() == root_netloc.lower()


def _should_skip_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in _SKIP_EXTENSIONS)


def _strip_noise(soup: BeautifulSoup) -> None:
    for tag in list(soup.find_all(_NOISE_TAGS)):
        tag.decompose()

    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or tag.attrs is None:
            continue
        classes = " ".join(tag.get("class", [])).lower()
        el_id = str(tag.get("id", "")).lower()
        role = str(tag.get("role", "")).lower()
        if role in ("navigation", "banner", "contentinfo", "complementary"):
            tag.decompose()
            continue
        haystack = f"{classes} {el_id}"
        if any(kw in haystack for kw in _NOISE_CLASS_KEYWORDS):
            # Avoid nuking the whole document body
            if tag.name not in ("body", "html", "main", "article"):
                tag.decompose()


def _node_to_markdown(node: Tag | NavigableString) -> str:
    if isinstance(node, NavigableString):
        text = re.sub(r"\s+", " ", str(node))
        return text

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()
    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        level = int(name[1])
        text = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
        return f"\n\n{'#' * level} {text}\n\n" if text else ""
    if name == "p":
        text = "".join(_node_to_markdown(c) for c in node.children).strip()
        return f"\n\n{text}\n\n" if text else ""
    if name == "br":
        return "\n"
    if name in ("ul", "ol"):
        items = []
        for idx, li in enumerate(node.find_all("li", recursive=False), start=1):
            li_text = re.sub(r"\s+", " ", "".join(_node_to_markdown(c) for c in li.children)).strip()
            if li_text:
                prefix = f"{idx}." if name == "ol" else "-"
                items.append(f"{prefix} {li_text}")
        return ("\n\n" + "\n".join(items) + "\n\n") if items else ""
    if name == "pre":
        code = node.get_text().strip("\n")
        return f"\n\n```\n{code}\n```\n\n" if code else ""
    if name == "code":
        txt = node.get_text(strip=True)
        return f"`{txt}`" if txt else ""
    if name == "a":
        label = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
        href = node.get("href", "").strip()
        if label and href and href.startswith(("http://", "https://")):
            return f"[{label}]({href})"
        return label
    if name == "blockquote":
        txt = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
        return f"\n\n> {txt}\n\n" if txt else ""
    if name == "table":
        rows = []
        for tr in node.find_all("tr"):
            cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        out = [
            "| " + " | ".join(rows[0]) + " |",
            "| " + " | ".join(["---"] * len(rows[0])) + " |",
        ]
        for r in rows[1:]:
            padded = [r[i] if i < len(r) else "" for i in range(len(rows[0]))]
            out.append("| " + " | ".join(padded) + " |")
        return "\n\n" + "\n".join(out) + "\n\n"

    return "".join(_node_to_markdown(c) for c in node.children)


def html_to_markdown(html: str, fallback_title: str = "") -> tuple[str, str, list[str]]:
    """Extracts (title, clean_markdown, internal_hrefs) from raw HTML."""
    soup = BeautifulSoup(html, "lxml")

    title = fallback_title
    if soup.title and soup.title.string:
        title = soup.title.string.strip()

    raw_links: list[str] = []
    for a in soup.find_all("a", href=True):
        raw_links.append(str(a["href"]).strip())

    _strip_noise(soup)
    root = soup.find("main") or soup.find("article") or soup.body or soup
    md = _node_to_markdown(root)
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return title or fallback_title, md, raw_links


async def _fetch_playwright_html(url: str, timeout_ms: int = 20000) -> Optional[str]:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.debug("Playwright not installed; skipping SPA render fallback.")
        return None

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=get_settings().crawl_user_agent)
            page = await context.new_page()
            await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            html = await page.content()
            await browser.close()
            return html
    except Exception as exc:
        logger.warning("Playwright render failed for %s: %s", url, exc)
        return None


async def _discover_sitemap_urls(client: httpx.AsyncClient, root_url: str, root_netloc: str, max_urls: int) -> list[str]:
    parsed = urlparse(root_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    candidates = [f"{origin}/sitemap.xml", f"{origin}/sitemap_index.xml", f"{origin}/rss.xml", f"{origin}/feed.xml"]
    discovered: list[str] = []
    seen: set[str] = set()

    for sm_url in candidates:
        if len(discovered) >= max_urls:
            break
        try:
            resp = await client.get(sm_url)
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.text)
            for elem in root.iter():
                tag = elem.tag.split("}")[-1].lower()
                if tag in ("loc", "link") and elem.text:
                    loc = _normalize_url(elem.text)
                    if loc.startswith(("http://", "https://")) and _is_same_domain(loc, root_netloc) and not _should_skip_url(loc):
                        if loc not in seen:
                            seen.add(loc)
                            discovered.append(loc)
                            if len(discovered) >= max_urls:
                                break
        except Exception:
            continue
    return discovered


async def crawl_website(
    root_url: str,
    max_pages: int = 25,
    use_playwright: Optional[bool] = None,
) -> list[CrawledPage]:
    settings = get_settings()
    start_url = root_url.strip()
    if not start_url.startswith(("http://", "https://")):
        start_url = f"https://{start_url}"
    start_url = _normalize_url(start_url)
    root_netloc = urlparse(start_url).netloc

    allow_playwright = settings.enable_playwright_fallback if use_playwright is None else use_playwright
    headers = {"User-Agent": settings.crawl_user_agent, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

    pages: list[CrawledPage] = []
    visited: set[str] = set()
    queue: deque[str] = deque([start_url])

    async with httpx.AsyncClient(headers=headers, timeout=settings.crawl_timeout_seconds, follow_redirects=True) as client:
        # Seed queue with sitemap/RSS discovered URLs
        sitemap_urls = await _discover_sitemap_urls(client, start_url, root_netloc, max_pages)
        for u in sitemap_urls:
            if u != start_url:
                queue.append(u)

        while queue and len(pages) < max_pages:
            current_url = _normalize_url(queue.popleft())
            if current_url in visited or _should_skip_url(current_url):
                continue
            visited.add(current_url)

            html = ""
            used_pw = False
            try:
                resp = await client.get(current_url)
                ctype = resp.headers.get("content-type", "").lower()
                if resp.status_code >= 400 or ("html" not in ctype and "xml" not in ctype and "text" not in ctype):
                    continue
                html = resp.text
            except Exception as exc:
                logger.warning("HTTP crawl error for %s: %s", current_url, exc)
                if not allow_playwright:
                    continue

            title, markdown, links = html_to_markdown(html, fallback_title=current_url)

            # SPA fallback: if extracted content is very thin, try Playwright headless render
            if allow_playwright and len(markdown) < 180:
                pw_html = await _fetch_playwright_html(current_url, timeout_ms=int(settings.crawl_timeout_seconds * 1000))
                if pw_html:
                    pw_title, pw_md, pw_links = html_to_markdown(pw_html, fallback_title=title or current_url)
                    if len(pw_md) > len(markdown):
                        title, markdown, links = pw_title, pw_md, pw_links
                        used_pw = True

            if len(markdown) >= 40:
                pages.append(
                    CrawledPage(
                        url=current_url,
                        title=title or current_url,
                        markdown=markdown,
                        content_hash=sha256_text(markdown),
                        used_playwright=used_pw,
                    )
                )

            for href in links:
                if href.startswith(("mailto:", "tel:", "javascript:", "#")):
                    continue
                abs_url = _normalize_url(urljoin(current_url, href))
                if _is_same_domain(abs_url, root_netloc) and abs_url not in visited and not _should_skip_url(abs_url):
                    queue.append(abs_url)

    return pages
