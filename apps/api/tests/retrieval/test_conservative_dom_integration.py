"""Regression tests for conservative_dom retrieval integration, identity, and GOV.UK layouts."""

import asyncio
import gc
import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from retrieval_doubles import RecordingNeuralRetrieval

import civiscope_api
from civiscope_api.acquisition.collector import observed_relationships
from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    AcquisitionRequest,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    InvestigationRunResult,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.contracts.examples import example_run_result
from civiscope_api.investigation.isolation import AnalysisProcess
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import (
    NeuralRetrieval,
    SeedAnchoredBM25,
    provider_for_mode,
    with_anchor,
)
from civiscope_api.reassembly import ContributionInput, union_run
from civiscope_api.retrieval import (
    BM25Baseline,
    MultilingualEncoderRetriever,
    chunk_artifacts,
    shared_text_relationships,
)
from civiscope_api.settings import Settings

FIXED_NOW = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
DATABASE_URL = "postgresql://civiscope:placeholder@127.0.0.1:1/unused"


def _build_artifact(
    url: str,
    raw_html: bytes,
    *,
    discovery: DiscoveryMethod = DiscoveryMethod.SEED,
) -> tuple[ArtifactVersion, ArtifactPassageStructure]:
    doc = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
    art_id = artifact_id_for(url)
    t_dig = text_digest(doc.text)
    ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
    c_dig = sha256_digest(raw_html)
    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-filter-test",
            requested_url=url,
            collected_at=FIXED_NOW,
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id="test-filter", version="1"),
            discovery_method=discovery,
        ),
        title=doc.title,
        language=doc.language,
        text=doc.text,
        passages=tuple(
            Passage(passage_id=f"p{i:04d}", start=s, end=e) for i, (s, e) in enumerate(doc.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=c_dig,
        text_digest=t_dig,
        declared_published_at=doc.declared_published_at,
    )
    structure = ArtifactPassageStructure(
        version_id=ver_id,
        content_digest=c_dig,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=doc.passage_meta,
    )
    return artifact, structure


def test_server_defaults_and_opt_in_passage_filter_settings():
    assert Settings.model_fields["retrieval_mode"].default == "bm25"
    assert Settings.model_fields["retrieval_passage_filter"].default == "none"

    default_provider = provider_for_mode("bm25")
    assert default_provider == SeedAnchoredBM25(passage_filter="none")

    filtered_bm25 = provider_for_mode("bm25", passage_filter="conservative_dom")
    assert filtered_bm25 == SeedAnchoredBM25(passage_filter="conservative_dom")

    filtered_e5 = provider_for_mode("e5", passage_filter="conservative_dom")
    assert filtered_e5 == NeuralRetrieval("e5", passage_filter="conservative_dom")

    with pytest.raises(ValueError, match="unknown passage filter"):
        provider_for_mode("bm25", passage_filter="aggressive")  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            database_url=DATABASE_URL,
            retrieval_passage_filter="aggressive",
        )


def test_method_ref_and_relationship_identity_preserve_defaults_and_distinguish_filtered():
    bm25_none = BM25Baseline(passage_filter="none")
    bm25_dom = BM25Baseline(passage_filter="conservative_dom")
    assert bm25_none.method.version == "1.0-k1.2-b0.75-c1200-o200-tall"
    assert bm25_dom.method.version == "1.0-k1.2-b0.75-c1200-o200-tall-fconservative_dom"
    assert bm25_none.method != bm25_dom.method

    enc_none = MultilingualEncoderRetriever(passage_filter="none", allow_lexical_fallback=False)
    enc_dom = MultilingualEncoderRetriever(
        passage_filter="conservative_dom", allow_lexical_fallback=False
    )
    assert enc_none.encoder_method.version.endswith("-tall")
    assert enc_dom.encoder_method.version == f"{enc_none.encoder_method.version}-fconservative_dom"
    assert NeuralRetrieval("e5", passage_filter="none").method == enc_none.encoder_method
    assert NeuralRetrieval("e5", passage_filter="conservative_dom").method == enc_dom.encoder_method

    seed_html = b"""<html><body><article>
      <header><h1>Reservoir levels drop sharply</h1></header>
      <p>The regional basin authority recorded a 34 percent drop in reservoir storage.</p>
    </article></body></html>"""
    cand_html = b"""<html><body><article>
      <header><h1>Basin authority drought briefing</h1></header>
      <p>Reservoir storage fell by 34 percent across the regional basin authority network.</p>
    </article></body></html>"""
    seed_art, seed_struct = _build_artifact(
        "https://example.org/seed", seed_html, discovery=DiscoveryMethod.SEED
    )
    cand_art, cand_struct = _build_artifact(
        "https://example.org/cand", cand_html, discovery=DiscoveryMethod.HYPERLINK
    )

    rels_none = bm25_none.related(
        (seed_art, cand_art),
        seed_version_id=seed_art.version_id,
        passage_structure=(seed_struct, cand_struct),
    )
    rels_dom = bm25_dom.related(
        (seed_art, cand_art),
        seed_version_id=seed_art.version_id,
        passage_structure=(seed_struct, cand_struct),
    )
    assert len(rels_none) == 1 and len(rels_dom) == 1
    assert rels_none[0].relationship_id != rels_dom[0].relationship_id
    assert rels_none[0].method == bm25_none.method
    assert rels_dom[0].method == bm25_dom.method


