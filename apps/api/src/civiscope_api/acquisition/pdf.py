"""Opt-in PDF text extraction with page-aware offsets.

The PDF is parsed in a separate, isolated Python process with a CPU limit and a wall-clock
timeout. The text keeps one span per page, so a quoted passage can be cited by page number.
A PDF with no text layer is reported as empty (no OCR is attempted), an encrypted one as failed,
and a capped or partly unreadable one as partial.
"""

import asyncio
import contextlib
import json
import re
import sys
from dataclasses import dataclass, field
from enum import StrEnum

from civiscope_api.acquisition.declarations import (
    PageDeclarations,
    normalise_language,
    pdf_date_candidate,
)
from civiscope_api.acquisition.extract import ExtractedDocument
from civiscope_api.contracts import MethodRef

PDF_TYPES = frozenset({"application/pdf"})
PDF_METHOD = MethodRef(name="civiscope-pdf-text", version="1")
MAX_PDF_TEXT_CHARS = 400_000
MAX_PASSAGE_CHARS = 1_200
"""A longer paragraph is split at the end of a sentence that closes a line."""
SHORT_LINE_SHARE = 0.7
"""A line shorter than this share of the page's longest line closes its paragraph."""
_MAX_OUTPUT_BYTES = 8_000_000
"""Most the worker may write; more is killed, not buffered."""
_READ_CHUNK_BYTES = 65_536
WORKER = ("-I", "-m", "civiscope_api.acquisition.pdf_worker")
"""Isolated mode: no environment variables, user site or current directory on the path."""
_SENTENCE_END = re.compile(r"[.!?:;»\"”)]$")
_GLYPH_CODE = re.compile(r"/gid\d+|/g\d+|/uni[0-9A-Fa-f]{4,}|/cid\d+")
UNREADABLE_SHARE = 0.3
"""A page whose non-space characters are more than this share glyph codes, replacement or
private-use characters has no usable text layer (fonts without a Unicode mapping)."""


@dataclass(frozen=True)
class PdfLimits:
    max_pages: int = 50
    timeout_seconds: float = 20.0


class PdfOutcome(StrEnum):
    EXTRACTED = "extracted"
    PARTIAL = "partial"
    EMPTY = "empty"
    FAILED = "failed"


@dataclass(frozen=True)
class ExtractedPdf:
    outcome: PdfOutcome
    message: str | None = None
    title: str | None = None
    language: str | None = None
    text: str = ""
    passages: tuple[tuple[int, int], ...] = ()
    pages: tuple[tuple[int, int, int], ...] = ()
    """(page number, start, end) for every extracted page, in order."""
    dates: tuple[tuple[str, str], ...] = field(default=())
    """(raw value, PDF info key) for /CreationDate and /ModDate."""


def pdf_document(pdf: ExtractedPdf) -> ExtractedDocument:
    """The collector's view of an extracted PDF. A PDF has no links, feeds or DOM structure."""
    language = normalise_language(pdf.language)
    dates = tuple(
        candidate
        for raw, key in pdf.dates
        if (candidate := pdf_date_candidate(raw, key)) is not None
    )
    return ExtractedDocument(
        title=pdf.title,
        language=(pdf.language or "").strip()[:35] or None,
        text=pdf.text,
        passages=pdf.passages,
        links=(),
        feed_urls=(),
        declared_published_at=None,
        declarations=PageDeclarations(
            language_evidence=((language, "pdf:lang"),) if language else (),
            date_candidates=dates,
        ),
        pages=pdf.pages,
        partial_reason=pdf.message if pdf.outcome is PdfOutcome.PARTIAL else None,
    )


def looks_like_pdf(body: bytes) -> bool:
    return body[:1024].lstrip().startswith(b"%PDF-")


async def extract_pdf(body: bytes, limits: PdfLimits | None = None) -> ExtractedPdf:
    """Extract the text of ``body``. Never raises for a bad file; a timeout is a failure."""
    limits = limits or PdfLimits()
    timeout = max(limits.timeout_seconds, 0.5)
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *WORKER,
            str(limits.max_pages),
            str(int(timeout) + 1),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        return ExtractedPdf(PdfOutcome.FAILED, f"PDF extraction could not start: {error.errno}")
    try:
        output = await asyncio.wait_for(_exchange(process, body), timeout=timeout)
    except TimeoutError:
        await _stop(process)
        return ExtractedPdf(
            PdfOutcome.FAILED, f"PDF text extraction did not finish within {timeout:.1f}s"
        )
    if output is None:
        await _stop(process)
        return ExtractedPdf(
            PdfOutcome.FAILED,
            f"PDF text extraction wrote more than {_MAX_OUTPUT_BYTES} bytes; it was stopped",
        )
    if process.returncode != 0:
        return ExtractedPdf(PdfOutcome.FAILED, "PDF text extraction stopped with an error")
    try:
        result = json.loads(output)
    except ValueError:
        return ExtractedPdf(PdfOutcome.FAILED, "PDF text extraction returned no result")
    return _assemble(result, limits)


