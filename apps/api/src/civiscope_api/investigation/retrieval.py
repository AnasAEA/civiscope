"""Which retrieval the worker runs, chosen by server configuration only (``RETRIEVAL_MODE``).

* ``disabled``: no retrieval; only hyperlinks and identical passages observed during collection.
* ``bm25``: Salah's ``BM25Baseline`` (bm25s, Lucene variant). Fast and reproducible; the default.
* ``e5``: multilingual-e5-small dense retrieval. Opt-in; needs the pinned weights cached locally.
* ``verified``: e5 plus the mDeBERTa XNLI stance classifier. Opt-in; needs both models cached.
* ``claims``: the report's claims as e5 queries, reranked by bge-reranker-v2-m3; ranking only,
  every relationship ``topical_similarity`` citing the claim it matched. Research prototype from
  docs/research/investigation-intelligence-v2-2026-11-29.md (stance stays off: not ready). Opt-in;
  needs both pinned models cached and ``RETRIEVAL_PASSAGE_FILTER=conservative_dom``.

Providers here are small picklable objects: the worker sends them to its analysis process, and
neural models are loaded there, never in the API or worker process.
"""

import dataclasses
import importlib.util
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal, get_args

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    DiscoveryMethod,
    InferredRelationship,
    MethodRef,
)
from civiscope_api.investigation.orchestration import RetrievalProvider
from civiscope_api.settings import PassageFilterMode, RetrievalMode

RETRIEVAL_MODES: tuple[str, ...] = get_args(RetrievalMode)
PASSAGE_FILTER_MODES: tuple[str, ...] = get_args(PassageFilterMode)

NO_RETRIEVAL_LIMITATION = (
    "No retrieval method is installed. Only hyperlinks and identical passages observed during "
    "collection are listed; related material that is paraphrased or unlinked is not suggested."
)
BM25_SCORE_LIMITATION = (
    "BM25 scores are unnormalised lexical match strengths against the submitted page. They are "
    "comparable only within one run, are not probabilities, and say nothing about agreement."
)


class NoRetrieval:
    """Stub provider: proposes no relationship. It is not a retrieval baseline."""

    method = MethodRef(name="civiscope-no-retrieval", version="0")
    limitations: tuple[str, ...] = (NO_RETRIEVAL_LIMITATION,)

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]:
        return ()


def _seed_version_id(artifacts: Sequence[ArtifactVersion]) -> str | None:
    """The page the report submitted, from provenance rather than list order."""
    for artifact in artifacts:
        if artifact.provenance.discovery_method is DiscoveryMethod.SEED:
            return artifact.version_id
    return None


def with_anchor(provider: RetrievalProvider, version_id: str) -> RetrievalProvider:
    """The same provider, ranking against ``version_id`` instead of guessing the seed.

    A union of several runs has several pages collected as a seed (each contribution's own page),
    so the investigation's anchor must be named (#38 decision B). Providers without an anchor
    (no retrieval, test doubles) are returned unchanged.
    """
    if dataclasses.is_dataclass(provider) and "anchor_version_id" in {
        field.name for field in dataclasses.fields(provider)
    }:
        return dataclasses.replace(provider, anchor_version_id=version_id)
    return provider


@dataclass(frozen=True)
class SeedAnchoredBM25:
    """Salah's BM25Baseline, ranking every collected page against the submitted one.

    ``BM25Baseline.related`` ranks against ``artifacts[0]`` unless told otherwise. Collection order
    puts the seed first today, but nothing guarantees it, so the seed is passed explicitly.
    """

    k1: float = 1.2
    b: float = 0.75
    passage_filter: PassageFilterMode = "none"
    # Set by ``with_anchor`` for a union; otherwise the run's only seed page.
    anchor_version_id: str | None = None

    def _ranker(self):
        from civiscope_api.retrieval import BM25Baseline

        return BM25Baseline(k1=self.k1, b=self.b, passage_filter=self.passage_filter)

    @property
    def method(self) -> MethodRef:
        return self._ranker().method

    @property
    def limitations(self) -> tuple[str, ...]:
        return (*self._ranker().limitations, BM25_SCORE_LIMITATION)

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        passage_structure: Sequence[ArtifactPassageStructure] = (),
    ) -> Sequence[InferredRelationship]:
        anchor = self.anchor_version_id or _seed_version_id(artifacts)
        return self._ranker().related(
            artifacts, seed_version_id=anchor, passage_structure=passage_structure
        )


@cache
def _loaded_neural(
    mode: str,
    passage_filter: PassageFilterMode = "none",
    device: str | None = "cpu",
):
    """Build once per process, from the local cache only: never download during a job."""
    from civiscope_api.retrieval import build_retriever

    return build_retriever(
        mode,
        local_files_only=True,
        passage_filter=passage_filter,
        device=device,
    )


