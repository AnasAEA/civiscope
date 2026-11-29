"""Model-free parts of the claim assessment prototype: claims, quotes, context, copies."""

from datetime import UTC, datetime

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.assessment.claims import extract_claims
from civiscope_api.assessment.independence import (
    content_shared_text,
    copy_groups,
    dependence_links,
    near_duplicate_links,
)
from civiscope_api.assessment.stance import (
    bounded_context,
    context_mismatches,
    decide,
    mask_claim_quotes,
)
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    ObservedRelationship,
    Passage,
    ProvenanceRef,
    RelationshipType,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)

CLAIM = "Les capteurs du barrage de Solignac indiquent un écartement de quatorze millimètres."


def page(url: str, body: str, *, seed: bool = False, published: str | None = None):
    meta = f'<meta property="article:published_time" content="{published}">' if published else ""
    html = f"<html lang='fr'><head><title>T</title>{meta}</head><body>{body}</body></html>"
    raw = html.encode()
    ex = extract_html(raw, base_url=url, content_type="text/html; charset=utf-8")
    art_id = artifact_id_for(url)
    digest = text_digest(ex.text)
    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=artifact_version_id_for(art_id, digest, EXTRACTION_METHOD),
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-test",
            requested_url=url,
            collected_at=datetime(2026, 11, 29, tzinfo=UTC),
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id="test", version="1"),
            discovery_method=DiscoveryMethod.SEED if seed else DiscoveryMethod.FEED,
        ),
        title=ex.title,
        language=ex.language,
        text=ex.text,
        passages=tuple(
            Passage(passage_id=f"p{i}", start=s, end=e) for i, (s, e) in enumerate(ex.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=sha256_digest(raw),
        text_digest=digest,
        declared_published_at=ex.declared_published_at,
    )
    structure = ArtifactPassageStructure(
        version_id=artifact.version_id,
        content_digest=artifact.content_digest,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=ex.passage_meta,
    )
    return artifact, structure


def test_claims_are_exact_spans_headline_first():
    seed, structure = page(
        "http://a.example/x.html",
        "<nav><a href='/'>Accueil</a></nav><main><h1>Fissures graves au barrage Solignac</h1>"
        f"<p>{CLAIM} Les ingénieurs réclament une vidange préventive immédiate du bassin.</p>"
        "</main>",
        seed=True,
    )
    claims = extract_claims(seed, [structure])
    assert [c.kind for c in claims] == ["headline", "lead_sentence", "lead_sentence"]
    assert claims[0].text == "Fissures graves au barrage Solignac"
    assert claims[1].text == CLAIM
    for claim in claims:
        assert seed.text[claim.span.start : claim.span.end] == claim.span.quote


def test_abbreviation_does_not_end_a_sentence():
    seed, structure = page(
        "http://a.example/y.html",
        "<main><h1>Le maire répond aux critiques</h1><p>Selon M. Dupont, la fermeture du pont "
        "de Solignac est prévue pour lundi prochain sans délai.</p></main>",
        seed=True,
    )
    claims = extract_claims(seed, [structure])
    assert claims[1].text.startswith("Selon M. Dupont, la fermeture")


def test_quoted_restatement_is_masked():
    context = f"Rappel de la rumeur diffusée ce matin : « {CLAIM} » Ce relevé est faux."
    masked, found = mask_claim_quotes(context, CLAIM)
    assert found
    assert "quatorze" not in masked
    assert masked.endswith("Ce relevé est faux.")


def test_unrelated_quote_is_kept():
    context = "Le préfet a déclaré : « Nous suivons la situation de près depuis hier soir. »"
    masked, found = mask_claim_quotes(context, CLAIM)
    assert not found
    assert masked == context


def test_bounded_context_reads_the_refutation_after_the_quote():
    passages = ["Titre", f"« {CLAIM} »", "Ce relevé alarmiste est faux et démenti."]
    assert bounded_context(passages, 1).endswith("démenti.")


def test_restatement_only_cannot_support():
    assert decide(0.95, 0.01, restates_claim_only=True, mismatches=()) == "insufficient"
    assert decide(0.95, 0.01, restates_claim_only=False, mismatches=()) == "support"
    assert decide(0.30, 0.80, restates_claim_only=False, mismatches=()) == "contradict"


def test_earlier_copy_and_other_year_block_support():
    reasons = context_mismatches(
        claim_texts=[CLAIM],
        seed_text=CLAIM,
        seed_published=datetime(2026, 11, 10, tzinfo=UTC),
        evidence_context="En 2019, les capteurs du barrage de Solignac indiquaient un écart.",
        candidate_text="En 2019, les capteurs du barrage de Solignac indiquaient un écart.",
        candidate_published=datetime(2019, 11, 10, tzinfo=UTC),
    )
    assert "earlier_publication" in reasons
    assert decide(0.9, 0.0, restates_claim_only=False, mismatches=reasons) == "insufficient"


def test_report_without_a_year_is_not_a_year_mismatch():
    # The production has_context_mismatch flags this; a denial dated in its text is ordinary.
    reasons = context_mismatches(
        claim_texts=[CLAIM],
        seed_text=CLAIM,
        seed_published=None,
        evidence_context="Le 12 mars 2026, l'exploitant du barrage de Solignac a démenti.",
        candidate_text="Le 12 mars 2026, l'exploitant du barrage de Solignac a démenti.",
        candidate_published=None,
    )
    assert reasons == ()


def test_other_place_is_a_subject_mismatch():
    reasons = context_mismatches(
        claim_texts=[CLAIM],
        seed_text=CLAIM,
        seed_published=None,
        evidence_context="Sensors at the Rotterdam dam show a fourteen millimetre gap.",
        candidate_text="Sensors at the Rotterdam dam show a fourteen millimetre gap.",
        candidate_published=None,
    )
    assert reasons == ("different_subject",)


ARTICLE = " ".join(
    f"Phrase {i} du rapport technique sur la retenue de Solignac et ses capteurs."
    for i in range(12)
)


def test_near_copy_with_an_added_paragraph_is_grouped():
    a, sa = page("http://a.example/1.html", f"<main><p>{ARTICLE}</p></main>", seed=True)
    b, sb = page(
        "http://b.example/2.html",
        f"<main><p>{ARTICLE}</p><p>Un paragraphe ajouté par le site qui reprend la dépêche.</p>"
        "</main>",
    )
    c, sc = page("http://c.example/3.html", f"<main><p>« {CLAIM} » C'est faux.</p></main>")
    links = near_duplicate_links([a, b, c], [sa, sb, sc])
    assert {(link.first, link.second) for link in links} == {
        tuple(sorted((a.version_id, b.version_id)))
    }
    groups = copy_groups([a, b, c], links)
    assert groups[a.version_id] == groups[b.version_id] != groups[c.version_id]


def test_shared_boilerplate_is_not_used_as_copying():
    banner = (
        "Nous utilisons des cookies pour mesurer l'audience et améliorer votre expérience sur "
        "ce site, vous pouvez les refuser à tout moment."
    )
    # Inside <main>, so extraction keeps it, as it does on many real templates.
    body = "<main><div class='cookie-banner'><p>{}</p></div><p>{}</p></main>"
    a, sa = page("http://a.example/1.html", body.format(banner, CLAIM), seed=True)
    b, sb = page(
        "http://b.example/2.html", body.format(banner, "Le pont ferme lundi pour travaux.")
    )
    start_a, start_b = a.text.index(banner), b.text.index(banner)
    shared = ObservedRelationship(
        source_version_id=a.version_id,
        target_version_id=b.version_id,
        relationship_type=RelationshipType.SHARED_TEXT,
        supporting_spans=(
            a.span(start_a, start_a + len(banner)),
            b.span(start_b, start_b + len(banner)),
        ),
        method={"name": "civiscope-exact-passage", "version": "1"},
    )
    content, boilerplate = content_shared_text([shared], [a, b], [sa, sb])
    assert content == [] and boilerplate == [shared]
    links = dependence_links([a, b], [shared], [sa, sb], use_same_site=False)
    assert links == []


def _assess(candidate_body: str, probs, options, relevance=None):
    import numpy as np

    from civiscope_api.assessment.assessor import assess_pages
    from civiscope_api.retrieval import chunk_artifacts

    seed, s_seed = page(
        "http://a.example/seed.html",
        f"<main><h1>Fissures graves au barrage Solignac</h1><p>{CLAIM}</p></main>",
        seed=True,
    )
    other, s_other = page("http://b.example/other.html", candidate_body)
    claims = extract_claims(seed, [s_seed])
    chunks = chunk_artifacts(
        [other], passage_filter="conservative_dom", passage_structure=[s_other]
    )
    sim = np.ones((len(claims), len(chunks)), dtype=np.float32)

    def nli(pairs):
        return np.tile(np.asarray(probs, dtype=np.float32), (len(pairs), 1))

    verdicts = assess_pages(
        seed, [other], claims, chunks, sim, nli, [s_seed, s_other], set(), options, relevance
    )
    return verdicts[other.version_id]


def test_other_place_cannot_contradict_when_gated():
    from civiscope_api.assessment.assessor import StanceOptions

    body = (
        "<main><p>Sensors at the Rotterdam dam in Zeeland show no gap at all this week.</p></main>"
    )
    contra = (0.02, 0.03, 0.95)
    assert _assess(body, contra, StanceOptions()).verdict == "contradict"
    gated = _assess(body, contra, StanceOptions(gate_contradictions=True))
    assert gated.verdict == "insufficient"
    assert gated.mismatches == ("different_subject",)


def test_relevance_gate_on_support_keeps_denials():
    from civiscope_api.assessment.assessor import StanceOptions

    body = (
        "<main><p>L'exploitant du barrage de Solignac dément tout écartement des capteurs "
        "ce matin.</p></main>"
    )
    options = StanceOptions(relevance_gate=0.5, relevance_gate_scope="support")
    low = {"unused": 0.0}  # the page has no relevance score, so it is below the gate
    assert _assess(body, (0.02, 0.03, 0.95), options, low).verdict == "contradict"
    support = _assess(body, (0.95, 0.03, 0.02), options, low)
    assert support.verdict == "insufficient"
    assert support.mismatches == ("low_relevance",)
    everything = StanceOptions(relevance_gate=0.5)
    assert _assess(body, (0.02, 0.03, 0.95), everything, low).verdict == "insufficient"
