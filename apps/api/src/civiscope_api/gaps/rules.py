"""Deterministic rules from one stored publication to its evidence requests (#41).

Pure functions: no database, no network, no model. The same publication gives the same JSON on
every machine. Every request comes from something stored: a failed attempt, a discovery trace
entry, a link in a stored page, an identical passage or a relationship. Nothing is inferred from
what a page "should" cite.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    AcquisitionResult,
    ArtifactVersion,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    FrontierDecision,
    InvestigationRunResult,
    MachineInvestigationVersion,
    RelationshipType,
    TextSpan,
)
from civiscope_api.contracts.common import text_digest
from civiscope_api.gaps.claims import (
    claim_key,
    extract_claims,
    match_claims,
    reference_publication_date,
)
from civiscope_api.gaps.contracts import (
    CLAIM_RULES,
    DIRECT_CONNECTIONS,
    KIND_LABELS,
    KIND_ORDER,
    NO_CANDIDATE,
    ROLE_ORDER,
    RULES,
    TRIED,
    AttemptOutcome,
    AttemptRef,
    Candidate,
    CandidateBasis,
    CandidateState,
    Connection,
    DocumentTarget,
    EvidenceRef,
    EvidenceRequest,
    EvidenceRequestSet,
    Gap,
    GapRule,
    GapState,
    Incomplete,
    ReferenceRole,
    RequestKind,
    Unavailable,
    request_id_for,
)

DATE_CONFLICT_MIN_GAP = timedelta(days=7)
"""Same passage, declared dates further apart than this: a date request. Ordinary syndication (the
seed at 08:00, the same text elsewhere at 09:30) stays well below it; a page dated 2024 holding a
passage of a 2026 report does not."""
IDENTICAL_WORDING = (
    "Identical wording can come from a quotation or a common source as well as a copy, so it does "
    "not show which page came first or that one copied the other."
)
MAX_DOCUMENT_REQUESTS = 25
REPORTED_PAGE_LABEL = "Reported page"

CODES = CoverageLimitationCode
OUTCOME_CODES = {
    AttemptOutcome.OUTSIDE_POLICY: CODES.OUT_OF_POLICY_LINKS,
    AttemptOutcome.BEYOND_DEPTH: CODES.BOUNDED_SCOPE,
    AttemptOutcome.NOT_ATTEMPTED: CODES.BOUNDED_SCOPE,
    AttemptOutcome.NOT_REACHED_BUDGET: CODES.BUDGET_EXHAUSTED,
    AttemptOutcome.EXTRACTION_EMPTY: CODES.EXTRACTION_FAILURES,
    AttemptOutcome.EXTRACTION_FAILED: CODES.EXTRACTION_FAILURES,
}
# Limits on how widely the collection looked. A failed fetch has its own document request.
CORROBORATION_CODES = (
    CODES.BUDGET_EXHAUSTED,
    CODES.OUT_OF_POLICY_LINKS,
    CODES.DISCOVERY_UNAVAILABLE,
    CODES.RELEVANCE_FILTER,
)
OUTCOME_ORDER = {outcome: index for index, outcome in enumerate(AttemptOutcome)}
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class AddressedContribution:
    """A contribution that named a request when it was submitted (needs the #41 field on
    ContributionRequest). It only makes the contribution a candidate, never a resolution."""

    request_id: str
    submitted_url: str


@dataclass(frozen=True)
class Publication:
    """Everything the rules read for one publication, all of it already stored.

    ``run`` is the run the version was assembled from (``investigation_jobs.result`` of the
    publishing job). ``included_runs`` are the stored runs of the contributions in its assembly
    manifest, in manifest order, or None when they cannot be loaded: they carry the discovery
    traces and depth limits that the union run leaves out. ``version_record_id`` is only copied
    to the output so references point at the right publication; it never enters a request ID.
    """

    version: MachineInvestigationVersion
    run: InvestigationRunResult
    included_runs: tuple[InvestigationRunResult, ...] | None
    addressed: tuple[AddressedContribution, ...] = ()
    version_record_id: str | None = None


def unavailable(
    investigation_id: str,
    reason: Unavailable,
    *,
    machine_version_id: str | None = None,
    version_record_id: str | None = None,
) -> EvidenceRequestSet:
    return EvidenceRequestSet(
        investigation_id=investigation_id,
        machine_version_id=machine_version_id,
        version_record_id=version_record_id,
        state="unavailable",
        unavailable_reason=reason,
    )


def _norm(url: str) -> str:
    return normalize_url(url) or url


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _same_site(first: str, second: str) -> bool:
    """Same host, or one is a subdomain of the other (archives.x.example and x.example)."""
    if not first or not second:
        return False
    return first == second or first.endswith("." + second) or second.endswith("." + first)


def _day(value: datetime) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _mismatch(version: MachineInvestigationVersion, run: InvestigationRunResult) -> bool:
    """True when the stored run is not the one this version was built from."""
    stored = {artifact.version_id: artifact for artifact in run.artifacts}
    if (
        version.investigation_id != run.request.investigation_id
        or {ref.version_id for ref in version.artifacts} != stored.keys()
        or version.run_status != run.status
        or version.stop_reason != run.stop_reason
        or version.coverage_limitations != run.coverage_limitations
    ):
        return True
    return any(
        stored[ref.version_id].text_digest != ref.text_digest
        or stored[ref.version_id].source_url != ref.source_url
        or stored[ref.version_id].artifact_id != ref.artifact_id
        for ref in version.artifacts
    )


@dataclass
class _Context:
    publication: Publication
    artifacts: dict[str, ArtifactVersion]
    seed: str
    stored: dict[str, str]  # normalised URL -> artifact version that holds it
    codes: set[CoverageLimitationCode]
    anchors: set[str] = field(default_factory=set)  # stored versions of the reported page

    @property
    def version(self) -> MachineInvestigationVersion:
        return self.publication.version

    def label(self, version_id: str) -> str:
        if version_id in self.anchors:
            return REPORTED_PAGE_LABEL
        return _host(self.artifacts[version_id].source_url) or version_id

    def addressed(self, request_id: str) -> list[Candidate]:
        found = []
        for item in self.publication.addressed:
            if item.request_id != request_id:
                continue
            version_id = self.stored.get(_norm(item.submitted_url))
            found.append(
                Candidate(
                    basis=CandidateBasis.ADDRESSED,
                    collection="stored" if version_id else "not_collected",
                    artifact_version_id=version_id,
                    label=self.label(version_id) if version_id else None,
                )
            )
        return found

    def limitation_codes(self, wanted: Iterable[CoverageLimitationCode]):
        return tuple(sorted({code for code in wanted if code in self.codes}))


def _candidates(items: Iterable[Candidate]) -> CandidateState:
    # Duplicate contributions of the same content give one candidate.
    unique = {
        (c.basis.value, c.collection, c.artifact_version_id or "", c.label or ""): c for c in items
    }
    if not unique:
        return NO_CANDIDATE
    return CandidateState(state="received", items=tuple(unique[key] for key in sorted(unique)))


def _references(refs: Iterable[EvidenceRef]) -> tuple[EvidenceRef, ...]:
    unique = {
        (r.role.value, r.artifact_version_id, r.span and (r.span.start, r.span.end)): r
        for r in refs
    }
    return tuple(
        sorted(
            unique.values(),
            key=lambda r: (
                ROLE_ORDER[r.role],
                r.artifact_version_id,
                r.span.start if r.span else -1,
                r.span.end if r.span else -1,
            ),
        )
    )


# --- 1 and 2: documents we do not have ---------------------------------------------------------


@dataclass
class _Document:
    url: str
    outcomes: dict[tuple[AttemptOutcome, int | None, bool], int] = field(default_factory=dict)
    citing: list[EvidenceRef] = field(default_factory=list)
    observed: bool = False  # named by a stored page, a trace entry or the report itself
    identified_by_collector: bool = False
    identifying_acquisition: int | None = None

    def note(self, outcome: AttemptOutcome, http_status: int | None = None, by_contribution=False):
        key = (outcome, http_status, by_contribution)
        if outcome in TRIED or outcome is AttemptOutcome.NOT_REACHED_BUDGET:
            self.outcomes[key] = self.outcomes.get(key, 0) + 1
        else:
            # A link seen in a page and in the trace is one observation, not two.
            self.outcomes[key] = 1


def _failure_outcome(acquisition: AcquisitionResult) -> AttemptOutcome:
    if acquisition.fetch_status is not FetchStatus.FETCHED:
        return AttemptOutcome(acquisition.fetch_status.value)
    if acquisition.extraction_status is ExtractionStatus.EMPTY:
        return AttemptOutcome.EXTRACTION_EMPTY
    return AttemptOutcome.EXTRACTION_FAILED


def _is_contribution(acquisition: AcquisitionResult, seed: str) -> bool:
    """A contribution run collects its one submitted URL as its own seed, at depth 0."""
    return (
        acquisition.discovery_method is DiscoveryMethod.SEED
        and acquisition.depth == 0
        and _norm(acquisition.requested_url) != seed
    )


def _document_requests(ctx: _Context) -> list[EvidenceRequest]:
    run, included = ctx.publication.run, ctx.publication.included_runs or ()
    documents: dict[str, _Document] = {}

    def document(url: str) -> _Document:
        return documents.setdefault(url, _Document(url))

    # Links written in stored pages. Only a link whose anchor is in the extracted text counts as
    # a citation: menus and footers are not where a page cites its sources.
    linked_in_policy: set[str] = set()
    for acquisition in run.acquisitions:
        source = acquisition.artifact_version_id
        if source is None or source not in ctx.artifacts:
            continue
        for link in acquisition.outgoing_links:
            if link.span is None:
                continue
            target = _norm(link.url)
            entry = document(target)
            entry.observed = True
            entry.citing.append(
                EvidenceRef(
                    role=ReferenceRole.CITING_PAGE,
                    artifact_version_id=source,
                    label=ctx.label(source),
                    span=TextSpan(start=link.span.start, end=link.span.end),
                )
            )
            if not link.in_policy:
                entry.note(AttemptOutcome.OUTSIDE_POLICY)
                entry.identified_by_collector = True
            else:
                linked_in_policy.add(target)

    # URLs the collector found in a page or a feed are not private input, so they can be shown.
    observed: set[str] = set()
    for event in (event for included_run in included for event in included_run.discovery_trace):
        url = _norm(event.url)
        if event.method is not DiscoveryMethod.SEED:
            observed.add(url)
        outcome = None
        if event.decision is FrontierDecision.SKIPPED_BUDGET:
            outcome = AttemptOutcome.NOT_REACHED_BUDGET
        elif event.method is DiscoveryMethod.HYPERLINK:
            outcome = {
                FrontierDecision.SKIPPED_DEPTH: AttemptOutcome.BEYOND_DEPTH,
                FrontierDecision.SKIPPED_OUT_OF_POLICY: AttemptOutcome.OUTSIDE_POLICY,
            }.get(event.decision)
        if outcome is not None:
            entry = document(url)
            entry.note(outcome)
            entry.identified_by_collector = True

    for index, acquisition in enumerate(run.acquisitions):
        if acquisition.artifact_version_id is not None:
            continue
        url = _norm(acquisition.requested_url)
        entry = document(url)
        by_contribution = _is_contribution(acquisition, ctx.seed)
        status = acquisition.response.http_status if acquisition.response else None
        entry.note(_failure_outcome(acquisition), status, by_contribution)
        if not by_contribution:
            entry.observed = True
            entry.identified_by_collector = True
        elif entry.identifying_acquisition is None:
            entry.identifying_acquisition = index

    # Pages the collector stored on its own, not because a contribution submitted their URL.
    by_collector = set()
    for acquisition in run.acquisitions:
        if acquisition.artifact_version_id and not _is_contribution(acquisition, ctx.seed):
            by_collector.add(_norm(acquisition.requested_url))
            if acquisition.final_url:
                by_collector.add(_norm(acquisition.final_url))

    # A run follows no link from a page at its own depth limit (a contribution run has limit 0)
    # and writes no trace entry for that, so the limit comes from the run's request. A target the
    # collector stored anyway was never missing; one stored only by a contribution was.
    for included_run in included:
        for acquisition in included_run.acquisitions:
            if acquisition.depth < included_run.request.max_depth:
                continue
            for link in acquisition.outgoing_links:
                url = _norm(link.url)
                cited = link.span is not None and link.in_policy and url in documents
                if cited and url not in by_collector:
                    documents[url].note(AttemptOutcome.BEYOND_DEPTH)
                    documents[url].identified_by_collector = True

    for url in linked_in_policy:
        entry = documents[url]
        if not entry.outcomes and url not in ctx.stored:
            entry.note(AttemptOutcome.NOT_ATTEMPTED)

    requests = []
    for entry in documents.values():
        entry.observed = entry.observed or entry.url in observed
        outcomes = {key[0] for key in entry.outcomes}
        tried = any(o in TRIED or o is AttemptOutcome.NOT_REACHED_BUDGET for o in outcomes)
        # A missing primary source must be cited in a stored page's text.
        if not entry.outcomes or (not tried and not entry.citing):
            continue
        requests.append(_document_request(ctx, entry, tried))
    return requests


def _document_request(ctx: _Context, entry: _Document, tried: bool) -> EvidenceRequest:
    url = entry.url
    kind = RequestKind.INACCESSIBLE_DOCUMENT if tried else RequestKind.MISSING_PRIMARY_SOURCE
    request_id = request_id_for(ctx.version.investigation_id, "document", url)
    shown = entry.observed or url == ctx.seed or url in ctx.stored
    target = (
        DocumentTarget(url=url, host=_host(url)) if shown else DocumentTarget(url=None, host=None)
    )
    attempts = tuple(
        AttemptRef(outcome=o, http_status=status, by_contribution=by, count=count)
        for (o, status, by), count in sorted(
            entry.outcomes.items(),
            key=lambda item: (OUTCOME_ORDER[item[0][0]], item[0][2], item[0][1] or 0),
        )
    )

    candidates = ctx.addressed(request_id)
    for index, acquisition in enumerate(ctx.publication.run.acquisitions):
        if _norm(acquisition.requested_url) != url or not _is_contribution(acquisition, ctx.seed):
            continue
        if not entry.identified_by_collector and index == entry.identifying_acquisition:
            continue  # this contribution is what found the gap, not an answer to it
        version_id = acquisition.artifact_version_id
        candidates.append(
            Candidate(
                basis=CandidateBasis.SAME_DOCUMENT,
                collection="stored" if version_id else "not_collected",
                artifact_version_id=version_id,
                label=ctx.label(version_id) if version_id else None,
            )
        )

    references = list(entry.citing)
    stored = ctx.stored.get(url)
    if stored is not None:
        references.append(
            EvidenceRef(
                role=ReferenceRole.RESOLVING_PAGE,
                artifact_version_id=stored,
                label=ctx.label(stored),
            )
        )
        gap = Gap(
            state=GapState.RESOLVED,
            rule=GapRule.DOCUMENT_STORED,
            detail="The requested page is now stored in this publication.",
        )
    else:
        gap = Gap(
            state=GapState.OPEN,
            rule=GapRule.DOCUMENT_NOT_STORED,
            detail="The requested page is still not stored in this publication. A failed "
            "collection does not show that the page does not exist.",
        )

    title, reason, action = _document_wording(kind, target.host, entry, attempts)
    codes = {OUTCOME_CODES.get(a.outcome, CoverageLimitationCode.FETCH_FAILURES) for a in attempts}
    return EvidenceRequest(
        request_id=request_id,
        kind=kind,
        type_label=KIND_LABELS[kind],
        title=title,
        reason=reason,
        action=action,
        target=target,
        references=_references(references),
        attempts=attempts,
        limitation_codes=ctx.limitation_codes(codes),
        gap=gap,
        candidate=_candidates(candidates),
    )


WHY = {
    AttemptOutcome.LOGIN_REQUIRED: "it requires sign-in",
    AttemptOutcome.HTTP_ERROR: "the server answered with an error",
    AttemptOutcome.TIMEOUT: "it did not answer in time",
    AttemptOutcome.NETWORK_ERROR: "it could not be reached",
    AttemptOutcome.RESPONSE_TOO_LARGE: "it was larger than the collection limit",
    AttemptOutcome.UNSUPPORTED_CONTENT: "it is not a supported document type",
    AttemptOutcome.ACCESS_CHECK: "the site answered with an access check instead of the document",
    AttemptOutcome.BLOCKED_BY_ROBOTS: "the site's robots.txt does not allow collection",
    AttemptOutcome.BLOCKED_BY_POLICY: "it redirected outside the source policy",
    AttemptOutcome.BLOCKED_DESTINATION: "it resolved to a blocked network address",
    AttemptOutcome.EXTRACTION_EMPTY: "no readable text could be extracted from it",
    AttemptOutcome.EXTRACTION_FAILED: "no readable text could be extracted from it",
    AttemptOutcome.NOT_REACHED_BUDGET: "the collection's budget ran out before it was reached",
    AttemptOutcome.BEYOND_DEPTH: "it is beyond the collection's link-depth limit",
    AttemptOutcome.OUTSIDE_POLICY: "it is outside the source policy",
    AttemptOutcome.NOT_ATTEMPTED: "the collection did not try it",
}


def _document_wording(kind, host: str | None, entry: _Document, attempts) -> tuple[str, str, str]:
    where = f"a page on {host}" if host else "a contributed page"
    reasons = []
    for attempt in attempts:
        if WHY[attempt.outcome] not in reasons:
            reasons.append(WHY[attempt.outcome])
    because = "; ".join(reasons)
    citing = len({r.artifact_version_id for r in entry.citing})
    cited = _count(citing, "stored page links", "stored pages link")
    if kind is RequestKind.MISSING_PRIMARY_SOURCE:
        return (
            f"Find the linked page on {host}",
            f"{cited} to {where} that was not collected: {because}.",
            "If you can open it, submit a permitted copy of the linked page or an archived copy "
            "of it.",
        )
    linked = f" {cited} to it." if citing else ""
    return (
        f"Find a readable copy of {where}",
        f"The collection could not store {where}: {because}.{linked}",
        "If you can read it, submit a permitted public copy or an archived copy of the same page.",
    )


# --- 3: one passage, dates far apart -----------------------------------------------------------


def _date_requests(ctx: _Context) -> list[EvidenceRequest]:
    # Keyed by the passage itself, so a page holding it in a later version joins the same request.
    # Every holder has the passage at its span: pages are grouped by identical text, never through
    # a third page.
    holders: dict[str, dict[str, TextSpan]] = defaultdict(dict)
    for relationship in ctx.version.relationships:
        if relationship.relationship_type is not RelationshipType.SHARED_TEXT:
            continue
        key = text_digest(relationship.supporting_spans[0].quote)
        for span in relationship.supporting_spans:
            holders[key].setdefault(
                span.artifact_version_id, TextSpan(start=span.start, end=span.end)
            )

    chronology = {entry.version_id: entry for entry in ctx.version.chronology}
    requests = []
    for key in sorted(holders):
        dated = {
            version_id: chronology[version_id].declared_published_at
            for version_id in holders[key]
            if chronology[version_id].declared_published_at is not None
            and chronology[version_id].declared_published_at.parsed is not None
        }
        if len(dated) < 2:
            continue
        instants = [declared.parsed for declared in dated.values()]
        earliest, latest = min(instants), max(instants)
        if latest - earliest <= DATE_CONFLICT_MIN_GAP:
            continue
        request_id = request_id_for(ctx.version.investigation_id, "date_conflict", key)
        references = [
            EvidenceRef(
                role=ReferenceRole.DATED_PAGE
                if version_id in dated
                else ReferenceRole.UNDATED_PAGE,
                artifact_version_id=version_id,
                label=ctx.label(version_id),
                span=span,
                declared_published_at=dated.get(version_id),
            )
            for version_id, span in holders[key].items()
        ]
        undated = len(holders[key]) - len(dated)
        extra = ""
        if undated:
            extra = f" {_count(undated, 'page declares', 'pages declare')} no exact date."
        if ctx.anchors and not ctx.anchors & holders[key].keys():
            extra += " The reported page is not among the pages cited for this passage."
        requests.append(
            EvidenceRequest(
                request_id=request_id,
                kind=RequestKind.CONFLICTING_PUBLICATION_DATE,
                type_label=KIND_LABELS[RequestKind.CONFLICTING_PUBLICATION_DATE],
                title="Check when this passage was published",
                reason=f"Among the {len(holders[key])} stored pages cited for this passage, "
                f"declared publication dates range from {_day(earliest)} to {_day(latest)}."
                f"{extra} {IDENTICAL_WORDING} A declared date is the page's own claim and can be "
                "missing, wrong or changed.",
                action="Submit a dated source or an archived capture that shows when this "
                "passage appeared.",
                references=_references(references),
                limitation_codes=ctx.limitation_codes([CoverageLimitationCode.MISSING_DATES]),
                gap=Gap(
                    state=GapState.OPEN,
                    rule=GapRule.NEEDS_REVIEW,
                    detail="No automatic rule decides which date is right. The request stays "
                    "open until a person reviews it.",
                ),
                candidate=_candidates(ctx.addressed(request_id)),
            )
        )
    return requests


# --- 4: nothing is established as independent ---------------------------------------------------


def _anchors(ctx: _Context) -> set[str]:
    """The stored versions of the investigation's own seed page."""
    found = {
        a.artifact_version_id
        for a in ctx.publication.run.acquisitions
        if a.artifact_version_id in ctx.artifacts and _norm(a.requested_url) == ctx.seed
    }
    found.update(
        v for v, artifact in ctx.artifacts.items() if _norm(artifact.source_url) == ctx.seed
    )
    return found


