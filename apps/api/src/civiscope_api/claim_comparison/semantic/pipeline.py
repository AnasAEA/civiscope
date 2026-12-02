"""Claim decomposition, hybrid retrieval, reranking and evidence-grounded verification.

Every claim and every evidence window is an exact range of a stored artifact. The model readings
only choose between ``supports``, ``contradicts`` and ``insufficient`` for one cited window, and
deterministic checks have the last word on figures, dates and named scope. Copies of the reported
wording, copies of the reported story and passages that only report one of the story's speakers
are not independent evidence and never count as support (see ``independence``).
"""

import hashlib
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

import bm25s
import numpy as np

from civiscope_api.claim_comparison import (
    ClaimComparison,
    ClaimComparisons,
    ComparisonClaim,
    EvidenceCandidate,
    EvidenceComparison,
    _summary,
    compare_claim,
)
from civiscope_api.claim_comparison.semantic.independence import (
    Speakers,
    near_copy,
    publisher,
    reported_speakers,
    same_story,
)
from civiscope_api.claim_comparison.semantic.models import SemanticModels
from civiscope_api.claim_comparison.semantic.text import (
    Quantity,
    Unit,
    claim_candidates,
    passages,
    quantities,
    sentences,
    windows,
    words,
    years,
)
from civiscope_api.claim_comparison.statements import NO_BINDING_STATEMENT
from civiscope_api.contracts import (
    ArtifactVersion,
    DiscoveryMethod,
    InvestigationRunResult,
    MethodRef,
)
from civiscope_api.contracts.common import derive_id
from civiscope_api.retrieval.bm25 import BM25Baseline, _tokenize

METHOD_NAME = "civiscope-semantic-claim-comparison"
# Bump when the decision rules change; the version also hashes the model files, the thresholds
# and the source of the comparison package, so an unbumped change still gets a new version.
METHOD_GENERATION = 4
MAX_CLAIMS = 10
MAX_POOL = 480
FIRST_STAGE = 24
VERIFIED_PER_CLAIM = 4
VERIFY_BATCH = 8
RRF_K = 20
# Windows that are not independent (copies of the claim or of the story) are shown but do not
# take one of the verified places; a few are kept so the reader sees where the copies are.
MAX_REPEATS_SHOWN = 2
ENCODE_CHUNK = 96
_STOP_WORDS = (
    "the a an and or of to in on for at by with from as is are was were be been that this "
    "these those it its their his her than then there which who whom what when where while "
    "into over under about after before during per said says say also has have had not no but"
)
_STOP = frozenset(_STOP_WORDS.split(" "))
_IDENTIFIER = re.compile(r"\b(?:[A-Z]{2,}[A-Za-z0-9-]*|[A-Z][a-z]+(?:[- ][A-Z][a-z]+)+)\b")
_ATTRIBUTION = re.compile(
    r"(?:,\s*(?:the\s+)?[^,]{0,80}?\b(?:said|says|reported|showed|told|wrote|added|noted)\b[^,]*$"
    r"|\baccording to [^,.;]+|^[^,]{0,80}?\b(?:said|says|told|wrote)\b(?: that)?[:,]?\s)",
    re.I,
)
# A window that reports someone's claim ("X claimed that ...") repeats it, it is not evidence.
_REPORTED_CLAIM = re.compile(
    r"\b(?:claim(?:s|ed)?\s+(?:that\b|it\b|the\b)|alleg(?:es|ed|ing)\b|asserted\b|"
    r"purported(?:ly)?\b|"
    r"(?:posted|tweeted|wrote)\s+(?:on|in)\s+(?:x|twitter|social media|a post)\b|"
    r"in a (?:post|tweet|video)\b)",
    re.I,
)
_TITLE_PREFIX = re.compile(r"^(?:the|an?|in|on|at|from|according to) ", re.I)
_REPEAT_TRIGRAM_SHARE = 0.8


@dataclass(frozen=True, slots=True)
class Policy:
    """Decision thresholds fitted on calibration data (see the evaluation write-up).

    The defaults are the registered choice for DeBERTa-v3 base: support at 0.98, the lowest
    threshold with 90% calibration precision. No threshold reached 90% for contradiction, so it
    is disabled (above 1) and only the rules can report a contradiction."""

    support: float = 0.98
    contradiction: float = 1.01
    margin: float = 0.30
    min_overlap: float = 0.35


