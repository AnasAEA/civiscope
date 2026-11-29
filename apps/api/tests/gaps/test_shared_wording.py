"""Shared wording is an observation, not dependence (rules 3 and 4).

Pages written here go through the real collector, BM25 analysis, assembly and the request rules:
- a report quoting a 2019 prefecture statement, an article written independently that quotes the
  same sentence, and a paper quoting another sentence of the statement;
- a genuine copy of the report that adds an editor's note, and a page quoting only that note;
- the report's paragraph on a page dated two years earlier and on an undated page.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from acq_support import SEED as REPORT
from acq_support import A, B, collect_once, page

from civiscope_api.acquisition.collector import MAX_SHARED_HOLDERS, observed_relationships
from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    InvestigationRunResult,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.contracts.common import text_digest
from civiscope_api.gaps import GapState, Publication, RequestKind, derive_requests
from civiscope_api.gaps.contracts import (
    Connection,
    EvidenceRequest,
    EvidenceRequestSet,
    GapRule,
    ReferenceRole,
    request_id_for,
)
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import provider_for_mode, with_anchor

ROBOTS = (200, {"Content-Type": "text/plain"}, "User-agent: *\nAllow: /\n")
Q2 = (
    "Les habitants peuvent continuer à consommer l'eau du robinet sans précaution particulière "
    "jusqu'à nouvel ordre."
)
Q3 = (
    "Une nouvelle campagne de prélèvements sera menée dans les écoles et les crèches au cours "
    "du mois de décembre."
)
C1 = (
    "Mardi soir, le service des eaux a confirmé que les analyses du réservoir nord étaient "
    "conformes aux normes en vigueur."
)
C2 = (
    "Les prélèvements ont été réalisés à six endroits du réseau, dont deux écoles et la maison "
    "de retraite du centre."
)
NOTE = (
    "Note de la rédaction : le maire a annoncé jeudi une réunion publique sur la qualité de l'eau "
    "à la salle des fêtes."
)
D1 = (
    "Selon le rapport du laboratoire régional, les taux de nitrates mesurés dans le réservoir nord "
    "dépassent le seuil réglementaire."
)
OFFICIAL, INDEPENDENT, OTHER_SENTENCE = (
    f"{B}/wire/prefecture",
    f"{B}/wire/analysis",
    f"{B}/wire/schools",
)
COPY, QUOTES_THE_COPY = f"{B}/wire/water-copy", f"{B}/wire/meeting"
DATED_2024, UNDATED = f"{B}/wire/archive-nitrates", f"{B}/wire/nitrates"

# What rules version 1 gave on main 16a5241 for these same pages. Version 2 must keep them.
V1_IDS = {
    "quotation_q2": "erq_36e9ef886fcebdf839d6c1dba57fd456",
    "quotation_q3": "erq_3dafa49b655490fa2fc121339781192e",
    "date_conflict_d1": "erq_38d65ddab8a8cced25079146e9d2f98b",
    "corroboration": "erq_96359efb89853fc14ae293730b3f7828",
}


def dated(iso: str) -> str:
    return f'<meta property="article:published_time" content="{iso}">'


def site(report_body: str, report_date: str, others: dict[str, tuple[str, str, str]]):
    feed = (
        '<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>t</title>'
        + "".join(
            f"<item><title>{title}</title><link>{url}</link></item>"
            for url, (title, _, _) in others.items()
        )
        + "</channel></rss>"
    )
    routes = {
        f"{A}/robots.txt": ROBOTS,
        f"{B}/robots.txt": ROBOTS,
        REPORT: page(
            "Water notice tap water tests",
            report_body,
            head=dated(report_date)
            + '<link rel="alternate" type="application/rss+xml" href="/news/feed.xml">',
            lang="fr",
        ),
        f"{A}/news/feed.xml": (200, {"Content-Type": "application/rss+xml"}, feed),
    }
    for url, (title, body, head) in others.items():
        routes[url] = page(title, body, head=head, lang="fr")
    return routes


@dataclass(frozen=True)
class SameAssertion:
    """Says every other page makes the reported page's assertion, as the verifier could."""

    method = MethodRef(name="test-double-same-assertion", version="0")

    def related(self, artifacts: Sequence[ArtifactVersion]) -> list[InferredRelationship]:
        seed = next(a for a in artifacts if a.source_url == REPORT)
        return [
            InferredRelationship(
                source_version_id=seed.version_id,
                target_version_id=other.version_id,
                relationship_type=RelationshipType.SAME_ASSERTION,
                supporting_spans=(
                    seed.span(seed.passages[0].start, seed.passages[0].end),
                    other.span(other.passages[0].start, other.passages[0].end),
                ),
                method=self.method,
                score=0.9,
                score_semantics=ScoreSemantics.UNCALIBRATED_MODEL_SCORE,
                limitations=("Test double.",),
            )
            for other in artifacts
            if other.source_url != REPORT
        ]


