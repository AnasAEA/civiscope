"""One test per request kind, each on what the collector really stored for boue_bleue_toxique."""

from conftest import (
    ARCHIVE,
    COPY,
    LOGIN_WALL,
    SEED,
    STATEMENT,
    contribution_run,
    narrowed_run,
    publish,
)

from civiscope_api.contracts import CoverageLimitationCode
from civiscope_api.gaps import GapState, RequestKind
from civiscope_api.gaps.contracts import (
    AttemptOutcome,
    Connection,
    GapRule,
    ReferenceRole,
)


def of_kind(published, kind: RequestKind):
    return [r for r in published.requests.requests if r.kind is kind]


def url_of(published, version_id: str) -> str:
    return next(a.source_url for a in published.version.artifacts if a.version_id == version_id)


def test_v1_asks_for_the_date_and_for_corroboration_and_nothing_else(journey):
    kinds = [r.kind for r in journey.v1.requests.requests]
    assert kinds == [
        RequestKind.CONFLICTING_PUBLICATION_DATE,
        RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION,
    ]
    # Every link in the report was collected and the login-walled page was never tried (the feed
    # filter skipped it), so V1 has no document request. It is not invented from the text.
    assert journey.v1.requests.incomplete == ()


def test_conflicting_dates_cite_the_same_passage_in_each_dated_copy(journey):
    [request] = of_kind(journey.v1, RequestKind.CONFLICTING_PUBLICATION_DATE)
    copies = {url_of(journey.v1, r.artifact_version_id): r for r in request.references}
    assert set(copies) == {SEED, COPY, ARCHIVE}
    assert {r.role for r in request.references} == {ReferenceRole.DATED_COPY}
    assert {copies[ARCHIVE].declared_published_at.raw, copies[SEED].declared_published_at.raw} == {
        "2024-12-02T08:00:00Z",
        "2026-12-02T08:00:00Z",
    }
    texts = {a.version_id: a.text for a in journey.v1.union.artifacts}
    quotes = {texts[r.artifact_version_id][r.span.start : r.span.end] for r in request.references}
    assert len(quotes) == 1  # one identical passage, cited at its exact span in each page
    assert "2 December 2024 to 2 December 2026" in request.reason
    assert request.gap.state is GapState.OPEN and request.gap.rule is GapRule.NEEDS_REVIEW


def test_syndication_on_the_same_day_is_not_a_date_conflict():
    # Without the archive host, only the report and its same-day copy share the passage.
    run = narrowed_run("job-no-archive", without_hosts=("archives.eco-lanceur.example",))
    published = publish([run], "job-no-archive-v1")
    assert not of_kind(published, RequestKind.CONFLICTING_PUBLICATION_DATE)


def test_corroboration_lists_why_each_page_is_not_independent(journey):
    [request] = of_kind(journey.v1, RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION)
    connections = {
        url_of(journey.v1, r.artifact_version_id): set(r.connections)
        for r in request.references
        if r.role is ReferenceRole.CONNECTED_PAGE
    }
    assert connections[COPY] == {Connection.SHARED_TEXT}
    assert connections[ARCHIVE] == {Connection.SHARED_TEXT, Connection.SAME_SITE}
    assert connections[STATEMENT] == {Connection.LINKS_TO_REPORT, Connection.LINKED_FROM_REPORT}
    assert not [r for r in request.references if r.role is ReferenceRole.UNCONNECTED_PAGE]
    [reported] = [r for r in request.references if r.role is ReferenceRole.REPORTED_PAGE]
    assert url_of(journey.v1, reported.artifact_version_id) == SEED
    assert request.gap.state is GapState.OPEN


