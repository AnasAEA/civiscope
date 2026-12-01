from civiscope_api.contracts.examples import example_artifact
from civiscope_api.gaps import compare_request_status, derive_requests
from civiscope_api.gaps.claims import extract_claims, match_claims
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
    assert enabled.rules.version == "3"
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
