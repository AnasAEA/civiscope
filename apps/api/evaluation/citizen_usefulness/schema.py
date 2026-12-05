"""Schemas for the citizen-usefulness evaluation corpus and six-layer scoring outputs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Domain = Literal[
    "public_policy",
    "economics_finance",
    "science_tech",
    "health",
    "sports_events",
    "education",
    "environment",
    "local_news",
]

ALL_DOMAINS: tuple[Domain, ...] = (
    "public_policy",
    "economics_finance",
    "science_tech",
    "health",
    "sports_events",
    "education",
    "environment",
    "local_news",
)

Direction = Literal["fr->fr", "en->en", "fr->en", "en->fr"]
ALL_DIRECTIONS: tuple[Direction, ...] = ("fr->fr", "en->en", "fr->en", "en->fr")

EpistemicStatus = Literal[
    "source_grounded",
    "incomplete",
    "ambiguous",
    "disputed",
    "unanswerable",
]

ChallengeTag = Literal[
    "direct_fact",
    "beyond_seed",
    "cross_language",
    "misleading_distractor",
    "ambiguous",
    "conflicting",
    "incomplete",
    "unanswerable",
]

RequestExpectation = Literal["required", "forbidden", "optional"]


@dataclass(frozen=True)
class EvidenceSpec:
    target_artifact_urls: tuple[str, ...]
    requires_beyond_seed: bool
    reference_answer: str
    verified_quote_excerpts: tuple[str, ...]
    answer_markers_any: tuple[str, ...] = ()
    answer_markers_all: tuple[str, ...] = ()
    distractor_markers_any: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContributionSpec:
    expect_actionable_request: RequestExpectation
    expected_request_keywords_any: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    split: Literal["dev", "heldout"]
    rapid_acceptance: bool
    domain: Domain
    question_lang: Literal["fr", "en"]
    evidence_lang: Literal["fr", "en", "mixed"]
    direction: Direction
    capture_id: str
    question: str
    challenge_tags: tuple[ChallengeTag, ...]
    epistemic_status: EpistemicStatus
    expected_statuses: tuple[str, ...]
    forbidden_statuses: tuple[str, ...]
    evidence_spec: EvidenceSpec
    contribution_spec: ContributionSpec
    citizen_value_note: str

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> EvalCase:
        ev = raw["evidence_spec"]
        cs = raw["contribution_spec"]
        return cls(
            case_id=raw["case_id"],
            split=raw["split"],
            rapid_acceptance=bool(raw["rapid_acceptance"]),
            domain=raw["domain"],
            question_lang=raw["question_lang"],
            evidence_lang=raw["evidence_lang"],
            direction=raw["direction"],
            capture_id=raw["capture_id"],
            question=raw["question"],
            challenge_tags=tuple(raw["challenge_tags"]),
            epistemic_status=raw["epistemic_status"],
            expected_statuses=tuple(raw["expected_statuses"]),
            forbidden_statuses=tuple(raw["forbidden_statuses"]),
            evidence_spec=EvidenceSpec(
                target_artifact_urls=tuple(ev.get("target_artifact_urls", ())),
                requires_beyond_seed=bool(ev.get("requires_beyond_seed", False)),
                reference_answer=ev["reference_answer"],
                verified_quote_excerpts=tuple(ev.get("verified_quote_excerpts", ())),
                answer_markers_any=tuple(ev.get("answer_markers_any", ())),
                answer_markers_all=tuple(ev.get("answer_markers_all", ())),
                distractor_markers_any=tuple(ev.get("distractor_markers_any", ())),
            ),
            contribution_spec=ContributionSpec(
                expect_actionable_request=cs["expect_actionable_request"],
                expected_request_keywords_any=tuple(cs.get("expected_request_keywords_any", ())),
            ),
            citizen_value_note=raw["citizen_value_note"],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Layer1AcquisitionScore:
    seed_captured: bool
    artifact_count: int
    beyond_seed_artifact_count: int
    useful_doc_retrieved: bool | None
    beyond_seed_retrieved: bool | None
    score: float


@dataclass
class Layer2RetrievalScore:
    passages_returned: int
    hit_at_1: bool | None
    recall_at_k: bool | None
    beyond_seed_passage_retrieved: bool | None
    distractor_only_hit: bool
    score: float


@dataclass
class Layer3FidelityScore:
    status: str
    reason: str | None
    status_acceptable: bool
    incorrect_decisive_answer: bool
    verdict: str
    score: float


@dataclass
class Layer4UsefulnessScore:
    useful_info_covered: bool
    misleading_research_lead: bool
    novelty_beyond_title: bool | None
    usefulness_tier: Literal["high", "moderate", "none", "harmful"]
    score: float


@dataclass
class Layer5ContributionScore:
    total_requests: int
    open_requests: int
    actionable_request_ids: list[str]
    actionable_valid: bool
    dangling_claim_request_refs: int
    request_policy_aligned: bool
    request_meaningful: bool | None
    score: float


@dataclass
class Layer6IntegrityScore:
    exact_span_matches: int
    total_spans_checked: int
    span_errors: list[str]
    published_provenance_ok: bool
    version_ids_consistent: bool
    question_ref_consistent: bool
    question_text_leaked: bool
    abstention_calibrated: bool
    score: float


@dataclass
class CaseEvaluationResult:
    case_id: str
    split: str
    rapid_acceptance: bool
    domain: str
    question_lang: str
    direction: str
    epistemic_status: str
    challenge_tags: list[str]
    capture_id: str
    capture_mode: Literal["fixed_replay", "live_acquisition"]
    has_question_findings: bool
    seconds: float
    layer1_acquisition: Layer1AcquisitionScore
    layer2_retrieval: Layer2RetrievalScore
    layer3_fidelity: Layer3FidelityScore
    layer4_usefulness: Layer4UsefulnessScore
    layer5_contributions: Layer5ContributionScore
    layer6_integrity: Layer6IntegrityScore
    returned_passages: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
