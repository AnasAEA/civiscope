"""Claim-level evidence assessment as a retrieval provider. Opt-in research prototype.

For each claim of the reported page, E5 finds candidate passages (conservative_dom content only)
and BGE-v2-m3 reranks the best ``pool_size`` (claim, passage) pairs to choose the pages to read.
Each chosen page then gets one verdict:

* a copy of the reported page (identical content passage or near-duplicate) states the same
  thing by observation, so no model is asked;
* otherwise the XNLI model reads the page's two most relevant (claim, passage) pairs, with the
  next passage as context and quotes of the claim masked.

The verdict becomes one relationship per page: ``same_assertion`` (the model read the page as
stating a claim too; never "the claim is true" or "the page is independent"), ``opposing_stance``
or ``topical_similarity``. Copies are always ``topical_similarity`` with a copy limitation: the
gap rules count any ``same_assertion`` page without an observed link as a corroboration
candidate, and a near-duplicate found by shingles has no observed link. Each relationship cites
the claim span and the decisive passage, plus the neighbouring passage the model read.

By default (``stance="off"``) no NLI runs: the ranking only, every page ``topical_similarity``.
``stance="research"`` is for the evaluation harnesses only. Its relationships carry a
research-only limitation and its method name says so, ``provider_for_mode`` never builds it, and
the worker refuses it (stance was chosen on development data and misses the 10 s budget).
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal

import numpy as np

from civiscope_api.acquisition.collector import observed_relationships
from civiscope_api.assessment.claims import Claim, extract_claims
from civiscope_api.assessment.independence import (
    content_passages,
    copy_groups,
    dependence_links,
)
from civiscope_api.assessment.reranker import BGE_RERANKER_REVISION, Quantization
from civiscope_api.assessment.stance import (
    MASK,
    XNLI_REVISION,
    Verdict,
    bounded_context,
    context_mismatches,
    decide,
    mask_claim_quotes,
)
from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    DiscoveryMethod,
    EvidenceSpan,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.retrieval import E5_SMALL_REVISION, IndexedChunk, chunk_artifacts
from civiscope_api.retrieval.chunking import resolve_seed_id

RANKER_LIMITATION = (
    "Ranked by claim-level model relevance (multilingual-e5-small, bge-reranker-v2-m3). A high "
    "score means the passage is about a claim of the reported page, not that it supports or "
    "contradicts it. Needs human review."
)
ASSESSOR_LIMITATION = (
    "Claim-level model suggestion (multilingual-e5-small, bge-reranker-v2-m3, mDeBERTa XNLI). "
    "same_assertion means the page states the claim too, which can be a copy; it never means the "
    "claim is true or that the page is independent. Needs human review."
)
RESEARCH_STANCE_LIMITATION = (
    "Research prototype: the support and contradiction labels were tuned on development data "
    "and are not validated. Never use them as findings."
)
StanceMode = Literal["off", "research"]
COPY_LIMITATION = (
    "The page repeats the reported page's text (identical or near-identical passages), so it "
    "states the same thing by copying. It is not a separate confirmation."
)
TYPE_OF_VERDICT = {
    "support": RelationshipType.SAME_ASSERTION,
    "contradict": RelationshipType.OPPOSING_STANCE,
    "insufficient": RelationshipType.TOPICAL_SIMILARITY,
}
NLI = Callable[[Sequence[tuple[str, str]]], np.ndarray]


@dataclass(frozen=True, slots=True)
class StanceOptions:
    bounded_context: bool = True
    mask_quotes: bool = True
    context_gates: bool = True
    copies_by_observation: bool = True
    pairs_per_page: int = 2
    # BGE page relevance below this: too far from every claim to judge, so no stance. 0.5 is
    # the sigmoid midpoint (logit 0), not a value fitted to our data.
    relevance_gate: float | None = None
    # "support" keeps contradictions: BGE scores most flat denials below 0.5.
    relevance_gate_scope: Literal["all", "support"] = "all"
    # A statement about another place or year cannot contradict the claim either.
    gate_contradictions: bool = False


# S9 in the 2026-11-29 report: the best stance design there, but chosen on the same families.
DEFAULT_OPTIONS = StanceOptions(
    relevance_gate=0.5, relevance_gate_scope="support", gate_contradictions=True
)


@dataclass(frozen=True, slots=True)
class PageVerdict:
    version_id: str
    verdict: Verdict
    basis: Literal["nli", "copy"]
    entailment: float
    contradiction: float
    claim_index: int
    chunk_index: int
    premise: str
    mismatches: tuple[str, ...]
    neighbour: EvidenceSpan | None


def seed_copies(
    artifacts: Sequence[ArtifactVersion],
    seed_id: str,
    structure: Sequence[ArtifactPassageStructure] | None,
) -> set[str]:
    """Pages that repeat the seed's content passages, directly or through another copy."""
    observed = observed_relationships([], {a.version_id: a for a in artifacts})
    links = dependence_links(artifacts, observed, structure, use_same_site=False)
    groups = copy_groups(artifacts, links)
    return {v for v, g in groups.items() if g == groups[seed_id] and v != seed_id}