def _connections(ctx: _Context, anchors: set[str]) -> dict[str, set[Connection]]:
    """What was observed between each other stored page and the reported page. Nothing here makes
    a page dependent or independent. A missing shared-text relationship can reflect collection
    limits, including the cap on holders of a passage."""
    found: dict[str, set[Connection]] = {v: set() for v in ctx.artifacts if v not in anchors}
    neighbours: dict[str, set[str]] = defaultdict(set)
    for relationship in ctx.version.relationships:
        source, target = relationship.source_version_id, relationship.target_version_id
        if relationship.relationship_type is RelationshipType.SHARED_TEXT:
            neighbours[source].add(target)
            neighbours[target].add(source)
            if source in anchors and target in found:
                found[target].add(Connection.SHARED_TEXT)
            if target in anchors and source in found:
                found[source].add(Connection.SHARED_TEXT)
        elif relationship.relationship_type is RelationshipType.EXPLICIT_HYPERLINK:
            if source in anchors and target in found:
                found[target].add(Connection.LINKED_FROM_REPORT)
            if target in anchors and source in found:
                found[source].add(Connection.LINKS_TO_REPORT)
    # Follow the recorded shared-text edges. The holder cap can omit a direct edge even when
    # both pages contain the same passage.
    reached, queue = set(anchors), list(anchors)
    while queue:
        for other in sorted(neighbours[queue.pop()]):
            if other not in reached:
                reached.add(other)
                queue.append(other)
    anchor_hosts = {_host(ctx.artifacts[v].source_url) for v in anchors}
    for version_id, connections in found.items():
        if version_id in reached and Connection.SHARED_TEXT not in connections:
            connections.add(Connection.INDIRECT_SHARED_TEXT)
        host = _host(ctx.artifacts[version_id].source_url)
        if any(_same_site(host, anchor_host) for anchor_host in anchor_hosts):
            connections.add(Connection.SAME_SITE)
    return found