def test_exact_shared_text_observations_and_artifact_passages_are_unaffected():
    shared_boilerplate = (
        "Published on November 14, 2026 by the regional press office for immediate distribution "
        "across all municipal bulletin boards."
    )
    html_a = f"""<html><body><article>
      <p class="dateline">{shared_boilerplate}</p>
      <p>Inspectors closed the northern viaduct after detecting structural cracks.</p>
    </article></body></html>""".encode()
    html_b = f"""<html><body><article>
      <p class="dateline">{shared_boilerplate}</p>
      <p>Commuter rail diversions remain in force until structural repairs conclude.</p>
    </article></body></html>""".encode()

    art_a, struct_a = _build_artifact(
        "https://example.org/a", html_a, discovery=DiscoveryMethod.SEED
    )
    art_b, struct_b = _build_artifact(
        "https://example.org/b", html_b, discovery=DiscoveryMethod.HYPERLINK
    )
    passages_a_before = art_a.passages
    passages_b_before = art_b.passages

    # Filtering drops the dateline from retrieval chunks without mutating artifacts.
    chunks = chunk_artifacts(
        (art_a, art_b),
        passage_filter="conservative_dom",
        passage_structure=(struct_a, struct_b),
    )
    assert art_a.passages == passages_a_before
    assert art_b.passages == passages_b_before
    assert all(shared_boilerplate not in c.text for c in chunks)
    for ch in chunks:
        owner = art_a if ch.version_id == art_a.version_id else art_b
        assert owner.supports(ch.span)

    # Exact shared-text observations (both collector and chunking helpers) stay unaffected.
    obs_collector = observed_relationships((), {art_a.version_id: art_a, art_b.version_id: art_b})
    assert len(obs_collector) == 1
    assert shared_boilerplate in obs_collector[0].supporting_spans[0].quote

    obs_chunking = shared_text_relationships((art_a, art_b), seed_version_id=art_a.version_id)
    assert len(obs_chunking) == 1
    assert obs_chunking[0].supporting_spans[0].quote == shared_boilerplate


