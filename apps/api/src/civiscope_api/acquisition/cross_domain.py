"""Discovery across a fixed set of publisher paths and keyword indexes."""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
from urllib.parse import urlsplit

from civiscope_api.acquisition.declarations import calendar_day
from civiscope_api.acquisition.external import is_public_external_url
from civiscope_api.acquisition.fetch import JSON_TYPES, FetchLimits
from civiscope_api.acquisition.planner import JsonSearchIndex
from civiscope_api.acquisition.rank import MIN_DISCOVERY_RELEVANCE, relevance, terms, url_words
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.urls import normalize_url, origin_of
from civiscope_api.contracts import (
    AcquisitionBudget,
    ArtifactVersion,
    DeclaredDate,
    ExtractionStatus,
    InvestigationRunResult,
    OriginRule,
    RelationshipType,
    SourcePolicy,
)

MAX_INDEXES = 2
MAX_RESULTS_PER_INDEX = 12
MAX_PUBLISHER_ORIGINS = 8
QUERY_PLAN_VERSION = "acquired-coverage-v3"
MAX_QUERY_ROUNDS = 2
MAX_DOCUMENT_REDIRECTS = FetchLimits().max_redirects
QUERY_WORDS = 5
LEAD_CHARS = 400
MAX_WORD_CHARS = 20
FOLLOW_UP_PAGE_RESERVE = 1
MIN_PASSAGE_CHARS = 50
MIN_MATCHING_TERMS = 2
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")

# Available to a reviewed profile. This is an index definition, not a source approval.
FEDERAL_REGISTER_INDEX = JsonSearchIndex(
    endpoint="https://www.federalregister.gov/api/v1/documents.json",
    query_param="conditions[term]",
    fixed_params=(("per_page", "10"),),
    link_key="html_url",
    summary_key="abstract",
    date_key="publication_date",
    max_results=10,
)


def _day(declared: DeclaredDate | None) -> date | None:
    if declared is None:
        return None
    return calendar_day(declared.raw) or (declared.parsed.date() if declared.parsed else None)


@dataclass(frozen=True)
class PublisherOrigin:
    publisher: str
    rule: OriginRule


