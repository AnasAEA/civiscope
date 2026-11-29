"""Opt-in PDF acquisition: bounded, isolated, page-aware, and explicit about what it misses."""

import asyncio
import time

import pytest
from acq_support import NOW, SEED, A, Site, page, policy
from acq_support import request as build_request
from pdf_samples import build_pdf, encrypted

from civiscope_api.acquisition import AcquisitionOptions, FeedSource, collect, pdf
from civiscope_api.acquisition.pdf import PDF_METHOD, PdfLimits, PdfOutcome, extract_pdf
from civiscope_api.contracts import (
    DateKind,
    ExtractionStatus,
    FetchStatus,
    RelationshipType,
    RunStatus,
)

SHARED = (
    "Les analyses du 10 novembre montrent que l'eau distribuée à Town A reste conforme "
    "aux limites de qualité."
)
REPORT = build_pdf(
    [
        ["Rapport sur l'eau potable", "", "Synthèse des prélèvements de novembre."],
        ["Résultats", "", SHARED],
        ["Annexe : méthode de prélèvement."],
    ],
    title="Rapport eau potable",
    created="D:20261110161943+01'00'",
    lang="fr-FR",
)
PDF_URL = f"{A}/news/rapport.pdf"
PDF_HEADERS = {"Content-Type": "application/pdf"}


def extract(body: bytes, **limits) -> pdf.ExtractedPdf:
    return asyncio.run(extract_pdf(body, PdfLimits(**limits)))


# --- extraction --------------------------------------------------------------------------------


def test_text_keeps_one_span_per_page() -> None:
    result = extract(REPORT)
    assert result.outcome is PdfOutcome.EXTRACTED and result.message is None
    assert result.title == "Rapport eau potable" and result.language == "fr-FR"
    assert [number for number, _, _ in result.pages] == [1, 2, 3]
    for _number, start, end in result.pages:
        assert result.text[start:end].strip()
    second = next((s, e) for n, s, e in result.pages if n == 2)
    assert SHARED in result.text[second[0] : second[1]]
    assert "Annexe : méthode de prélèvement." in result.text


def test_a_page_without_text_layer_makes_the_document_partial() -> None:
    result = extract(build_pdf([["Page one has text."], None, ["Page three has text."]]))
    assert result.outcome is PdfOutcome.PARTIAL
    assert result.message == "page(s) 2 have no text layer; OCR was not attempted"


def test_a_scanned_pdf_is_empty_and_says_ocr_was_not_attempted() -> None:
    result = extract(build_pdf([None, None]))
    assert result.outcome is PdfOutcome.EMPTY
    assert result.message == "no text layer on any of the 2 page(s); OCR was not attempted"


def test_glyph_codes_without_a_unicode_mapping_are_not_text() -> None:
    # What the CNIL flyer we captured gives: fonts with no ToUnicode map.
    coded = build_pdf([["/gid00049/gid00084/gid00065/gid00075/gid00072 /gid00068/gid00081"]])
    result = extract(coded)
    assert result.outcome is PdfOutcome.EMPTY
    assert "glyph codes with no Unicode mapping" in result.message


def test_an_encrypted_pdf_is_not_decrypted() -> None:
    result = extract(encrypted(REPORT))
    assert result.outcome is PdfOutcome.FAILED
    assert result.message == "the PDF is encrypted; it was not decrypted"
    assert result.text == ""


def test_a_broken_pdf_fails_without_raising() -> None:
    result = extract(b"%PDF-1.4\nnot really a pdf")
    assert result.outcome is PdfOutcome.FAILED and "could not be read" in result.message


def test_pages_past_the_cap_are_not_read() -> None:
    result = extract(build_pdf([[f"Page {n}."] for n in range(1, 8)]), max_pages=3)
    assert result.outcome is PdfOutcome.PARTIAL
    assert result.message == "only the first 3 of 7 pages were extracted"
    assert "Page 4." not in result.text


def test_a_slow_extraction_is_stopped(monkeypatch) -> None:
    monkeypatch.setattr(pdf, "WORKER", ("-I", "-c", "import time; time.sleep(30)"))
    result = extract(REPORT, timeout_seconds=0.5)
    assert result.outcome is PdfOutcome.FAILED
    assert result.message == "PDF text extraction did not finish within 0.5s"


ENDLESS_WRITER = (
    "import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n    sys.stdout.flush()"
)


def test_endless_output_is_stopped_at_the_limit_not_buffered(monkeypatch) -> None:
    # With communicate() this filled memory until the timeout; now it stops at the size limit.
    monkeypatch.setattr(pdf, "_MAX_OUTPUT_BYTES", 300_000)
    monkeypatch.setattr(pdf, "WORKER", ("-I", "-c", ENDLESS_WRITER))
    started = time.monotonic()
    result = extract(REPORT, timeout_seconds=20)
    assert time.monotonic() - started < 10
    assert result.outcome is PdfOutcome.FAILED
    assert result.message == "PDF text extraction wrote more than 300000 bytes; it was stopped"


