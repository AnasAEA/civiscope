"""Unit tests for general multilingual passage retrieval and 3-tier scope evaluation."""

import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace

from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    ExtractedPassageMeta,
    MethodRef,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
)
from civiscope_api.investigation.multilingual_retrieval import (
    CandidatePassage,
    evaluate_scope_and_tier,
    extract_candidates,
    normalize_for_bm25,
)


def _make_artifact(
    url: str,
    title: str,
    blocks: list[tuple[str, str, bool]],
    language: str = "en",
) -> tuple[ArtifactVersion, tuple[ExtractedPassageMeta, ...]]:
    """Build an ArtifactVersion and matching ExtractedPassageMeta tuple."""
    parts: list[str] = []
    passages: list[Passage] = []
    metas: list[ExtractedPassageMeta] = []
    cursor = 0
    for idx, (tag, text, css_chrome) in enumerate(blocks):
        if parts:
            parts.append("\n")
            cursor += 1
        start = cursor
        parts.append(text)
        cursor += len(text)
        passages.append(Passage(passage_id=f"p{idx}", start=start, end=cursor))
        metas.append(
            ExtractedPassageMeta(
                block_tag=tag,
                in_chrome_container=False,
                in_header=False,
                css_chrome_match=css_chrome,
                link_density=0.0,
            )
        )
    full_text = "".join(parts)
    digest = f"sha256:{hashlib.sha256(full_text.encode()).hexdigest()}"
    art = ArtifactVersion.model_construct(
        artifact_id="art_00000001",
        version_id="ver_00000001",
        source_url=url,
        title=title,
        language=language,
        text=full_text,
        passages=tuple(passages),
        extraction=MethodRef(name="test-extractor", version="1"),
        content_digest=digest,
        text_digest=digest,
        provenance=ProvenanceRef(
            run_id="run_00000001",
            discovery_method=DiscoveryMethod.SEED,
            requested_url=url,
            collected_at=datetime(2026, 12, 4, tzinfo=UTC),
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id="test", version="1"),
        ),
    )
    return art, tuple(metas)


def _make_run(art: ArtifactVersion, metas: tuple[ExtractedPassageMeta, ...]):
    return SimpleNamespace(
        artifacts=(art,),
        passage_structure_for=lambda a: metas if a.version_id == art.version_id else None,
    )


def test_multilingual_bm25_normalization_handles_accents_elisions_and_decimals() -> None:
    tokens = normalize_for_bm25(
        "L'indice des prix à la consommation harmonisé (IPCH) augmente de 0,8 % "
        "en octobre 2025 en France."
    )
    assert "0.8" in tokens
    assert "ipch" in tokens
    assert "__month_10" in tokens
    assert "__reg_france" in tokens
    assert "__c_hicp" in tokens


def test_extract_candidates_rescues_css_chrome_prose_and_preserves_exact_spans() -> None:
    p1 = (
        "In 2025, according to ERA5, the global surface air temperature was 1.47°C "
        "above the pre-industrial level."
    )
    p2 = "The last three years 2023-2025 were exceptionally warm because of greenhouse gases."
    p3 = (
        "2025 was the third-warmest year on record for Europe, with an average "
        "temperature of 10.41°C."
    )
    art, metas = _make_artifact(
        "https://climate.copernicus.eu/global-climate-highlights-2025",
        "Global Climate Highlights 2025",
        [("p", p1, True), ("p", p2, True), ("p", p3, True)],
    )
    run = _make_run(art, metas)
    cands = extract_candidates(run, (art,))
    quotes = [c.quote for c in cands]
    assert p1 in quotes
    for c in cands:
        span = art.span(c.unit.start, c.unit.end)
        assert art.text[span.start : span.end] == span.quote