CONTRADICTION_GATES = frozenset({"different_subject", "different_year"})


def _gated(options: StanceOptions, relevance: dict[str, float] | None, vid: str) -> bool:
    if options.relevance_gate is None or relevance is None:
        return False
    return relevance.get(vid, 0.0) < options.relevance_gate


def _skips_page(options: StanceOptions, relevance: dict[str, float] | None, vid: str) -> bool:
    return options.relevance_gate_scope == "all" and _gated(options, relevance, vid)


def _parsed(artifact: ArtifactVersion):
    declared = artifact.declared_published_at
    return declared.parsed if declared is not None else None


def _content(artifact, structure) -> tuple[list[int], list[str]]:
    kept = content_passages(artifact, structure)
    idx = [i for i, p in enumerate(artifact.passages) if p.passage_id in kept]
    return idx, [artifact.passage_text(artifact.passages[i]) for i in idx]


def assess_pages(
    seed: ArtifactVersion,
    pages: Sequence[ArtifactVersion],
    claims: Sequence[Claim],
    chunks: Sequence[IndexedChunk],
    sim: np.ndarray,
    nli: NLI,
    structure: Sequence[ArtifactPassageStructure] | None,
    copies: set[str],
    options: StanceOptions = DEFAULT_OPTIONS,
    relevance: dict[str, float] | None = None,
) -> dict[str, PageVerdict]:
    """One verdict per page. ``sim`` is claims x chunks (E5 cosine), chunks of ``pages`` only."""
    _, seed_text = _content(seed, structure)
    by_page: dict[str, list[int]] = defaultdict(list)
    for k, chunk in enumerate(chunks):
        by_page[chunk.version_id].append(k)

    rows = []  # (page id, claim index, chunk index, premise, restate_only, neighbour span)
    for page in pages:
        ks = by_page.get(page.version_id, [])
        if not ks or (options.copies_by_observation and page.version_id in copies):
            continue
        if _skips_page(options, relevance, page.version_id):
            continue
        kept_idx, kept_text = _content(page, structure)
        pairs = sorted(
            ((float(sim[ci, k]), ci, k) for ci in range(len(claims)) for k in ks),
            key=lambda x: (-x[0], x[1], x[2]),
        )
        chosen, used_claims = [], set()
        for _, ci, k in pairs:
            if ci not in used_claims:
                used_claims.add(ci)
                chosen.append((ci, k))
            if len(chosen) >= options.pairs_per_page:
                break
        for ci, k in chosen:
            chunk = chunks[k]
            index = next(i for i, p in enumerate(page.passages) if p.passage_id == chunk.passage_id)
            pos = kept_idx.index(index) if index in kept_idx else None
            premise, neighbour = chunk.text, None
            if options.bounded_context and pos is not None:
                premise = bounded_context(kept_text, pos)
                for n in (pos + 1, pos - 1):
                    if 0 <= n < len(kept_idx) and kept_text[n] in premise:
                        p = page.passages[kept_idx[n]]
                        neighbour = page.span(p.start, min(p.end, p.start + 1000))
                        break
            restate_only = False
            if options.mask_quotes:
                premise, found = mask_claim_quotes(premise, claims[ci].text)
                restate_only = found and len(premise.replace(f"« {MASK} »", "").strip()) < 40
            rows.append((page.version_id, ci, k, premise, restate_only, neighbour))
    probs = nli([(r[3], claims[r[1]].text) for r in rows])

    per_page: dict[str, list] = defaultdict(list)
    for row, (e, _, x) in zip(rows, probs, strict=True):
        per_page[row[0]].append((row, float(e), float(x)))

    def gates(page, context: str) -> tuple[str, ...]:
        if not options.context_gates:
            return ()
        _, page_text = _content(page, structure)
        return context_mismatches(
            claim_texts=[c.text for c in claims],
            seed_text="\n".join(seed_text),
            seed_published=_parsed(seed),
            evidence_context=context,
            candidate_text="\n".join(page_text),
            candidate_published=_parsed(page),
        )

    out: dict[str, PageVerdict] = {}
    for page in pages:
        vid = page.version_id
        ks = by_page.get(vid, [])
        if not ks:
            continue
        if options.copies_by_observation and vid in copies:
            k = max(ks, key=lambda k: float(sim[:, k].max()))
            ci = int(sim[:, k].argmax())
            mismatches = gates(page, chunks[k].text)
            verdict: Verdict = "insufficient" if mismatches else "support"
            out[vid] = PageVerdict(
                vid, verdict, "copy", 1.0, 0.0, ci, k, chunks[k].text, mismatches, None
            )
            continue
        if _skips_page(options, relevance, vid):
            k = max(ks, key=lambda k: float(sim[:, k].max()))
            ci = int(sim[:, k].argmax())
            out[vid] = PageVerdict(
                vid, "insufficient", "nli", 0.0, 0.0, ci, k, chunks[k].text, (), None
            )
            continue
        verdicts = [
            (decide(e, x, restates_claim_only=row[4], mismatches=()), row, e, x)
            for row, e, x in per_page.get(vid, [])
        ]
        support = [v for v in verdicts if v[0] == "support"]
        contra = [v for v in verdicts if v[0] == "contradict"]
        best_e = max((v[2] for v in verdicts), default=0.0)
        best_x = max((v[3] for v in verdicts), default=0.0)
        mismatches = ()
        # A page with both verdicts is never support: it may quote the claim to refute it.
        if contra and (not support or best_x > best_e):
            verdict, decisive = "contradict", max(contra, key=lambda v: v[3])
            if options.gate_contradictions:
                mismatches = tuple(
                    m for m in gates(page, decisive[1][3]) if m in CONTRADICTION_GATES
                )
                if mismatches:
                    verdict = "insufficient"
        elif support and not contra:
            decisive = max(support, key=lambda v: v[2])
            mismatches = gates(page, decisive[1][3])
            if not mismatches and _gated(options, relevance, vid):
                mismatches = ("low_relevance",)
            verdict = "insufficient" if mismatches else "support"
        else:
            verdict, decisive = "insufficient", max(verdicts, key=lambda v: v[2] + v[3])
        row = decisive[1]
        out[vid] = PageVerdict(
            vid, verdict, "nli", best_e, best_x, row[1], row[2], row[3], mismatches, row[5]
        )
    return out