def _independence_role(found: set[Connection]) -> ReferenceRole:
    if found & DIRECT_CONNECTIONS:
        return ReferenceRole.CONNECTED_PAGE
    if Connection.INDIRECT_SHARED_TEXT in found:
        return ReferenceRole.INDIRECTLY_CONNECTED_PAGE
    return ReferenceRole.UNCONNECTED_PAGE


def _corroboration_request(ctx: _Context) -> EvidenceRequest:
    kind = RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION
    request_id = request_id_for(ctx.version.investigation_id, "corroboration", ctx.seed)
    anchors = ctx.anchors
    common = {
        "request_id": request_id,
        "kind": kind,
        "type_label": KIND_LABELS[kind],
        "title": "Find an independently sourced account",
        "action": "Submit an account based on its own records, measurements or reporting.",
        "limitation_codes": ctx.limitation_codes(CORROBORATION_CODES),
    }
    if not anchors:
        return EvidenceRequest(
            **common,
            reason="The reported page is not stored in this publication, so no other page can "
            "be compared with it.",
            gap=Gap(
                state=GapState.UNKNOWN,
                rule=GapRule.REPORTED_PAGE_MISSING,
                detail="The reported page could not be collected.",
            ),
            candidate=_candidates(ctx.addressed(request_id)),
        )

    connections = _connections(ctx, anchors)
    references = [
        EvidenceRef(
            role=ReferenceRole.REPORTED_PAGE, artifact_version_id=v, label=REPORTED_PAGE_LABEL
        )
        for v in anchors
    ]
    roles = {version_id: _independence_role(found) for version_id, found in connections.items()}
    for version_id, found in connections.items():
        references.append(
            EvidenceRef(
                role=roles[version_id],
                artifact_version_id=version_id,
                label=ctx.label(version_id),
                connections=tuple(sorted(found)),
            )
        )
    unconnected = {v for v, role in roles.items() if role is ReferenceRole.UNCONNECTED_PAGE}
    indirect = {v for v, role in roles.items() if role is ReferenceRole.INDIRECTLY_CONNECTED_PAGE}
    candidates = ctx.addressed(request_id)
    for relationship in ctx.version.relationships:
        if relationship.relationship_type is not RelationshipType.SAME_ASSERTION:
            continue
        ends = {relationship.source_version_id, relationship.target_version_id}
        other = next(iter(ends - anchors), None) if ends & anchors else None
        # Only a direct connection keeps a page out: an indirect one says nothing about it.
        if other in unconnected | indirect:
            candidates.append(
                Candidate(
                    basis=CandidateBasis.SAME_ASSERTION,
                    collection="stored",
                    artifact_version_id=other,
                    label=ctx.label(other),
                )
            )

    def having(connection: Connection) -> int:
        return sum(1 for found in connections.values() if connection in found)

    others = len(connections)
    if others == 0:
        reason = "No other page is stored, so nothing confirms the reported page independently."
    else:
        linked = sum(
            1
            for found in connections.values()
            if found & {Connection.LINKS_TO_REPORT, Connection.LINKED_FROM_REPORT}
        )
        shared, same_site = having(Connection.SHARED_TEXT), having(Connection.SAME_SITE)
        parts = [
            f"{shared} {'has' if shared == 1 else 'have'} a recorded shared-text relationship "
            "with it",
            f"{linked} {'is' if linked == 1 else 'are'} linked to or from it",
            f"{same_site} {'is' if same_site == 1 else 'are'} on the same site",
        ]
        reason = (
            f"None of the {_count(others, 'other stored page', 'other stored pages')} is "
            f"established as independent of the reported page: {', '.join(parts)}."
        )
        if shared:
            reason += f" {IDENTICAL_WORDING}"
        if indirect:
            n = len(indirect)
            reason += (
                f" {n} {'has' if n == 1 else 'have'} an indirect shared-text connection through "
                "other stored pages, with no direct shared-text relationship recorded."
            )
        if unconnected:
            n = len(unconnected)
            reason += (
                f" {n} {'has' if n == 1 else 'have'} no observed connection to it, which does not "
                "establish independence."
            )
    return EvidenceRequest(
        **common,
        reason=reason,
        references=_references(references),
        gap=Gap(
            state=GapState.OPEN,
            rule=GapRule.NEEDS_REVIEW,
            detail="No automatic rule can establish that a source is independent. The request "
            "stays open until a person reviews it.",
        ),
        candidate=_candidates(candidates),
    )