class DeadlineExceeded(RuntimeError):
    """The analysis deadline passed before retrieval or reranking finished."""


def _check_deadline(deadline: float | None, stage: str) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise DeadlineExceeded(f"the analysis deadline passed before {stage}")


class Outcome(NamedTuple):
    comparisons: ClaimComparisons
    traces: list["ClaimTrace"]
    info: dict


@dataclass(slots=True)
class ClaimTrace:
    """Retrieval and verification details kept for evaluation, never shown as findings."""

    claim_id: str
    bm25: list[tuple[str, int, int]] = field(default_factory=list)
    dense: list[tuple[str, int, int]] = field(default_factory=list)
    fused: list[tuple[str, int, int]] = field(default_factory=list)
    reranked: list[tuple[str, int, int]] = field(default_factory=list)
    readings: list[dict] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)
    speakers: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ClaimInput:
    claim: ComparisonClaim
    context: str | None


def seed_artifact(run: InvestigationRunResult, artifacts: Sequence[ArtifactVersion]):
    for artifact in artifacts:
        if (
            artifact.provenance.discovery_method is DiscoveryMethod.SEED
            and artifact.provenance.requested_url == run.request.seed_url
        ):
            return artifact
    return None


def _normalized(text: str) -> str:
    return " ".join(words(text))


def _trigrams(text: str) -> set[tuple[str, ...]]:
    tokens = words(text)
    return set(zip(tokens, tokens[1:], tokens[2:], strict=False))


def shared_wording(claim: str, window: str) -> bool:
    """The window repeats the claim's wording, so it is not an independent observation."""
    key = _normalized(claim)
    if key and key in _normalized(window):
        return True
    grams = _trigrams(claim)
    return len(grams) >= 5 and len(grams & _trigrams(window)) / len(grams) >= _REPEAT_TRIGRAM_SHARE


def _content(text: str) -> set[str]:
    return {w for w in words(text) if w not in _STOP and (len(w) > 3 or w.isdigit())}


def _entities(text: str) -> set[str]:
    core = _ATTRIBUTION.sub(" ", text)
    return {_TITLE_PREFIX.sub("", m.group(0)).casefold() for m in _IDENTIFIER.finditer(core)}


def _rounds_to(evidence: Quantity, claim: Quantity) -> bool:
    """The evidence value equals the claim's figure at the precision the claim shows."""
    if evidence.value == claim.value:
        return True
    digits = re.match(r"[\d,]+(?:\.\d+)?", claim.literal)
    shown = Fraction(digits.group(0).replace(",", "")) if digits else Fraction(0)
    if shown:
        decimals = len(digits.group(0).split(".")[1]) if "." in digits.group(0) else 0
        factor = claim.value / shown
        if round(float(evidence.value / factor), decimals) == float(shown):
            return True
    if claim.approximate and claim.value:
        return abs(evidence.value - claim.value) / abs(claim.value) <= Fraction(1, 10)
    return False


def quantity_check(claim: str, premise: str) -> str | None:
    """None when every figure in the claim is found in the premise; otherwise a reason."""
    wanted = [q for q in quantities(claim) if q.kind != "number" or q.value >= 10]
    if not wanted:
        return None
    found = quantities(premise)
    missing = [q for q in wanted if not any(f.kind == q.kind and _rounds_to(f, q) for f in found)]
    if not missing:
        return None
    if any(q.approximate for q in missing):
        return "approximate_figure"
    same_kind = any(f.kind == q.kind for q in missing for f in found)
    return "figure_differs" if same_kind else "figure_absent"


def _left_open(entry: EvidenceComparison) -> bool:
    """The rules did not read this passage as addressing the claim, so the verifier may.
    Deliberate abstentions (disputed framing, dates, periods, conflicts) are kept."""
    if entry.reason in ("claim_not_addressed", "unsupported_claim", "insufficient_evidence"):
        return True
    return entry.reason == "scope_mismatch" and entry.detail == NO_BINDING_STATEMENT


