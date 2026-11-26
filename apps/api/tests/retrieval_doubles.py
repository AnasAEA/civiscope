"""Retrieval test doubles for the worker. Not retrievers.

They live at module level because the worker pickles the provider into its analysis process,
which has to import the class again.
"""

import json
import os
import threading
import time
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.investigation.retrieval import NeuralRetrieval


class FirstPassages:
    """Relates the first passages of the first two documents."""

    method = MethodRef(name="test-double-first-passages", version="0")

    def related(self, artifacts: Sequence[ArtifactVersion]) -> list[InferredRelationship]:
        first, second = artifacts[0], artifacts[1]
        pa, pb = first.passages[0], second.passages[0]
        return [
            InferredRelationship(
                source_version_id=first.version_id,
                target_version_id=second.version_id,
                relationship_type=RelationshipType.TOPICAL_SIMILARITY,
                supporting_spans=(first.span(pa.start, pa.end), second.span(pb.start, pb.end)),
                method=self.method,
                score=0.5,
                score_semantics=ScoreSemantics.TOKEN_OVERLAP,
                limitations=("Test double.",),
            )
        ]


class NeverReturns:
    method = MethodRef(name="test-double-never-returns", version="0")

    def related(self, artifacts):
        threading.Event().wait()


class KillsItsProcess:
    method = MethodRef(name="test-double-kills-process", version="0")

    def related(self, artifacts):
        os._exit(3)


@dataclass(frozen=True)
class Sleeps:
    seconds: float
    method = MethodRef(name="test-double-sleeps", version="0")

    def related(self, artifacts):
        time.sleep(self.seconds)
        return ()


class PrepareNeverReturns:
    """A model load that hangs."""

    method = MethodRef(name="test-double-prepare-hangs", version="0")

    def prepare(self):
        threading.Event().wait()

    def related(self, artifacts):
        return []


class PrepareRaises:
    """A model that is not there."""

    method = MethodRef(name="test-double-prepare-raises", version="0")

    def prepare(self):
        raise FileNotFoundError("weights")

    def related(self, artifacts):
        raise FileNotFoundError("weights")


class Raises:
    """A provider that fails on every job."""

    method = MethodRef(name="test-double-raises", version="0")

    def related(self, artifacts):
        raise RuntimeError("provider failure")


@dataclass(frozen=True)
class RecordingNeuralRetrieval(NeuralRetrieval):
    """Picklable NeuralRetrieval double that intercepts build_retriever in the analysis process.

    Runs the real NeuralRetrieval prepare/warmup/caching/device/IPC path without needing
    sentence-transformers or cached E5 weights.
    """

    record_path: str = ""

    @contextmanager
    def _patched_builder(self):
        import civiscope_api.retrieval as retrieval_pkg
        from civiscope_api.retrieval import MultilingualEncoderRetriever

        record_file = Path(self.record_path) if self.record_path else None

        def log_event(event: dict[str, object]) -> None:
            if record_file is not None:
                with record_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event) + "\n")

        def fake_build_retriever(
            mode: str,
            *,
            local_files_only: bool = True,
            passage_filter: str = "none",
            device: str | None = "cpu",
        ):
            log_event(
                {
                    "event": "build",
                    "mode": mode,
                    "local_files_only": local_files_only,
                    "passage_filter": passage_filter,
                    "device": device,
                }
            )

            def fake_backend(texts):
                items = list(texts)
                log_event({"event": "encode", "texts": items})
                return np.ones((len(items), 4), dtype=np.float32)

            return MultilingualEncoderRetriever(
                backend=fake_backend,
                passage_filter=passage_filter,
                allow_lexical_fallback=False,
            )

        original = retrieval_pkg.build_retriever
        retrieval_pkg.build_retriever = fake_build_retriever
        try:
            yield
        finally:
            retrieval_pkg.build_retriever = original

    def prepare(self) -> None:
        with self._patched_builder():
            super().prepare()

    @property
    def limitations(self) -> tuple[str, ...]:
        with self._patched_builder():
            return super().limitations

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        passage_structure: Sequence[ArtifactPassageStructure] = (),
    ) -> Sequence[InferredRelationship]:
        with self._patched_builder():
            return super().related(artifacts, passage_structure=passage_structure)
