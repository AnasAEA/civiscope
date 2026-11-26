"""Stage-2 NLI stance and temporal/location verification over dense retrieval candidates."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, Protocol

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.retrieval.bm25 import BM25Baseline
from civiscope_api.retrieval.chunking import PassageFilterMode
from civiscope_api.retrieval.encoder import (
    FALLBACK_DISCLOSURE,
    MultilingualEncoderRetriever,
    load_sentence_transformer_backend,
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
_CIVIC_PLACE_RE = re.compile(
    r"\b(?:[Vv]ille|[Cc]ity|[Tt]own|[Cc]ommune|[Mm]airie|[Pp]r[eé]fecture)"
    r"(?:\s+(?:de\s+|du\s+|d['’]\s*)?|\s*[-_]\s*)([A-Z0-9][A-Za-z0-9_-]*)\b"
)


class NLIBackend(Protocol):
    """Callable returning ``(entailment_prob, contradiction_prob)`` in ``[0, 1]``."""

    def __call__(self, seed_text: str, candidate_text: str) -> tuple[float, float]: ...


def extract_years(text: str) -> frozenset[str]:
    """Extract explicit 4-digit years (19xx or 20xx) mentioned in a passage."""
    return frozenset(_YEAR_RE.findall(text))


def extract_locations(text: str) -> frozenset[str]:
    """Extract canonicalized civic place designators (e.g. Ville A / City A / Prefecture de X)."""
    return frozenset(m.group(1).casefold() for m in _CIVIC_PLACE_RE.finditer(text))


def has_context_mismatch(seed_text: str, candidate_text: str) -> bool:
    """True when candidate passage introduces a conflicting explicit year or civic place."""
    seed_years, cand_years = extract_years(seed_text), extract_years(candidate_text)
    if cand_years and seed_years != cand_years:
        return True
    seed_locs, cand_locs = extract_locations(seed_text), extract_locations(candidate_text)
    return bool(seed_locs and cand_locs and seed_locs != cand_locs)


@lru_cache(maxsize=2)
def load_xnli_backend(
    model_id: str = XNLI_MODEL_ID,
    *,
    local_files_only: bool = False,
) -> Callable[[str, str], tuple[float, float]]:
    """Load and cache the bidirectional multilingual XNLI cross-encoder backend."""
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

    encoder: MultilingualEncoderRetriever = field(default_factory=MultilingualEncoderRetriever)
    nli_backend: NLIBackend | None = None
    entailment_threshold: float = 0.5
    contradiction_threshold: float = 0.6
    prioritize_same_assertion: bool = True
    only_same_assertion: bool = False
    _limitations: tuple[str, ...] = (VERIFIED_LIMITATION,)

    @property
    def verified_method(self) -> MethodRef:
        """Pinned MethodRef encoding all encoder and verifier hyperparameters."""
        enc_ver = self.encoder.encoder_method.version
        version = (
            f"{enc_ver}-e{self.entailment_threshold:g}-x{self.contradiction_threshold:g}"
            f"-p{int(self.prioritize_same_assertion)}-s{int(self.only_same_assertion)}"
        )
        return MethodRef(name="e5-small-xnli-verified", version=version)

    @property
    def method(self) -> MethodRef:
        """MethodRef matching what will actually execute."""
        if self.nli_backend is None or self.encoder.backend is None:
            return self.encoder.method
        return self.verified_method

    @property
    def limitations(self) -> tuple[str, ...]:
        """Declared limitations matching the active execution mode."""
        if self.nli_backend is None or self.encoder.backend is None:
            return self.encoder.limitations
        return self._limitations

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        seed_version_id: str | None = None,
        passage_structure: Sequence[ArtifactPassageStructure] | None = None,
    ) -> tuple[InferredRelationship, ...]:
        """Retrieve candidates with ``encoder`` and classify their ``RelationshipType``."""
        stage1 = self.encoder.related(
            artifacts, seed_version_id=seed_version_id, passage_structure=passage_structure
        )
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
                lims = (*self._limitations, CONTEXT_MISMATCH_LIMITATION)
            elif contra_prob >= self.contradiction_threshold:
                rel_type = RelationshipType.OPPOSING_STANCE
                lims = self._limitations
            elif entail_prob >= self.entailment_threshold:
                rel_type = RelationshipType.SAME_ASSERTION
                lims = self._limitations
            else:
                rel_type = RelationshipType.TOPICAL_SIMILARITY
                lims = self._limitations

            typed.append(
                InferredRelationship(
                    source_version_id=rel.source_version_id,
                    target_version_id=rel.target_version_id,
                    relationship_type=rel_type,
                    supporting_spans=rel.supporting_spans,
                    method=self.verified_method,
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


def build_retriever(
    mode: Literal["bm25", "e5", "verified"] = "bm25",
    *,
    local_files_only: bool = True,
    passage_filter: PassageFilterMode = "none",
    device: str | None = "cpu",
) -> BM25Baseline | MultilingualEncoderRetriever | VerifiedSemanticRetriever:
    """Build an explicitly named retrieval provider for the requested mode.

    ``mode="bm25"`` (default) returns ``BM25Baseline`` without requiring ML packages.
    ``mode="e5"`` and ``mode="verified"`` require the local neural weights and raise
    ``RuntimeError`` if they are not installed or cached, never mislabeling a fallback.
    """
    if mode == "bm25":
        return BM25Baseline(passage_filter=passage_filter)
    try:
        emb = load_sentence_transformer_backend(local_files_only=local_files_only, device=device)
    except Exception as exc:
        raise RuntimeError(
            f"Mode {mode!r} requires sentence-transformers and cached e5-small weights"
        ) from exc
    encoder = MultilingualEncoderRetriever(
        backend=emb,
        passage_filter=passage_filter,
        allow_lexical_fallback=False,
    )
    if mode == "e5":
        return encoder
    if mode == "verified":
        try:
            nli = load_xnli_backend(local_files_only=local_files_only)
        except Exception as exc:
            raise RuntimeError(
                "Mode 'verified' requires transformers, torch, and cached XNLI weights"
            ) from exc
        return VerifiedSemanticRetriever(encoder=encoder, nli_backend=nli)
    raise ValueError(f"Unknown retrieval mode: {mode!r}")