@dataclass(frozen=True)
class CrossDomainSource:
    policy: SourcePolicy
    publishers: tuple[PublisherOrigin, ...]
    indexes: tuple[JsonSearchIndex, ...]
    max_rounds: int = MAX_QUERY_ROUNDS
    max_document_redirects: int = MAX_DOCUMENT_REDIRECTS

    def effective_fetch_limits(self, budget: AcquisitionBudget) -> FetchLimits:
        return FetchLimits(
            max_response_bytes=budget.max_response_bytes,
            max_redirects=self.max_document_redirects,
        )

    def approval_scope(self, budget: AcquisitionBudget) -> dict:
        """The cross-domain inputs that add to the hosted profile's policy and budget."""
        return {
            "policy": self.policy.model_dump(mode="json"),
            "publishers": [
                {"name": item.publisher, "origin": item.rule.model_dump(mode="json")}
                for item in self.publishers
            ],
            "indexes": [
                {"kind": "json_get", "parameters": asdict(index)} for index in self.indexes
            ],
            "planner": {
                "version": QUERY_PLAN_VERSION,
                "max_rounds": self.max_rounds,
                "query_words": QUERY_WORDS,
                "lead_chars": LEAD_CHARS,
                "max_word_chars": MAX_WORD_CHARS,
                "candidate_relevance_floor": MIN_DISCOVERY_RELEVANCE,
                "min_passage_chars": MIN_PASSAGE_CHARS,
                "min_matching_terms": MIN_MATCHING_TERMS,
                "follow_up_page_reserve": FOLLOW_UP_PAGE_RESERVE,
            },
            "redirects": {
                "search": "none",
                "robots": "none",
                "document": "approved_path_on_same_origin",
            },
            "transport": {
                **asdict(self.effective_fetch_limits(budget)),
                "max_concurrency": budget.max_concurrency,
                "max_elapsed_seconds": budget.max_elapsed_seconds,
            },
        }

    def __post_init__(self) -> None:
        if not self.policy.respect_robots_txt or self.policy.discovery_endpoints:
            raise ValueError("cross-domain discovery requires robots.txt and fixed search indexes")
        if type(self.max_rounds) is not int or not 0 <= self.max_rounds <= MAX_QUERY_ROUNDS:
            raise ValueError(f"configure between 0 and {MAX_QUERY_ROUNDS} search rounds")
        if (
            type(self.max_document_redirects) is not int
            or not 0 <= self.max_document_redirects <= MAX_DOCUMENT_REDIRECTS
        ):
            raise ValueError(f"configure between 0 and {MAX_DOCUMENT_REDIRECTS} document redirects")
        if not 1 <= len(self.indexes) <= MAX_INDEXES:
            raise ValueError(f"configure between 1 and {MAX_INDEXES} search indexes")
        if not 2 <= len(self.publishers) <= MAX_PUBLISHER_ORIGINS:
            raise ValueError(f"configure between 2 and {MAX_PUBLISHER_ORIGINS} publisher origins")
        if len({item.publisher for item in self.publishers}) < 2:
            raise ValueError("configure at least two publishers")
        hosts = {(item.rule.scheme, item.rule.host) for item in self.publishers}
        if len(hosts) != len(self.publishers):
            raise ValueError("configure one publisher entry per origin")
        for item in self.publishers:
            if not item.publisher.strip() or item.rule not in self.policy.allowed_origins:
                raise ValueError("each publisher needs a name and a rule in the source policy")
        for index in self.indexes:
            if (
                normalize_url(index.endpoint) != index.endpoint
                or urlsplit(index.endpoint).query
                or not self.policy.permits(index.endpoint)
                or self.publisher_for(index.endpoint) is not None
                or not 1 <= index.max_results <= MAX_RESULTS_PER_INDEX
            ):
                raise ValueError(
                    "index must be in policy, outside publisher paths, with bounded results"
                )

    def validate_public(self) -> None:
        urls = [index.endpoint for index in self.indexes]
        for item in self.publishers:
            rule = item.rule
            if rule.port is not None:
                raise ValueError("public publisher rules must use the default HTTPS port")
            urls.append(f"{rule.scheme}://{rule.host}/")
        if not all(is_public_external_url(url) for url in urls):
            raise ValueError("public cross-domain origins must be normalized public HTTPS URLs")

    def publisher_for(self, url: str) -> str | None:
        if urlsplit(url).query:
            return None
        return next((item.publisher for item in self.publishers if item.rule.permits(url)), None)

    def permits_search(self, url: str) -> bool:
        return any(url.partition("?")[0] == index.endpoint for index in self.indexes)

    def queries(self, seed: ArtifactVersion) -> tuple[str, ...]:
        title = seed.title or ""
        lead = seed.text[:LEAD_CHARS]
        headline_terms = list(
            dict.fromkeys(word for word in terms(title) if len(word) <= MAX_WORD_CHARS)
        )
        lead_terms = list(
            dict.fromkeys(word for word in terms(lead) if len(word) <= MAX_WORD_CHARS)
        )
        year = _YEAR.search(title) or _YEAR.search(lead)
        first = list(dict.fromkeys([*headline_terms, *lead_terms]))[:QUERY_WORDS]
        if len(first) < 2:
            return ()
        anchors = list(dict.fromkeys([*first[:2], (headline_terms[:QUERY_WORDS] or first)[-1]]))
        specific_lead_terms = sorted(lead_terms, key=len, reverse=True)
        follow_up = [
            *anchors,
            *(word for word in specific_lead_terms if word not in first and word not in anchors),
        ][:QUERY_WORDS]
        queries = [" ".join([*first, *([year[0]] if year else [])])]
        if len(follow_up) > len(anchors) or year:
            # The year in the seed can itself be wrong. Try without it when coverage is thin.
            queries.append(" ".join(follow_up if len(follow_up) > len(anchors) else first))
        return tuple(queries[: self.max_rounds])

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        queries = self.queries(context.seed)
        return await self.search(context, queries[0]) if queries else []

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        candidates: dict[str, tuple[float, Candidate]] = {}
        for index in self.indexes:
            if context.discovery_requests_left <= 0:
                break
            url = index.url(query)
            body = await context.fetch(url, accept=JSON_TYPES)
            if body is None:
                continue
            try:
                found = index.parse(body, url, strict=True)
            except ValueError:
                context.note_unavailable(url, "search index returned an unexpected result format")
                continue
            for candidate in found:
                score = relevance(
                    context.vocabulary, f"{candidate.hint} {url_words(candidate.url)}"
                )
                previous = candidates.get(candidate.url)
                if previous is None or score > previous[0]:
                    # Keep the query, hint and timestamp from the same result.
                    candidates[candidate.url] = (score, candidate)
        return [candidate for _, candidate in candidates.values()]

    def has_coverage(self, run: InvestigationRunResult, vocabulary: frozenset[str]) -> bool:
        """Check whether collection supplied outside text relevant enough to stop discovery."""
        seed = run.artifacts[0]
        seed_publisher = self.publisher_for(seed.source_url)
        seed_day = _day(seed.declared_published_at)
        seed_text = {seed.passage_text(passage) for passage in seed.passages}
        copies = {
            version_id
            for overlap in source_overlap(run)
            if seed.version_id in overlap.version_ids
            and overlap.kind in ("identical_text", "canonical_target")
            for version_id in overlap.version_ids
        }
        complete = {
            item.artifact_version_id
            for item in run.acquisitions
            if item.extraction_status is ExtractionStatus.EXTRACTED
        }
        for artifact in run.artifacts:
            publisher = self.publisher_for(artifact.source_url)
            if publisher is None or publisher == seed_publisher:
                continue
            if artifact.version_id in copies or artifact.version_id not in complete:
                continue
            day = _day(artifact.declared_published_at)
            if seed_day is not None and (day is None or day >= seed_day):
                continue
            for passage in artifact.passages:
                text = artifact.passage_text(passage)
                if (
                    len(text) >= MIN_PASSAGE_CHARS
                    and text not in seed_text
                    and len(vocabulary.intersection(terms(text))) >= MIN_MATCHING_TERMS
                    and relevance(vocabulary, text) >= MIN_DISCOVERY_RELEVANCE
                ):
                    return True
        return False


