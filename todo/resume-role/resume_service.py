"""Deferred in-memory resume parsing and PII-free DOCX/PDF generation."""

from __future__ import annotations

import io
import re
import zipfile
from html import escape
from typing import Any

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .privacy import redact_text, redact_value

MAX_RESUME_BYTES = 10 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 40
_HEADING = re.compile(r"^[A-Z][A-Z0-9 &/,+()-]{1,60}$")
_SUPPORTED_FORMATS = {"docx", "pdf"}


class ResumeError(ValueError):
    """A resume is unsafe, unsupported, or cannot be parsed without OCR."""


def _sections_from_text(text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_label = "Resume"
    current_lines: list[str] = []

    def flush() -> None:
        content = "\n".join(line for line in current_lines if line.strip()).strip()
        if content:
            sections.append({"label": current_label, "content": content})

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        is_heading = len(line) <= 64 and (
            _HEADING.fullmatch(line)
            or (line.istitle() and len(line.split()) <= 7 and not line.endswith((".", ",", ";")))
        )
        if is_heading and current_lines:
            flush()
            current_label = line
            current_lines = []
        elif is_heading and not current_lines and current_label == "Resume":
            current_label = line
        else:
            current_lines.append(line)
    flush()
    if not sections and text.strip():
        sections = [{"label": "Resume", "content": text.strip()}]
    return sections


def _read_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if (
                len(infos) > 200
                or sum(item.file_size for item in infos) > MAX_DOCX_UNCOMPRESSED_BYTES
                or "[Content_Types].xml" not in archive.namelist()
                or "word/document.xml" not in archive.namelist()
            ):
                raise ResumeError("DOCX structure exceeds safe limits or is incomplete.")
        document = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError) as exc:
        if isinstance(exc, ResumeError):
            raise
        raise ResumeError("DOCX file is invalid.") from exc
    content = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            content.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(content)


def _read_pdf(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ResumeError("Encrypted PDFs must be locally converted before upload.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ResumeError("PDF exceeds the 40-page limit.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except ResumeError:
        raise
    except (PdfReadError, ValueError, OSError, KeyError, TypeError) as exc:
        raise ResumeError("PDF file is invalid or could not be parsed safely.") from exc
    if not text.strip():
        raise ResumeError("PDF contains no extractable text; OCR/image-only files are unsupported.")
    return text


def parse_resume_upload(filename: str, data: bytes) -> tuple[dict[str, Any], dict[str, int]]:
    """Parse an uploaded document from memory and return scrubbed flexible sections."""
    if not data or len(data) > MAX_RESUME_BYTES:
        raise ResumeError("Resume must be non-empty and no larger than 10 MiB.")
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in _SUPPORTED_FORMATS:
        raise ResumeError("Only DOCX and PDF resumes are supported.")
    if extension == "docx":
        if not data.startswith(b"PK"):
            raise ResumeError("File content does not match a DOCX document.")
        text = _read_docx(data)
    else:
        if not data.startswith(b"%PDF-"):
            raise ResumeError("File content does not match a PDF document.")
        text = _read_pdf(data)
    clean_text, redactions = redact_text(text)
    return {"category": "resume", "sections": _sections_from_text(clean_text)}, redactions


def normalize_resume(content: dict[str, Any]) -> dict[str, Any]:
    """Validate flexible resume sections without constraining section labels."""
    sections = content.get("sections")
    if not isinstance(sections, list) or not sections or len(sections) > 100:
        raise ResumeError("Resume content must contain 1 to 100 sections.")
    normalized: list[dict[str, str]] = []
    for section in sections:
        if not isinstance(section, dict):
            raise ResumeError("Each resume section must be an object.")
        label = section.get("label")
        body = section.get("content")
        if not isinstance(label, str) or not label.strip():
            raise ResumeError("Each resume section requires a label.")
        if isinstance(body, list):
            body = "\n".join(str(item) for item in body)
        if not isinstance(body, str):
            raise ResumeError("Resume section content must be text or a list of text.")
        normalized.append({"label": label.strip()[:120], "content": body[:100_000]})
    cleaned, _ = redact_value({"sections": normalized})
    return cleaned


def resume_text(content: dict[str, Any]) -> str:
    normalized = normalize_resume(content)
    return "\n\n".join(
        f"{section['label']}\n{section['content']}" for section in normalized["sections"]
    )


def render_resume(
    content: dict[str, Any],
    file_format: str,
    format_options: dict[str, Any] | None = None,
) -> bytes:
    """Build fresh documents with cleared metadata and no temporary files."""
    normalized = normalize_resume(content)
    rendered_text, _ = redact_text(resume_text(normalized))
    if rendered_text != resume_text(normalized):
        normalized = {"sections": _sections_from_text(rendered_text)}
    file_format = file_format.lower()
    if file_format not in _SUPPORTED_FORMATS:
        raise ResumeError("Output format must be DOCX or PDF.")
    options = format_options or {}
    font_size = options.get("font_size", 10)
    if not isinstance(font_size, (int, float)) or not 8 <= font_size <= 12:
        raise ResumeError("font_size must be between 8 and 12.")

    if file_format == "docx":
        document = Document()
        properties = document.core_properties
        for field in (
            "author",
            "category",
            "comments",
            "identifier",
            "keywords",
            "language",
            "last_modified_by",
            "subject",
            "title",
            "version",
        ):
            setattr(properties, field, "")
        for section in normalized["sections"]:
            document.add_heading(section["label"], level=2)
            for line in section["content"].splitlines():
                document.add_paragraph(line)
        output = io.BytesIO()
        document.save(output)
        return output.getvalue()

    output = io.BytesIO()
    styles = getSampleStyleSheet()
    body_style = styles["BodyText"]
    body_style.fontSize = float(font_size)
    body_style.leading = float(font_size) * 1.3
    story: list[Any] = []
    for index, section in enumerate(normalized["sections"]):
        if index:
            story.append(Spacer(1, 0.1 * inch))
        story.append(Paragraph(escape(section["label"]), styles["Heading2"]))
        for line in section["content"].splitlines():
            if line.strip():
                story.append(Paragraph(escape(line), body_style))
                story.append(Spacer(1, 0.04 * inch))
    document = SimpleDocTemplate(
        output,
        pagesize=LETTER,
        title="",
        author="",
        subject="",
        creator="",
        keywords="",
    )
    document.build(story)
    return output.getvalue()