def test_links_beyond_the_depth_limit_are_missing_primary_sources():
    run = narrowed_run("job-depth-0", max_depth=0)
    published = publish([run], "job-depth-0-v1")
    requests = of_kind(published, RequestKind.MISSING_PRIMARY_SOURCE)
    assert len(requests) == 3  # the three links written in the report
    texts = {a.version_id: a.text for a in published.union.artifacts}
    for request in requests:
        assert request.attempts[0].outcome is AttemptOutcome.BEYOND_DEPTH
        [citing] = request.references
        assert citing.role is ReferenceRole.CITING_PAGE
        assert url_of(published, citing.artifact_version_id) == SEED
        assert texts[citing.artifact_version_id][citing.span.start : citing.span.end]
        assert request.gap.state is GapState.OPEN
    assert {r.target.url for r in requests} == {
        STATEMENT,
        "http://terre-en-colere.example/rumeur_radioactive.html",
        "http://green-watch.example/english_different_spill.html",
    }


def test_links_outside_the_policy_are_missing_primary_sources():
    run = narrowed_run("job-no-statement", without_hosts=("chem-industrie.example",))
    published = publish([run], "job-no-statement-v1")
    [request] = of_kind(published, RequestKind.MISSING_PRIMARY_SOURCE)
    assert request.target.url == STATEMENT
    assert request.attempts[0].outcome is AttemptOutcome.OUTSIDE_POLICY
    assert request.limitation_codes == (CoverageLimitationCode.OUT_OF_POLICY_LINKS,)


def test_a_login_wall_is_an_inaccessible_document(journey):
    [request] = of_kind(journey.v3, RequestKind.INACCESSIBLE_DOCUMENT)
    assert request.target.url == LOGIN_WALL
    [attempt] = request.attempts
    assert (attempt.outcome, attempt.http_status, attempt.by_contribution) == (
        AttemptOutcome.LOGIN_REQUIRED,
        401,
        True,
    )
    assert request.limitation_codes == (CoverageLimitationCode.FETCH_FAILURES,)
    assert request.gap.state is GapState.OPEN
    assert "requires sign-in" in request.reason


def test_pages_the_budget_did_not_reach_are_inaccessible_documents():
    run = narrowed_run("job-budget", max_pages=2)
    published = publish([run], "job-budget-v1")
    assert published.version.stop_reason.value == "page_budget_exhausted"
    assert published.version.run_status.value == "partial"
    requests = of_kind(published, RequestKind.INACCESSIBLE_DOCUMENT)
    skipped = sum(1 for e in run.discovery_trace if e.decision.value == "skipped_budget")
    assert len(requests) == skipped > 0
    for request in requests:
        assert [a.outcome for a in request.attempts] == [AttemptOutcome.NOT_REACHED_BUDGET]
        assert request.limitation_codes == (CoverageLimitationCode.BUDGET_EXHAUSTED,)
        assert request.gap.state is GapState.OPEN
    # The relevance filter's skips are a coverage limitation, not a request.
    assert LOGIN_WALL not in {r.target.url for r in requests}


def test_a_failed_retry_keeps_the_document_gap_open_and_counts_as_a_candidate(journey):
    again = contribution_run(LOGIN_WALL, "job-login-wall-again")
    published = publish(
        [journey.seed, journey.paraphrase, journey.login_wall, again], "job-v3-retry"
    )
    [request] = of_kind(published, RequestKind.INACCESSIBLE_DOCUMENT)
    assert request.gap.state is GapState.OPEN
    assert request.attempts[0].count == 2
    [candidate] = request.candidate.items
    assert (candidate.basis.value, candidate.collection) == ("same_document", "not_collected")


def test_a_collected_document_resolves_its_request():
    run = narrowed_run("job-depth-0", max_depth=0)
    statement = contribution_run(STATEMENT, "job-statement")
    published = publish([run, statement], "job-depth-0-v2")
    [request] = [
        r
        for r in of_kind(published, RequestKind.MISSING_PRIMARY_SOURCE)
        if r.target.url == STATEMENT
    ]
    assert request.gap.state is GapState.RESOLVED and request.gap.rule is GapRule.DOCUMENT_STORED
    [resolving] = [r for r in request.references if r.role is ReferenceRole.RESOLVING_PAGE]
    assert url_of(published, resolving.artifact_version_id) == STATEMENT
    [candidate] = request.candidate.items
    assert candidate.collection == "stored"
