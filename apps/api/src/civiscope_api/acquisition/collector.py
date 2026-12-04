"""The bounded collector: from one permitted seed to a structured, provenance-carrying result.

It is a library. It owns no queue, database or scheduler: a worker calls ``collect`` and persists
what comes back. Expected failures are returned as data, never raised.
"""

import asyncio
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import islice
from urllib import robotparser

from civiscope_api.acquisition.cross_domain import FOLLOW_UP_PAGE_RESERVE, CrossDomainSource
from civiscope_api.acquisition.declarations import calendar_day, date_confidence
from civiscope_api.acquisition.extract import (
    EXTRACTION_METHOD,
    HTML_METHODS,
    ExtractedDocument,
    ExtractionError,
    extract_html,
)
from civiscope_api.acquisition.fetch import (
    HTML_TYPES,
    MAX_RETRY_AFTER_SECONDS,
    TEXT_TYPES,
    Fetcher,
    FetchLimits,
    FetchOutcome,
)
from civiscope_api.acquisition.network import NetworkBoundary
from civiscope_api.acquisition.pdf import (
    PDF_METHOD,
    PDF_TYPES,
    PdfLimits,
    PdfOutcome,
    extract_pdf,
    looks_like_pdf,
    pdf_document,
)
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.rank import (
    MIN_DISCOVERY_RELEVANCE,
    relevance,
    seed_vocabulary,
    url_words,
)
from civiscope_api.acquisition.sources import Candidate, SourceAdapter
from civiscope_api.acquisition.urls import host_of, normalize_url, origin_of
from civiscope_api.acquisition.web_search import PublicSearchSource
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    STORED_EXTRACTIONS,
    AcquisitionRequest,
    AcquisitionResult,
    AlternateVersion,
    ArtifactPassageStructure,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DateCandidate,
    DateKind,
    DiscoveryEvent,
    DiscoveryMethod,
    DocumentMetadata,
    ExtractionStatus,
    FailureDetail,
    FailureStage,
    FetchStatus,
    FrontierDecision,
    InvestigationRunResult,
    LanguageEvidence,
    MethodRef,
    ObservedRelationship,
    OutgoingLink,
    PageSpan,
    Passage,
    ProvenanceRef,
    RelationshipType,
    ResponseMetadata,
    RunStatus,
    StopReason,
    TextSpan,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.contracts.artifacts import MAX_QUOTE_LENGTH