@dataclass(frozen=True)
class NeuralRetrieval:
    """``e5`` or ``verified``. The model loads in the analysis process, on prepare or first use."""

    mode: Literal["e5", "verified"]
    passage_filter: PassageFilterMode = "none"
    device: str | None = "cpu"
    anchor_version_id: str | None = None  # as for SeedAnchoredBM25

    @property
    def method(self) -> MethodRef:
        """The configured method, computed without loading a model."""
        from civiscope_api.retrieval import MultilingualEncoderRetriever, VerifiedSemanticRetriever

        encoder = MultilingualEncoderRetriever(
            passage_filter=self.passage_filter,
            allow_lexical_fallback=False,
        )
        if self.mode == "e5":
            return encoder.encoder_method
        return VerifiedSemanticRetriever(encoder=encoder).verified_method

    @property
    def limitations(self) -> tuple[str, ...]:
        return tuple(_loaded_neural(self.mode, self.passage_filter, self.device).limitations)

    def prepare(self) -> None:
        retriever = _loaded_neural(self.mode, self.passage_filter, self.device)
        encoder = retriever if self.mode == "e5" else getattr(retriever, "encoder", None)
        backend = getattr(encoder, "backend", None)
        if backend is not None:
            # Warm up CPU kernels outside any job lease so first inference stays bounded.
            backend(["query: warmup", "passage: warmup"])

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        passage_structure: Sequence[ArtifactPassageStructure] = (),
    ) -> Sequence[InferredRelationship]:
        retriever = _loaded_neural(self.mode, self.passage_filter, self.device)
        anchor = self.anchor_version_id or _seed_version_id(artifacts)
        return retriever.related(
            artifacts, seed_version_id=anchor, passage_structure=passage_structure
        )


def provider_for_mode(
    mode: RetrievalMode,
    *,
    passage_filter: PassageFilterMode = "none",
) -> RetrievalProvider:
    if passage_filter not in PASSAGE_FILTER_MODES:
        raise ValueError(
            f"unknown passage filter {passage_filter!r}; expected one of {PASSAGE_FILTER_MODES}"
        )
    if mode == "disabled":
        return NoRetrieval()
    if mode == "bm25":
        return SeedAnchoredBM25(passage_filter=passage_filter)
    if mode in ("e5", "verified"):
        return NeuralRetrieval(mode, passage_filter=passage_filter)
    if mode == "claims":
        if passage_filter != "conservative_dom":
            raise ValueError(
                "RETRIEVAL_MODE=claims only reads conservative_dom content; set "
                "RETRIEVAL_PASSAGE_FILTER=conservative_dom"
            )
        from civiscope_api.assessment.assessor import ClaimEvidenceAssessor

        return ClaimEvidenceAssessor()
    raise ValueError(f"unknown retrieval mode {mode!r}; expected one of {RETRIEVAL_MODES}")


def refuse_research_stance(provider: RetrievalProvider) -> None:
    """The claim assessor's stance labels are research-only, so the worker never runs them."""
    if getattr(provider, "stance", "off") != "off":
        raise ValueError(
            "claim stance is research-only (docs/research/investigation-intelligence-v2-2026-11-29"
            ".md); the worker only runs the claim ranker with stance='off'"
        )


def default_retrieval_provider() -> RetrievalProvider:
    """Kept for callers that predate modes. The worker uses ``provider_for_mode``."""
    return NoRetrieval()


def check_mode_available(mode: RetrievalMode) -> None:
    """Fail at worker start, with a clear reason, if the configured mode cannot run here.

    Only checks that packages are installed and that the weights are in the local cache. It does
    not load a model; that happens in the analysis process.
    """
    if mode not in RETRIEVAL_MODES:
        raise ValueError(f"unknown retrieval mode {mode!r}; expected one of {RETRIEVAL_MODES}")
    if mode in ("disabled", "bm25"):
        return
    needed = ["sentence_transformers", "huggingface_hub"]
    if mode in ("verified", "claims"):
        needed += ["transformers", "torch"]
    missing = [name for name in needed if importlib.util.find_spec(name) is None]
    if missing:
        raise RuntimeError(
            f"RETRIEVAL_MODE={mode} needs the Python packages {', '.join(missing)}, which are not "
            "installed in this environment"
        )
    from huggingface_hub import try_to_load_from_cache

    from civiscope_api.assessment.reranker import BGE_RERANKER_ID, BGE_RERANKER_REVISION
    from civiscope_api.retrieval import E5_SMALL_MODEL_ID, E5_SMALL_REVISION, XNLI_MODEL_ID

    # The files the loaders read. A full snapshot check would also demand ONNX and other variants
    # that sentence-transformers and transformers never open.
    models = [(E5_SMALL_MODEL_ID, E5_SMALL_REVISION, ("modules.json", "config.json"))]
    if mode == "verified":
        models.append((XNLI_MODEL_ID, None, ("config.json",)))
    if mode == "claims":
        models.append((BGE_RERANKER_ID, BGE_RERANKER_REVISION, ("config.json", "tokenizer.json")))
    for model_id, revision, required in models:

        def cached(filename: str, model_id=model_id, revision=revision) -> bool:
            return isinstance(try_to_load_from_cache(model_id, filename, revision=revision), str)

        weights = cached("model.safetensors") or cached("pytorch_model.bin")
        missing = [name for name in required if not cached(name)]
        if missing or not weights:
            pinned = f"@{revision[:12]}" if revision else " (no pinned revision)"
            absent = ", ".join(missing + ([] if weights else ["weights"]))
            raise RuntimeError(
                f"RETRIEVAL_MODE={mode} needs {model_id}{pinned} in the local Hugging Face cache; "
                f"missing: {absent}. Download it before starting the worker."
            )