async def _exchange(process: asyncio.subprocess.Process, body: bytes) -> bytes | None:
    """Send ``body`` and read the answer, or None as soon as it passes ``_MAX_OUTPUT_BYTES``.

    Read in chunks so the parent never holds more than the limit plus one chunk: communicate()
    would buffer everything the child writes before we could look at its size.
    """

    async def feed() -> None:
        try:
            process.stdin.write(body)
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the child stopped reading; its exit status says why
        finally:
            process.stdin.close()

    feeder = asyncio.create_task(feed())
    chunks: list[bytes] = []
    size = 0
    try:
        while chunk := await process.stdout.read(_READ_CHUNK_BYTES):
            size += len(chunk)
            if size > _MAX_OUTPUT_BYTES:
                return None
            chunks.append(chunk)
        await process.wait()
    finally:
        feeder.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await feeder
    return b"".join(chunks)


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()


def _assemble(result: dict, limits: PdfLimits) -> ExtractedPdf:
    if result.get("encrypted"):
        return ExtractedPdf(PdfOutcome.FAILED, "the PDF is encrypted; it was not decrypted")
    if error := result.get("error"):
        return ExtractedPdf(PdfOutcome.FAILED, str(error)[:500])
    page_texts = [str(page) for page in result.get("pages") or []]
    page_count = int(result.get("page_count") or 0)
    failed = [int(n) for n in result.get("failed_pages") or []]

    parts: list[str] = []
    length = 0
    passages: list[tuple[int, int]] = []
    pages: list[tuple[int, int, int]] = []
    blank: list[int] = []
    unmapped: list[int] = []
    truncated = False
    for number, raw in enumerate(page_texts, start=1):
        if _unreadable(raw):
            unmapped.append(number)
            raw = ""
        paragraphs = _paragraphs(raw)
        if not paragraphs and number not in failed and number not in unmapped:
            blank.append(number)
        page_start: int | None = None
        for paragraph in paragraphs:
            if length + len(paragraph) + 1 > MAX_PDF_TEXT_CHARS:
                truncated = True
                break
            if parts:
                parts.append("\n")
                length += 1
            if page_start is None:
                page_start = length  # after the separator, so a page span holds only its text
            passages.append((length, length + len(paragraph)))
            parts.append(paragraph)
            length += len(paragraph)
        pages.append((number, length if page_start is None else page_start, length))
        if truncated:
            break
    text = "".join(parts)
    dates = tuple(
        (str(result[key]), name)
        for key, name in (("creation_date", "CreationDate"), ("modification_date", "ModDate"))
        if result.get(key)
    )
    common = {
        "title": result.get("title"),
        "language": result.get("language"),
        "text": text,
        "passages": tuple(passages),
        "pages": tuple(pages),
        "dates": dates,
    }
    if not text.strip():
        message = f"no text layer on any of the {len(page_texts)} page(s); OCR was not attempted"
        if unmapped:
            message = (
                f"the text of page(s) {_numbers(unmapped)} is glyph codes with no Unicode "
                "mapping, so it cannot be read; OCR was not attempted"
            )
        if failed:
            message = f"no readable text; page(s) {_numbers(failed)} could not be read"
        return ExtractedPdf(PdfOutcome.EMPTY, message, **{**common, "pages": ()})
    missing: list[str] = []
    if page_count > len(page_texts):
        missing.append(f"only the first {len(page_texts)} of {page_count} pages were extracted")
    if truncated:
        missing.append(f"the text stops at {len(text)} characters")
    if failed:
        missing.append(f"page(s) {_numbers(failed)} could not be read")
    if blank:
        missing.append(f"page(s) {_numbers(blank)} have no text layer; OCR was not attempted")
    if unmapped:
        missing.append(f"page(s) {_numbers(unmapped)} are glyph codes with no Unicode mapping")
    if missing:
        return ExtractedPdf(PdfOutcome.PARTIAL, "; ".join(missing)[:500], **common)
    return ExtractedPdf(PdfOutcome.EXTRACTED, None, **common)


def _unreadable(raw: str) -> bool:
    visible = "".join(raw.split())
    if not visible:
        return False
    coded = sum(len(match) for match in _GLYPH_CODE.findall(raw))
    odd = sum(1 for c in visible if c == "\ufffd" or "\ue000" <= c <= "\uf8ff")
    return (coded + odd) / len(visible) > UNREADABLE_SHARE


def _paragraphs(raw: str) -> list[str]:
    """Join a page's layout lines into paragraphs.

    A blank line ends a paragraph, and so does a line clearly shorter than the page's longest
    one: the last line of a paragraph, a heading. Wrapped lines run close to the full width.
    """
    lines = [" ".join(line.split()) for line in raw.splitlines()]
    longest = max((len(line) for line in lines), default=0)
    paragraphs: list[str] = []
    current: list[str] = []
    size = 0
    for line in lines:
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current, size = [], 0
            continue
        current.append(line)
        size += len(line) + 1
        short = len(line) < SHORT_LINE_SHARE * longest
        if short or (size >= MAX_PASSAGE_CHARS and _SENTENCE_END.search(line)):
            paragraphs.append(" ".join(current))
            current, size = [], 0
    if current:
        paragraphs.append(" ".join(current))
    return paragraphs


def _numbers(numbers: list[int]) -> str:
    shown = ", ".join(str(n) for n in numbers[:10])
    return shown + (f" and {len(numbers) - 10} more" if len(numbers) > 10 else "")
