"""Reproducible retrieval evaluation: P@k, Recall@k, nDCG@k, relationship typing and telemetry."""

import math
import os
import platform
import time
import tracemalloc
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import numpy as np

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    sha256_digest,
)


class CandidateLabel(StrEnum):
    """Ground-truth relationship role for a candidate artifact in an event family."""

    SYNDICATION = "syndication"
    PARAPHRASE = "paraphrase"
    CROSS_LANGUAGE = "cross_language"
    DENIAL = "denial"
    SAME_TOPIC_OTHER_CLAIM = "same_topic_other_claim"
    OLD_YEAR_OR_PLACE = "old_year_or_place"
    UNRELATED = "unrelated"


POSITIVE_LABELS = frozenset(
    {
        CandidateLabel.SYNDICATION,
        CandidateLabel.PARAPHRASE,
        CandidateLabel.CROSS_LANGUAGE,
    }
)

EXPECTED_RELATIONSHIP_TYPE: dict[CandidateLabel, RelationshipType | None] = {
    CandidateLabel.SYNDICATION: RelationshipType.SAME_ASSERTION,
    CandidateLabel.PARAPHRASE: RelationshipType.SAME_ASSERTION,
    CandidateLabel.CROSS_LANGUAGE: RelationshipType.SAME_ASSERTION,
    CandidateLabel.DENIAL: RelationshipType.OPPOSING_STANCE,
    CandidateLabel.SAME_TOPIC_OTHER_CLAIM: RelationshipType.TOPICAL_SIMILARITY,
    CandidateLabel.OLD_YEAR_OR_PLACE: RelationshipType.TOPICAL_SIMILARITY,
    CandidateLabel.UNRELATED: None,
}


class RetrieverLike(Protocol):
    """Minimal protocol required by the evaluation runner."""

    @property
    def method(self) -> MethodRef: ...

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]: ...


@dataclass(frozen=True, slots=True)
class EventFamilyCase:
    """One held-out or development event family with seed, candidates and labels."""

    family_id: str
    seed: ArtifactVersion
    candidates: tuple[ArtifactVersion, ...]
    labels: dict[str, CandidateLabel]

    @property
    def artifacts(self) -> tuple[ArtifactVersion, ...]:
        """Ordered sequence ``(seed, *candidates)`` passed to ``retriever.related``."""
        return (self.seed, *self.candidates)


@dataclass(frozen=True, slots=True)
class FamilyEvaluation:
    """Measured retrieval metrics, relationship-type accuracy, raw rankings and false links."""

    family_id: str
    precision_at_k: float
    recall_at_k: float
    ndcg_at_k: float
    hits_at_k: int
    total_positives: int
    paraphrase_or_cross_lang_hits: int
    type_matches_at_k: int
    false_links_at_k: tuple[tuple[str, CandidateLabel, float], ...]
    raw_ranking: tuple[tuple[str, float, str], ...]
    latency_ms: float


@dataclass(frozen=True, slots=True)
class BenchmarkReport:
    """Complete reproducible run record across a set of held-out event families."""

    method: MethodRef
    k: int
    corpus_digest: str
    machine: dict[str, str | int]
    peak_memory_mib: float
    latency_p50_ms: float
    latency_p95_ms: float
    mean_precision_at_k: float
    mean_recall_at_k: float
    mean_ndcg_at_k: float
    total_hits: int
    total_positives: int
    families: tuple[FamilyEvaluation, ...]


def _ndcg_at_k(relevances: Sequence[int], total_positives: int, k: int) -> float:
    if total_positives == 0:
        return 1.0 if not any(relevances[:k]) else 0.0
    dcg = sum(rel / math.log2(idx + 2) for idx, rel in enumerate(relevances[:k]) if rel > 0)
    ideal_hits = min(k, total_positives)
    idcg = sum(1.0 / math.log2(idx + 2) for idx in range(ideal_hits))
    return dcg / idcg if idcg > 0 else 0.0


def _is_positive_hit(
    label: CandidateLabel,
    rel_type: RelationshipType,
    emits_typed_stances: bool,
) -> bool:
    """True when ``rel_type`` is a valid positive hit for ``label``."""
    if label not in POSITIVE_LABELS:
        return False
    if emits_typed_stances:
        return rel_type is RelationshipType.SAME_ASSERTION
    return rel_type in (RelationshipType.TOPICAL_SIMILARITY, RelationshipType.SAME_ASSERTION)