def test_mixed_historical_and_new_artifacts_and_contribution_arrival_orders():
    html_doc = b"""<!doctype html><html><body><article>
      <p class="cookie-banner">We use cookies to measure traffic.</p>
      <h1>Transit strike enters third day</h1>
      <p>Regional bus operators suspended 40 percent of morning routes.</p>
    </article></body></html>"""
    art_new, struct_new = _build_artifact(
        "https://example.org/new", html_doc, discovery=DiscoveryMethod.SEED
    )
    art_hist, _ = _build_artifact(
        "https://example.org/hist", html_doc, discovery=DiscoveryMethod.HYPERLINK
    )

    # Mixed run: art_new has metadata (cookie banner dropped), art_hist has none (keep-all).
    chunks = chunk_artifacts(
        (art_new, art_hist),
        passage_filter="conservative_dom",
        passage_structure=(struct_new,),
    )
    new_texts = [c.text for c in chunks if c.version_id == art_new.version_id]
    hist_texts = [c.text for c in chunks if c.version_id == art_hist.version_id]
    assert "We use cookies to measure traffic." not in new_texts
    assert "Transit strike enters third day" in new_texts
    assert "We use cookies to measure traffic." in hist_texts

    # Different contribution arrival orders for the same content_digest populate metadata cleanly.
    base = example_run_result()
    req = AcquisitionRequest(
        run_id="run-order",
        investigation_id=base.request.investigation_id,
        seed_url=art_new.source_url,
        source_policy=art_new.provenance.source_policy,
    )
    run_hist = InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=base.status,
        stop_reason=base.stop_reason,
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        artifacts=(art_new,),
        passage_structure=(),
        budget=base.budget,
        coverage_limitations=base.coverage_limitations,
    )
    run_with_meta = run_hist.model_copy(update={"passage_structure": (struct_new,)})

    u_hist_first = union_run(
        req,
        [
            ContributionInput("c1", "j1", "succeeded", run_hist),
            ContributionInput("c2", "j2", "succeeded", run_with_meta),
        ],
    )
    u_meta_first = union_run(
        req,
        [
            ContributionInput("c1", "j1", "succeeded", run_with_meta),
            ContributionInput("c2", "j2", "succeeded", run_hist),
        ],
    )
    assert u_hist_first.passage_structure == u_meta_first.passage_structure == (struct_new,)


def test_govuk_snapshot_and_independent_layouts_preserve_evidence_and_remove_boilerplate():
    # Realistic GOV.UK Design System press release layout (outside train_9 / bench_20 / ville_a).
    govuk_html = b"""<!doctype html><html lang="en" class="govuk-template"><body>
    <header class="govuk-header" role="banner">
      <div class="govuk-header__container"><a href="https://www.gov.uk">GOV.UK</a></div>
    </header>
    <div class="govuk-width-container">
      <div class="govuk-breadcrumbs" role="navigation">
        <ol><li><a href="/">Home</a></li><li><a href="/environment">Environment</a></li></ol>
      </div>
      <main id="content" role="main">
        <header class="gem-c-title">
          <h1>Environment Agency announces reservoir drought measures</h1>
          <p class="gem-c-metadata dateline">Published on 19 November 2026</p>
        </header>
        <div class="gem-c-govspeak">
          <p>The Environment Agency confirmed that three northern reservoirs fell below
          45 percent capacity after six weeks of dry weather.</p>
          <p><a href="https://www.gov.uk/government/publications/drought-order-2026">Inspectors
          issued temporary abstraction restrictions covering twelve river catchments across
          the region.</a></p>
          <table>
            <tr><th>Catchment</th><th>Status</th></tr>
            <tr><td>Upper Trent</td><td>- Temporary restriction active</td></tr>
          </table>
        </div>
        <div class="gem-c-contextual-sidebar sidebar">
          <p>Related content:</p>
          <ul>
            <li><a href="/government/organisations/environment-agency">Environment Agency</a></li>
            <li><a href="/guidance/drought-management">Drought management guidance</a></li>
          </ul>
        </div>
        <footer class="govuk-footer">
          <p><a href="/help/cookies">Cookies</a></p>
          <p><a href="/help/accessibility-statement">Accessibility statement</a></p>
        </footer>
      </main>
    </div>
    </body></html>"""

    # Independent French municipal notice layout with <article><header><h2> and paywall/cookie.
    fr_notice_html = b"""<!doctype html><html lang="fr"><body>
    <article>
      <header>
        <h2>Fermeture temporaire de la passerelle Est</h2>
        <p class="timestamp">Mis \xc3\xa0 jour le 18 novembre 2026</p>
      </header>
      <div class="cookie-banner"><p>Nous utilisons des cookies techniques.</p></div>
      <p>La direction des ouvrages a suspendu le passage pi\xc3\xa9ton apr\xc3\xa8s
      un contr\xc3\xb4le des c\xc3\xa2bles porteurs.</p>
      <p>Aucune victime n'est signal\xc3\xa9e.</p>
      <div class="paywall"><p>Connectez-vous pour lire la suite.</p></div>
    </article>
    </body></html>"""

    gov_art, gov_struct = _build_artifact(
        "https://www.gov.uk/government/news/reservoir-drought-measures", govuk_html
    )
    fr_art, fr_struct = _build_artifact(
        "https://mairie-est.example/avis/passerelle", fr_notice_html
    )

    chunks = chunk_artifacts(
        (gov_art, fr_art),
        passage_filter="conservative_dom",
        passage_structure=(gov_struct, fr_struct),
    )
    gov_kept = [c.text for c in chunks if c.version_id == gov_art.version_id]
    fr_kept = [c.text for c in chunks if c.version_id == fr_art.version_id]

    # GOV.UK: primary headline, body claim, linked claim sentence, and table row preserved.
    assert "Environment Agency announces reservoir drought measures" in gov_kept
    assert any("three northern reservoirs fell below 45 percent" in t for t in gov_kept)
    assert any("Inspectors issued temporary abstraction restrictions" in t for t in gov_kept)
    assert any("Temporary restriction active" in t for t in gov_kept)
    # GOV.UK: metadata date, sidebar links, and footer removed.
    assert not any("Published on 19 November 2026" in t for t in gov_kept)
    assert not any("Drought management guidance" in t for t in gov_kept)
    assert not any("Accessibility statement" in t for t in gov_kept)

    # FR municipal notice: <article><header><h2> headline and body preserved; cookie/paywall gone.
    assert "Fermeture temporaire de la passerelle Est" in fr_kept
    assert any("suspendu le passage piéton" in t for t in fr_kept)
    assert "Aucune victime n'est signalée." in fr_kept
    assert not any("cookies" in t.lower() for t in fr_kept)
    assert not any("Connectez-vous" in t for t in fr_kept)

    for ch in chunks:
        owner = gov_art if ch.version_id == gov_art.version_id else fr_art
        assert owner.supports(ch.span)