@cache
def _models(quantization: Quantization, device: str, with_nli: bool):
    """Loaded once per analysis process, from the local cache only."""
    from civiscope_api.assessment.reranker import load_bge_reranker
    from civiscope_api.assessment.stance import load_nli_batch
    from civiscope_api.retrieval import load_sentence_transformer_backend

    return (
        load_sentence_transformer_backend(local_files_only=True, device=device),
        load_bge_reranker(quantization=quantization),
        load_nli_batch(device=device) if with_nli else None,
    )


@dataclass(frozen=True)
class ClaimEvidenceAssessor:
    options: StanceOptions = DEFAULT_OPTIONS
    pool_size: int = 20
    stance_pages: int = 10
    max_claims: int = 4
    quantization: Quantization = "fp32"
    device: str = "cpu"
    stance: StanceMode = "off"
    anchor_version_id: str | None = None

    @property
    def method(self) -> MethodRef:
        stance = f"-xnli{XNLI_REVISION[:8]}" if self.assess_stance else "-rankonly"
        version = (
            f"0.2-e5{E5_SMALL_REVISION[:8]}-bge{BGE_RERANKER_REVISION[:8]}{self.quantization}"
            f"{stance}-n{self.pool_size}-k{self.stance_pages}-c{self.max_claims}"
        )
        name = (
            "civiscope-claim-assessor-research" if self.assess_stance else "civiscope-claim-ranker"
        )
        return MethodRef(name=name, version=version)

    def __post_init__(self) -> None:
        if self.stance not in ("off", "research"):
            raise ValueError(f"stance must be 'off' or 'research', got {self.stance!r}")

    @property
    def assess_stance(self) -> bool:
        return self.stance == "research"

    @property
    def limitations(self) -> tuple[str, ...]:
        if self.assess_stance:
            return (ASSESSOR_LIMITATION, RESEARCH_STANCE_LIMITATION)
        return (RANKER_LIMITATION,)

    def prepare(self) -> None:
        e5, bge, nli = _models(self.quantization, self.device, self.assess_stance)
        e5(["query: warmup"])
        bge([("warmup", "warmup")])
        if self.assess_stance:
            nli([("warmup", "warmup")])

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        passage_structure: Sequence[ArtifactPassageStructure] = (),
    ) -> Sequence[InferredRelationship]:
        if len(artifacts) < 2:
            return ()
        anchor = self.anchor_version_id or next(
            (
                a.version_id
                for a in artifacts
                if a.provenance.discovery_method is DiscoveryMethod.SEED
            ),
            None,
        )
        structure = passage_structure or None
        seed_id = resolve_seed_id(artifacts, anchor)
        seed = next(a for a in artifacts if a.version_id == seed_id)
        others = [a for a in artifacts if a.version_id != seed_id]
        claims = extract_claims(seed, structure, max_claims=self.max_claims)
        chunks = chunk_artifacts(
            others,
            chunk_size=1000,
            chunk_overlap=150,
            passage_filter="conservative_dom",
            passage_structure=structure,
        )
        if not claims or not chunks:
            return ()
        e5, bge, nli = _models(self.quantization, self.device, self.assess_stance)
        sim = (
            e5([f"query: {c.text}" for c in claims]) @ e5([f"passage: {c.text}" for c in chunks]).T
        )
        best_claim = sim.argmax(axis=0)
        pool = [int(k) for k in np.argsort(-sim.max(axis=0), kind="stable")[: self.pool_size]]
        relevance = bge([(claims[best_claim[k]].text, chunks[k].text) for k in pool])
        page_score: dict[str, float] = {}
        for k, score in zip(pool, relevance, strict=True):
            vid = chunks[k].version_id
            page_score[vid] = max(page_score.get(vid, -1.0), float(score))
        top = sorted(page_score, key=lambda v: (-page_score[v], v))[: self.stance_pages]
        pages = [a for a in others if a.version_id in top]
        copies = seed_copies(artifacts, seed_id, structure)
        if self.assess_stance:
            verdicts = assess_pages(
                seed, pages, claims, chunks, sim, nli, structure, copies, self.options, page_score
            )
        else:
            verdicts = {}
            for k, _score in sorted(zip(pool, relevance, strict=True), key=lambda x: -float(x[1])):
                vid = chunks[k].version_id
                if vid in top and vid not in verdicts:
                    basis = "copy" if vid in copies else "nli"
                    ci = int(best_claim[k])
                    verdicts[vid] = PageVerdict(
                        vid, "insufficient", basis, 0.0, 0.0, ci, k, chunks[k].text, (), None
                    )
        out = []
        for vid in top:
            v = verdicts.get(vid)
            if v is None:
                continue
            spans = [claims[v.claim_index].span, chunks[v.chunk_index].span]
            if v.neighbour is not None and v.neighbour not in spans:
                spans.append(v.neighbour)
            limitations = list(self.limitations)
            if v.basis == "copy":
                limitations.append(COPY_LIMITATION)
            if v.mismatches:
                limitations.append(
                    "The page states a claim, but "
                    + ", ".join(m.replace("_", " ") for m in v.mismatches)
                    + " suggests it is about another time or subject."
                )
            score = {"support": v.entailment, "contradict": v.contradiction}.get(
                v.verdict, page_score[vid]
            )
            kind = TYPE_OF_VERDICT[v.verdict]
            if v.basis == "copy":
                kind = RelationshipType.TOPICAL_SIMILARITY
                score = page_score[vid]
            out.append(
                InferredRelationship(
                    source_version_id=seed_id,
                    target_version_id=vid,
                    relationship_type=kind,
                    supporting_spans=tuple(spans),
                    method=self.method,
                    score=round(float(score), 6),
                    score_semantics=ScoreSemantics.UNCALIBRATED_MODEL_SCORE,
                    limitations=tuple(limitations),
                )
            )
        return tuple(out)