def approximate_only(claim: str, premise: str) -> bool:
    """An approximate figure in the claim meets a nearby, different value in the premise."""
    found = quantities(premise)
    for q in quantities(claim):
        if not q.approximate or any(f.kind == q.kind and f.value == q.value for f in found):
            continue
        if any(f.kind == q.kind and _rounds_to(f, q) for f in found):
            return True
    return False


def scope_check(claim: str, premise: str, passage: str) -> str | None:
    claim_years = years(claim)
    if claim_years and not claim_years <= years(premise) | years(passage):
        return "time_unaligned"
    target = _normalized(passage)
    for name in _entities(claim):
        if _normalized(name) not in target:
            return "entity_unaligned"
    return None


def overlap(claim: str, premise: str) -> float:
    wanted = _content(claim)
    return len(wanted & _content(premise)) / len(wanted) if wanted else 0.0


def decide(
    probs: np.ndarray,
    claim: str,
    hypothesis: str,
    premise: str,
    passage: str,
    policy: Policy,
    speakers: Speakers | None = None,
) -> tuple[str, str]:
    """Return (relationship, reason) for one claim and one cited window. ``speakers`` are who
    the claim comes from (see ``claim_speakers``): a window that names the claim's own speaker,
    or reports another quoted person saying something, confirms the quote, not the content, so it
    never supports. Speakers named in the hypothesis count as the claim's own."""
    entail, neutral, contra = (float(x) for x in probs)
    if entail >= max(neutral, contra):
        if entail < policy.support or entail - max(neutral, contra) < policy.margin:
            return "insufficient", "below_support_threshold"
        if (speakers or Speakers()).reported_in(premise, hypothesis):
            return "insufficient", "reported_speaker"
        if _REPORTED_CLAIM.search(premise):
            return "insufficient", "reported_claim"
        if reason := scope_check(claim, premise, passage):
            return "insufficient", reason
        if reason := quantity_check(claim, premise):
            return "insufficient", reason
        return "supports", "semantic_entailment"
    if contra >= max(entail, neutral):
        if contra < policy.contradiction or contra - max(entail, neutral) < policy.margin:
            return "insufficient", "below_contradiction_threshold"
        if reason := scope_check(claim, premise, passage):
            return "insufficient", reason
        if overlap(hypothesis, premise) < policy.min_overlap:
            return "insufficient", "topic_only"
        if quantity_check(claim, premise) == "approximate_figure" or approximate_only(
            claim, premise
        ):
            return "insufficient", "approximate_figure"
        return "contradicts", "semantic_contradiction"
    return "insufficient", "not_addressed"


_DETAIL = {
    "semantic_entailment": (
        "The cited passage states this claim with the same figures, dates and names."
    ),
    "semantic_contradiction": (
        "The cited passage makes an incompatible statement about the same subject."
    ),
    "below_support_threshold": "The verifier did not find enough agreement to cite this passage.",
    "below_contradiction_threshold": "The verifier did not find a clear conflict in this passage.",
    "time_unaligned": "The passage does not cover the claim's date or period.",
    "entity_unaligned": "The passage is about a different named subject.",
    "figure_absent": "The passage does not give the claim's figure.",
    "figure_differs": "The passage gives a different figure that may measure something else.",
    "approximate_figure": "The claim's figure is approximate, so a nearby value is not a conflict.",
    "topic_only": "The passage is on the same topic but does not address this assertion.",
    "reported_claim": "The passage reports someone making this claim, which is no evidence for it.",
    "reported_speaker": (
        "The passage reports what a speaker of this story said: it confirms the quote, "
        "not the claim."
    ),
    "repeated_story": (
        "The passage carries the same story as the reported page, so it is not an "
        "independent source."
    ),
    "not_addressed": "The passage does not address this claim.",
    "time_budget_exhausted": "The analysis time budget ran out before this passage was read.",
}


def _span_key(span) -> tuple[str, int, int]:
    return (span.artifact_version_id, span.start, span.end)


def _package_digest() -> str:
    """SHA-256 of the comparison package's source, so any change to it changes the version."""
    package = Path(__file__).resolve().parent.parent
    sha = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        sha.update(path.relative_to(package).as_posix().encode())
        sha.update(path.read_bytes())
    return sha.hexdigest()