# --- 5: claim-specific requests ---------------------------------------------------------------


def _claim_requests(ctx: _Context) -> list[EvidenceRequest]:
    seed_id = ctx.stored.get(ctx.seed)
    if seed_id is None:
        return []
    seed = ctx.artifacts[seed_id]
    structure = ctx.publication.run.passage_structure
    claims = extract_claims(seed, structure)
    others = [artifact for vid, artifact in ctx.artifacts.items() if vid not in ctx.anchors]
    matches = match_claims(claims, others, structure, seed_text=seed.text)
    connections = _connections(ctx, ctx.anchors) if claims else {}
    kind = RequestKind.CLAIM_PRIMARY_EVIDENCE
    requests = []
    for claim, match in zip(claims, matches, strict=True):
        request_id = request_id_for(
            ctx.version.investigation_id,
            "claim_primary_evidence",
            ctx.seed,
            claim_key(claim.span.quote),
        )
        references = [
            EvidenceRef(
                role=ReferenceRole.CLAIM_PASSAGE,
                artifact_version_id=seed_id,
                label=REPORTED_PAGE_LABEL,
                span=TextSpan(start=claim.span.start, end=claim.span.end),
                quote=claim.span.quote,
                declared_published_at=reference_publication_date(seed),
            )
        ]
        passages = [(ReferenceRole.RELATED_PASSAGE, span) for span in match.related]
        if match.repeated is not None:
            passages.append((ReferenceRole.REPEATED_CLAIM, match.repeated))
        for role, span in passages:
            artifact = ctx.artifacts[span.artifact_version_id]
            references.append(
                EvidenceRef(
                    role=role,
                    artifact_version_id=artifact.version_id,
                    label=ctx.label(artifact.version_id),
                    span=TextSpan(start=span.start, end=span.end),
                    declared_published_at=reference_publication_date(artifact),
                    connections=tuple(sorted(connections.get(artifact.version_id, ()))),
                )
            )
        if claim.kind == "scope":
            title = "Find records for the datasets in this claim"
            action = (
                "Submit a dataset or comparison table that identifies the series, reporting "
                "period and baseline used."
            )
        elif claim.kind == "date":
            title = "Find a primary record for this date"
            action = (
                "Submit a dated record, official notice or archived page for the event described."
            )
        else:
            title = "Find the source of this figure"
            action = (
                "Submit the original report, dataset or measurement record that gives the "
                "figure and its scope."
            )
        if match.related:
            reason = (
                "The stored passages share terms with this claim and can help locate the "
                "original record."
            )
        else:
            reason = (
                "The search of stored passages found no distinct related passage for this claim."
            )
        if match.repeated:
            reason += (
                " A separate page repeats the wording. Repetition alone gives no new verification."
            )
        requests.append(
            EvidenceRequest(
                request_id=request_id,
                kind=kind,
                type_label=KIND_LABELS[kind],
                title=title,
                reason=reason,
                action=action,
                references=_references(references),
                limitation_codes=ctx.limitation_codes(CORROBORATION_CODES),
                gap=Gap(
                    state=GapState.OPEN,
                    rule=GapRule.NEEDS_REVIEW,
                    detail="Someone needs to check whether a primary record addresses the claim.",
                ),
                candidate=_candidates(ctx.addressed(request_id)),
            )
        )
    return requests