@dataclass(frozen=True)
class Derived:
    run: InvestigationRunResult
    requests: EvidenceRequestSet

    def url(self, version_id: str) -> str:
        return next(a.source_url for a in self.run.artifacts if a.version_id == version_id)

    def text(self, version_id: str) -> str:
        return next(a.text for a in self.run.artifacts if a.version_id == version_id)

    def of_kind(self, kind: RequestKind) -> list[EvidenceRequest]:
        return [r for r in self.requests.requests if r.kind is kind]

    def corroboration(self) -> EvidenceRequest:
        [request] = self.of_kind(RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION)
        return request

    def by_url(self, request: EvidenceRequest) -> dict:
        return {self.url(r.artifact_version_id): r for r in request.references}

    def date_request_for(self, passage: str) -> EvidenceRequest:
        return next(
            r
            for r in self.of_kind(RequestKind.CONFLICTING_PUBLICATION_DATE)
            if passage
            in self.text(r.references[0].artifact_version_id)[
                r.references[0].span.start : r.references[0].span.end
            ]
        )


def derive(run: InvestigationRunResult, provider=None) -> Derived:
    if provider is None:
        seed = next(a.version_id for a in run.artifacts if a.source_url == REPORT)
        provider = with_anchor(provider_for_mode("bm25"), seed)
    version = assemble_investigation(run, analyze(run, provider))
    publication = Publication(version=version, run=run, included_runs=(run,))
    return Derived(run, derive_requests(publication))


@pytest.fixture(scope="module")
def quotation_run() -> InvestigationRunResult:
    others = {
        OFFICIAL: (
            "Prefecture statement on tap water tests",
            f"<p>Communiqué de la préfecture.</p><p>{Q2}</p><p>{Q3}</p>",
            dated("2019-03-04T10:00:00+01:00"),
        ),
        INDEPENDENT: (
            "Laboratory tap water tests analysis",
            "<p>Le laboratoire municipal a publié ses propres relevés, réalisés sans les services "
            f"de l'État, et arrive à la même conclusion.</p><blockquote><p>{Q2}</p></blockquote>",
            dated("2026-11-13T10:00:00+01:00"),
        ),
        OTHER_SENTENCE: (
            "School tap water tests in December",
            "<p>Le journal voisin ne parle pas des analyses de mardi.</p>"
            f"<blockquote><p>{Q3}</p></blockquote>",
            dated("2026-11-14T10:00:00+01:00"),
        ),
    }
    body = (
        "<p>Notre rédaction a interrogé la préfecture sur les résultats de mardi.</p>"
        f"<blockquote><p>{Q2}</p></blockquote>"
    )
    run, _ = collect_once(site(body, "2026-11-12T07:00:00+01:00", others))
    return run


@pytest.fixture(scope="module")
def copy_chain_run() -> InvestigationRunResult:
    others = {
        COPY: (
            "Wire: tap water tests in the north reservoir",
            f"<p>{C1}</p><p>{C2}</p><p>{NOTE}</p>",
            dated("2026-11-12T09:30:00+01:00"),
        ),
        QUOTES_THE_COPY: (
            "Public meeting on tap water tests",
            f"<p>La réunion est ouverte à tous.</p><blockquote><p>{NOTE}</p></blockquote>",
            dated("2026-11-14T10:00:00+01:00"),
        ),
    }
    run, _ = collect_once(site(f"<p>{C1}</p><p>{C2}</p>", "2026-11-12T07:00:00+01:00", others))
    return run


@pytest.fixture(scope="module")
def date_conflict_run() -> InvestigationRunResult:
    others = {
        DATED_2024: (
            "Archive: nitrates tap water tests",
            f"<p>{D1}</p><p>Archive du service.</p>",
            dated("2024-11-12T07:00:00+01:00"),
        ),
        UNDATED: ("Wire: nitrates tap water tests", f"<p>{D1}</p>", ""),
    }
    body = f"<p>{D1}</p><p>La mairie n'a pas encore répondu à nos questions.</p>"
    run, _ = collect_once(site(body, "2026-11-12T07:00:00+01:00", others))
    return run


