"""Document parser supporting PDF (PyMuPDF), DOCX, TXT, MD, and CSV."""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass


class DocumentParseError(ValueError):
    """Raised when an uploaded document format is unsupported or corrupted."""


@dataclass
class ParsedDocument:
    title: str
    markdown: str
    file_type: str


def parse_document_bytes(filename: str, content: bytes) -> ParsedDocument:
    ext = os.path.splitext(filename)[1].lower()
    base_title = os.path.splitext(os.path.basename(filename))[0] or filename

    if ext == ".pdf":
        return ParsedDocument(title=base_title, markdown=_parse_pdf(content), file_type="pdf")
    if ext == ".docx":
        return ParsedDocument(title=base_title, markdown=_parse_docx(content), file_type="docx")
    if ext in (".txt", ".md", ".markdown"):
        text = _decode_text(content)
        return ParsedDocument(title=base_title, markdown=text, file_type=ext.lstrip("."))
    if ext == ".csv":
        return ParsedDocument(title=base_title, markdown=_parse_csv(content), file_type="csv")

    raise DocumentParseError(f"Unsupported file type '{ext}'. Supported types: PDF, DOCX, TXT, MD, CSV.")


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore").strip()


def _parse_pdf(content: bytes) -> str:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise DocumentParseError("PyMuPDF (fitz) is not installed on the server.") from exc

    parts: list[str] = []
    with fitz.open(stream=content, filetype="pdf") as doc:
        for page_num, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if text:
                parts.append(f"## Page {page_num}\n\n{text}")
    return "\n\n".join(parts).strip()


def _parse_docx(content: bytes) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise DocumentParseError("python-docx is not installed on the server.") from exc

    doc = Document(io.BytesIO(content))
    lines: list[str] = []
    for para in doc.paragraphs:
        txt = para.text.strip()
        if not txt:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if style_name.startswith("heading 1"):
            lines.append(f"# {txt}")
        elif style_name.startswith("heading 2"):
            lines.append(f"## {txt}")
        elif style_name.startswith("heading 3"):
            lines.append(f"### {txt}")
        else:
            lines.append(txt)

    for table in doc.tables:
        rows = [[cell.text.strip().replace("\n", " ") for cell in row.cells] for row in table.rows]
        if rows:
            header = rows[0]
            lines.append("| " + " | ".join(header) + " |")
            lines.append("| " + " | ".join(["---"] * len(header)) + " |")
            for row in rows[1:]:
                lines.append("| " + " | ".join(row) + " |")

    return "\n\n".join(lines).strip()


def _parse_csv(content: bytes) -> str:
    text = _decode_text(content)
    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    if not rows:
        return ""
    header = [h.strip() for h in rows[0]]
    md_lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * len(header)) + " |",
    ]
    for row in rows[1:]:
        padded = [row[i].strip().replace("\n", " ") if i < len(row) else "" for i in range(len(header))]
        md_lines.append("| " + " | ".join(padded) + " |")
    return "\n".join(md_lines)