def _nested_container_html(*, depth: int, num_passages: int, classes_per_div: int = 200) -> bytes:
    huge_class = " ".join(f"cls-{i}" for i in range(classes_per_div))
    open_divs = f'<div class="{huge_class}">' * depth
    close_divs = "</div>" * depth
    # Zero-padded so every passage has the same length, and so the same work.
    paragraphs = "".join(
        f"<p>Passage {i:05d}: regional inspectors verified the bridge report.</p>"
        for i in range(num_passages)
    )
    return (
        f"<html><body><article>{open_divs}{paragraphs}{close_divs}</article></body></html>"
    ).encode()


def test_adversarial_html_stays_bounded_in_runtime_and_metadata():
    depth = 200
    huge_class = " ".join(f"cls-{i}" for i in range(200))
    links_html = "".join(f'<li><a href="/p/{i}">Item {i}</a></li>' for i in range(600))
    raw = (
        f"<html><body><article>{'<div>' * depth}"
        f'<p class="{huge_class}">Primary adversarial evidence paragraph.</p>'
        f"<ul>{links_html}</ul>"
        f"{'</div>' * depth}</article></body></html>"
    ).encode()

    t0 = time.perf_counter()
    art, struct = _build_artifact("https://example.org/adversarial", raw)
    chunks = chunk_artifacts((art,), passage_filter="conservative_dom", passage_structure=(struct,))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert len(struct.passages) == len(art.passages)
    assert any("Primary adversarial evidence paragraph." in c.text for c in chunks)
    # 600 nav list items should be filtered out by link_density + li rule.
    assert len(chunks) == 1
    assert elapsed_ms < 500.0


_PACKAGE_DIR = str(Path(civiscope_api.__file__).parent)