def test_shared_text_stays_the_exact_observation(quotation_run):
    # The collector's records are untouched: four identical passages, each verifiable at its span.
    shared = [
        r
        for r in quotation_run.relationships
        if r.relationship_type is RelationshipType.SHARED_TEXT
    ]
    assert len(shared) == 4
    texts = {a.version_id: a.text for a in quotation_run.artifacts}
    for relationship in shared:
        first, second = relationship.supporting_spans
        assert texts[first.artifact_version_id][first.start : first.end] == first.quote
        assert texts[second.artifact_version_id][second.start : second.end] == second.quote
        assert first.quote == second.quote


def test_an_independent_article_quoting_the_same_statement_shares_wording_with_the_report(
    quotation_run,
):
    derived = derive(quotation_run)
    request = derived.corroboration()
    pages = derived.by_url(request)
    assert pages[INDEPENDENT].role is ReferenceRole.CONNECTED_PAGE
    assert pages[INDEPENDENT].connections == (Connection.SHARED_TEXT,)
    assert pages[OFFICIAL].connections == (Connection.SHARED_TEXT,)
    assert "2 have a recorded shared-text relationship with it" in request.reason
    assert "can come from a quotation or a common source as well as a copy" in request.reason
    assert request.gap.state is GapState.OPEN and request.gap.rule is GapRule.NEEDS_REVIEW


def test_a_page_quoting_another_sentence_of_the_statement_is_only_indirectly_connected(
    quotation_run,
):
    derived = derive(quotation_run)
    request = derived.corroboration()
    other = derived.by_url(request)[OTHER_SENTENCE]
    # It shares a sentence with the statement, which shares another one with the report.
    assert other.role is ReferenceRole.INDIRECTLY_CONNECTED_PAGE
    assert other.connections == (Connection.INDIRECT_SHARED_TEXT,)
    assert Connection.SHARED_TEXT not in other.connections
    assert "1 has an indirect shared-text connection" in request.reason
    assert "no direct shared-text relationship recorded" in request.reason


def test_only_a_direct_connection_keeps_a_page_out_of_same_assertion_candidates(quotation_run):
    derived = derive(quotation_run, SameAssertion())
    request = derived.corroboration()
    assert {derived.url(c.artifact_version_id) for c in request.candidate.items} == {OTHER_SENTENCE}
    assert {c.basis.value for c in request.candidate.items} == {"same_assertion"}
    assert request.gap.state is GapState.OPEN


def test_a_copy_has_a_direct_connection_and_a_page_quoting_its_note_has_an_indirect_one(
    copy_chain_run,
):
    derived = derive(copy_chain_run)
    request = derived.corroboration()
    pages = derived.by_url(request)
    assert pages[COPY].role is ReferenceRole.CONNECTED_PAGE
    assert pages[COPY].connections == (Connection.SHARED_TEXT,)
    assert pages[QUOTES_THE_COPY].role is ReferenceRole.INDIRECTLY_CONNECTED_PAGE
    assert pages[QUOTES_THE_COPY].connections == (Connection.INDIRECT_SHARED_TEXT,)
    assert "1 has a recorded shared-text relationship with it" in request.reason
    # The copy and the report are from the same morning, the note two days later.
    assert not derived.of_kind(RequestKind.CONFLICTING_PUBLICATION_DATE)


def test_a_recorded_direct_connection_keeps_the_copy_out_of_candidates(copy_chain_run):
    derived = derive(copy_chain_run, SameAssertion())
    request = derived.corroboration()
    assert {derived.url(c.artifact_version_id) for c in request.candidate.items} == {
        QUOTES_THE_COPY
    }