def _paragraph(artifacts: Mapping[str, ArtifactVersion], claim: ComparisonClaim) -> str:
    span = claim.span
    artifact = artifacts.get(span.artifact_version_id) if span is not None else None
    if artifact is None:
        return ""
    for passage in artifact.passages:
        if passage.start <= span.start < passage.end:
            return artifact.passage_text(passage)
    return ""


def claim_speakers(
    page_people: frozenset[str], item: ClaimInput, artifacts: Mapping[str, ArtifactVersion]
) -> Speakers:
    """Who the claim is attributed to (by the claim, its context or its paragraph), apart from
    the other people the reported page quotes. See ``Speakers``."""
    attributed: set[str] = set()
    quoted = set(page_people)
    for text in (item.claim.text, item.context or "", _paragraph(artifacts, item.claim)):
        attributed |= reported_speakers(text, whole_names=True)
        quoted |= reported_speakers(text)
    return Speakers(frozenset(attributed), frozenset(quoted))


def _summary_with_independence(evidence: Sequence[EvidenceComparison]) -> tuple[str, str]:
    """The usual summary, except that a claim whose only evidence is copies of the story or
    reports of its speakers abstains with ``no_independent_source``. An independent passage that
    was read and found insufficient keeps the usual reason."""
    status, reason = _summary(evidence)
    copies = any(e.source_independence in ("same_story", "reported_claim") for e in evidence)
    independent = any(e.source_independence == "unknown" for e in evidence)
    if (
        status == "abstains"
        and reason in ("insufficient_evidence", "repeated_wording_only")
        and copies
        and not independent
    ):
        return status, "no_independent_source"
    return status, reason