def test_extract_candidates_collapses_table_rows_and_tracks_headers() -> None:
    art, metas = _make_artifact(
        "https://www.insee.fr/fr/statistiques/8200000",
        "Indice des prix à la consommation - octobre 2025 - Insee",
        [
            ("h3", "Glissements annuels IPC et IPCH", False),
            ("th", "Mois", False),
            ("th", "IPC", False),
            ("th", "ISJ", False),
            ("th", "IPCH", False),
            ("th", "2025-10", False),
            ("td", "0.9", False),
            ("td", "1.2", False),
            ("td", "0.84", False),
        ],
        language="fr",
    )
    run = _make_run(art, metas)
    cands = extract_candidates(run, (art,))
    table_cands = [c for c in cands if c.is_table_row]
    assert len(table_cands) == 1
    assert "2025-10" in table_cands[0].quote
    assert "0.84" in table_cands[0].quote
    assert "IPCH" in table_cands[0].table_header


def test_scope_distinguishes_direct_answer_vs_topic_relevant_hard_negatives() -> None:
    art, _ = _make_artifact(
        "https://www.insee.fr/fr/statistiques/8200000",
        "Indice des prix à la consommation - octobre 2025 - Insee",
        [
            (
                "p",
                "Sur un an, les prix à la consommation augmentent de 0,9 % "
                "en octobre 2025 après +1,2 % en septembre.",
                False,
            )
        ],
        language="fr",
    )
    cand = CandidatePassage(
        unit=Unit(art, art.passages[0].start, art.passages[0].end),
        heading="",
        table_header="",
        prev_sentence="",
        block_tag="p",
        is_table_row=False,
    )

    tier_ok, _, _ = evaluate_scope_and_tier(
        "How much did France's consumer prices rise year on year in October 2025?",
        cand,
        dense_score=0.86,
        rerank_score=0.86,
    )
    assert tier_ok == "direct_answer"

    tier_be, reasons_be, _ = evaluate_scope_and_tier(
        "De combien les prix à la consommation ont-ils augmenté sur un an "
        "en octobre 2025 en Belgique ?",
        cand,
        dense_score=0.86,
        rerank_score=0.86,
    )
    assert tier_be == "topic_relevant"
    assert any(r.startswith("region_absent:") for r in reasons_be)

    tier_en, reasons_en, _ = evaluate_scope_and_tier(
        "De combien les prix de l'énergie ont-ils baissé sur un an en octobre 2025 en France ?",
        cand,
        dense_score=0.86,
        rerank_score=0.86,
    )
    assert tier_en == "topic_relevant"
    assert any("energy" in r for r in reasons_en)


def test_scope_rejects_multi_year_range_for_single_year_and_numbered_entity_mismatch() -> None:
    art, _ = _make_artifact(
        "https://climate.copernicus.eu/fr/2025",
        "Bilan climatique 2025",
        [
            (
                "p",
                "Les températures mondiales des trois dernières années (2023-2025) "
                "ont dépassé en moyenne de plus de 1,5 °C le niveau préindustriel.",
                False,
            )
        ],
        language="fr",
    )
    cand = CandidatePassage(
        unit=Unit(art, art.passages[0].start, art.passages[0].end),
        heading="",
        table_header="",
        prev_sentence="",
        block_tag="p",
        is_table_row=False,
    )
    tier, reasons, _ = evaluate_scope_and_tier(
        "How far above the pre-industrial level was the global average temperature in 2025?",
        cand,
        dense_score=0.86,
        rerank_score=0.86,
    )
    assert tier == "topic_relevant"
    assert "multi_year_range_instead_of_single_year" in reasons

    art_a6, _ = _make_artifact(
        "https://cnes.fr/ariane-6",
        "Décollage Ariane 6 CSO-3",
        [("p", "Ariane 6 a décollé ce 6 mars 2025 depuis le Centre spatial guyanais.", False)],
        language="fr",
    )
    cand_a6 = CandidatePassage(
        unit=Unit(art_a6, art_a6.passages[0].start, art_a6.passages[0].end),
        heading="",
        table_header="",
        prev_sentence="",
        block_tag="p",
        is_table_row=False,
    )
    tier_a5, reasons_a5, _ = evaluate_scope_and_tier(
        "Quand Ariane 5 a-t-elle décollé avec le satellite Helios ?",
        cand_a6,
        dense_score=0.85,
        rerank_score=0.85,
    )
    assert tier_a5 == "topic_relevant"
    assert any(r.startswith("numbered_entity_mismatch:") for r in reasons_a5)