def test_the_same_paragraph_dated_two_years_earlier_is_a_date_request(date_conflict_run):
    derived = derive(date_conflict_run)
    [request] = derived.of_kind(RequestKind.CONFLICTING_PUBLICATION_DATE)
    pages = derived.by_url(request)
    assert set(pages) == {REPORT, DATED_2024, UNDATED}
    assert pages[REPORT].role is ReferenceRole.DATED_PAGE
    assert pages[DATED_2024].role is ReferenceRole.DATED_PAGE
    assert pages[UNDATED].role is ReferenceRole.UNDATED_PAGE
    quotes = {
        derived.text(r.artifact_version_id)[r.span.start : r.span.end] for r in request.references
    }
    assert quotes == {D1}  # one identical passage, cited at its exact span in each page
    assert "12 November 2024 to 12 November 2026" in request.reason
    assert "1 page declares no exact date." in request.reason
    assert "The reported page is not among the pages cited" not in request.reason
    assert request.title == "Check when this passage was published"
    assert request.gap.state is GapState.OPEN and request.gap.rule is GapRule.NEEDS_REVIEW


def test_date_requests_use_no_copy_roles_or_titles(quotation_run, date_conflict_run):
    for run in (quotation_run, date_conflict_run):
        for request in derive(run).of_kind(RequestKind.CONFLICTING_PUBLICATION_DATE):
            assert "cop" not in request.title.lower()
            assert "first published" not in request.title
            assert "archived copy" not in request.action
            assert {r.role for r in request.references} <= {
                ReferenceRole.DATED_PAGE,
                ReferenceRole.UNDATED_PAGE,
            }


def test_a_date_request_says_when_the_reported_page_is_missing_from_the_citations(quotation_run):
    derived = derive(quotation_run)
    with_report = derived.date_request_for(Q2)
    without_report = derived.date_request_for(Q3)
    assert REPORT in derived.by_url(with_report)
    assert "The reported page is not among the pages cited" not in with_report.reason
    assert set(derived.by_url(without_report)) == {OFFICIAL, OTHER_SENTENCE}
    assert (
        "The reported page is not among the pages cited for this passage." in without_report.reason
    )


def test_the_holder_cap_can_omit_a_page_that_contains_the_passage():
    bridge = f"{B}/wire/bulletin-0"
    others = {
        f"{B}/wire/bulletin-{index}": (
            f"Tap water tests bulletin {index}",
            f"<p>{Q2}</p>" + (f"<p>{NOTE}</p>" if index == 0 else ""),
            dated(f"{2019 + index}-03-04T10:00:00+01:00"),
        )
        for index in range(MAX_SHARED_HOLDERS)
    }
    run, _ = collect_once(site(f"<p>{Q2}</p><p>{NOTE}</p>", "2026-11-12T07:00:00+01:00", others))
    report = next(artifact for artifact in run.artifacts if artifact.source_url == REPORT)
    assert len(run.artifacts) == MAX_SHARED_HOLDERS + 1
    assert all(Q2 in artifact.text for artifact in run.artifacts)

    # Reassembly can see the report after other holders. Only the bridge also shares its note.
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts if artifact != report}
    artifacts[report.version_id] = report
    relationships = observed_relationships(run.acquisitions, artifacts)
    derived = derive(run.model_copy(update={"relationships": tuple(relationships)}))

    date_request = derived.date_request_for(Q2)
    assert set(derived.by_url(date_request)) == set(others)
    assert "The reported page is not among the pages cited for this passage." in date_request.reason

    corroboration = derived.corroboration()
    pages = derived.by_url(corroboration)
    assert pages[bridge].connections == (Connection.SHARED_TEXT,)
    for url in others.keys() - {bridge}:
        assert pages[url].role is ReferenceRole.INDIRECTLY_CONNECTED_PAGE
        assert pages[url].connections == (Connection.INDIRECT_SHARED_TEXT,)
    assert "1 has a recorded shared-text relationship with it" in corroboration.reason
    assert "no direct shared-text relationship recorded" in corroboration.reason


def test_request_ids_are_the_ones_rules_version_1_gave(quotation_run, date_conflict_run):
    # Passes on main too: only roles and wording changed, never what a request is keyed by.
    quotation, dates = derive(quotation_run), derive(date_conflict_run)
    investigation = quotation_run.request.investigation_id
    assert quotation.date_request_for(Q2).request_id == V1_IDS["quotation_q2"]
    assert quotation.date_request_for(Q3).request_id == V1_IDS["quotation_q3"]
    [d1] = dates.of_kind(RequestKind.CONFLICTING_PUBLICATION_DATE)
    assert d1.request_id == V1_IDS["date_conflict_d1"]
    assert d1.request_id == request_id_for(investigation, "date_conflict", text_digest(D1))
    assert quotation.corroboration().request_id == V1_IDS["corroboration"]
    assert dates.corroboration().request_id == V1_IDS["corroboration"]