def _work_units(action: Callable[[], None]) -> int:
    """Lines, calls, loop iterations and generator resumptions in civiscope_api code.

    A count, not a timing: the same input gives the same number on any runner and under any load,
    so a scaling regression fails every time instead of now and then (#112). Loop back-edges and
    resumptions are counted too, because a loop written on one line (``any(... for a in ...)``)
    fires a single line event however many times it turns. Work inside lxml or other C code is
    not counted; the CPU-time ceiling below is the backstop for that.
    """
    monitoring = sys.monitoring
    events = monitoring.events
    tool = next((t for t in range(6) if monitoring.get_tool(t) is None), None)
    assert tool is not None, "every sys.monitoring tool id is taken, cannot count work"
    counted = (events.LINE, events.CALL, events.JUMP, events.PY_RESUME)
    count = 0

    def on_event(code, *_):
        nonlocal count
        if code.co_filename.startswith(_PACKAGE_DIR):
            count += 1

    monitoring.use_tool_id(tool, "civiscope-work-count")
    for event in counted:
        monitoring.register_callback(tool, event, on_event)
    # A collection could run finalizers in the middle of the count.
    gc_was_enabled = gc.isenabled()
    gc.disable()
    monitoring.set_events(tool, sum(counted))
    try:
        action()
    finally:
        monitoring.set_events(tool, 0)
        if gc_was_enabled:
            gc.enable()
        for event in counted:
            monitoring.register_callback(tool, event, None)
        monitoring.free_tool_id(tool)
    return count


def _nested_container_work(depth: int, num_passages: int) -> int:
    """Work to extract the nested markup and filter it with conservative_dom."""
    raw = _nested_container_html(depth=depth, num_passages=num_passages)
    results = []

    def extract_and_filter() -> None:
        artifact, structure = _build_artifact("https://example.org/nested", raw)
        chunks = chunk_artifacts(
            (artifact,), passage_filter="conservative_dom", passage_structure=(structure,)
        )
        results.append((structure, chunks))

    work = _work_units(extract_and_filter)
    ((structure, chunks),) = results
    assert len(structure.passages) == num_passages
    assert all(m.block_tag == "p" and not m.css_chrome_match for m in structure.passages)
    # Every passage is content, so the filter keeps all of them.
    assert len(chunks) == num_passages
    return work


def test_nested_containers_add_no_work_per_passage_per_ancestor():
    # Adversarial markup from #99: nested <div>s with 200 classes each around many <p> passages.
    # Each container's chrome check must happen once, not once per passage below it.
    work = {
        (depth, passages): _nested_container_work(depth, passages)
        for depth, passages in ((5, 200), (5, 600), (5, 1000), (50, 200), (50, 1000), (95, 200))
    }
    assert _nested_container_work(50, 1000) == work[50, 1000], "work counts must be repeatable"

    per_passage = (work[5, 1000] - work[5, 200]) / 800
    per_level = (work[50, 200] - work[5, 200]) / 45
    assert per_passage > 10 and per_level > 10, f"counting is broken: {work}"

    # O(depth x passages), e.g. every passage walking its ancestors: zero for linear code, at
    # least 1 when each passage does anything at all per ancestor.
    per_passage_per_level = (work[50, 1000] - work[50, 200] - work[5, 1000] + work[5, 200]) / (
        45 * 800
    )
    assert per_passage_per_level < 0.1, (
        f"each ancestor level adds {per_passage_per_level:.2f} work units to every passage "
        f"(expected 0, at most 0.1); per passage {per_passage:.1f}, per level {per_level:.1f}"
    )
    # O(passages^2): the 800th passage must cost what the 400th did.
    passage_bend = (work[5, 1000] - work[5, 600]) / 400 - (work[5, 600] - work[5, 200]) / 400
    assert abs(passage_bend) < 0.5, (
        f"work per passage changes by {passage_bend:.2f} units between 200-600 and 600-1000 "
        f"passages (expected 0, at most 0.5); per passage {per_passage:.1f}"
    )
    # O(depth^2), e.g. each container rechecking every ancestor: the 90th level must cost what
    # the 45th did.
    depth_bend = (work[95, 200] - work[50, 200]) / 45 - (work[50, 200] - work[5, 200]) / 45
    assert abs(depth_bend) < 0.5, (
        f"work per level changes by {depth_bend:.2f} units between depth 5-50 and 50-95 "
        f"(expected 0, at most 0.5); per level {per_level:.1f}"
    )


