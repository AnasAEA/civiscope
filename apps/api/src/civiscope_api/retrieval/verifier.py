"""Stage-2 NLI stance and temporal/location verification over dense retrieval candidates."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.retrieval.encoder import (
    FALLBACK_DISCLOSURE,
    MultilingualEncoderRetriever,
)

XNLI_MODEL_ID = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
XNLI_LICENSE = "MIT"

VERIFIED_LIMITATION = (
    "Two-stage retrieval (multilingual-e5-small + mDeBERTa-v3-base-xnli + date/location check); "
    "separates same_assertion, opposing_stance and topical_similarity, but remains a machine "
    "suggestion requiring human review."
)

CONTEXT_MISMATCH_LIMITATION = (
    "Explicit year or location mismatch between passages; downgraded to topical_similarity."
)

_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_LOCATION_RE = re.compile(
    r"\b(?:[Vv]ille|[Cc]ity|[Tt]own|[Cc]ommune)(?:\s*[-_]\s*|\s+)([A-Z0-9][A-Za-z0-9]*)\b"
)
_MUNICIPALITY_RE = re.compile(
    r"\b(paris|lyon|marseille|bordeaux|lille|toulouse|nantes)\b",
    re.IGNORECASE,
)


class NLIBackend(Protocol):
    """Callable returning ``(entailment_prob, contradiction_prob)`` in ``[0, 1]``."""

    def __call__(self, seed_text: str, candidate_text: str) -> tuple[float, float]: ...


def extract_years(text: str) -> frozenset[str]:
    """Extract explicit 4-digit years (19xx or 20xx) mentioned in a passage."""
    return frozenset(_YEAR_RE.findall(text))


def extract_locations(text: str) -> frozenset[str]:
    """Extract canonicalized civic location identifiers (e.g. Ville A / City A / Lyon)."""
    coded = {m.group(1).casefold() for m in _LOCATION_RE.finditer(text)}
    named = {m.group(1).casefold() for m in _MUNICIPALITY_RE.finditer(text)}
    return frozenset(coded | named)


def has_context_mismatch(seed_text: str, candidate_text: str) -> bool:
    """True when candidate introduces a conflicting explicit year or civic location."""
    seed_years, cand_years = extract_years(seed_text), extract_years(candidate_text)
    if cand_years and seed_years != cand_years:
        return True
    seed_locs, cand_locs = extract_locations(seed_text), extract_locations(candidate_text)
    return bool(seed_locs and cand_locs and seed_locs != cand_locs)


def load_xnli_backend(
    model_id: str = XNLI_MODEL_ID,
    *,
    local_files_only: bool = False,
) -> Callable[[str, str], tuple[float, float]]:
    """Load the bidirectional multilingual XNLI cross-encoder backend."""
    import torch  # type: ignore[import-not-found]
    from transformers import (  # type: ignore[import-not-found]
        AutoModelForSequenceClassification,
        AutoTokenizer,
    )

    tokenizer = AutoTokenizer.from_pretrained(model_id, local_files_only=local_files_only)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_id, local_files_only=local_files_only
    )
    if torch.cuda.is_available():
        model = model.to("cuda")
    model.eval()

    id2label = {int(idx): lbl.lower() for idx, lbl in model.config.id2label.items()}
    entail_idx = next(idx for idx, lbl in id2label.items() if "entail" in lbl)
    contra_idx = next(idx for idx, lbl in id2label.items() if "contra" in lbl)

    def _score_pair(seed_text: str, candidate_text: str) -> tuple[float, float]:
        inputs = tokenizer(
            [candidate_text, seed_text],
            [seed_text, candidate_text],
            padding=True,
            truncation=True,
            return_tensors="pt",
        ).to(model.device)
        with torch.no_grad():
            probs = torch.softmax(model(**inputs).logits, dim=-1).cpu().numpy()
        entail_prob = float(probs[:, entail_idx].mean())
        contra_prob = float(max(probs[0, contra_idx], probs[1, contra_idx]))
        return entail_prob, contra_prob

    return _score_pair


_TYPE_PRIORITY: dict[RelationshipType, int] = {
    RelationshipType.SAME_ASSERTION: 0,
    RelationshipType.OPPOSING_STANCE: 1,
    RelationshipType.TOPICAL_SIMILARITY: 2,
}


@dataclass(frozen=True, slots=True)
class VerifiedSemanticRetriever:
    """Two-stage retriever combining dense bi-encoder recall with NLI stance typing."""

    encoder: MultilingualEncoderRetriever = field(
        default_factory=lambda: MultilingualEncoderRetriever(min_score=0.82)
    )
    nli_backend: NLIBackend | None = None
    entailment_threshold: float = 0.45
    contradiction_threshold: float = 0.60
    opposing_min_cosine: float = 0.90
    prioritize_same_assertion: bool = True
    only_same_assertion: bool = False
    limitations: tuple[str, ...] = (VERIFIED_LIMITATION,)

    @property
    def method(self) -> MethodRef:
        """Pinned MethodRef naming the two-stage retrieval and verification pipeline."""
        return MethodRef(
            name="e5-small-xnli-verified",
            version=self.encoder.spec.version_tag,
        )

    def related(self, artifacts: Sequence[ArtifactVersion]) -> tuple[InferredRelationship, ...]:
        """Retrieve candidates with ``encoder`` and classify their ``RelationshipType``."""
        stage1 = self.encoder.related(artifacts)
        if not stage1 or self.nli_backend is None:
            return stage1
        if any(FALLBACK_DISCLOSURE in rel.limitations for rel in stage1):
            return stage1

        typed: list[InferredRelationship] = []
        for rel in stage1:
            seed_quote = rel.supporting_spans[0].quote
            cand_quote = rel.supporting_spans[1].quote
            mismatch = has_context_mismatch(seed_quote, cand_quote)
            entail_prob, contra_prob = self.nli_backend(seed_quote, cand_quote)

            if mismatch:
                rel_type = RelationshipType.TOPICAL_SIMILARITY
                lims = (*self.limitations, CONTEXT_MISMATCH_LIMITATION)
            elif contra_prob >= self.contradiction_threshold and (
                rel.score >= self.opposing_min_cosine
            ):
                rel_type = RelationshipType.OPPOSING_STANCE
                lims = self.limitations
            elif entail_prob >= self.entailment_threshold:
                rel_type = RelationshipType.SAME_ASSERTION
                lims = self.limitations
            else:
                rel_type = RelationshipType.TOPICAL_SIMILARITY
                lims = self.limitations

            typed.append(
                InferredRelationship(
                    source_version_id=rel.source_version_id,
                    target_version_id=rel.target_version_id,
                    relationship_type=rel_type,
                    supporting_spans=rel.supporting_spans,
                    method=self.method,
                    score=rel.score,
                    score_semantics=ScoreSemantics.COSINE_SIMILARITY,
                    limitations=lims,
                )
            )

        if self.prioritize_same_assertion:
            typed.sort(
                key=lambda r: (_TYPE_PRIORITY[r.relationship_type], -r.score, r.target_version_id)
            )
        if self.only_same_assertion:
            typed = [r for r in typed if r.relationship_type is RelationshipType.SAME_ASSERTION]
        return tuple(typed)
