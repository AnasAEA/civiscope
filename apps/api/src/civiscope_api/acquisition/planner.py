"""Restricted discovery planner that proposes follow-up index queries from an evidence gap.

The planner sees a small typed state derived from this run's seed and candidates, and can answer
with exactly two actions: search the already approved index with a text query, or stop. It never
supplies a URL, a host, a policy or a budget. The executor builds the request itself and sends it
through the same policy, boundary and discovery budget as every other discovery request.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Protocol
from urllib.parse import urlencode

from pydantic import Field, StringConstraints, TypeAdapter, ValidationError

from civiscope_api.acquisition.extract import parse_declared_date
from civiscope_api.acquisition.fetch import JSON_TYPES
from civiscope_api.acquisition.rank import relevance, terms
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext, FeedSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import DiscoveryMethod, SourcePolicy
from civiscope_api.contracts.common import ContractModel, ShortText, UtcDatetime

MAX_ROUNDS = 2
STRONGLY_RELATED = 0.5
ENOUGH_RELATED = 3
QUERY_TERMS = 4
# What PlannedSource hands the planner: the first seed terms and the start of each hint.
PLANNER_SEED_TERMS = 40
PLANNER_HINT_CHARACTERS = 300
# Source approvals bind these (hosted/approval.py). Bump one when its algorithm changes, even if
# every number above stays the same.
GAP_QUERY_PLANNER_REVISION = 1
PLANNED_SOURCE_REVISION = 1
# JsonSearchIndex.parse: what a response becomes. Bump with any change to it.
JSON_SEARCH_INDEX_REVISION = 1

Query = Annotated[str, StringConstraints(min_length=2, max_length=120, pattern=r"^[^\x00-\x1f]+$")]


class SearchIndexAction(ContractModel):
    action: Literal["search_index"] = "search_index"
    query: Query


class StopAction(ContractModel):
    action: Literal["stop"] = "stop"
    reason: ShortText


PlannerAction = Annotated[SearchIndexAction | StopAction, Field(discriminator="action")]
_ACTION = TypeAdapter(PlannerAction)


class GapCode(StrEnum):
    FEW_RELATED_CANDIDATES = "few_related_candidates"
    NO_EARLIER_DOCUMENT = "no_earlier_document"
    NONE = "none"


class EvidenceGap(ContractModel):
    code: GapCode
    detail: ShortText


class CandidateSummary(ContractModel):
    url: str
    method: DiscoveryMethod
    hint: str
    relevance: float
    declared_at: UtcDatetime | None = None


class PlannerState(ContractModel):
    """Everything a planner may see. No other case, no credentials, no configuration."""

    seed_title: str
    seed_terms: tuple[str, ...]
    seed_declared_at: UtcDatetime | None
    candidates: tuple[CandidateSummary, ...]
    gap: EvidenceGap
    previous_queries: tuple[str, ...]
    rounds_left: int


class Planner(Protocol):
    def propose(self, state: PlannerState) -> PlannerAction: ...


def parse_action(raw: str) -> PlannerAction:
    """Validate a model's raw output. Anything that is not exactly a permitted action means stop."""
    try:
        return _ACTION.validate_python(json.loads(raw), strict=True)
    except (ValueError, ValidationError):
        return StopAction(reason="planner output was not a permitted action")


def identify_gap(state_candidates: tuple[CandidateSummary, ...], seed_declared_at) -> EvidenceGap:
    related = [c for c in state_candidates if c.relevance >= STRONGLY_RELATED]
    if len(related) < ENOUGH_RELATED:
        return EvidenceGap(
            code=GapCode.FEW_RELATED_CANDIDATES,
            detail=f"Only {len(related)} candidate(s) strongly share the seed's vocabulary.",
        )
    if seed_declared_at is not None and not any(
        c.declared_at is not None and c.declared_at < seed_declared_at for c in related
    ):
        return EvidenceGap(
            code=GapCode.NO_EARLIER_DOCUMENT,
            detail="No related candidate declares a date earlier than the seed.",
        )
    return EvidenceGap(code=GapCode.NONE, detail="No gap this planner knows how to act on.")


@dataclass(frozen=True)
class GapQueryPlanner:
    """Deterministic rule-based planner: turns the gap into a query of unused seed terms."""

    def propose(self, state: PlannerState) -> PlannerAction:
        if state.rounds_left <= 0:
            return StopAction(reason="no planner rounds left")
        if state.gap.code is GapCode.NONE:
            return StopAction(reason="no actionable evidence gap")
        used = {term for query in state.previous_queries for term in terms(query)}
        fresh = [term for term in state.seed_terms if term not in used][:QUERY_TERMS]
        if len(fresh) < 2:
            return StopAction(reason="no unused seed terms to search with")
        return SearchIndexAction(query=" ".join(fresh))