def evaluate_family(
    retriever: RetrieverLike,
    case: EventFamilyCase,
    *,
    k: int = 5,
) -> FamilyEvaluation:
    """Run ``retriever`` on one ``EventFamilyCase`` and compute @k metrics and controls."""
    expected_method = retriever.method
    t0 = time.perf_counter()
    relationships = tuple(retriever.related(case.artifacts))
    latency_ms = (time.perf_counter() - t0) * 1000.0

    for rel in relationships:
        if rel.method != expected_method:
            raise ValueError(
                f"Provider method {expected_method} does not match relationship method {rel.method}"
            )

    emits_typed_stances = any(
        rel.relationship_type in (RelationshipType.SAME_ASSERTION, RelationshipType.OPPOSING_STANCE)
        for rel in relationships
    )

    top_k = relationships[:k]
    total_positives = sum(1 for label in case.labels.values() if label in POSITIVE_LABELS)

    relevances: list[int] = []
    false_links: list[tuple[str, CandidateLabel, float]] = []
    para_or_xlang = 0
    type_matches = 0

    for rel in top_k:
        label = case.labels.get(rel.target_version_id, CandidateLabel.UNRELATED)
        if EXPECTED_RELATIONSHIP_TYPE.get(label) == rel.relationship_type:
            type_matches += 1

        if _is_positive_hit(label, rel.relationship_type, emits_typed_stances):
            relevances.append(1)
            if label in (CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE):
                para_or_xlang += 1
        else:
            relevances.append(0)
            false_links.append((rel.target_version_id, label, rel.score))

    hits = sum(relevances)
    precision = hits / k if k > 0 else 0.0
    recall = hits / total_positives if total_positives > 0 else (1.0 if not top_k else 0.0)
    ndcg = _ndcg_at_k(relevances, total_positives, k)

    raw_ranking = tuple(
        (rel.target_version_id, rel.score, str(rel.relationship_type)) for rel in relationships
    )
    return FamilyEvaluation(
        family_id=case.family_id,
        precision_at_k=round(precision, 4),
        recall_at_k=round(recall, 4),
        ndcg_at_k=round(ndcg, 4),
        hits_at_k=hits,
        total_positives=total_positives,
        paraphrase_or_cross_lang_hits=para_or_xlang,
        type_matches_at_k=type_matches,
        false_links_at_k=tuple(false_links),
        raw_ranking=raw_ranking,
        latency_ms=round(latency_ms, 3),
    )


def evaluate_benchmark(
    retriever: RetrieverLike,
    cases: Sequence[EventFamilyCase],
    *,
    k: int = 5,
) -> BenchmarkReport:
    """Evaluate ``retriever`` across held-out ``cases`` with memory and latency telemetry."""
    if not cases:
        raise ValueError("cases must not be empty")

    manifest_material = "|".join(
        f"{case.family_id}:{art.version_id}:{art.text_digest}"
        for case in cases
        for art in case.artifacts
    )
    corpus_digest = sha256_digest(manifest_material.encode("utf-8"))

    tracemalloc.start()
    try:
        family_results = tuple(evaluate_family(retriever, case, k=k) for case in cases)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    latencies = [res.latency_ms for res in family_results]
    answerable = [res for res in family_results if res.total_positives > 0]

    mean_p = float(np.mean([res.precision_at_k for res in family_results]))
    mean_r = float(np.mean([res.recall_at_k for res in answerable])) if answerable else 0.0
    mean_ndcg = float(np.mean([res.ndcg_at_k for res in family_results]))

    return BenchmarkReport(
        method=retriever.method,
        k=k,
        corpus_digest=corpus_digest,
        machine={
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count() or 1,
        },
        peak_memory_mib=round(peak_bytes / (1024 * 1024), 4),
        latency_p50_ms=round(float(np.percentile(latencies, 50)), 3),
        latency_p95_ms=round(float(np.percentile(latencies, 95)), 3),
        mean_precision_at_k=round(mean_p, 4),
        mean_recall_at_k=round(mean_r, 4),
        mean_ndcg_at_k=round(mean_ndcg, 4),
        total_hits=sum(res.hits_at_k for res in answerable),
        total_positives=sum(res.total_positives for res in answerable),
        families=family_results,
    )
