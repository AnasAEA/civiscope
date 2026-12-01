from civiscope_api.acquisition.extract import parse_declared_date
from civiscope_api.contracts import ArtifactPassageStructure, ExtractedPassageMeta
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.gaps import compare_request_status, derive_requests
from civiscope_api.gaps.claims import extract_claims, match_claims, reference_publication_date
from civiscope_api.gaps.contracts import ReferenceRole, RequestKind


def page(name: str, text: str):
    return example_artifact(f"https://{name}.example/article", text, title=name)


QUANTITY = "Le laboratoire mesure 48 microgrammes de nitrate dans la rivière."
DATE = "The valley authority reopened the flood barrier on July 2, 2026."


def test_extracts_exact_quantity_and_date_spans_and_skips_questions():
    seed = page(
        "report",
        f"Published July 1, 2026\n🧪 Local news\n"
        f"Did the laboratory measure 48 micrograms of nitrate in the river?\n"
        f"  {QUANTITY}  {DATE}\n{QUANTITY}",
    )
    claims = extract_claims(seed, ())
    assert [(claim.kind, claim.span.quote) for claim in claims] == [
        ("quantity", QUANTITY),
        ("date", DATE),
    ]
    assert all(seed.supports(claim.span) for claim in claims)
    assert claims[0].span.start == seed.text.index(QUANTITY)


def test_claim_queries_keep_passages_separate_from_repeated_wording():
    seed = page("report", f"{QUANTITY}\n{DATE}")
    duplicate = page("repost", QUANTITY)
    measurement = page(
        "laboratory", "Le laboratoire publie une autre mesure de 29 microgrammes de nitrate."
    )
    reopening = page("municipality", "The valley authority reopened the flood barrier on July 3.")
    same_number = page("trading", "The portfolio dropped 48 shares on the stock exchange.")
    artifacts = [duplicate, measurement, reopening, same_number]
    claims = extract_claims(seed, ())
    first, second = match_claims(claims, artifacts, ())
    assert first.repeated is not None and duplicate.supports(first.repeated)
    assert len(first.related) == 1 and measurement.supports(first.related[0])
    assert second.repeated is None
    assert len(second.related) == 1 and reopening.supports(second.related[0])
    assert match_claims(claims, artifacts[::-1], ()) == (first, second)


def test_extracts_temperature_with_no_space_before_unit():
    text = "Global surface temperatures reached 1.48°C above the pre-industrial average."
    (claim,) = extract_claims(page("climate", text), ())
    assert claim.kind == "quantity" and claim.span.quote == text


def test_body_measurement_keeps_abbreviations_and_uncertainty():
    text = (
        "On Oct. 8, 2022, the observatory measured a change of 32 minutes, "
        "calculated from the before and after orbital periods."
    )
    uncertainty = "This measurement had an uncertainty of 2 minutes."
    seed = page(
        "orbit",
        f"The team observed debris 285 hours after impact.\n{text} {uncertainty}\n"
        "This page was last modified on Sep 11, 2026 by the archive editors.",
    )
    claims = extract_claims(seed, (structure_for(seed, "div", "p", "p"),))
    assert claims[0].span.quote == f"{text} {uncertainty}"
    assert claims[0].kind == "quantity"
    assert all("modified" not in claim.span.quote for claim in claims)
    assert all(seed.supports(claim.span) for claim in claims)


def test_claim_reference_does_not_relabel_a_matching_modified_date_as_publication():
    text = "This page was last modified on Sep 11, 2026 by the archive editors."
    stamp = parse_declared_date("2026-09-11T21:52:35Z", "html:time[datetime]")
    artifact = example_artifact("https://docs.example/page", text, title="Docs", declared=stamp)
    assert artifact.declared_published_at == stamp
    assert reference_publication_date(artifact) is None
    earlier = parse_declared_date("2026-09-10T12:00:00Z", "html:time[datetime]")
    assert (
        reference_publication_date(artifact.model_copy(update={"declared_published_at": earlier}))
        == earlier
    )
    published = parse_declared_date("2026-09-11T12:00:00Z", "meta:article:published_time")
    assert (
        reference_publication_date(artifact.model_copy(update={"declared_published_at": published}))
        == published
    )


def test_scope_exception_keeps_its_subject_and_leads_the_request_list():
    subject = "All six series gave an annual record for global temperature in 2024."
    exception = "But not all put the anomaly above 1.5°C for the common reference period."
    seed = page("report", f"{QUANTITY}\n{DATE}\n{subject} {exception}")
    (first, *_) = extract_claims(seed, ())
    assert first.kind == "scope"
    assert first.span.quote == f"{subject} {exception}"
    repeated = page("second-url", f"Lead. {subject} {exception} More context follows.")
    (match,) = match_claims([first], [repeated], (), seed_text=seed.text)
    assert match.repeated is not None and match.repeated.quote == first.span.quote
    assert repeated.supports(match.repeated)
    assert match.related == ()


def structure_for(artifact, *tags, css=False, semantic_chrome=False):
    return ArtifactPassageStructure(
        version_id=artifact.version_id,
        content_digest=artifact.content_digest,
        passages=tuple(
            ExtractedPassageMeta(
                block_tag=tag, css_chrome_match=css, in_chrome_container=semantic_chrome
            )
            for tag in tags
        ),
    )