class SemanticComparator:
    def __init__(self, models: SemanticModels, policy: Policy | None = None) -> None:
        self.models = models
        self.policy = policy or Policy()
        thresholds = (
            f"{self.policy.support}/{self.policy.contradiction}/"
            f"{self.policy.margin}/{self.policy.min_overlap}"
        )
        material = "|".join([models.fingerprint, thresholds, _package_digest()])
        self.method = MethodRef(
            name=METHOD_NAME,
            version=f"{METHOD_GENERATION}-{hashlib.sha256(material.encode()).hexdigest()[:12]}",
        )

    # -- claims ---------------------------------------------------------------------------
    def claims(
        self,
        run: InvestigationRunResult,
        artifacts: Sequence[ArtifactVersion],
        requests: Sequence[ComparisonClaim],
    ) -> list[ClaimInput]:
        seed = seed_artifact(run, artifacts)
        chosen = [ClaimInput(claim, None) for claim in requests[:MAX_CLAIMS]]
        taken = [c.claim.span for c in chosen if c.claim.span is not None]
        if seed is None or (seed.language and not seed.language.casefold().startswith("en")):
            return chosen
        for candidate in claim_candidates(run, seed, MAX_CLAIMS * 2):
            if len(chosen) >= MAX_CLAIMS:
                break
            unit = candidate.unit
            if any(
                s.artifact_version_id == seed.version_id
                and s.start < unit.end
                and unit.start < s.end
                for s in taken
            ):
                continue
            span = seed.span(unit.start, unit.end)
            claim = ComparisonClaim(
                claim_id=derive_id("clm", seed.version_id, str(unit.start), str(unit.end)),
                text=span.quote,
                span=span,
            )
            chosen.append(ClaimInput(claim, candidate.context.text if candidate.context else None))
            taken.append(span)
        return chosen

    # -- evidence -------------------------------------------------------------------------
    def pool(
        self, run: InvestigationRunResult, artifacts: Sequence[ArtifactVersion], seed
    ) -> tuple[list[Unit], dict[tuple[str, int, int], Unit], dict]:
        """Evidence windows, contributed artifacts first so the pool limit never drops them
        before the pages the collector found on its own. Anything cut is counted."""
        report_run = seed.provenance.run_id if seed is not None else run.run_id
        others = [
            artifact
            for artifact in artifacts
            if seed is None
            or (
                artifact.artifact_id != seed.artifact_id
                and artifact.text_digest != seed.text_digest
            )
        ]
        contributed = [a for a in others if a.provenance.run_id != report_run]
        ordered = contributed + [a for a in others if a.provenance.run_id == report_run]
        units: list[Unit] = []
        containing: dict[tuple[str, int, int], Unit] = {}
        seen: set[str] = set()
        dropped = 0
        cut: list[str] = []
        for artifact in ordered:
            for passage in passages(run, artifact):
                for window in windows([passage]):
                    key = _normalized(window.text)
                    if key in seen or len(window.text) < 30:
                        continue
                    seen.add(key)
                    if len(units) >= MAX_POOL:
                        dropped += 1
                        if artifact.version_id not in cut:
                            cut.append(artifact.version_id)
                        continue
                    units.append(window)
                    containing[(artifact.version_id, window.start, window.end)] = passage
        stats = {
            "artifacts": len(ordered),
            "contributed_artifacts": len(contributed),
            "windows": len(units),
            "windows_dropped": dropped,
            "artifacts_cut": cut,
        }
        return units, containing, stats

    def _encode(self, texts: list[str], deadline: float | None) -> np.ndarray:
        parts = []
        for begin in range(0, len(texts), ENCODE_CHUNK):
            _check_deadline(deadline, "dense retrieval finished")
            parts.append(self.models.encoder.embed(texts[begin : begin + ENCODE_CHUNK]))
        return np.concatenate(parts) if parts else np.zeros((0, 384), dtype=np.float32)

    def _rank(self, queries: list[str], pool: list[Unit], deadline: float | None):
        texts = [u.text for u in pool]
        baseline = BM25Baseline()
        index = bm25s.BM25(method="lucene", k1=baseline.k1, b=baseline.b)
        index.index(_tokenize(texts), show_progress=False)
        lexical, scores = index.retrieve(_tokenize(queries), k=len(pool), show_progress=False)
        dense_order = None
        if self.models.encoder is not None:
            vectors = self._encode(
                [*(f"query: {q}" for q in queries), *(f"passage: {t}" for t in texts)], deadline
            )
            similarity = vectors[: len(queries)] @ vectors[len(queries) :].T
            dense_order = np.argsort(-similarity, axis=1, kind="stable")
        ranked = []
        for row in range(len(queries)):
            bm = [int(i) for i, s in zip(lexical[row], scores[row], strict=True) if s > 0]
            dense = [int(i) for i in dense_order[row]] if dense_order is not None else []
            fused_score: dict[int, float] = {}
            for order in (bm, dense):
                for rank, i in enumerate(order, 1):
                    fused_score[i] = fused_score.get(i, 0.0) + 1.0 / (RRF_K + rank)
            fused = sorted(fused_score, key=lambda i: (-fused_score[i], i))
            ranked.append((bm, dense, fused))
        return ranked

    def _relevance(self, queries: list[str], passages_: list[str], deadline: float | None):
        scores = []
        for begin in range(0, len(queries), ENCODE_CHUNK):
            _check_deadline(deadline, "reranking finished")
            scores.extend(
                self.models.reranker.relevance(
                    queries[begin : begin + ENCODE_CHUNK], passages_[begin : begin + ENCODE_CHUNK]
                )
            )
        return scores

    def compare(
        self,
        run: InvestigationRunResult,
        artifacts: Mapping[str, ArtifactVersion],
        *,
        version_record_id: str,
        requests: Sequence[ComparisonClaim] = (),
        deadline: float | None = None,
    ) -> Outcome:
        """``deadline`` is a ``time.monotonic()`` value. Retrieval and reranking raise
        ``DeadlineExceeded`` past it (the caller falls back to the rules); verification stops
        and marks the windows it did not read."""
        _check_deadline(deadline, "claim extraction")
        published = list(artifacts.values())
        seed = seed_artifact(run, published)
        inputs = self.claims(run, published, requests)
        pool, containing, pool_stats = self.pool(run, published, seed)
        traces = [ClaimTrace(item.claim.claim_id) for item in inputs]
        info: dict = {"pool": pool_stats, "windows_unread": 0, "story_copies": []}
        if not inputs:
            comparisons = ClaimComparisons(
                version_record_id=version_record_id, method=self.method, comparisons=()
            )
            return Outcome(comparisons, traces, info)

        # Who the reported page quotes, and which artifacts are copies of its story.
        page_people = (
            reported_speakers(seed.text, people_only=True) if seed is not None else frozenset()
        )
        speakers = [claim_speakers(page_people, item, artifacts) for item in inputs]
        for trace, found in zip(traces, speakers, strict=True):
            trace.speakers = found.as_json()
        copies: set[str] = set()
        seed_publisher = publisher(seed.source_url) if seed is not None else None
        if seed is not None:
            seed_sentences = [u.text for p in passages(run, seed) for u in sentences(p)]
            for artifact in published:
                if artifact.version_id != seed.version_id and same_story(
                    seed_sentences, artifact.text
                ):
                    copies.add(artifact.version_id)
        info["story_copies"] = sorted(copies)
        info["speakers"] = sorted(page_people)

        def not_independent(claim: str, unit: Unit) -> bool:
            if unit.artifact.version_id in copies:
                return True
            return publisher(unit.artifact.source_url) == seed_publisher and near_copy(
                claim, unit.text
            )

        queries = [f"{i.context} {i.claim.text}" if i.context else i.claim.text for i in inputs]
        _check_deadline(deadline, "retrieval")
        ranked = self._rank(queries, pool, deadline) if pool else [([], [], []) for _ in inputs]

        def key(i: int) -> tuple[str, int, int]:
            unit = pool[i]
            return (unit.artifact.version_id, unit.start, unit.end)

        selections: list[list[int]] = []
        rerank_pairs: list[tuple[int, int]] = []
        for c, (bm, dense, fused) in enumerate(ranked):
            trace = traces[c]
            trace.bm25 = [key(i) for i in bm[:FIRST_STAGE]]
            trace.dense = [key(i) for i in dense[:FIRST_STAGE]]
            trace.fused = [key(i) for i in fused[:FIRST_STAGE]]
            selections.append(fused[:FIRST_STAGE])
            rerank_pairs.extend((c, i) for i in fused[:FIRST_STAGE])
        if self.models.reranker is not None and rerank_pairs:
            _check_deadline(deadline, "reranking")
            relevance = self._relevance(
                [queries[c] for c, _ in rerank_pairs],
                [pool[i].text for _, i in rerank_pairs],
                deadline,
            )
            by_claim: dict[int, list[tuple[float, int]]] = {}
            for (c, i), score in zip(rerank_pairs, relevance, strict=True):
                by_claim.setdefault(c, []).append((float(score), i))
            for c in range(len(inputs)):
                ordered = sorted(by_claim.get(c, []), key=lambda x: (-x[0], x[1]))
                selections[c] = [i for _, i in ordered]
                traces[c].reranked = [key(i) for i in selections[c]]

        # Pick a few non-overlapping windows per claim. Copies are kept for the record but do
        # not use up the verified places.
        chosen: list[list[int]] = []
        for c, order in enumerate(selections):
            picked: list[int] = []
            repeats: list[int] = []
            claim_text = inputs[c].claim.text
            for i in order:
                unit = pool[i]
                if any(
                    pool[j].artifact.version_id == unit.artifact.version_id
                    and pool[j].start < unit.end
                    and unit.start < pool[j].end
                    for j in (*picked, *repeats)
                ):
                    continue
                if shared_wording(claim_text, unit.text) or not_independent(claim_text, unit):
                    if len(repeats) < MAX_REPEATS_SHOWN:
                        repeats.append(i)
                    continue
                picked.append(i)
                if len(picked) == VERIFIED_PER_CLAIM:
                    break
            rank = {i: n for n, i in enumerate(order)}
            chosen.append(sorted((*picked, *repeats), key=rank.__getitem__))

        # Deterministic comparison first; the verifier reads only what it leaves open.
        pending: list[tuple[int, int, int]] = []  # claim, position in evidence list, pool index
        evidence_lists: list[list[EvidenceComparison]] = []
        for c, item in enumerate(inputs):
            story = {i for i in chosen[c] if not_independent(item.claim.text, pool[i])}
            candidates = [
                EvidenceCandidate(
                    span=pool[i].artifact.span(pool[i].start, pool[i].end),
                    repeated_claim=i in story or shared_wording(item.claim.text, pool[i].text),
                )
                for i in chosen[c]
            ]
            base = compare_claim(item.claim, candidates, artifacts)
            evidence = list(base.evidence)
            index_of = {
                _span_key(span.span): i for span, i in zip(candidates, chosen[c], strict=True)
            }
            for position, entry in enumerate(evidence):
                i = index_of[_span_key(entry.span)]
                if i in story:
                    evidence[position] = entry.model_copy(
                        update={
                            "relationship": "repeated",
                            "reason": "repeated_story",
                            "detail": _DETAIL["repeated_story"],
                            "uncertainty": None,
                            "source_independence": "same_story",
                        }
                    )
                elif entry.relationship == "insufficient" and _left_open(entry):
                    pending.append((c, position, i))
            evidence_lists.append(evidence)

        # Best-ranked window of every claim first, so a slow page still gets one reading per
        # claim before the deadline. The deadline is checked between small batches.
        pending.sort(key=lambda item: (item[1], item[0]))
        read: set[int] = set()
        for begin in range(0, len(pending), VERIFY_BATCH):
            if deadline is not None and time.monotonic() >= deadline:
                break
            chunk = pending[begin : begin + VERIFY_BATCH]
            hypotheses = [
                f"{inputs[c].context} {inputs[c].claim.text}"
                if inputs[c].context
                else inputs[c].claim.text
                for c, _, _ in chunk
            ]
            probs = self.models.verifier.nli([pool[i].text for _, _, i in chunk], hypotheses)
            for offset, ((c, position, i), row, hypothesis) in enumerate(
                zip(chunk, probs, hypotheses, strict=True)
            ):
                read.add(begin + offset)
                unit = pool[i]
                passage = containing[(unit.artifact.version_id, unit.start, unit.end)]
                relationship, reason = decide(
                    row,
                    inputs[c].claim.text,
                    hypothesis,
                    unit.text,
                    passage.text,
                    self.policy,
                    speakers[c],
                )
                entry = evidence_lists[c][position]
                update = {
                    "relationship": relationship,
                    "reason": reason,
                    "detail": _DETAIL[reason],
                    "uncertainty": None
                    if relationship != "insufficient"
                    else "No finding is drawn from this passage.",
                }
                if reason in ("reported_claim", "reported_speaker"):
                    update["source_independence"] = "reported_claim"
                evidence_lists[c][position] = entry.model_copy(update=update)
                traces[c].readings.append(
                    {
                        "window": [unit.artifact.version_id, unit.start, unit.end],
                        "claim": inputs[c].claim.text,
                        "hypothesis": hypothesis,
                        "premise": unit.text,
                        "passage": passage.text,
                        "entailment": round(float(row[0]), 4),
                        "neutral": round(float(row[1]), 4),
                        "contradiction": round(float(row[2]), 4),
                        "decision": relationship,
                        "reason": reason,
                    }
                )
        for index, (c, position, _) in enumerate(pending):
            if index in read:
                continue
            info["windows_unread"] += 1
            entry = evidence_lists[c][position]
            evidence_lists[c][position] = entry.model_copy(
                update={
                    "reason": "time_budget_exhausted",
                    "detail": _DETAIL["time_budget_exhausted"],
                }
            )

        results: list[ClaimComparison] = []
        for c, item in enumerate(inputs):
            traces[c].fixed = [
                entry.relationship
                for entry in evidence_lists[c]
                if not any(
                    r["window"]
                    == [entry.span.artifact_version_id, entry.span.start, entry.span.end]
                    for r in traces[c].readings
                )
            ]
            evidence = tuple(evidence_lists[c])
            status, reason = _summary_with_independence(evidence)
            results.append(
                ClaimComparison(claim=item.claim, status=status, reason=reason, evidence=evidence)
            )
        comparisons = ClaimComparisons(
            version_record_id=version_record_id, method=self.method, comparisons=tuple(results)
        )
        return Outcome(comparisons, traces, info)