# --- entry point -------------------------------------------------------------------------------


def derive_requests(
    publication: Publication, *, include_claims: bool = False
) -> EvidenceRequestSet:
    """The evidence requests of one stored publication, in a fixed order."""
    version, run = publication.version, publication.run
    if _mismatch(version, run):
        return unavailable(
            version.investigation_id,
            Unavailable.PROVENANCE_MISMATCH,
            machine_version_id=version.machine_version_id,
            version_record_id=publication.version_record_id,
        )
    artifacts = {a.version_id: a for a in run.artifacts}
    stored: dict[str, str] = {}
    for artifact in run.artifacts:
        stored.setdefault(_norm(artifact.source_url), artifact.version_id)
    for acquisition in run.acquisitions:
        if acquisition.artifact_version_id in artifacts:
            redirects = acquisition.response.redirect_chain if acquisition.response else ()
            for url in (acquisition.requested_url, acquisition.final_url, *redirects):
                if url:
                    stored.setdefault(_norm(url), acquisition.artifact_version_id)
    ctx = _Context(
        publication=publication,
        artifacts=artifacts,
        seed=_norm(run.request.seed_url),
        stored=stored,
        codes={limitation.code for limitation in version.coverage_limitations},
    )
    ctx.anchors = _anchors(ctx)

    incomplete = set()
    if publication.included_runs is None:
        incomplete.add(Incomplete.DISCOVERY_TRACE_UNAVAILABLE)
    if CoverageLimitationCode.TRACE_TRUNCATED in ctx.codes:
        incomplete.add(Incomplete.DISCOVERY_TRACE_TRUNCATED)

    # When truncating to MAX_DOCUMENT_REQUESTS, keep inaccessible documents ahead of missing
    # primary sources (explicitly tried or budget-blocked URLs are higher priority than unfollowed
    # links). The final EvidenceRequestSet still sorts all kept requests by KIND_ORDER, request_id.
    documents = sorted(
        _document_requests(ctx),
        key=lambda r: (0 if r.kind is RequestKind.INACCESSIBLE_DOCUMENT else 1, r.request_id),
    )
    if len(documents) > MAX_DOCUMENT_REQUESTS:
        documents = documents[:MAX_DOCUMENT_REQUESTS]
        incomplete.add(Incomplete.REQUESTS_TRUNCATED)
    requests = [*documents, *_date_requests(ctx), _corroboration_request(ctx)]
    if include_claims:
        requests.extend(_claim_requests(ctx))
    return EvidenceRequestSet(
        rules=CLAIM_RULES if include_claims else RULES,
        investigation_id=version.investigation_id,
        machine_version_id=version.machine_version_id,
        version_record_id=publication.version_record_id,
        state="available",
        incomplete=tuple(sorted(incomplete)),
        requests=tuple(sorted(requests, key=lambda r: (KIND_ORDER[r.kind], r.request_id))),
    )