def test_adversarial_nested_containers_stay_under_a_cpu_time_ceiling():
    # Smoke check for work the count cannot see (inside lxml). CPU time of this thread, best of 3,
    # so waiting on a busy runner does not count. Local CPU time is about 20 ms; the strict
    # relative timings live in evaluation/test_conservative_dom_scaling_benchmark.py.
    raw = _nested_container_html(depth=50, num_passages=2000)
    assert len(raw) > 100_000
    extract_html(raw, base_url="https://example.org/warmup")
    best_ms = float("inf")
    for _ in range(3):
        gc.collect()
        started = time.thread_time()
        doc = extract_html(raw, base_url="https://example.org/nested", content_type="text/html")
        best_ms = min(best_ms, (time.thread_time() - started) * 1000.0)
    assert len(doc.passage_meta) == len(doc.passages) == 2000
    assert all(m.block_tag == "p" and not m.css_chrome_match for m in doc.passage_meta)
    assert best_ms < 500.0, f"best of 3 took {best_ms:.0f} ms of CPU time (ceiling 500 ms)"


def test_analysis_process_forwards_passage_structure_and_filters_without_mutating_artifacts():
    seed_html = b"""<html><body><article>
      <div class="sidebar"><p>Shared noisy sidebar token xyzzy123</p></div>
      <h1>Bridge closure announced</h1>
      <p>Engineers closed northern span for emergency repairs.</p>
    </article></body></html>"""
    noise_html = b"""<html><body><article>
      <div class="sidebar"><p>Shared noisy sidebar token xyzzy123</p></div>
      <h1>Weather forecast</h1>
      <p>Light rain expected Saturday.</p>
    </article></body></html>"""

    seed_art, seed_struct = _build_artifact(
        "https://example.org/bridge", seed_html, discovery=DiscoveryMethod.SEED
    )
    noise_art, noise_struct = _build_artifact(
        "https://example.org/weather", noise_html, discovery=DiscoveryMethod.HYPERLINK
    )
    base = example_run_result()
    req = AcquisitionRequest(
        run_id="run-ipc-filter",
        investigation_id=base.request.investigation_id,
        seed_url=seed_art.source_url,
        source_policy=seed_art.provenance.source_policy,
    )
    run = InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=base.status,
        stop_reason=base.stop_reason,
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        artifacts=(seed_art, noise_art),
        passage_structure=(seed_struct, noise_struct),
        budget=base.budget,
        coverage_limitations=base.coverage_limitations,
    )

    # Unfiltered BM25 matches on the shared sidebar noise; conservative_dom drops it over IPC.
    unfiltered = analyze(run, SeedAnchoredBM25(passage_filter="none"))
    assert len(unfiltered.relationships) == 1

    analysis = AnalysisProcess()
    try:
        version = asyncio.run(
            analysis.investigate(
                run, SeedAnchoredBM25(passage_filter="conservative_dom"), timeout=20
            )
        )
    finally:
        analysis.stop()

    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert inferred == []
    assert any(m.version.endswith("-fconservative_dom") for m in version.methods)


def test_encoder_retriever_uses_passage_structure_and_preserves_spans():
    seed_html = b"""<html><body><article>
      <p class="cookie-banner">Cookie notice</p>
      <p>Bridge inspection found steel fatigue.</p>
    </article></body></html>"""
    cand_html = b"""<html><body><article>
      <p class="cookie-banner">Cookie notice</p>
      <p>Structural engineers reported steel fatigue on the bridge.</p>
    </article></body></html>"""
    seed_art, seed_struct = _build_artifact(
        "https://example.org/s", seed_html, discovery=DiscoveryMethod.SEED
    )
    cand_art, cand_struct = _build_artifact(
        "https://example.org/c", cand_html, discovery=DiscoveryMethod.HYPERLINK
    )

    seen_texts: list[str] = []

    def fake_backend(texts):
        seen_texts.extend(texts)
        return np.ones((len(texts), 4), dtype=np.float32)

    retriever = MultilingualEncoderRetriever(
        backend=fake_backend,
        passage_filter="conservative_dom",
        allow_lexical_fallback=False,
    )
    rels = retriever.related(
        (seed_art, cand_art),
        seed_version_id=seed_art.version_id,
        passage_structure=(seed_struct, cand_struct),
    )
    assert len(rels) == 1
    assert all("Cookie notice" not in t for t in seen_texts)
    assert seed_art.supports(rels[0].supporting_spans[0])
    assert cand_art.supports(rels[0].supporting_spans[1])