def test_the_parent_never_reads_more_than_the_limit_and_one_chunk(monkeypatch) -> None:
    monkeypatch.setattr(pdf, "_MAX_OUTPUT_BYTES", 300_000)
    monkeypatch.setattr(pdf, "WORKER", ("-I", "-c", ENDLESS_WRITER))
    reads = []
    original = asyncio.StreamReader.read

    async def read(self, n=-1):
        chunk = await original(self, n)
        reads.append(len(chunk))
        return chunk

    monkeypatch.setattr(asyncio.StreamReader, "read", read)
    extract(REPORT, timeout_seconds=20)
    assert all(size <= pdf._READ_CHUNK_BYTES for size in reads)
    assert sum(reads) <= 300_000 + pdf._READ_CHUNK_BYTES


def test_output_that_is_not_json_fails_cleanly(monkeypatch) -> None:
    monkeypatch.setattr(pdf, "WORKER", ("-I", "-c", "print('not json')"))
    result = extract(REPORT, timeout_seconds=5)
    assert result.outcome is PdfOutcome.FAILED
    assert result.message == "PDF text extraction returned no result"


# --- in a run ----------------------------------------------------------------------------------


def routes(pdf_body: bytes = REPORT):
    return {
        f"{A}/robots.txt": (200, {"Content-Type": "text/plain"}, "User-agent: *\n"),
        SEED: page(
            "Water notice",
            f"<p>{SHARED}</p><p>Read the <a href='/news/rapport.pdf'>laboratory report</a>.</p>",
        ),
        PDF_URL: (200, PDF_HEADERS, pdf_body),
    }


def run(site_routes, options=None):
    async def scenario():
        site = Site(site_routes)
        async with site.serve():
            source = policy(discovery_endpoints=())
            return await collect(
                build_request(SEED, source),
                sources={source.policy_id: FeedSource(source)},
                boundary=site.boundary(),
                now=lambda: NOW,
                options=options,
            )

    return asyncio.run(scenario())


def acquisition(result, url: str = PDF_URL):
    return next(a for a in result.acquisitions if a.requested_url == url)


def test_pdfs_stay_unsupported_unless_a_profile_enables_them() -> None:
    result = run(routes())
    report = acquisition(result)
    assert report.fetch_status is FetchStatus.UNSUPPORTED_CONTENT
    assert report.failure.message == "unsupported content type: application/pdf"


def test_an_enabled_pdf_is_stored_with_its_pages_and_cited_by_page() -> None:
    result = run(routes(), AcquisitionOptions(pdf=True))
    report = acquisition(result)
    assert (report.fetch_status, report.extraction_status) == (
        FetchStatus.FETCHED,
        ExtractionStatus.EXTRACTED,
    )
    artifact = next(a for a in result.artifacts if a.version_id == report.artifact_version_id)
    assert artifact.extraction == PDF_METHOD and artifact.title == "Rapport eau potable"
    assert artifact.declared_published_at is None  # a file's creation date is not a publication
    meta = result.document_metadata_for(artifact)
    assert [p.page_number for p in meta.pages] == [1, 2, 3]
    assert meta.language == "fr-fr"
    [created] = meta.date_candidates
    assert created.source_field == "pdf:CreationDate" and created.kind is DateKind.PUBLISHED
    assert created.parsed.isoformat() == "2026-11-10T15:19:43+00:00"

    shared = next(
        r for r in result.relationships if r.relationship_type is RelationshipType.SHARED_TEXT
    )
    span = next(s for s in shared.supporting_spans if s.artifact_version_id == artifact.version_id)
    assert meta.page_for(span.start) == 2
    assert result.status is RunStatus.COMPLETE


def test_an_enabled_scanned_pdf_is_reported_empty() -> None:
    result = run(routes(build_pdf([None])), AcquisitionOptions(pdf=True))
    report = acquisition(result)
    assert report.extraction_status is ExtractionStatus.EMPTY
    assert "OCR was not attempted" in report.failure.message
    assert result.status is RunStatus.PARTIAL


def test_an_enabled_capped_pdf_is_stored_as_partial() -> None:
    long_pdf = build_pdf([[f"Page {n}: {SHARED}"] for n in range(1, 6)])
    options = AcquisitionOptions(pdf=True, pdf_limits=PdfLimits(max_pages=2))
    result = run(routes(long_pdf), options)
    report = acquisition(result)
    assert report.extraction_status is ExtractionStatus.PARTIAL
    assert report.failure.message == "only the first 2 of 5 pages were extracted"
    assert report.artifact_version_id is not None


def test_an_enabled_encrypted_pdf_fails_explicitly() -> None:
    result = run(routes(encrypted(REPORT)), AcquisitionOptions(pdf=True))
    report = acquisition(result)
    assert report.extraction_status is ExtractionStatus.FAILED
    assert report.failure.message == "the PDF is encrypted; it was not decrypted"


@pytest.mark.parametrize("enabled", [False, True])
def test_html_pages_are_unaffected_by_the_pdf_option(enabled: bool) -> None:
    result = run(routes(), AcquisitionOptions(pdf=enabled))
    seed = acquisition(result, SEED)
    assert seed.extraction_status is ExtractionStatus.EXTRACTED
    assert result.artifacts[0].extraction.name == "civiscope-html-text"