def test_retrieval_recovers_prose_from_css_only_flag_but_keeps_semantic_chrome_out():
    seed = page("report", "The global average surface temperature was 1.55 °C above the baseline.")
    text = (
        "The station record gives the global average surface temperature as 1.60 °C "
        "above the same pre-industrial baseline."
    )
    record = page("series", text)
    menu = page("menu", text)
    structure = (
        structure_for(record, "p", css=True),
        structure_for(menu, "p", css=True, semantic_chrome=True),
    )
    (match,) = match_claims(extract_claims(seed, ()), [record, menu], structure)
    assert len(match.related) == 1 and record.supports(match.related[0])


def test_directive_retrieval_requires_the_directive_and_its_condition():
    seed = page(
        "reference",
        "When using preload, the max-age directive must be at least 31536000 (1 year), "
        "and the includeSubDomains directive must be present.",
    )
    generic = page("generic", "Set the max-age directive for 1 year and enable includeSubDomains.")
    other = page("other", "To preload the site, turn on includeSubDomains first.")
    specific = page(
        "specific",
        "The preload service recommends a max-age directive of 2 years for this rollout.",
    )
    (match,) = match_claims(extract_claims(seed, ()), [generic, other, specific], ())
    assert len(match.related) == 1 and specific.supports(match.related[0])


def test_a_page_repeating_the_claim_can_have_a_separate_related_passage():
    seed = page("report", QUANTITY)
    mixed = page("record", f"{QUANTITY}\nLe laboratoire compare les niveaux de nitrate en amont.")
    (match,) = match_claims(extract_claims(seed, ()), [mixed], ())
    assert match.repeated is not None and match.repeated.quote == QUANTITY
    assert len(match.related) == 1 and match.related[0].start > match.repeated.end


def test_claim_requests_are_opt_in_and_keep_existing_requests(journey):
    publication = journey.v1.publication()
    base = derive_requests(publication)
    enabled = derive_requests(publication, include_claims=True)
    assert base.rules.version == "2"
    assert enabled.rules.version == "4"
    assert enabled.requests[: len(base.requests)] == base.requests
    for request in base.model_dump(mode="json")["requests"]:
        assert all("quote" not in ref for ref in request["references"])

    claims = [r for r in enabled.requests if r.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE]
    assert claims
    by_id = {a.version_id: a for a in publication.run.artifacts}
    for request in claims:
        claim = next(ref for ref in request.references if ref.role is ReferenceRole.CLAIM_PASSAGE)
        assert claim.span is not None
        assert (
            by_id[claim.artifact_version_id].text[claim.span.start : claim.span.end] == claim.quote
        )
        assert request.gap.rule == "needs_review"
        assert request.candidate.state == "none"

    without_claim = enabled.model_copy(update={"requests": base.requests})
    transition = next(
        t
        for t in compare_request_status(enabled, without_claim).transitions
        if t.kind == claims[0].kind
    )
    assert transition.change == "withdrawn"
    assert transition.current_gap == "unknown"


def test_directive_retrieval_matches_hyphenated_directive_without_equals_or_directive_word():
    seed = page(
        "mdn",
        "When using preload, the max-age directive must be at least 31536000 (1 year), "
        "and the includeSubDomains directive must be present.",
    )
    preload_spec = page(
        "hstspreload",
        "To be eligible for the HSTS preload list, the max-age must be at least "
        "31536000 seconds (1 year) and includeSubDomains must be set.",
    )
    generic = page("generic", "Set max-age to 31536000 seconds (1 year) for normal HTTPS sites.")
    (match,) = match_claims(extract_claims(seed, ()), [preload_spec, generic], ())
    assert len(match.related) == 1
    assert preload_spec.supports(match.related[0])


def test_retrieval_keeps_non_p_article_prose_when_later_comments_use_p_tags():
    seed = page(
        "mdn",
        "When using preload, the max-age directive must be at least 31536000 (1 year), "
        "and the includeSubDomains directive must be present.",
    )
    article_line = (
        "For preload eligibility, the max-age must be at least 31536000 seconds (1 year) "
        "with includeSubDomains enabled."
    )
    comments = "\n".join(f"Comment {i}: thanks for posting this update." for i in range(18))
    blog = page("blog", f"{article_line}\n{comments}")
    structure = (structure_for(blog, "div", *("p" for _ in range(18))),)
    (match,) = match_claims(extract_claims(seed, ()), [blog], structure)
    assert len(match.related) == 1
    assert match.related[0].quote == article_line


def test_reference_publication_date_omits_malformed_metadata_but_keeps_valid_unparsed_dates():
    malformed = parse_declared_date("[node:created]", "meta:dcterms.created")
    bad_iso = parse_declared_date("2024-13-45T99:00:00Z", "meta:date")
    ixdtf = parse_declared_date("2025-01-10T03:00Z[Europe/London]", "html:time[datetime]")
    date_only = parse_declared_date("2024-08-13", "meta:dcterms.date")
    for bad in (malformed, bad_iso):
        artifact = example_artifact("https://nist.example/pub", "Text.", title="NIST", declared=bad)
        assert reference_publication_date(artifact) is None
    for valid in (ixdtf, date_only):
        artifact = example_artifact("https://met.example/pub", "Text.", title="Met", declared=valid)
        assert reference_publication_date(artifact) == valid
