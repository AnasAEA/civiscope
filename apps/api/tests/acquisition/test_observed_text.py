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
