"""Retrieval test doubles for the worker. Not retrievers.

They live at module level because the worker pickles the provider into its analysis process,
which has to import the class again.
"""

import os
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)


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
