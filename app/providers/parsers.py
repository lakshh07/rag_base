import io
from dataclasses import dataclass
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.services.errors import UnsupportedFileError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MARKDOWN = "text/markdown"
TEXT = "text/plain"

_BY_EXTENSION = {".pdf": PDF, ".docx": DOCX, ".md": MARKDOWN, ".markdown": MARKDOWN, ".txt": TEXT}


@dataclass
class ParsedPage:
    text: str
    page: int | None  # 1-based for PDFs, None otherwise


def resolve_mime(filename: str, given: str | None) -> str:
    """Browsers send unreliable content-types, so trust the extension first"""
    mime = _BY_EXTENSION.get(Path(filename).suffix.lower())
    if mime is None and given in _BY_EXTENSION.values():
        mime = given
    if mime is None:
        raise UnsupportedFileError(f"Supported file types: {', '.join(_BY_EXTENSION.keys())}")
    return mime


def parse(data: bytes, mime_type: str) -> list[ParsedPage]:
    if mime_type == PDF:
        reader = PdfReader(io.BytesIO(data))
        return [ParsedPage(p.extract_text() or "", i) for i, p in enumerate(reader.pages, 1)]
    if mime_type == DOCX:
        doc = DocxDocument(io.BytesIO(data))
        return [ParsedPage("\n".join(p.text for p in doc.paragraphs), None)]
    if mime_type in (MARKDOWN, TEXT):
        return [ParsedPage(data.decode("utf-8-sig", errors="replace"), None)]
    raise UnsupportedFileError(f"No parser for {mime_type}")