def test_neural_retrieval_device_prepare_warmup_and_ipc_via_picklable_double(tmp_path):
    seed_html = b"""<!doctype html><html lang="fr"><body><article>
      <header><h1>Le pont nord ferme pour trois semaines</h1></header>
      <p class="cookie-banner">Nous utilisons des cookies.</p>
      <p>La mairie a ferme le pont nord apres la decouverte d'une fissure structurelle.</p>
    </article></body></html>"""
    en_html = b"""<!doctype html><html lang="en"><body><article>
      <header><h1>North bridge closed for three weeks</h1></header>
      <p class="cookie-banner">We use cookies.</p>
      <p>City engineers shut the north bridge after finding a structural crack.</p>
    </article></body></html>"""

    seed_art, seed_struct = _build_artifact(
        "https://example.org/fr-bridge", seed_html, discovery=DiscoveryMethod.SEED
    )
    en_art, en_struct = _build_artifact(
        "https://example.org/en-bridge", en_html, discovery=DiscoveryMethod.HYPERLINK
    )
    base = example_run_result()
    req = AcquisitionRequest(
        run_id="run-e5-double",
        investigation_id=base.request.investigation_id,
        seed_url=seed_art.source_url,
        source_policy=seed_art.provenance.source_policy,
    )
    run = InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=base.status,
        stop_reason=base.stop_reason,
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        artifacts=(seed_art, en_art),
        passage_structure=(seed_struct, en_struct),
        budget=base.budget,
        coverage_limitations=base.coverage_limitations,
    )

    # Production NeuralRetrieval defaults to CPU and preserves device/filter through with_anchor().
    default_neural = provider_for_mode("e5", passage_filter="conservative_dom")
    assert isinstance(default_neural, NeuralRetrieval)
    assert default_neural.device == "cpu"
    anchored = with_anchor(default_neural, seed_art.version_id)
    assert isinstance(anchored, NeuralRetrieval)
    assert anchored.device == "cpu"
    assert anchored.passage_filter == "conservative_dom"
    assert anchored.anchor_version_id == seed_art.version_id

    record_file = tmp_path / "neural_ipc_events.jsonl"
    provider = RecordingNeuralRetrieval(
        "e5",
        passage_filter="conservative_dom",
        record_path=str(record_file),
    )
    assert provider.device == "cpu"

    analysis = AnalysisProcess()
    try:
        asyncio.run(analysis.prepare(provider, timeout=20.0))
        version = asyncio.run(analysis.investigate(run, provider, timeout=10.0))
        # A different explicit device selection is forwarded and cached separately.
        custom_device = RecordingNeuralRetrieval(
            "e5",
            passage_filter="conservative_dom",
            device="cuda:0",
            record_path=str(record_file),
        )
        asyncio.run(analysis.prepare(custom_device, timeout=20.0))
    finally:
        analysis.stop()

    assert version is not None
    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert len(inferred) == 1
    assert inferred[0].method.version.endswith("-fconservative_dom")
    artifacts = {seed_art.version_id: seed_art, en_art.version_id: en_art}
    for sp in inferred[0].supporting_spans:
        assert artifacts[sp.artifact_version_id].supports(sp)
        assert "cookies" not in sp.quote.lower()

    events = [
        json.loads(line)
        for line in record_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    builds = [e for e in events if e["event"] == "build"]
    encodes = [e for e in events if e["event"] == "encode"]

    # First prepare() built once for device="cpu" and investigate() reused the cached instance;
    # second prepare() built once for device="cuda:0".
    assert builds == [
        {
            "event": "build",
            "mode": "e5",
            "local_files_only": True,
            "passage_filter": "conservative_dom",
            "device": "cpu",
        },
        {
            "event": "build",
            "mode": "e5",
            "local_files_only": True,
            "passage_filter": "conservative_dom",
            "device": "cuda:0",
        },
    ]
    # Warmup ran during prepare() before inference.
    assert encodes[0]["texts"] == ["query: warmup", "passage: warmup"]
    # Inference encoded the filtered passages without cookie banners.
    inference_texts = [t for e in encodes[1:-1] for t in e["texts"]]
    assert inference_texts
    assert all("cookies" not in t.lower() for t in inference_texts)
    assert encodes[-1]["texts"] == ["query: warmup", "passage: warmup"]
