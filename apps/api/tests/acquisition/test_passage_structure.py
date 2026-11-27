"""Phase 1 regression tests for extraction structural metadata and run-scoped sidecar."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from acq_support import A, collect_once
from acq_support import policy as make_policy
from pydantic import ValidationError

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    AcquisitionRequest,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    ExtractedPassageMeta,
    InvestigationRunResult,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    resolve_passage_structure,
    sha256_digest,
    text_digest,
)
from civiscope_api.contracts.examples import example_run_result
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import NoRetrieval
from civiscope_api.publication_export import VersionApproval, project_version
from civiscope_api.reassembly import ContributionInput, union_run
from civiscope_api.retrieval import chunk_artifacts, keep_passage_conservative_dom

FIXED_NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _artifact_from_html(
    url: str,
    raw_html: bytes,
    *,
    run_id: str = "run-1",
    policy_id: str = "test-policy",
) -> tuple[ArtifactVersion, ArtifactPassageStructure]:
    doc = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
    art_id = artifact_id_for(url)
    t_digest = text_digest(doc.text)
    ver_id = artifact_version_id_for(art_id, t_digest, EXTRACTION_METHOD)
    c_digest = sha256_digest(raw_html)
    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        provenance=ProvenanceRef(
            run_id=run_id,
            requested_url=url,
            collected_at=FIXED_NOW,
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id=policy_id, version="1"),
            discovery_method=DiscoveryMethod.SEED,
        ),
        title=doc.title,
        language=doc.language,
        text=doc.text,
        passages=tuple(
            Passage(passage_id=f"p{i:04d}", start=s, end=e) for i, (s, e) in enumerate(doc.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=c_digest,
        text_digest=t_digest,
        declared_published_at=doc.declared_published_at,
    )
    structure = ArtifactPassageStructure(
        version_id=ver_id,
        content_digest=c_digest,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=doc.passage_meta,
    )
    return artifact, structure


def test_extract_html_preserves_offsets_and_emits_aligned_structural_signals():
    raw = b"""<!doctype html><html lang="en"><body>
    <article>
      <header class="article-header">
        <h1>Water lead tests failed</h1>
        <p class="dateline">Published on November 14, 2026</p>
      </header>
      <p><a href="https://example.org/order">The regional board ordered an immediate
      pipe flush across District 4.</a></p>
      <p>Lab assays measured 28 micrograms per liter at three schools.</p>
      <div class="links-box">
        <ul><li><a href="/other">Related budget overview</a></li></ul>
      </div>
      <footer class="article-footer"><p><a href="/contact">Contact desk</a></p></footer>
    </article>
    </body></html>"""

    doc = extract_html(raw, base_url="https://example.org/story", content_type="text/html")

    assert EXTRACTION_METHOD.name == "civiscope-html-text"
    assert EXTRACTION_METHOD.version == "1"
    assert len(doc.passage_meta) == len(doc.passages) == 6

    texts = [doc.text[s:e] for s, e in doc.passages]
    assert texts == [
        "Water lead tests failed",
        "Published on November 14, 2026",
        "The regional board ordered an immediate pipe flush across District 4.",
        "Lab assays measured 28 micrograms per liter at three schools.",
        "Related budget overview",
        "Contact desk",
    ]
    # Exact character offset reconstruction
    assert doc.text == "\n".join(texts)

    # 0: <h1> inside <article><header>
    assert doc.passage_meta[0] == ExtractedPassageMeta(
        block_tag="h1",
        in_header=True,
        in_chrome_container=False,
        css_chrome_match=False,
        link_density=0.0,
    )
    # 1: <p class="dateline"> inside <header>
    assert doc.passage_meta[1] == ExtractedPassageMeta(
        block_tag="p",
        in_header=True,
        in_chrome_container=False,
        css_chrome_match=True,
        link_density=0.0,
    )
    # 2: linked claim sentence in <p>
    assert doc.passage_meta[2] == ExtractedPassageMeta(
        block_tag="p",
        in_header=False,
        in_chrome_container=False,
        css_chrome_match=False,
        link_density=1.0,
    )
    # 3: plain body paragraph
    assert doc.passage_meta[3] == ExtractedPassageMeta(
        block_tag="p",
        in_header=False,
        in_chrome_container=False,
        css_chrome_match=False,
        link_density=0.0,
    )
    # 4: <li> inside .links-box
    assert doc.passage_meta[4] == ExtractedPassageMeta(
        block_tag="li",
        in_header=False,
        in_chrome_container=False,
        css_chrome_match=True,
        link_density=1.0,
    )
    # 5: <p> inside <footer>
    assert doc.passage_meta[5] == ExtractedPassageMeta(
        block_tag="p",
        in_header=False,
        in_chrome_container=True,
        css_chrome_match=False,
        link_density=1.0,
    )


def test_extract_html_handles_block_wrapping_links_and_long_custom_tags():
    long_tag = b"extremely-long-custom-component-tag-name-over-thirty-two-chars"
    raw = (
        b"<html><body><article>"
        b"<a href='/wrap'><p>First wrapped paragraph.</p><p>Second wrapped paragraph.</p></a>"
        b"<" + long_tag + b">Inline text</" + long_tag + b">"
        b"</article></body></html>"
    )
    doc = extract_html(raw, base_url="https://example.org/page", content_type="text/html")
    assert len(doc.passage_meta) == len(doc.passages) == 3
    assert doc.passage_meta[0].link_density == 1.0
    assert doc.passage_meta[1].link_density == 1.0
    assert len(doc.passage_meta[2].block_tag) <= 32


def test_identical_text_different_html_bodies_keep_distinct_run_sidecars_and_safe_unions():
    url = f"{A}/news/bridge-update"
    source = make_policy(discovery_endpoints=())
    body_plain = (
        "<!doctype html><html><body><article>"
        "<p>Independent inspectors confirmed the bridge crack.</p>"
        "</article></body></html>"
    )
    body_sidebar = (
        "<!doctype html><html><body><article>"
        '<div class="sidebar"><p><a href="/news/ref">'
        "Independent inspectors confirmed the bridge crack."
        "</a></p></div>"
        "</article></body></html>"
    )

    run_1, _ = collect_once({url: body_plain}, seed=url, source=source, max_depth=0)
    run_2, _ = collect_once({url: body_sidebar}, seed=url, source=source, max_depth=0)

    art_1 = run_1.artifacts[0]
    art_2 = run_2.artifacts[0]
    assert art_1.text == art_2.text
    assert art_1.passages == art_2.passages
    assert art_1.text_digest == art_2.text_digest
    assert art_1.version_id == art_2.version_id
    assert art_1.content_digest != art_2.content_digest

    meta_1 = run_1.passage_structure_for(art_1)
    meta_2 = run_2.passage_structure_for(art_2)
    assert meta_1 is not None and meta_2 is not None
    assert meta_1[0].css_chrome_match is False
    assert meta_1[0].link_density == 0.0
    assert meta_2[0].css_chrome_match is True
    assert meta_2[0].link_density == 1.0

    union_req = AcquisitionRequest(
        run_id="run-union",
        investigation_id=run_1.request.investigation_id,
        seed_url=url,
        source_policy=source.ref,
    )

    # Case A: Body 1 (with meta) + Body 2 (different HTML, with meta) -> keeps Body 1's metadata.
    union_both = union_run(
        union_req,
        [
            ContributionInput("c1", "j1", "succeeded", run_1),
            ContributionInput("c2", "j2", "succeeded", run_2),
        ],
    )
    assert len(union_both.artifacts) == 1
    assert union_both.artifacts[0].content_digest == art_1.content_digest
    assert union_both.passage_structure_for(union_both.artifacts[0]) == meta_1

    # Case B: Historical Body 1 (NO meta) + newer Body 2 (different HTML, WITH meta)
    # -> MUST NEVER attach Body 2's metadata to Body 1.
    historical_run_1 = run_1.model_copy(update={"passage_structure": ()})
    union_mismatch = union_run(
        union_req,
        [
            ContributionInput("c1", "j1", "succeeded", historical_run_1),
            ContributionInput("c2", "j2", "succeeded", run_2),
        ],
    )
    assert union_mismatch.artifacts[0].content_digest == art_1.content_digest
    assert union_mismatch.passage_structure == ()
    assert union_mismatch.passage_structure_for(union_mismatch.artifacts[0]) is None

    # Case C: Historical Body 1 (NO meta) + newer Body 1 (SAME content_digest, WITH meta)
    # -> populates Body 1's metadata from the newer contribution.
    union_backfill = union_run(
        union_req,
        [
            ContributionInput("c1", "j1", "succeeded", historical_run_1),
            ContributionInput("c2", "j2", "succeeded", run_1),
        ],
    )
    assert union_backfill.artifacts[0].content_digest == art_1.content_digest
    assert union_backfill.passage_structure_for(union_backfill.artifacts[0]) == meta_1


def test_missing_or_inconsistent_metadata_falls_back_explicitly():
    raw = b"<html><body><article><p>First claim.</p><p>Second claim.</p></article></body></html>"
    artifact, valid_structure = _artifact_from_html("https://example.org/a", raw)

    assert resolve_passage_structure(artifact, None) is None
    assert resolve_passage_structure(artifact, ()) is None
    assert resolve_passage_structure(artifact, (valid_structure,)) == valid_structure.passages

    wrong_digest = valid_structure.model_copy(update={"content_digest": sha256_digest(b"other")})
    assert resolve_passage_structure(artifact, (wrong_digest,)) is None

    wrong_version = valid_structure.model_copy(update={"meta_version": "99"})
    assert resolve_passage_structure(artifact, (wrong_version,)) is None

    wrong_count = valid_structure.model_copy(update={"passages": valid_structure.passages[:1]})
    assert resolve_passage_structure(artifact, (wrong_count,)) is None


def test_run_result_integrity_rejects_unknown_or_duplicate_passage_structure():
    run = example_run_result()
    art = run.artifacts[0]
    meta = tuple(ExtractedPassageMeta(block_tag="p") for _ in art.passages)
    entry = ArtifactPassageStructure(
        version_id=art.version_id,
        content_digest=art.content_digest,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=meta,
    )

    # Duplicate key rejected
    with pytest.raises(ValidationError, match="unique per artifact key"):
        InvestigationRunResult.model_validate(
            {
                **run.model_dump(mode="json"),
                "passage_structure": [entry.model_dump(mode="json"), entry.model_dump(mode="json")],
            }
        )

    # Unknown artifact version rejected
    dangling = entry.model_copy(update={"version_id": "av_nonexistent"})
    with pytest.raises(ValidationError, match="unknown artifact version"):
        InvestigationRunResult.model_validate(
            {
                **run.model_dump(mode="json"),
                "passage_structure": [dangling.model_dump(mode="json")],
            }
        )


def test_historical_json_and_publication_export_compatibility():
    run = example_run_result()
    raw_historical = run.model_dump(mode="json")
    raw_historical.pop("passage_structure", None)
    assert "passage_structure" not in raw_historical

    # Historical JSON without passage_structure validates cleanly under extra="forbid".
    restored = InvestigationRunResult.model_validate_json(json.dumps(raw_historical))
    assert restored.passage_structure == ()
    assert restored.passage_structure_for(restored.artifacts[0]) is None

    # Build a GOV.UK-shaped public run with and without passage_structure and verify
    # publication_export.project_version produces identical output.
    govuk_url = "https://www.gov.uk/government/news/water-update"
    raw_html = (
        b"<!doctype html><html lang='en'><body><main>"
        b"<header><h1>Water update</h1></header>"
        b"<p>The Environment Agency published updated drought measures today.</p>"
        b"</main></body></html>"
    )
    gov_art, gov_struct = _artifact_from_html(
        govuk_url, raw_html, run_id="run-govuk", policy_id="govuk-news"
    )
    gov_art = gov_art.model_copy(
        update={
            "provenance": gov_art.provenance.model_copy(update={"connector": ConnectorKind.PUBLIC})
        }
    )
    inv_id = str(uuid4())
    gov_req = AcquisitionRequest(
        run_id="run-govuk",
        investigation_id=inv_id,
        seed_url=govuk_url,
        source_policy=SourcePolicyRef(policy_id="govuk-news", version="1"),
    )
    base_run = InvestigationRunResult(
        request=gov_req,
        connector=ConnectorKind.PUBLIC,
        status=run.status,
        stop_reason=run.stop_reason,
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        artifacts=(gov_art,),
        budget=run.budget,
        coverage_limitations=run.coverage_limitations,
    )
    run_with_meta = base_run.model_copy(update={"passage_structure": (gov_struct,)})

    version_without = assemble_investigation(base_run, analyze(base_run, NoRetrieval()))
    version_with = assemble_investigation(run_with_meta, analyze(run_with_meta, NoRetrieval()))
    assert version_without.machine_version_id == version_with.machine_version_id

    approval = VersionApproval(
        record_id=uuid4(),
        source_urls=[govuk_url],
        relationship_ids=[],
    )
    row_base = {
        "id": approval.record_id,
        "investigation_id": inv_id,
        "sequence": 1,
        "created_at": FIXED_NOW,
        "machine_version_id": version_without.machine_version_id,
        "version": version_without.model_dump(mode="json"),
        "active_corrections": [],
        "previous_corrections": [],
    }
    hist_result = base_run.model_dump(mode="json")
    hist_result.pop("passage_structure", None)

    projected_hist = project_version(None, {**row_base, "result": hist_result}, approval, None)
    projected_new = project_version(
        None, {**row_base, "result": run_with_meta.model_dump(mode="json")}, approval, None
    )
    assert projected_hist == projected_new


def test_inline_dateline_and_timestamp_do_not_taint_enclosing_paragraph():
    raw = b"""<!doctype html><html lang="en"><body><article>
      <p><span class="dateline">PARIS -</span> The ministry confirmed the water supply
      failed safety checks.</p>
      <p><time class="timestamp">14:30</time> Inspectors ordered an immediate shutdown of
      plant B.</p>
      <p class="dateline">Published on November 14, 2026</p>
      <div class="timestamp"><time>14:30</time></div>
    </article></body></html>"""

    art, struct = _artifact_from_html("https://example.org/wire", raw)
    texts = [art.passage_text(p) for p in art.passages]
    assert texts == [
        "PARIS - The ministry confirmed the water supply failed safety checks.",
        "14:30 Inspectors ordered an immediate shutdown of plant B.",
        "Published on November 14, 2026",
        "14:30",
    ]
    assert struct.passages[0].block_tag == "p"
    assert struct.passages[0].css_chrome_match is False
    assert keep_passage_conservative_dom(texts[0], struct.passages[0]) is True

    assert struct.passages[1].block_tag == "p"
    assert struct.passages[1].css_chrome_match is False
    assert keep_passage_conservative_dom(texts[1], struct.passages[1]) is True

    # Standalone block dateline/timestamp containers are still flagged and dropped.
    assert struct.passages[2].css_chrome_match is True
    assert keep_passage_conservative_dom(texts[2], struct.passages[2]) is False
    assert struct.passages[3].css_chrome_match is True
    assert keep_passage_conservative_dom(texts[3], struct.passages[3]) is False

    chunks = chunk_artifacts((art,), passage_filter="conservative_dom", passage_structure=(struct,))
    assert [c.text for c in chunks] == [texts[0], texts[1]]
    assert all(art.supports(c.span) for c in chunks)


def test_css_chrome_pairs_evaluate_per_element_not_across_ancestors():
    raw = b"""<!doctype html><html lang="en"><body>
      <article class="section-news">
        <p id="link-1">The council published the full water quality audit.</p>
        <div class="link-section"><p>Related stories</p></div>
        <div class="section" id="link-box"><p>More coverage</p></div>
      </article>
    </body></html>"""

    art, struct = _artifact_from_html("https://example.org/section", raw)
    texts = [art.passage_text(p) for p in art.passages]
    assert texts == [
        "The council published the full water quality audit.",
        "Related stories",
        "More coverage",
    ]
    # Split across <article class="section-news"> and <p id="link-1">: must NOT match
    # the ("link", "section") pair.
    assert struct.passages[0].css_chrome_match is False
    assert keep_passage_conservative_dom(texts[0], struct.passages[0]) is True

    # Both tokens on the same container element: MUST still match.
    assert struct.passages[1].css_chrome_match is True
    assert keep_passage_conservative_dom(texts[1], struct.passages[1]) is False
    assert struct.passages[2].css_chrome_match is True
    assert keep_passage_conservative_dom(texts[2], struct.passages[2]) is False

    chunks = chunk_artifacts((art,), passage_filter="conservative_dom", passage_structure=(struct,))
    assert [c.text for c in chunks] == [texts[0]]
    assert all(art.supports(c.span) for c in chunks)
