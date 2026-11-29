"""Shared text that comes from a site template is not evidence that two pages copied each other."""

from datetime import UTC, datetime

from acq_support import collect_once

from civiscope_api.acquisition.collector import (
    SHARED_CONTENT_TEXT_METHOD,
    SHARED_TEXT_METHOD,
    observed_relationships,
)
from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    Passage,
    ProvenanceRef,
    RelationshipType,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)

BANNER = (
    "Nous utilisons des cookies pour mesurer l'audience et améliorer votre expérience sur ce "
    "site, vous pouvez les refuser à tout moment."
)
ARTICLE = (
    "Les capteurs du barrage de Solignac indiquent un écartement de quatorze millimètres depuis "
    "lundi, selon le relevé publié par l'exploitant."
)


def page(url: str, body: str) -> tuple[ArtifactVersion, ArtifactPassageStructure]:
    html = f"<html lang='fr'><head><title>T</title></head><body>{body}</body></html>"
    raw = html.encode()
    extracted = extract_html(raw, base_url=url, content_type="text/html; charset=utf-8")
    artifact_id = artifact_id_for(url)
    digest = text_digest(extracted.text)
    artifact = ArtifactVersion(
        artifact_id=artifact_id,
        version_id=artifact_version_id_for(artifact_id, digest, EXTRACTION_METHOD),
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-test",
            requested_url=url,
            collected_at=datetime(2026, 11, 29, tzinfo=UTC),
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id="test", version="1"),
            discovery_method=DiscoveryMethod.FEED,
        ),
        title=extracted.title,
        language=extracted.language,
        text=extracted.text,
        passages=tuple(
            Passage(passage_id=f"p{i}", start=start, end=end)
            for i, (start, end) in enumerate(extracted.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=sha256_digest(raw),
        text_digest=digest,
    )
    structure = ArtifactPassageStructure(
        version_id=artifact.version_id,
        content_digest=artifact.content_digest,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=extracted.passage_meta,
    )
    return artifact, structure


# Inside <main>, so extraction keeps the banner, as it does on many real templates.
TEMPLATE = "<main><div class='cookie-banner'><p>{banner}</p></div><p>{text}</p></main>"


def two_pages(second_text: str):
    first = page("http://a.example/1.html", TEMPLATE.format(banner=BANNER, text=ARTICLE))
    second = page("http://b.example/2.html", TEMPLATE.format(banner=BANNER, text=second_text))
    return [first[0], second[0]], [first[1], second[1]]


def shared_quotes(relationships) -> list[set[str]]:
    return [
        {span.quote for span in r.supporting_spans}
        for r in relationships
        if r.relationship_type is RelationshipType.SHARED_TEXT
    ]


def test_by_default_a_shared_cookie_banner_links_two_unrelated_pages():
    artifacts, _ = two_pages("Le conseil municipal a voté le budget des écoles pour l'an prochain.")
    found = observed_relationships([], {a.version_id: a for a in artifacts})
    assert shared_quotes(found) == [{BANNER}]


def test_content_only_leaves_the_banner_out():
    artifacts, structure = two_pages(
        "Le conseil municipal a voté le budget des écoles pour l'an prochain."
    )
    found = observed_relationships(
        [], {a.version_id: a for a in artifacts}, passage_structure=structure, content_only=True
    )
    assert shared_quotes(found) == []


def test_content_only_still_links_a_copied_article():
    artifacts, structure = two_pages(ARTICLE)
    found = observed_relationships(
        [], {a.version_id: a for a in artifacts}, passage_structure=structure, content_only=True
    )
    assert shared_quotes(found) == [{ARTICLE}]
    assert {r.method for r in found} == {SHARED_CONTENT_TEXT_METHOD}


def test_content_only_without_a_structure_sidecar_keeps_every_passage():
    artifacts, _ = two_pages("Le conseil municipal a voté le budget des écoles pour l'an prochain.")
    found = observed_relationships([], {a.version_id: a for a in artifacts}, content_only=True)
    assert shared_quotes(found) == [{BANNER}]


def test_the_collector_still_uses_the_original_rule():
    result, _ = collect_once()
    shared = [
        r for r in result.relationships if r.relationship_type is RelationshipType.SHARED_TEXT
    ]
    assert shared and {r.method for r in shared} == {SHARED_TEXT_METHOD}


# --- near copies: identical runs of sentences inside passages -----------------------------------

REPORT = (
    "Le barrage de Solignac présente une fissure de quatorze millimètres selon les capteurs. "
    "Les ingénieurs de l'exploitant demandent une vidange préventive du bassin dès lundi. "
    "La préfecture a convoqué une cellule de crise pour la soirée de dimanche prochain."
)


def test_sentence_windows_are_whole_sentences_of_80_characters_or_more():
    from civiscope_api.acquisition.collector import _sentence_windows

    windows = _sentence_windows(REPORT, 80)
    assert windows, "three sentences should give windows"
    for start, end in windows:
        piece = REPORT[start:end]
        assert len(piece) >= 80 and piece.endswith(".") and piece[0].isupper()
    assert (
        _sentence_windows("Une seule phrase assez longue pour compter, mais une seule.", 20) == []
    )


def near_copy_pages():
    edited = REPORT.replace("dès lundi", "dès mardi matin")  # one sentence changed
    first = page("http://a.example/1.html", f"<main><p>{REPORT}</p></main>")
    second = page("http://b.example/2.html", f"<main><p>{edited}</p></main>")
    return [first[0], second[0]], [first[1], second[1]]


def test_a_copy_with_one_sentence_changed_is_not_linked_by_default():
    artifacts, _ = near_copy_pages()
    assert shared_quotes(observed_relationships([], {a.version_id: a for a in artifacts})) == []


def test_near_copies_links_it_citing_identical_text_in_both_pages():
    artifacts, structure = near_copy_pages()
    found = observed_relationships(
        [], {a.version_id: a for a in artifacts}, passage_structure=structure, near_copies=True
    )
    (relationship,) = [r for r in found if r.relationship_type is RelationshipType.SHARED_TEXT]
    first, second = relationship.supporting_spans
    assert first.quote == second.quote and len(first.quote) >= 80
    assert "dès lundi" not in first.quote and "dès mardi" not in first.quote
    texts = {a.version_id: a for a in artifacts}
    assert all(texts[s.artifact_version_id].supports(s) for s in relationship.supporting_spans)


def test_near_copies_keeps_the_whole_passage_when_it_is_identical():
    first = page("http://a.example/1.html", f"<main><p>{REPORT}</p></main>")
    second = page("http://b.example/2.html", f"<main><p>{REPORT}</p></main>")
    found = observed_relationships(
        [], {first[0].version_id: first[0], second[0].version_id: second[0]}, near_copies=True
    )
    assert shared_quotes(found) == [{REPORT}]


def test_a_paraphrase_is_never_linked():
    paraphrase = (
        "Selon les capteurs, une fissure de quatorze millimètres touche le barrage de Solignac. "
        "L'exploitant voudrait vider le bassin par précaution dès le début de la semaine. "
        "Une cellule de crise se réunira dimanche soir à la préfecture du département."
    )
    first = page("http://a.example/1.html", f"<main><p>{REPORT}</p></main>")
    second = page("http://b.example/2.html", f"<main><p>{paraphrase}</p></main>")
    found = observed_relationships(
        [], {first[0].version_id: first[0], second[0].version_id: second[0]}, near_copies=True
    )
    assert shared_quotes(found) == []


def test_both_options_leave_the_banner_out_and_link_the_near_copy():
    edited = REPORT.replace("dès lundi", "dès mardi matin")
    first = page("http://a.example/1.html", TEMPLATE.format(banner=BANNER, text=REPORT))
    second = page("http://b.example/2.html", TEMPLATE.format(banner=BANNER, text=edited))
    found = observed_relationships(
        [],
        {first[0].version_id: first[0], second[0].version_id: second[0]},
        passage_structure=[first[1], second[1]],
        content_only=True,
        near_copies=True,
    )
    quotes = shared_quotes(found)
    assert len(quotes) == 1 and BANNER not in quotes[0]