@dataclass(frozen=True)
class JsonSearchIndex:
    """An approved keyword index that returns JSON. The endpoint is fixed; only the query varies."""

    endpoint: str
    query_param: str = "q"
    fixed_params: tuple[tuple[str, str], ...] = ()
    results_key: str = "results"
    link_key: str = "link"
    title_key: str = "title"
    summary_key: str = "description"
    date_key: str = "public_timestamp"
    max_results: int = 20

    def url(self, query: str) -> str:
        return f"{self.endpoint}?{urlencode([(self.query_param, query), *self.fixed_params])}"

    def parse(self, body: bytes, search_url: str, *, strict: bool = False) -> list[Candidate]:
        try:
            results = json.loads(body).get(self.results_key)
        except (ValueError, AttributeError, RecursionError):
            results = None
        if not isinstance(results, list):
            if strict:
                raise ValueError("search index did not return a result list")
            return []
        candidates = []
        for item in results[: self.max_results]:
            if not isinstance(item, dict):
                continue
            link = item.get(self.link_key)
            url = normalize_url(link, base=self.endpoint) if isinstance(link, str) else None
            if url is None:
                continue
            title, summary = item.get(self.title_key), item.get(self.summary_key)
            raw_stamp = item.get(self.date_key)
            stamp = None
            if isinstance(raw_stamp, str) and raw_stamp.isprintable():
                try:
                    datetime.fromisoformat(raw_stamp.strip())
                except ValueError:
                    pass
                else:
                    stamp = parse_declared_date(raw_stamp, f"index:{self.date_key}")
            candidates.append(
                Candidate(
                    url=url,
                    method=DiscoveryMethod.SEARCH_INDEX,
                    parent_url=search_url,
                    hint=" ".join(str(v)[:300] for v in (title, summary) if isinstance(v, str)),
                    index_timestamp=stamp,
                )
            )
        return candidates


@dataclass(frozen=True)
class PlannerStep:
    gap: EvidenceGap
    action: PlannerAction
    results: int


@dataclass
class PlannedSource:
    """Feed discovery first, then up to ``max_rounds`` planner-chosen searches of ``index``."""

    policy: SourcePolicy
    index: JsonSearchIndex
    planner: Planner
    max_rounds: int = MAX_ROUNDS
    steps: list[PlannerStep] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.policy.permits(self.index.endpoint):
            raise ValueError("the search index endpoint is outside the source policy")
        self.max_rounds = min(self.max_rounds, MAX_ROUNDS)

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        candidates = await FeedSource(self.policy).discover(context)
        seed = context.seed
        title_terms = list(dict.fromkeys(terms(seed.title or "")))
        ranked = title_terms + sorted(context.vocabulary - set(title_terms))
        declared = seed.declared_published_at.parsed if seed.declared_published_at else None
        queries: list[str] = []
        for round_number in range(self.max_rounds):
            summaries = tuple(
                CandidateSummary(
                    url=c.url,
                    method=c.method,
                    hint=c.hint[:PLANNER_HINT_CHARACTERS],
                    relevance=relevance(context.vocabulary, c.hint),
                    declared_at=c.declared_published_at.parsed if c.declared_published_at else None,
                )
                for c in candidates
                if self.policy.permits(c.url)
            )
            state = PlannerState(
                seed_title=seed.title or "",
                seed_terms=tuple(ranked[:PLANNER_SEED_TERMS]),
                seed_declared_at=declared,
                candidates=summaries,
                gap=identify_gap(summaries, declared),
                previous_queries=tuple(queries),
                rounds_left=self.max_rounds - round_number,
            )
            action = self.planner.propose(state)
            if not isinstance(action, SearchIndexAction):
                # Anything other than a validated search action ends planning.
                if not isinstance(action, StopAction):
                    action = StopAction(reason="planner returned an action that is not permitted")
                self.steps.append(PlannerStep(state.gap, action, 0))
                break
            queries.append(action.query)
            search_url = self.index.url(action.query)
            body = await context.fetch(search_url, accept=JSON_TYPES)
            found = self.index.parse(body, search_url) if body is not None else []
            self.steps.append(PlannerStep(state.gap, action, len(found)))
            candidates += found
        return candidates
