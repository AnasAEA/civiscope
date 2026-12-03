"""Bounded English article analysis over an existing captured investigation."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import bm25s
import numpy as np

from civiscope_api.claim_comparison import (
    ClaimComparison,
    ComparisonClaim,
    EvidenceCandidate,
    _summary,
    compare_claim,
)
from civiscope_api.claim_comparison.rules import normalized
from civiscope_api.claim_comparison.semantic_scope import Calibration, scope_gate
from civiscope_api.contracts import (
    ArtifactVersion,
    DiscoveryMethod,
    EvidenceSpan,
    InvestigationRunResult,
)
from civiscope_api.contracts.common import derive_id
from civiscope_api.retrieval.bm25 import BM25Baseline, _tokenize
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom
from civiscope_api.retrieval.encoder import EncoderSpec, load_sentence_transformer_backend
from civiscope_api.retrieval.verifier import XNLI_MODEL_ID

NLI_CHECKPOINTS = {
    "fever": (
        "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli",
        "6f5cf0a2b59cabb106aca4c287eed12e357e90eb",
    ),
    "mdeberta": (XNLI_MODEL_ID, "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"),
    "minilm": ("cross-encoder/nli-MiniLM2-L6-H768", "b95119ce93d3e065de6214e38cd4a97b0f2f2c6d"),
}
METHOD = "civiscope-semantic-article-1"
MAX_CLAIMS = 8
MAX_PASSAGES = 120
MAX_ARTIFACTS = 12
TOP_K = 4
MIN_MODEL_MARGIN = 0.10
_LABELS = ("supports", "contradicts", "insufficient")
_SUBJECTS = {"nsubj", "nsubjpass", "csubj", "csubjpass"}
_EDITORIAL = re.compile(
    r"^(?:editor.s note|correction|updated|published|credit|image credit)\b", re.I
)
_REFERENCE_START = re.compile(
    r"^(?:(?:although|because|if|when) )?"
    r"(?:it|its|they|their|these|this|that|there|we|our|he|she)\b|"
    r"^the (?:spacecraft|satellite|directive|instrument|quake)\b",
    re.I,
)
_DANGLING_COORDINATOR = re.compile(r"\b(?:and|but|or)[,.;:]?$", re.I)
_SCOPE_START = {"advcl", "prep", "advmod", "neg"}
_WORD = re.compile(r"[^\W_]+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NEGATION = re.compile(r"\b(?:not|never|neither|cannot|no)\b", re.I)


@dataclass(frozen=True, slots=True)
class Reading:
    label: Literal["supports", "contradicts", "insufficient"]
    score: float
    margin: float


class ArticleModels:
    """Use local pinned weights and four or fewer inference threads."""

    def __init__(self, threads: int, nli: str = "mdeberta") -> None:
        if not 1 <= threads <= 4:
            raise ValueError("choose between one and four CPU threads")
        import spacy
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        torch.set_num_threads(threads)
        self.torch = torch
        self.parser = spacy.load("en_core_web_sm", disable=["ner", "lemmatizer"])
        self.embed = load_sentence_transformer_backend(local_files_only=True)
        self.nli_id, self.nli_revision = NLI_CHECKPOINTS[nli]
        options = {"local_files_only": True, "revision": self.nli_revision}
        self.tokenizer = AutoTokenizer.from_pretrained(self.nli_id, **options)
        self.nli = AutoModelForSequenceClassification.from_pretrained(self.nli_id, **options).eval()
        labels = {label.casefold(): index for index, label in self.nli.config.id2label.items()}
        self.indices = [labels[name] for name in ("entailment", "contradiction", "neutral")]

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[Reading | None]:
        if not pairs:
            return []
        tokens = self.tokenizer([p for p, _ in pairs], [c for _, c in pairs], verbose=False)
        valid = sorted(
            (i for i, ids in enumerate(tokens.input_ids) if len(ids) <= 512),
            key=lambda i: len(tokens.input_ids[i]),
        )
        results: list[Reading | None] = [None] * len(pairs)
        for start in range(0, len(valid), 8):
            indices = valid[start : start + 8]
            batch = self.tokenizer.pad(
                [{key: value[i] for key, value in tokens.items()} for i in indices],
                return_tensors="pt",
            )
            with self.torch.inference_mode():
                readings = self.nli(**batch).logits.softmax(dim=-1).tolist()
            for index, row in zip(indices, readings, strict=True):
                scores = [row[label_id] for label_id in self.indices]
                first, second, _ = sorted(range(3), key=scores.__getitem__, reverse=True)
                results[index] = Reading(
                    _LABELS[first], scores[first], scores[first] - scores[second]
                )
        return results

    def weight_bytes(self) -> dict[str, int]:
        from huggingface_hub import try_to_load_from_cache

        sizes = {}
        for name, revision in (
            (EncoderSpec().model_id, EncoderSpec().revision),
            (self.nli_id, self.nli_revision),
        ):
            filename = try_to_load_from_cache(name, "model.safetensors", revision=revision)
            if isinstance(filename, str):
                sizes[name] = Path(filename).stat().st_size
        parser = Path(self.parser.path)
        sizes[f"{self.parser.meta['name']}@{self.parser.meta['version']}"] = sum(
            file.stat().st_size for file in parser.rglob("*") if file.is_file()
        )
        return sizes


def _proposition(root) -> bool:
    return root.pos_ in {"VERB", "AUX"} and any(c.dep_ in _SUBJECTS for c in root.children)


def _parts(sentence) -> list[tuple[int, int]]:
    """Split one coordination when both clauses have their own subject and predicate."""
    root = sentence.root
    right = [child for child in root.children if child.dep_ == "conj" and _proposition(child)]
    if len(right) == 1 and not any(
        child.i < root.i and child.dep_ in _SCOPE_START for child in root.children
    ):
        boundary = right[0].left_edge.i
        while boundary < right[0].i and sentence.doc[boundary].dep_ == "cc":
            boundary += 1
        left_end = boundary
        while left_end > sentence.start and sentence.doc[left_end - 1].pos_ in {"CCONJ", "PUNCT"}:
            left_end -= 1
        left = sentence.doc[sentence.start : left_end].text
        other = sentence.doc[boundary : sentence.end]
        if left and other and len(left.split()) >= 4 and len(other.text.split()) >= 4:
            return [
                (sentence.start_char, sentence.start_char + len(left)),
                (other.start_char, other.end_char),
            ]
    return [(sentence.start_char, sentence.end_char)]


def _passages(run: InvestigationRunResult, artifact: ArtifactVersion):
    structure = run.passage_structure_for(artifact)
    for index, passage in enumerate(artifact.passages):
        text = artifact.passage_text(passage)
        if structure is not None and not keep_passage_conservative_dom(text, structure[index]):
            continue
        if 28 <= len(text) <= 1800:
            yield artifact.span(passage.start, passage.end)


def extract_atoms(
    run: InvestigationRunResult, seed: ArtifactVersion, parser
) -> tuple[ComparisonClaim, ...]:
    spans = list(_passages(run, seed))[:24]
    seen: set[str] = set()
    atoms = []
    for source, doc in zip(spans, parser.pipe([span.quote for span in spans]), strict=True):
        if _EDITORIAL.match(source.quote):
            continue
        for sentence in doc.sents:
            if not _proposition(sentence.root) or sentence.text.endswith("?"):
                continue
            for start, end in _parts(sentence):
                text = source.quote[start:end]
                key = normalized(text)
                if (
                    key in seen
                    or _REFERENCE_START.match(text)
                    or _EDITORIAL.match(text)
                    or _DANGLING_COORDINATOR.search(text)
                    or not 30 <= len(text) <= 420
                    or text[0] in '"“‘'
                ):
                    continue
                seen.add(key)
                span = seed.span(source.start + start, source.start + end)
                claim_id = derive_id("atom", seed.version_id, str(span.start), str(span.end))
                atoms.append(ComparisonClaim(claim_id=claim_id, text=span.quote, span=span))
                if len(atoms) == MAX_CLAIMS:
                    return tuple(atoms)
    return tuple(atoms)


def seed_artifact(run: InvestigationRunResult) -> ArtifactVersion | None:
    return next(
        (
            artifact
            for artifact in run.artifacts
            if artifact.provenance.discovery_method is DiscoveryMethod.SEED
            and artifact.provenance.requested_url == run.request.seed_url
        ),
        None,
    )


def evidence_pool(run: InvestigationRunResult, seed: ArtifactVersion) -> tuple[EvidenceSpan, ...]:
    sources = [a for a in run.artifacts if a.artifact_id != seed.artifact_id][:MAX_ARTIFACTS]
    pool = []
    seen = set()
    for source in sources:
        if source.text_digest == seed.text_digest:
            continue
        for index, span in enumerate(_passages(run, source)):
            if index >= 40 or len(pool) == MAX_PASSAGES:
                break
            key = normalized(span.quote)
            if key not in seen:
                seen.add(key)
                pool.append(span)
    return tuple(pool)


def _trigrams(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(normalized(text))
    return set(zip(words, words[1:], words[2:], strict=False))


def repeats_claim(claim: str, premise: str) -> bool:
    key = normalized(claim).rstrip(".!?")
    if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", normalized(premise)):
        return True
    if set(_NUMBER.findall(claim)) - set(_NUMBER.findall(premise)):
        return False
    if bool(_NEGATION.search(claim)) != bool(_NEGATION.search(premise)):
        return False
    claim_words = _trigrams(claim)
    return (
        len(claim_words) >= 5 and len(claim_words & _trigrams(premise)) / len(claim_words) >= 0.85
    )


def _ranks(atoms, pool, embed):
    texts = [span.quote for span in pool]
    query = [atom.text for atom in atoms]
    baseline = BM25Baseline()
    bm25 = bm25s.BM25(method="lucene", k1=baseline.k1, b=baseline.b)
    bm25.index(_tokenize(texts), show_progress=False)
    lexical, values = bm25.retrieve(_tokenize(query), k=len(pool), show_progress=False)
    vectors = embed([*(f"query: {q}" for q in query), *(f"passage: {p}" for p in texts)])
    dense = np.argsort(-(vectors[: len(query)] @ vectors[len(query) :].T), axis=1, kind="stable")
    for sparse, scores, semantic in zip(lexical, values, dense, strict=True):
        bm_order = [int(i) for i, score in zip(sparse, scores, strict=True) if score > 0]
        e5_order = [int(i) for i in semantic]
        bm_rank = {i: rank for rank, i in enumerate(bm_order, 1)}
        e5_rank = {i: rank for rank, i in enumerate(e5_order, 1)}
        fused = sorted(
            e5_order,
            key=lambda i: (
                -(1 / (20 + e5_rank[i]) + (1 / (20 + bm_rank[i]) if i in bm_rank else 0)),
                i,
            ),
        )
        yield bm_order[:TOP_K], e5_order[:TOP_K], fused[:TOP_K]


def decide(reading: Reading | None, claim: str, evidence: str, calibration: Calibration) -> str:
    if reading is None or reading.label == "insufficient" or reading.margin < MIN_MODEL_MARGIN:
        return "model_uncertainty"
    if gate := scope_gate(claim, evidence):
        return gate
    # Keep numeric contradictions in the exact comparator until the observation can be aligned.
    if reading.label == "contradicts" and re.search(r"\d", claim):
        return "numeric_conflict_unresolved"
    threshold = calibration.support if reading.label == "supports" else calibration.contradiction
    return (
        "below_calibrated_threshold"
        if threshold >= 1 or reading.score < threshold
        else reading.label
    )


def analyze_article(run: InvestigationRunResult, models: ArticleModels, calibration: Calibration):
    seed = seed_artifact(run)
    if seed is None or (seed.language and seed.language.split("-")[0].lower() != "en"):
        return (), {}, 0
    artifacts = {a.version_id: a for a in run.artifacts}
    atoms = extract_atoms(run, seed, models.parser)
    pool = evidence_pool(run, seed)
    ranked = (
        list(_ranks(atoms, pool, models.embed)) if atoms and pool else [((), (), ()) for _ in atoms]
    )
    readings: list[ClaimComparison] = []
    model_pairs = []
    positions = []
    diagnostics = {}
    for i, (atom, (bm_order, e5_order, fused)) in enumerate(zip(atoms, ranked, strict=True)):
        candidates = [
            EvidenceCandidate(
                span=pool[index], repeated_claim=repeats_claim(atom.text, pool[index].quote)
            )
            for index in fused
        ]
        base = compare_claim(atom, candidates, artifacts)
        readings.append(base)
        diagnostics[atom.claim_id] = {
            key: [pool[index] for index in order]
            for key, order in (("bm25", bm_order), ("e5", e5_order), ("hybrid", fused))
        }
        checked = list(base.evidence)
        for j, example in enumerate(base.evidence):
            if example.relationship != "insufficient":
                continue
            if gate := scope_gate(atom.text, example.span.quote):
                checked[j] = example.model_copy(
                    update={
                        "reason": gate,
                        "uncertainty": "The claim and passage could not be aligned.",
                    }
                )
                continue
            model_pairs.append((example.span.quote, atom.text))
            positions.append((i, j))
        readings[i] = base.model_copy(update={"evidence": tuple(checked)})
    for (i, j), score in zip(positions, models.score(model_pairs), strict=True):
        comparison = readings[i]
        evidence = list(comparison.evidence)
        item = evidence[j]
        status = decide(score, comparison.claim.text, item.span.quote, calibration)
        if status in ("supports", "contradicts"):
            evidence[j] = item.model_copy(
                update={
                    "relationship": status,
                    "reason": "directional_entailment"
                    if status == "supports"
                    else "directional_contradiction",
                    "detail": "The verifier read the cited passage against the extracted claim.",
                }
            )
        else:
            evidence[j] = item.model_copy(
                update={"reason": status, "uncertainty": "The verifier abstained."}
            )
        verdict, reason = _summary(evidence)
        readings[i] = comparison.model_copy(
            update={"status": verdict, "reason": reason, "evidence": tuple(evidence)}
        )
    return tuple(readings), diagnostics, len(model_pairs)