ROBOTS_AGENT = "CiviscopeCollector"
MIN_SHARED_PASSAGE_CHARS = 80
MAX_TRACE_EVENTS = 1000
MAX_SHARED_HOLDERS = 8
LINK_METHOD = MethodRef(name="civiscope-link-extractor", version="1")
SHARED_TEXT_METHOD = MethodRef(name="civiscope-exact-passage", version="1")
SHARED_TEXT_LIMITATION = (
    "Identical wording only. It does not show who wrote it first, that one page copied the other, "
    "or that the publishers acted together."
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class AcquisitionOptions:
    """Opt-in extraction choices, set per source profile by trusted configuration.

    The defaults keep every existing profile byte-for-byte as before: HTML text v1, no PDF.
    """

    html_method: MethodRef = EXTRACTION_METHOD
    pdf: bool = False
    pdf_limits: PdfLimits = PdfLimits()
    robots_pacing_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.html_method not in HTML_METHODS:
            raise ValueError(f"unknown HTML extraction method {self.html_method.version}")


@dataclass
class _Pending:
    candidate: Candidate
    depth: int
    score: float
    sequence: int


class _Run:
    def __init__(
        self,
        request: AcquisitionRequest,
        adapter: SourceAdapter,
        boundary: NetworkBoundary,
        fetcher: Fetcher,
        now: Callable[[], datetime],
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
        started_monotonic: float,
        options: AcquisitionOptions | None = None,
    ) -> None:
        self.options = options or AcquisitionOptions()
        self.request = request
        self.budget = request.budget
        self.policy = adapter.policy
        self.cross_domain = adapter if isinstance(adapter, CrossDomainSource) else None
        self.public_search = adapter if isinstance(adapter, PublicSearchSource) else None
        self.public_links = adapter if isinstance(adapter, PublicLinkSource) else None
        self.web_source = self.cross_domain or self.public_links
        self.admitted_public_urls = {self.public_links.seed_url} if self.public_links else set()
        self.adapter = adapter
        self.boundary = boundary
        self.fetcher = fetcher
        self.now = now
        self.monotonic = monotonic
        self.sleep = sleep
        self.started_monotonic = started_monotonic
        self.deadline = started_monotonic + request.budget.max_elapsed_seconds

        self.acquisitions: list[AcquisitionResult] = []
        self.artifacts: dict[str, ArtifactVersion] = {}
        self.passage_structure: dict[str, ArtifactPassageStructure] = {}
        self.document_metadata: dict[str, DocumentMetadata] = {}
        self.trace: list[DiscoveryEvent] = []
        self.trace_dropped = 0
        self.closed_urls: set[str] = set()
        self.pending: dict[str, _Pending] = {}
        self.sequence = 0
        self.page_attempts = 0
        self.page_attempt_limit = self.budget.max_page_fetches
        self.discovery_requests = 0
        self.robots_requests = 0
        self.retries = 0
        self.http_requests = 0
        self.bytes_received = 0
        self.unavailable: list[str] = []
        self.out_of_policy = 0
        self.low_relevance = 0
        self.budget_skipped = 0
        self.depth_skipped = 0
        self.vocabulary: frozenset[str] = frozenset()
        self.seed: ArtifactVersion | None = None
        self.seed_feed_urls: tuple[str, ...] = ()
        self._robots: dict[str, asyncio.Future[robotparser.RobotFileParser | None | bool]] = {}

    # --- budgets -------------------------------------------------------------------------------

    def time_left(self) -> float:
        return self.deadline - self.monotonic()

    def _reserve_page_attempt(self) -> bool:
        if self.page_attempts >= self.page_attempt_limit:
            return False
        self.page_attempts += 1
        return True

    def _account(self, outcome: FetchOutcome) -> None:
        self.http_requests += outcome.requests_made
        self.bytes_received += outcome.bytes_received

    # --- discovery context given to adapters ---------------------------------------------------

    @property
    def discovery_requests_left(self) -> int:
        return self.budget.max_discovery_requests - self.discovery_requests

    async def fetch(self, url: str, *, accept: frozenset[str]) -> bytes | None:
        normal = normalize_url(url)
        if (
            normal is None
            or not self.policy.permits(normal)
            or self.public_links is not None
            or (self.cross_domain is not None and not self.cross_domain.permits_search(normal))
        ):
            self.note_unavailable(url, "outside the source policy")
            return None
        if self.discovery_requests_left <= 0:
            self.note_unavailable(normal, "discovery request budget exhausted")
            return None
        if self.time_left() <= 0:
            self.note_unavailable(normal, "time budget exhausted")
            return None
        if not await self._robots_allow(normal):
            self.note_unavailable(normal, "disallowed by robots.txt")
            return None
        self.discovery_requests += 1
        outcome = await self.fetcher.get(
            normal,
            accept=accept,
            deadline=self.deadline,
            hop_allowed=self._robots_allow,
            redirect_allowed=(lambda _: False) if self.web_source else None,
        )
        self._account(outcome)
        if not outcome.ok:
            self.note_unavailable(normal, outcome.message or outcome.status.value)
            return None
        return outcome.body

    async def search_fetch(
        self,
        url: str,
        *,
        accept: frozenset[str],
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> bytes | None:
        """Bounded search-provider call through the same NetworkBoundary, TLS, and budget."""
        normal = normalize_url(url)
        clean_endpoint = (normal or url).partition("?")[0]
        if (
            normal is None
            or self.public_search is None
            or not self.policy.permits(normal)
            or not self.public_search.permits_search_endpoint(normal)
        ):
            self.note_unavailable(clean_endpoint, "outside configured search provider endpoints")
            return None
        if self.discovery_requests_left <= 0:
            self.note_unavailable(clean_endpoint, "discovery request budget exhausted")
            return None
        if self.time_left() <= 0:
            self.note_unavailable(clean_endpoint, "time budget exhausted")
            return None
        self.discovery_requests += 1
        outcome = await self.fetcher.get(
            normal,
            accept=accept,
            deadline=self.deadline,
            redirect_allowed=lambda _: False,
            method=method,
            extra_headers=headers,
            json_body=json_body,
        )
        self._account(outcome)
        if not outcome.ok:
            self.note_unavailable(clean_endpoint, outcome.message or outcome.status.value)
            return None
        return outcome.body

    def note_unavailable(self, url: str, reason: str) -> None:
        if self.cross_domain or self.public_search:
            url = url.partition("?")[0]
        self.unavailable.append(f"{url}: {reason}"[:300])

    # --- robots.txt ----------------------------------------------------------------------------

    async def _robots_allow(self, url: str) -> bool:
        if not self.policy.respect_robots_txt:
            return True
        origin = origin_of(url)
        if origin not in self._robots:
            self._robots[origin] = asyncio.ensure_future(self._load_robots(origin))
        rules = await asyncio.shield(self._robots[origin])
        if isinstance(rules, bool):
            return rules
        return rules is None or rules.can_fetch(ROBOTS_AGENT, url)

    async def _load_robots(self, origin: str) -> robotparser.RobotFileParser | None | bool:
        """Parsed rules, None when the site publishes none, False when they cannot be known."""
        self.robots_requests += 1
        outcome = await self.fetcher.get(
            f"{origin}/robots.txt",
            accept=TEXT_TYPES,
            deadline=self.deadline,
            internal_path="/robots.txt",
            gated=False,  # may be asked for by a request that already holds the gate
            redirect_allowed=(lambda _: False) if self.web_source else None,
        )
        self._account(outcome)
        if outcome.ok and outcome.body is not None:
            rules = robotparser.RobotFileParser()
            rules.parse(outcome.body.decode("utf-8", errors="replace").splitlines())
            delay = rules.crawl_delay(ROBOTS_AGENT)
            if isinstance(delay, (int, float)) and delay > 0:
                self.fetcher.note_crawl_delay(host_of(origin), float(delay))
            return rules
        if outcome.status is FetchStatus.ACCESS_CHECK:
            # The site is checking clients before it shows anything, robots.txt included: its
            # rules are unknown and it is not asking to be read, so stay out.
            self.note_unavailable(f"{origin}/robots.txt", outcome.message or outcome.status.value)
            return False
        if self.web_source:
            if outcome.http_status in (404, 410) and outcome.status is FetchStatus.HTTP_ERROR:
                return None
            self.note_unavailable(f"{origin}/robots.txt", outcome.message or outcome.status.value)
            return False
        missing = outcome.http_status is not None and 400 <= outcome.http_status < 500
        if missing or outcome.status is FetchStatus.UNSUPPORTED_CONTENT:
            return None
        # Unreachable or failing robots.txt: the site's wishes are unknown, so stay out.
        self.note_unavailable(f"{origin}/robots.txt", outcome.message or outcome.status.value)
        return False

    # --- frontier ------------------------------------------------------------------------------

    def _record(
        self, candidate: Candidate, depth: int, decision: FrontierDecision, score: float | None
    ) -> None:
        if len(self.trace) >= MAX_TRACE_EVENTS:
            self.trace_dropped += 1
            return
        hint = candidate.hint
        if (
            self.cross_domain or self.public_search
        ) and candidate.method is DiscoveryMethod.SEARCH_INDEX:
            hint = ""
        if (stamp := candidate.index_timestamp) is not None:
            hint = f"Search index timestamp ({stamp.source_field}): {stamp.raw}"
        self.trace.append(
            DiscoveryEvent(
                sequence=len(self.trace),
                url=candidate.url,
                method=candidate.method,
                parent_url=None
                if candidate.method is DiscoveryMethod.SEED
                else candidate.parent_url,
                depth=depth,
                decision=decision,
                relevance_score=score,
                hint=hint[:300],
            )
        )

    def consider(self, candidate: Candidate, depth: int, *, refresh_pending: bool = False) -> None:
        """Decide what to do with a newly discovered URL and record the decision."""
        url = normalize_url(candidate.url)
        if url is None or url in self.closed_urls:
            return
        previous = self.pending.get(url)
        if previous is not None and not refresh_pending:
            return
        candidate = replace(candidate, url=url)
        if not self.permits_document(url):
            self.closed_urls.add(url)
            self.out_of_policy += 1
            self._record(candidate, depth, FrontierDecision.SKIPPED_OUT_OF_POLICY, None)
            return
        hint = f"{candidate.hint} {url_words(url)}"
        score = relevance(self.vocabulary, hint)
        focus = self.public_links.question_focus if self.public_links else None
        scope = focus.for_seed(self.seed).search_score(hint) if focus and self.seed else 0
        if previous is not None and score <= previous.score:
            return
        if depth > self.request.max_depth:
            self.closed_urls.add(url)
            self.depth_skipped += 1
            self._record(candidate, depth, FrontierDecision.SKIPPED_DEPTH, score)
            return
        if (
            candidate.method is not DiscoveryMethod.HYPERLINK
            and not (
                candidate.method is DiscoveryMethod.SEARCH_INDEX
                and self.public_search is not None
                and (
                    self.public_search.question_focus is not None
                    or (self.seed is None and self.public_search.allow_unavailable_seed_fallback)
                )
            )
            and score < MIN_DISCOVERY_RELEVANCE
            and not (scope >= 2 and score >= 0.08)
        ):
            self.low_relevance += 1
            self._record(candidate, depth, FrontierDecision.SKIPPED_LOW_RELEVANCE, score)
            # A weak cross-domain search hit still leaves an in-scope hyperlink eligible.
            if self.cross_domain is None:
                self.closed_urls.add(url)
            return
        if previous is None:
            sequence = self.sequence
            self.sequence += 1
        else:
            sequence = previous.sequence
        self.pending[url] = _Pending(candidate, depth, score, sequence)
        self._record(candidate, depth, FrontierDecision.ENQUEUED, score)

    def close_alias(self, url: str) -> None:
        self.closed_urls.add(url)
        if self.web_source:
            self.pending.pop(url, None)

    def permits_document(self, url: str) -> bool:
        if self.public_links:
            return url in self.admitted_public_urls
        if self.cross_domain:
            return self.cross_domain.publisher_for(url) is not None
        return self.policy.permits(url)

    def order_level(self, depth: int) -> list[_Pending]:
        items = sorted(
            (pending for pending in self.pending.values() if pending.depth == depth),
            key=lambda p: (-p.score, p.sequence),
        )
        if self.web_source is None:
            return items
        # Give each publisher one slot per pass, with the seed publisher last on a tie.
        seed_source_url = self.seed.source_url if self.seed is not None else self.request.seed_url
        seed_publisher = self.web_source.publisher_for(seed_source_url)
        publisher_counts: dict[str | None, int] = defaultdict(int)

        focused_search = self.public_search is not None and (
            self.public_search.question_focus is not None
            or (self.seed is None and self.public_search.allow_unavailable_seed_fallback)
        )
        # Pre-sort by information relevance BEFORE assigning per-publisher slots so the best URL
        # from each publisher always gets slot 0.
        if focused_search:
            assert self.public_search is not None
            scored_items = []
            for pending in items:
                _scope, info_score, _q_match, priority, _conflict = (
                    self.public_search.candidate_info_score(
                        pending.candidate.url, pending.candidate.hint, self.vocabulary, self.seed
                    )
                )
                scored_items.append((-info_score, priority, pending.sequence, pending))
            scored_items.sort(key=lambda row: (row[0], row[1], row[2]))
            items = [row[3] for row in scored_items]

        def order(pending: _Pending) -> tuple[int, int, float, int, bool]:
            publisher = self.web_source.publisher_for(pending.candidate.url)
            slot = publisher_counts[publisher]
            publisher_counts[publisher] += 1
            if focused_search:
                assert self.public_search is not None
                _scope, info_score, _q_match, priority, _conflict = (
                    self.public_search.candidate_info_score(
                        pending.candidate.url, pending.candidate.hint, self.vocabulary, self.seed
                    )
                )
                return (
                    slot,
                    0,
                    -info_score,
                    priority,
                    publisher == seed_publisher,
                )
            priority = (
                self.public_search.candidate_priority(pending.candidate.url)
                if self.public_search is not None
                else 0
            )
            focus = self.public_links.question_focus if self.public_links else None
            scope = (
                focus.for_seed(self.seed).search_score(
                    f"{pending.candidate.hint} {url_words(pending.candidate.url)}",
                    url=pending.candidate.url,
                )
                if focus
                else 0
            )
            return (
                -scope,
                slot,
                -pending.score if focus else 0,
                priority,
                publisher == seed_publisher,
            )

        ordered = sorted(items, key=order)
        if (
            self.public_search is not None
            and depth == 1
            and self.public_search.reserved_search_pages > 0
        ):
            # Reserve front page slots for top search-discovered candidates so hyperlinks cannot
            # exhaust the page budget before unlinked search evidence is tried.
            cap = min(
                self.public_search.reserved_search_pages,
                max(0, self.budget.max_page_fetches - 2),
            )
            if cap > 0:
                search_front: list[_Pending] = []
                rest: list[_Pending] = []
                for item in ordered:
                    if (
                        len(search_front) < cap
                        and item.candidate.method is DiscoveryMethod.SEARCH_INDEX
                    ):
                        search_front.append(item)
                    else:
                        rest.append(item)
                return [*search_front, *rest]
        return ordered

    def consider_links(self, result: AcquisitionResult, depth: int) -> AcquisitionResult:
        parent = result.final_url or result.requested_url
        if self.public_links and depth <= self.request.max_depth:
            additions = self.public_links.admit_links(
                result.outgoing_links, parent, self.vocabulary, self.admitted_public_urls
            )
            if additions:
                self.admitted_public_urls.update(url for url, _ in additions)
                # The per-run transport sees only public targets admitted from fetched links.
                self.fetcher.policy = self.fetcher.policy.model_copy(
                    update={
                        "allowed_origins": (
                            *self.fetcher.policy.allowed_origins,
                            *(rule for _, rule in additions),
                        )
                    }
                )
                result = result.model_copy(
                    update={
                        "outgoing_links": tuple(
                            link.model_copy(update={"in_policy": self.permits_document(link.url)})
                            for link in result.outgoing_links
                        )
                    }
                )
        for link in result.outgoing_links:
            if self.public_links and not link.in_policy:
                continue
            self.consider(
                Candidate(
                    url=link.url,
                    method=DiscoveryMethod.HYPERLINK,
                    parent_url=parent,
                    hint=link.anchor_text,
                ),
                depth,
            )
        return result

    async def discover_candidates(
        self, discovery: Awaitable[list[Candidate]], *, refresh_pending: bool = False
    ) -> None:
        try:
            discovered = await discovery
        except Exception as error:  # discovery input is untrusted too
            self.note_unavailable("source adapter", f"discovery failed: {type(error).__name__}")
            return
        if self.public_search is not None and discovered:
            additions = self.public_search.admit_search_candidates(
                discovered, self.vocabulary, self.admitted_public_urls, self.seed
            )
            if additions:
                self.admitted_public_urls.update(url for url, _ in additions)
                self.fetcher.policy = self.fetcher.policy.model_copy(
                    update={
                        "allowed_origins": (
                            *self.fetcher.policy.allowed_origins,
                            *(rule for _, rule in additions),
                        )
                    }
                )
        for candidate in discovered:
            self.consider(candidate, 1, refresh_pending=refresh_pending)

    async def acquire_level(
        self, level: list[_Pending], depth: int, *, reserve_pages: int = 0
    ) -> StopReason:
        remaining = (item for item in level if item.candidate.url in self.pending)
        self.page_attempt_limit = self.budget.max_page_fetches - reserve_pages
        try:
            for first in remaining:
                if self.time_left() <= 0:
                    return StopReason.TIME_BUDGET_EXHAUSTED
                room = self.page_attempt_limit - self.page_attempts
                if room <= 0:
                    return StopReason.PAGE_BUDGET_EXHAUSTED
                batch = [first, *islice(remaining, min(self.budget.max_concurrency, room) - 1)]
                for pending in batch:
                    url = pending.candidate.url
                    self.pending.pop(url)
                    self.closed_urls.add(url)
                    self._reserve_page_attempt()
                outcomes = await asyncio.gather(
                    *(self.fetch_document(pending.candidate, depth) for pending in batch)
                )
                for result, _document in outcomes:
                    self.acquisitions.append(result)
                    if result.final_url:
                        self.close_alias(result.final_url)
                    if result.artifact_version_id is not None:
                        self.acquisitions[-1] = self.consider_links(result, depth + 1)
            return StopReason.FRONTIER_EXHAUSTED
        finally:
            self.page_attempt_limit = self.budget.max_page_fetches

    async def stage_follow_up(self, level: list[_Pending], started_at: datetime) -> list[_Pending]:
        assert self.cross_domain is not None and self.seed is not None
        queries = self.cross_domain.queries(self.seed)
        room = self.budget.max_page_fetches - self.page_attempts
        if len(queries) < 2 or self.discovery_requests_left <= 0 or room <= 0:
            return level
        reserve = FOLLOW_UP_PAGE_RESERVE if room > FOLLOW_UP_PAGE_RESERVE else 0
        stop_reason = await self.acquire_level(level, 1, reserve_pages=reserve)
        if self.time_left() <= 0 or self.page_attempts >= self.budget.max_page_fetches:
            return level
        coverage = self.result(RunStatus.COMPLETE, stop_reason, started_at)
        if self.cross_domain.has_coverage(coverage, self.vocabulary):
            return level
        await self.discover_candidates(
            self.cross_domain.search(self, queries[1]), refresh_pending=True
        )
        return self.order_level(1)

    # --- one document --------------------------------------------------------------------------

    async def fetch_document(
        self, candidate: Candidate, depth: int
    ) -> tuple[AcquisitionResult, ExtractedDocument | None]:
        """Fetch and extract one document. The caller has already reserved one page attempt."""
        url = candidate.url
        collected_at = self.now()
        common = {
            "requested_url": url,
            "discovery_method": candidate.method,
            "discovery_parent_url": (
                None if candidate.method is DiscoveryMethod.SEED else candidate.parent_url
            ),
            "depth": depth,
            "connector": self.boundary.kind,
            "source_policy": self.policy.ref,
            "collected_at": collected_at,
        }

        def not_fetched(status: FetchStatus, stage: FailureStage, message: str, **extra: object):
            return AcquisitionResult(
                **common,
                fetch_status=status,
                failure=FailureDetail(stage=stage, message=message[:500]),
                **extra,
            )

        if not await self._robots_allow(url):
            self.page_attempts -= 1
            if self.time_left() <= 0:
                return not_fetched(
                    FetchStatus.TIMEOUT,
                    FailureStage.FETCH,
                    "time budget exhausted during robots check",
                ), None
            return not_fetched(
                FetchStatus.BLOCKED_BY_ROBOTS,
                FailureStage.POLICY,
                "the site's robots.txt disallows this URL or could not be read",
            ), None

        attempts = 0
        origin = origin_of(url)

        def document_redirect(target: str) -> bool:
            return origin_of(target) == origin and self.permits_document(target)

        while True:
            accept = HTML_TYPES | PDF_TYPES if self.options.pdf else HTML_TYPES
            outcome = await self.fetcher.get(
                url,
                accept=accept,
                deadline=self.deadline,
                hop_allowed=self._robots_allow,
                redirect_allowed=document_redirect if self.web_source else None,
            )
            self._account(outcome)
            attempts += 1
            if not (outcome.attempts_started or outcome.requests_made):
                self.page_attempts -= 1  # refused before starting a transport attempt
            if not outcome.retryable or attempts > self.budget.max_retries_per_url:
                break
            # The fetcher holds the host back (Retry-After or backoff) before the next request.
            wait = self.fetcher.wait_before_next(outcome.final_url or url)
            if outcome.retry_after is not None and outcome.retry_after > MAX_RETRY_AFTER_SECONDS:
                outcome = replace(
                    outcome, message=f"{outcome.message}; not retried, the pause is too long"
                )
                break
            if wait >= self.time_left():
                outcome = replace(
                    outcome, message=f"{outcome.message}; not retried, no time left to wait"
                )
                break
            if not self._reserve_page_attempt():
                break
            self.retries += 1

        response = None
        if outcome.http_status is not None:
            response = ResponseMetadata(
                http_status=outcome.http_status,
                content_type=outcome.content_type,
                content_encoding=outcome.content_encoding,
                body_bytes=len(outcome.body or b""),
                redirect_chain=outcome.redirect_chain,
                etag=outcome.etag,
                last_modified=outcome.last_modified,
                attempts=attempts,
            )
        if not outcome.ok or outcome.body is None or outcome.final_url is None:
            policy_stops = (FetchStatus.BLOCKED_BY_POLICY, FetchStatus.BLOCKED_BY_ROBOTS)
            stage = FailureStage.POLICY if outcome.status in policy_stops else FailureStage.FETCH
            message = outcome.message or outcome.status.value
            return not_fetched(outcome.status, stage, message, response=response), None

        fetched = {
            **common,
            "final_url": outcome.final_url,
            "fetch_status": FetchStatus.FETCHED,
            "response": response,
            "content_digest": sha256_digest(outcome.body),
        }

        def unextracted(status: ExtractionStatus, message: str) -> AcquisitionResult:
            return AcquisitionResult(
                **fetched,
                extraction_status=status,
                failure=FailureDetail(stage=FailureStage.EXTRACTION, message=message),
            )

        media_type = (outcome.content_type or "").split(";", 1)[0].strip().lower()
        if self.options.pdf and (media_type in PDF_TYPES or looks_like_pdf(outcome.body)):
            method = PDF_METHOD
            limits = replace(
                self.options.pdf_limits,
                timeout_seconds=min(self.options.pdf_limits.timeout_seconds, self.time_left()),
            )
            pdf = await extract_pdf(outcome.body, limits)
            if pdf.outcome is PdfOutcome.FAILED:
                return unextracted(ExtractionStatus.FAILED, pdf.message or "PDF failed"), None
            if pdf.outcome is PdfOutcome.EMPTY:
                return unextracted(ExtractionStatus.EMPTY, pdf.message or "no text"), None
            document = pdf_document(pdf)
        else:
            method = self.options.html_method
            try:
                document = extract_html(
                    outcome.body,
                    base_url=outcome.final_url,
                    content_type=outcome.content_type,
                    content_language=outcome.content_language,
                    method=method,
                )
            except ExtractionError as error:
                return unextracted(ExtractionStatus.FAILED, str(error)[:500]), None
            except Exception as error:  # a hostile page must not be able to end the run
                message = f"extraction failed unexpectedly: {type(error).__name__}"
                return unextracted(ExtractionStatus.FAILED, message), None
        if not document.text.strip():
            message = "no text content found in the page"
            if outcome.note:
                message += f"; {outcome.note}, which is not executed (it may be an access check)"
            return unextracted(ExtractionStatus.EMPTY, message[:500]), None

        feed_date = (
            candidate.declared_published_at if candidate.method is DiscoveryMethod.FEED else None
        )
        declared = document.declared_published_at or feed_date
        artifact_id = artifact_id_for(outcome.final_url)
        digest = text_digest(document.text)
        artifact = ArtifactVersion(
            artifact_id=artifact_id,
            version_id=artifact_version_id_for(artifact_id, digest, method),
            source_url=outcome.final_url,
            provenance=ProvenanceRef(
                run_id=self.request.run_id,
                requested_url=url,
                collected_at=collected_at,
                connector=self.boundary.kind,
                source_policy=self.policy.ref,
                discovery_method=candidate.method,
            ),
            title=document.title,
            language=document.language,
            text=document.text,
            passages=tuple(
                Passage(passage_id=f"p{index:04d}", start=start, end=end)
                for index, (start, end) in enumerate(document.passages)
            ),
            extraction=method,
            content_digest=fetched["content_digest"],
            text_digest=digest,
            declared_published_at=declared,
        )
        stored = self.artifacts.setdefault(artifact.version_id, artifact)
        if (
            stored.content_digest == artifact.content_digest
            and artifact.version_id not in self.passage_structure
            and len(document.passage_meta) == len(artifact.passages)
        ):
            self.passage_structure[artifact.version_id] = ArtifactPassageStructure(
                version_id=artifact.version_id,
                content_digest=artifact.content_digest,
                meta_version=PASSAGE_STRUCTURE_META_VERSION,
                passages=document.passage_meta,
            )
        if stored is artifact and artifact.version_id not in self.document_metadata:
            self.document_metadata[artifact.version_id] = self._metadata(
                artifact, document, candidate
            )
            canonical = self.document_metadata[artifact.version_id].canonical_url
            if (
                canonical is not None
                and origin_of(canonical) == origin_of(artifact.source_url)
                and self.policy.permits(canonical)
                and canonical not in self.pending
            ):
                # The declaration blocks future discovery of this alias.
                self.closed_urls.add(canonical)
        links = tuple(
            OutgoingLink(
                url=link.url,
                anchor_text=link.anchor_text,
                span=None if link.start is None else TextSpan(start=link.start, end=link.end),
                in_policy=self.permits_document(link.url),
            )
            for link in document.links
        )
        partial = None
        reason = document.partial_reason
        if reason is None and document.truncated:
            reason = (
                f"only the first {len(document.text)} characters of text were kept; "
                "the rest of the page was not extracted"
            )
        if reason is not None:
            partial = FailureDetail(stage=FailureStage.EXTRACTION, message=reason[:500])
        result = AcquisitionResult(
            **fetched,
            extraction_status=ExtractionStatus.PARTIAL if partial else ExtractionStatus.EXTRACTED,
            failure=partial,
            artifact_version_id=artifact.version_id,
            title=document.title,
            excerpt=document.text[:280],
            declared_published_at=declared,
            outgoing_links=links,
        )
        return result, document

    def _metadata(
        self, artifact: ArtifactVersion, document: ExtractedDocument, candidate: Candidate
    ) -> DocumentMetadata:
        try:
            return self._declared_metadata(artifact, document, candidate)
        except ValueError as error:  # page content must not be able to end the run
            return DocumentMetadata(
                version_id=artifact.version_id,
                content_digest=artifact.content_digest,
                notes=(f"declarations could not be recorded: {type(error).__name__}",),
            )

    def _declared_metadata(
        self, artifact: ArtifactVersion, document: ExtractedDocument, candidate: Candidate
    ) -> DocumentMetadata:
        declared = document.declarations
        dates = list(declared.date_candidates)
        feed_date = (
            candidate.declared_published_at if candidate.method is DiscoveryMethod.FEED else None
        )
        if feed_date is not None:
            dates.append(
                DateCandidate(
                    raw=feed_date.raw,
                    kind=DateKind.PUBLISHED,
                    source_field=feed_date.source_field[:80],
                    calendar_date=calendar_day(feed_date.raw),
                    parsed=feed_date.parsed,
                )
            )
        confidence, date_notes = date_confidence(artifact.declared_published_at, dates)
        duplicate_of = None
        notes = list(declared.notes)
        for other in self.artifacts.values():
            if (
                other.artifact_id != artifact.artifact_id
                and other.text_digest == artifact.text_digest
                and host_of(other.source_url) == host_of(artifact.source_url)
            ):
                duplicate_of = other.version_id
                notes.append(f"same text as {other.source_url} on the same host"[:300])
                break
        evidence = tuple(
            LanguageEvidence(value=value, source=source)
            for value, source in declared.language_evidence
        )
        return DocumentMetadata(
            version_id=artifact.version_id,
            content_digest=artifact.content_digest,
            canonical_url=declared.canonical_url,
            duplicate_of=duplicate_of,
            language=evidence[0].value if evidence else None,
            language_evidence=evidence,
            alternates=tuple(
                AlternateVersion(language=language, url=url, in_policy=self.policy.permits(url))
                for language, url in declared.alternates
            ),
            date_candidates=tuple(dates[:20]),
            published_confidence=confidence,
            notes=tuple([*notes, *date_notes][:10]),
            pages=tuple(
                PageSpan(page_number=number, start=start, end=end)
                for number, start, end in document.pages
            ),
        )

    # --- observed relationships ----------------------------------------------------------------

    def observed_relationships(self) -> list[ObservedRelationship]:
        return observed_relationships(self.acquisitions, self.artifacts)

    # --- result --------------------------------------------------------------------------------

    def limitations(self, stop_reason: StopReason) -> list[CoverageLimitation]:
        def limitation(code: CoverageLimitationCode, detail: str) -> CoverageLimitation:
            return CoverageLimitation(code=code, detail=detail[:500])

        codes = CoverageLimitationCode
        origins = ", ".join(
            f"{rule.scheme}://{rule.host}{prefix}"
            for rule in self.policy.allowed_origins
            for prefix in rule.path_prefixes
        )
        items = [
            limitation(
                codes.BOUNDED_SCOPE,
                f"Collection was limited to policy {self.policy.policy_id} "
                f"({self.policy.version}): {origins}, depth {self.request.max_depth}. "
                "It is not an exhaustive search and finding nothing proves nothing.",
            )
        ]
        if self.public_links:
            admitted = Counter(origin_of(url) for url in self.admitted_public_urls)
            fetched = {
                acquisition.final_url
                for acquisition in self.acquisitions
                if acquisition.fetch_status is FetchStatus.FETCHED and acquisition.final_url
            }
            fetched_by_origin = Counter(origin_of(url) for url in fetched)
            items = [
                limitation(
                    codes.BOUNDED_SCOPE,
                    f"Policy {self.policy.policy_id} ({self.policy.version}) admitted "
                    f"{len(self.admitted_public_urls)} exact document URL(s) across "
                    f"{len(admitted)} HTTPS origin(s), to depth {self.request.max_depth}. "
                    "Admission follows relevant links and is not an exhaustive search.",
                ),
                *(
                    limitation(
                        codes.BOUNDED_SCOPE,
                        f"{origin}: {count} admitted URL(s), "
                        f"{fetched_by_origin[origin]} fetched URL(s).",
                    )
                    for origin, count in sorted(admitted.items())
                ),
            ]
            if self.public_search is not None:
                providers = ", ".join(p.name for p in self.public_search.providers)
                search_hits = sum(
                    1 for ev in self.trace if ev.method is DiscoveryMethod.SEARCH_INDEX
                )
                search_fetched = sum(
                    1
                    for acq in self.acquisitions
                    if acq.discovery_method is DiscoveryMethod.SEARCH_INDEX
                    and acq.fetch_status is FetchStatus.FETCHED
                )
                items.append(
                    limitation(
                        codes.BOUNDED_SCOPE,
                        f"Claim-driven search ({providers}) ran "
                        f"{len(self.public_search.queries_executed)} query(ies), "
                        f"traced {search_hits} candidate hit(s), and fetched "
                        f"{search_fetched} original page(s).",
                    )
                )
                if self.public_search.unavailable_seed_notices:
                    for notice in dict.fromkeys(self.public_search.unavailable_seed_notices):
                        items.append(limitation(codes.BOUNDED_SCOPE, notice))
                if self.public_search.fallback_reasons:
                    reasons = "; ".join(dict.fromkeys(self.public_search.fallback_reasons))
                    items.append(
                        limitation(
                            codes.BOUNDED_SCOPE,
                            f"Search degraded gracefully to hyperlink-only acquisition: {reasons}.",
                        )
                    )
        if stop_reason in (StopReason.PAGE_BUDGET_EXHAUSTED, StopReason.TIME_BUDGET_EXHAUSTED):
            items.append(
                limitation(
                    codes.BUDGET_EXHAUSTED,
                    f"Stopped on {stop_reason.value}; {self.budget_skipped} known candidate "
                    "URL(s) were not fetched.",
                )
            )
        if self.out_of_policy:
            items.append(
                limitation(
                    codes.OUT_OF_POLICY_LINKS,
                    f"{self.out_of_policy} linked URL(s) are outside the source policy and were "
                    "not fetched. They may hold relevant material.",
                )
            )
        if self.depth_skipped:
            items.append(
                limitation(
                    codes.BOUNDED_SCOPE,
                    f"{self.depth_skipped} permitted URL(s) lie beyond the depth limit.",
                )
            )
        if self.low_relevance:
            items.append(
                limitation(
                    codes.RELEVANCE_FILTER,
                    f"{self.low_relevance} feed or index item(s) shared too little vocabulary "
                    "with the seed and were not fetched. The filter is lexical and can miss "
                    "paraphrases and other languages.",
                )
            )
        failed = [a for a in self.acquisitions if a.fetch_status is not FetchStatus.FETCHED]
        if failed:
            checked = sum(a.fetch_status is FetchStatus.ACCESS_CHECK for a in failed)
            checks = (
                f" {checked} of them met an access check, which was not passed." if checked else ""
            )
            items.append(
                limitation(
                    codes.FETCH_FAILURES,
                    f"{len(failed)} permitted URL(s) could not be fetched.{checks} A failed fetch "
                    "does not show that the page does not exist.",
                )
            )
        unextracted = [
            a
            for a in self.acquisitions
            if a.fetch_status is FetchStatus.FETCHED
            and a.extraction_status not in STORED_EXTRACTIONS
        ]
        if unextracted:
            items.append(
                limitation(
                    codes.EXTRACTION_FAILURES,
                    f"{len(unextracted)} fetched page(s) yielded no usable text.",
                )
            )
        partial = [a for a in self.acquisitions if a.extraction_status is ExtractionStatus.PARTIAL]
        if partial:
            items.append(
                limitation(
                    codes.EXTRACTION_FAILURES,
                    f"{len(partial)} document(s) were stored only in part: what is missing from "
                    "them was not read.",
                )
            )
        for note in self.unavailable[:5]:
            items.append(limitation(codes.DISCOVERY_UNAVAILABLE, note))
        undated = [v for v in self.artifacts.values() if v.declared_published_at is None]
        unparsed = [
            v
            for v in self.artifacts.values()
            if v.declared_published_at is not None and v.declared_published_at.parsed is None
        ]
        if undated or unparsed:
            items.append(
                limitation(
                    codes.MISSING_DATES,
                    f"{len(undated)} document(s) declare no publication date and "
                    f"{len(unparsed)} declare one that is not an exact instant.",
                )
            )
        if self.trace_dropped:
            items.append(
                limitation(
                    codes.TRACE_TRUNCATED,
                    f"{self.trace_dropped} discovery event(s) were not recorded.",
                )
            )
        return items

    def result(
        self, status: RunStatus, stop_reason: StopReason, started_at: datetime
    ) -> InvestigationRunResult:
        clean = (
            all(
                a.fetch_status is FetchStatus.FETCHED
                and a.extraction_status is ExtractionStatus.EXTRACTED
                for a in self.acquisitions
            )
            and not self.unavailable
        )
        exhausted = stop_reason is StopReason.FRONTIER_EXHAUSTED
        if status is RunStatus.COMPLETE and not (clean and exhausted):
            status = RunStatus.PARTIAL
        acquisitions = self.acquisitions
        if self.public_links:
            acquisitions = [
                item.model_copy(
                    update={
                        "outgoing_links": tuple(
                            link.model_copy(update={"in_policy": self.permits_document(link.url)})
                            for link in item.outgoing_links
                        )
                    }
                )
                if item.outgoing_links
                else item
                for item in acquisitions
            ]
        return InvestigationRunResult(
            request=self.request,
            connector=self.boundary.kind,
            status=status,
            stop_reason=stop_reason,
            started_at=started_at,
            finished_at=max(self.now(), started_at),
            acquisitions=tuple(acquisitions),
            artifacts=tuple(self.artifacts.values()),
            passage_structure=tuple(self.passage_structure.values()),
            document_metadata=tuple(self.document_metadata.values()),
            discovery_trace=tuple(self.trace),
            relationships=tuple(self.observed_relationships()),
            budget=BudgetConsumption(
                page_fetch_attempts=self.page_attempts,
                discovery_requests=self.discovery_requests,
                retries=self.retries,
                robots_requests=self.robots_requests,
                http_requests=self.http_requests,
                bytes_received=self.bytes_received,
                elapsed_seconds=round(max(self.monotonic() - self.started_monotonic, 0.0), 3),
            ),
            coverage_limitations=tuple(self.limitations(stop_reason)),
        )


def observed_relationships(
    acquisitions: Sequence[AcquisitionResult], artifacts: Mapping[str, ArtifactVersion]
) -> list[ObservedRelationship]:
    """Hyperlinks and identical passages between collected pages: observations, not inferences.

    A pure function of what was collected, so the same rule can be applied to a union of runs
    (#38 reassembly) as to one run.
    """
    relationships: dict[str, ObservedRelationship] = {}
    by_url: dict[str, str] = {}
    for acquisition in acquisitions:
        if acquisition.artifact_version_id is not None:
            by_url.setdefault(acquisition.requested_url, acquisition.artifact_version_id)
            by_url.setdefault(acquisition.final_url or "", acquisition.artifact_version_id)
    for acquisition in acquisitions:
        source_id = acquisition.artifact_version_id
        if source_id is None:
            continue
        source = artifacts[source_id]
        for link in acquisition.outgoing_links:
            target_id = by_url.get(link.url)
            if target_id is None or target_id == source_id or link.span is None:
                continue
            relationship = ObservedRelationship(
                source_version_id=source_id,
                target_version_id=target_id,
                relationship_type=RelationshipType.EXPLICIT_HYPERLINK,
                supporting_spans=(
                    source.span(
                        link.span.start, min(link.span.end, link.span.start + MAX_QUOTE_LENGTH)
                    ),
                ),
                method=LINK_METHOD,
            )
            relationships.setdefault(relationship.relationship_id, relationship)

    shared: dict[str, list[tuple[ArtifactVersion, Passage]]] = defaultdict(list)
    for version in artifacts.values():
        own: set[str] = set()
        for passage in version.passages:
            if passage.end - passage.start < MIN_SHARED_PASSAGE_CHARS:
                continue
            text = version.passage_text(passage)
            # One holder per document and a cap per text keep the pairing below linear in
            # passages, however repetitive the pages are.
            if text not in own and len(shared[text]) < MAX_SHARED_HOLDERS:
                own.add(text)
                shared[text].append((version, passage))
    best: dict[tuple[str, str], tuple[int, ObservedRelationship]] = {}
    for text, holders in shared.items():
        for index, (first, first_passage) in enumerate(holders):
            for second, second_passage in holders[index + 1 :]:
                if first.artifact_id == second.artifact_id or _same_document(first, second):
                    continue
                (a, pa), (b, pb) = sorted(
                    ((first, first_passage), (second, second_passage)),
                    key=lambda pair: pair[0].version_id,
                )
                key = (a.version_id, b.version_id)
                if key in best and best[key][0] >= len(text):
                    continue
                length = min(len(text), MAX_QUOTE_LENGTH)
                best[key] = (
                    len(text),
                    ObservedRelationship(
                        source_version_id=a.version_id,
                        target_version_id=b.version_id,
                        relationship_type=RelationshipType.SHARED_TEXT,
                        supporting_spans=(
                            a.span(pa.start, pa.start + length),
                            b.span(pb.start, pb.start + length),
                        ),
                        method=SHARED_TEXT_METHOD,
                        limitations=(SHARED_TEXT_LIMITATION,),
                    ),
                )
    return [*relationships.values(), *(entry[1] for _, entry in sorted(best.items()))]


def _same_document(first: ArtifactVersion, second: ArtifactVersion) -> bool:
    """One document at two URLs of one host (a query variant, an alias): not shared wording."""
    return first.text_digest == second.text_digest and host_of(first.source_url) == host_of(
        second.source_url
    )


async def collect(
    request: AcquisitionRequest,
    *,
    sources: Mapping[str, SourceAdapter],
    boundary: NetworkBoundary,
    fetch_limits: FetchLimits | None = None,
    now: Callable[[], datetime] = _utc_now,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    options: AcquisitionOptions | None = None,
) -> InvestigationRunResult:
    """Run one bounded acquisition.

    ``sources`` maps policy IDs to adapters and ``boundary`` is the network boundary; both come
    from trusted application configuration. The request can only name a policy that is registered
    with exactly the version it asks for.
    """
    started_at = now()
    started_monotonic = monotonic()
    adapter = sources.get(request.source_policy.policy_id)
    if adapter is None or adapter.policy.ref != request.source_policy:
        return InvestigationRunResult(
            request=request,
            connector=boundary.kind,
            status=RunStatus.BLOCKED,
            stop_reason=StopReason.UNKNOWN_SOURCE_POLICY,
            started_at=started_at,
            finished_at=max(now(), started_at),
            budget=BudgetConsumption(
                page_fetch_attempts=0,
                discovery_requests=0,
                retries=0,
                bytes_received=0,
                elapsed_seconds=0.0,
            ),
            coverage_limitations=(
                CoverageLimitation(
                    code=CoverageLimitationCode.BOUNDED_SCOPE,
                    detail="The requested source policy and version are not registered; "
                    "nothing was fetched.",
                ),
            ),
        )

    limits = replace(
        fetch_limits or FetchLimits(), max_response_bytes=request.budget.max_response_bytes
    )
    if isinstance(adapter, CrossDomainSource):
        if boundary.kind is ConnectorKind.PUBLIC:
            adapter.validate_public()
        approved_limits = adapter.effective_fetch_limits(request.budget)
        if fetch_limits is not None and limits != approved_limits:
            raise ValueError("cross-domain fetch limits must match the source approval scope")
        limits = approved_limits
    if isinstance(adapter, PublicLinkSource) and boundary.kind is not ConnectorKind.PUBLIC:
        raise ValueError("public link collection requires the public network boundary")
    fetcher = Fetcher(
        boundary=boundary,
        policy=adapter.policy,
        limits=limits,
        monotonic=monotonic,
        sleep=sleep,
        max_concurrency=request.budget.max_concurrency,
        robots_pacing_seconds=(options.robots_pacing_seconds if options else None),
    )
    async with fetcher:
        run = _Run(
            request, adapter, boundary, fetcher, now, monotonic, sleep, started_monotonic, options
        )
        return await _execute(run, started_at)


def _eligible_for_unavailable_seed_fallback(seed_result: AcquisitionResult) -> bool:
    from civiscope_api.acquisition.unavailable_seed import ELIGIBLE_SEED_FAILURE_STATUSES

    return (
        seed_result.fetch_status in ELIGIBLE_SEED_FAILURE_STATUSES
        or seed_result.extraction_status is ExtractionStatus.EMPTY
    )


async def _execute(run: _Run, started_at: datetime) -> InvestigationRunResult:
    request = run.request
    seed_url = normalize_url(request.seed_url)
    seed = Candidate(url=seed_url or request.seed_url, method=DiscoveryMethod.SEED, parent_url="")
    if seed_url is None or not run.permits_document(seed_url):
        run.acquisitions.append(
            AcquisitionResult(
                requested_url=request.seed_url,
                fetch_status=FetchStatus.BLOCKED_BY_POLICY,
                discovery_method=DiscoveryMethod.SEED,
                depth=0,
                connector=run.boundary.kind,
                source_policy=run.policy.ref,
                collected_at=run.now(),
                failure=FailureDetail(
                    stage=FailureStage.POLICY,
                    message="seed URL is outside the source policy; it was not fetched",
                ),
            )
        )
        return run.result(RunStatus.BLOCKED, StopReason.SEED_NOT_PERMITTED, started_at)

    run.closed_urls.add(seed_url)
    run._record(seed, 0, FrontierDecision.ENQUEUED, None)
    run._reserve_page_attempt()
    seed_result, seed_document = await run.fetch_document(seed, 0)
    run.acquisitions.append(seed_result)
    if seed_document is None or seed_result.artifact_version_id is None:
        if run.time_left() <= 0:
            return run.result(RunStatus.FAILED, StopReason.TIME_BUDGET_EXHAUSTED, started_at)
        if (
            run.public_search is not None
            and run.public_search.allow_unavailable_seed_fallback
            and request.max_depth >= 1
            and _eligible_for_unavailable_seed_fallback(seed_result)
        ):
            reason = (
                seed_result.failure.message
                if seed_result.failure is not None
                else seed_result.fetch_status.value
            )
            plan, discovered = await run.public_search.discover_for_unavailable_seed(run, reason)
            if discovered:
                run.vocabulary = seed_vocabulary(" ".join(plan.slug_tokens), " ".join(plan.queries))
                additions = run.public_search.admit_unavailable_seed_candidates(
                    discovered, plan, run.admitted_public_urls
                )
                if additions:
                    run.admitted_public_urls.update(url for url, _ in additions)
                    run.fetcher.policy = run.fetcher.policy.model_copy(
                        update={
                            "allowed_origins": (
                                *run.fetcher.policy.allowed_origins,
                                *(rule for _, rule in additions),
                            )
                        }
                    )
                for candidate in discovered:
                    run.consider(candidate, 1)
                level = run.order_level(1)
                stop_reason = await run.acquire_level(level, 1)
                if run.artifacts:
                    if stop_reason is not StopReason.FRONTIER_EXHAUSTED:
                        leftovers = [item for item in level if item.candidate.url in run.pending]
                        for pending in leftovers:
                            run.budget_skipped += 1
                            run._record(
                                pending.candidate,
                                pending.depth,
                                FrontierDecision.SKIPPED_BUDGET,
                                pending.score,
                            )
                    if run.time_left() <= 0:
                        stop_reason = StopReason.TIME_BUDGET_EXHAUSTED
                    return run.result(RunStatus.PARTIAL, stop_reason, started_at)
        if seed_result.fetch_status is FetchStatus.BLOCKED_BY_ROBOTS:
            return run.result(RunStatus.BLOCKED, StopReason.SEED_NOT_PERMITTED, started_at)
        return run.result(RunStatus.FAILED, StopReason.SEED_UNAVAILABLE, started_at)

    run.seed = run.artifacts[seed_result.artifact_version_id]
    run.seed_feed_urls = seed_document.feed_urls
    run.vocabulary = seed_vocabulary(run.seed.title, run.seed.text)
    run.close_alias(run.seed.source_url)

    if request.max_depth >= 1:
        search_first = run.cross_domain or (run.public_search and run.public_search.question_focus)
        # Ranked search hits need access to the origin budget before seed navigation fills it.
        if not search_first:
            run.acquisitions[-1] = run.consider_links(seed_result, 1)
        await run.discover_candidates(run.adapter.discover(run))
        if search_first:
            run.acquisitions[-1] = run.consider_links(seed_result, 1)
    else:
        run.depth_skipped += sum(1 for link in seed_result.outgoing_links if link.in_policy)

    stop_reason = StopReason.FRONTIER_EXHAUSTED
    for depth in range(1, request.max_depth + 1):
        level = run.order_level(depth)
        if depth == 1 and run.cross_domain:
            level = await run.stage_follow_up(level, started_at)
        stop_reason = await run.acquire_level(level, depth)
        if stop_reason is not StopReason.FRONTIER_EXHAUSTED:
            leftovers = [item for item in level if item.candidate.url in run.pending]
            leftovers.extend(item for item in run.pending.values() if item.depth > depth)
            for pending in leftovers:
                run.budget_skipped += 1
                run._record(
                    pending.candidate, pending.depth, FrontierDecision.SKIPPED_BUDGET, pending.score
                )
            break

    if run.time_left() <= 0:
        stop_reason = StopReason.TIME_BUDGET_EXHAUSTED
    return run.result(RunStatus.COMPLETE, stop_reason, started_at)
