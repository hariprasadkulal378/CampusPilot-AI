import re
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError


class InvalidStudyPdf(Exception):
    pass


class StudyPdfPageLimitExceeded(Exception):
    pass


class StudyPdfHasNoText(Exception):
    pass


@dataclass(frozen=True)
class AcademicTextChunk:
    index: int
    page_number: int
    text: str


def extract_pdf_pages(content: bytes, max_pages: int) -> list[tuple[int, str]]:
    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise InvalidStudyPdf
        if len(reader.pages) > max_pages:
            raise StudyPdfPageLimitExceeded
        pages = [
            (page_number, page.extract_text() or "")
            for page_number, page in enumerate(reader.pages, start=1)
        ]
    except PdfReadError as error:
        raise InvalidStudyPdf from error

    if not any(text.strip() for _, text in pages):
        raise StudyPdfHasNoText
    return pages


def chunk_pdf_pages(
    pages: list[tuple[int, str]],
    chunk_size: int,
    overlap: int,
) -> list[AcademicTextChunk]:
    chunks: list[AcademicTextChunk] = []
    for page_number, raw_text in pages:
        paragraphs = re.split(r"\n\s*\n", raw_text.replace("\x00", " "))
        for paragraph in paragraphs:
            normalized = re.sub(r"\s+", " ", paragraph).strip()
            if not normalized:
                continue
            sentences = re.split(r"(?<=[.!?])\s+", normalized)
            current = ""
            for sentence in sentences:
                if len(sentence) > chunk_size:
                    if current:
                        chunks.append(AcademicTextChunk(len(chunks), page_number, current))
                        current = ""
                    for part in _split_long_text(sentence, chunk_size, overlap):
                        chunks.append(AcademicTextChunk(len(chunks), page_number, part))
                    continue

                candidate = f"{current} {sentence}".strip()
                if current and len(candidate) > chunk_size:
                    chunks.append(AcademicTextChunk(len(chunks), page_number, current))
                    prefix = _overlap_tail(current, overlap)
                    candidate = f"{prefix} {sentence}".strip() if prefix else sentence
                    if len(candidate) > chunk_size:
                        candidate = sentence
                current = candidate
            if current:
                chunks.append(AcademicTextChunk(len(chunks), page_number, current))

    if not chunks:
        raise StudyPdfHasNoText
    return chunks


def _overlap_tail(text: str, overlap: int) -> str:
    if overlap == 0:
        return ""
    tail = text[-overlap:]
    first_space = tail.find(" ")
    return tail[first_space + 1 :] if first_space >= 0 else tail


def _split_long_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            boundary_start = start + chunk_size // 2
            boundary = max(
                text.rfind(" ", boundary_start, end),
                text.rfind(",", boundary_start, end),
                text.rfind(";", boundary_start, end),
                text.rfind(".", boundary_start, end),
                text.rfind("?", boundary_start, end),
                text.rfind("!", boundary_start, end),
            )
            if boundary > boundary_start:
                end = boundary + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
        while start < len(text) and text[start].isspace():
            start += 1
    return chunks
