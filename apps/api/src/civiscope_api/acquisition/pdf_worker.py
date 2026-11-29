"""Child process for PDF text extraction: a PDF on stdin, one JSON object on stdout.

Started as ``python -I -m civiscope_api.acquisition.pdf_worker MAX_PAGES CPU_SECONDS`` by
``pdf.extract_pdf``. A broken or hostile PDF can only hang or exhaust this process, which the
parent kills on its timeout. Nothing in the file is executed: pypdf only parses it, and
JavaScript, forms, attachments and links are ignored. Encrypted files are reported, not opened.
"""

import contextlib
import io
import json
import logging
import sys


def _limit_resources(cpu_seconds: int) -> None:
    try:
        import resource
    except ImportError:  # not on every platform
        return
    for limit, value in (
        (resource.RLIMIT_CPU, cpu_seconds),
        (resource.RLIMIT_AS, 1_073_741_824),  # 1 GiB; macOS refuses it, Linux enforces it
    ):
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(limit, (value, value))


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:500] or None


def extract(body: bytes, max_pages: int) -> dict[str, object]:
    from pypdf import PdfReader

    logging.disable(logging.CRITICAL)  # pypdf reports damaged files through logging
    try:
        reader = PdfReader(io.BytesIO(body), strict=False)
    except Exception as error:
        return {"error": f"the PDF could not be read: {type(error).__name__}"}
    if reader.is_encrypted:
        return {"encrypted": True}
    try:
        page_count = len(reader.pages)
    except Exception as error:
        return {"error": f"the PDF page tree could not be read: {type(error).__name__}"}
    pages: list[str] = []
    failed: list[int] = []
    for index in range(min(page_count, max_pages)):
        try:
            pages.append(reader.pages[index].extract_text() or "")
        except Exception:
            pages.append("")
            failed.append(index + 1)
    try:
        metadata = reader.metadata or {}
    except Exception:
        metadata = {}
    try:
        language = reader.trailer["/Root"].get("/Lang")
    except Exception:
        language = None
    return {
        "page_count": page_count,
        "pages": pages,
        "failed_pages": failed,
        "title": _text(metadata.get("/Title")),
        "creation_date": _text(metadata.get("/CreationDate")),
        "modification_date": _text(metadata.get("/ModDate")),
        "language": _text(language),
    }


def main() -> None:
    max_pages, cpu_seconds = int(sys.argv[1]), int(sys.argv[2])
    _limit_resources(cpu_seconds)
    result = extract(sys.stdin.buffer.read(), max_pages)
    sys.stdout.write(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