@dataclass(frozen=True)
class SourceOverlap:
    kind: str
    version_ids: tuple[str, ...]
    url: str | None = None


def source_overlap(run: InvestigationRunResult) -> tuple[SourceOverlap, ...]:
    """Review leads from observed text and links. Absence of a match says nothing about origin."""
    text: dict[str, set[str]] = defaultdict(set)
    canonical: dict[str, set[str]] = defaultdict(set)
    cited: dict[str, set[str]] = defaultdict(set)
    for artifact in run.artifacts:
        text[artifact.text_digest].add(artifact.version_id)
        canonical[artifact.source_url].add(artifact.version_id)
        metadata = run.document_metadata_for(artifact)
        if metadata and metadata.canonical_url:
            canonical[metadata.canonical_url].add(artifact.version_id)
    for acquisition in run.acquisitions:
        if acquisition.artifact_version_id is None or acquisition.final_url is None:
            continue
        for link in acquisition.outgoing_links:
            if (
                link.span is not None
                and origin_of(link.url) != origin_of(acquisition.final_url)
                and urlsplit(link.url).path not in ("", "/")
            ):
                cited[link.url].add(acquisition.artifact_version_id)

    def groups(kind: str, matches: dict[str, set[str]]) -> Iterable[SourceOverlap]:
        return (
            SourceOverlap(kind, tuple(sorted(ids)), None if kind == "identical_text" else key)
            for key, ids in sorted(matches.items())
            if len(ids) > 1
        )

    shared = (
        SourceOverlap("shared_passage", (rel.source_version_id, rel.target_version_id))
        for rel in run.relationships
        if rel.relationship_type is RelationshipType.SHARED_TEXT
    )
    return (
        *groups("identical_text", text),
        *groups("canonical_target", canonical),
        *groups("common_outbound_link", cited),
        *shared,
    )
