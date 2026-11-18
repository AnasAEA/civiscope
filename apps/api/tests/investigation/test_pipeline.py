"""Acquisition result to machine version, with the stub and with stand-in retrieval providers."""

import asyncio
from collections.abc import Sequence
from uuid import uuid4

from retrieval_doubles import Sleeps

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import collect, fixture_boundary
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus, load_corpus
from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MachineInvestigationVersion,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.investigation import NoRetrieval, default_retrieval_provider, investigate
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION
from civiscope_api.investigation.retrieval import NO_RETRIEVAL_LIMITATION
from civiscope_api.settings import Settings


def request():
    return acquisition_request(str(uuid4()), str(uuid4()), load_corpus().seed_urls[0])


def run():
    return asyncio.run(collect_corpus(request(), "test"))


class FirstPassages:
    """Test double, not a retriever: relates the first passages of the first two documents."""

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


class Broken:
    method = MethodRef(name="test-double-broken", version="0")

    def related(self, artifacts):
        raise RuntimeError("sensitive provider detail")


def test_stub_provider_yields_a_version_with_observed_findings_only():
    assert isinstance(default_retrieval_provider(), NoRetrieval)
    acquisition = run()
    version = investigate(acquisition, default_retrieval_provider())
    assert version.generated_by == "machine"
    assert version.run_id == acquisition.run_id
    assert version.investigation_id == acquisition.request.investigation_id
    assert [a.version_id for a in version.artifacts] == [
        a.version_id for a in acquisition.artifacts
    ]
    assert version.relationships == acquisition.relationships
    assert {r.basis for r in version.relationships} == {"observed"}
    assert NO_RETRIEVAL_LIMITATION in version.analysis_limitations
    assert NoRetrieval.method in version.methods
    assert len(version.chronology) == 4
    assert MachineInvestigationVersion.model_validate_json(version.model_dump_json()) == version


def test_a_real_provider_only_has_to_satisfy_the_protocol():
    acquisition = run()
    version = investigate(acquisition, FirstPassages())
    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert len(inferred) == 1 and inferred[0].method == FirstPassages.method
    assert len(version.relationships) == len(acquisition.relationships) + 1
    assert NO_RETRIEVAL_LIMITATION not in version.analysis_limitations
    assert version.machine_version_id != investigate(acquisition, NoRetrieval()).machine_version_id


def test_a_failing_provider_keeps_the_acquisition_and_says_so():
    acquisition = run()
    version = investigate(acquisition, Broken())
    assert version.relationships == acquisition.relationships
    assert RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations
    assert "sensitive" not in version.model_dump_json()


class MalformedLimitations(FirstPassages):
    def __init__(self, limitations):
        self.limitations = limitations


def test_malformed_or_oversized_provider_limitations_fall_back_to_observed_evidence():
    acquisition = run()
    for bad in (("x" * 600,), ("",), (123,), 42):
        version = investigate(acquisition, MalformedLimitations(bad))
        assert version is not None
        assert version.relationships == acquisition.relationships
        assert RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations


class BadPropertyLimitations(FirstPassages):
    @property
    def limitations(self):
        raise RuntimeError("sensitive limitation error")


def test_raising_provider_limitations_property_falls_back_cleanly():
    acquisition = run()
    version = investigate(acquisition, BadPropertyLimitations())
    assert version is not None
    assert version.relationships == acquisition.relationships
    assert RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations
    assert "sensitive" not in version.model_dump_json()


def test_a_run_that_collected_nothing_has_no_machine_version():
    blocked = asyncio.run(
        collect(
            request(),
            sources={},
            boundary=fixture_boundary({"checkpoint.example": "127.0.0.1:9"}, environment="test"),
        )
    )
    assert blocked.status == "blocked" and not blocked.artifacts
    assert investigate(blocked, NoRetrieval()) is None


def test_worker_runs_the_pipeline_after_acquisition_and_stores_both(monkeypatch):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://local:placeholder@127.0.0.1:1/local",
        checkpoint_enabled=True,
        checkpoint_environment="test",
        retrieval_mode="disabled",
    )
    job = {"request": request().model_dump(mode="json")}
    finished = []
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: job)
    monkeypatch.setattr(checkpoint_store, "finish", lambda *args: finished.append(args) or True)
    assert asyncio.run(worker.run_once(settings)) is True
    assert asyncio.run(worker.run_once(settings, FirstPassages())) is True
    (_, _, result, stub_version), (_, _, _, provided_version) = finished
    assert stub_version.run_id == result.run_id
    assert {r.basis for r in stub_version.relationships} == {"observed"}
    assert "machine_inferred" in {r.basis for r in provided_version.relationships}


def test_worker_bounds_slow_retrieval_and_checks_finish_lease(monkeypatch, caplog):
    import time

    settings = Settings(
        _env_file=None,
        database_url="postgresql://local:placeholder@127.0.0.1:1/local",
        checkpoint_enabled=True,
        checkpoint_environment="test",
    )
    job = {"request": request().model_dump(mode="json")}
    finished = []
    retried = []
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: job)
    monkeypatch.setattr(checkpoint_store, "finish", lambda *args: finished.append(args) or False)
    monkeypatch.setattr(checkpoint_store, "retry_or_fail", lambda *args: retried.append(args))
    monkeypatch.setattr(worker, "ANALYSIS_TIMEOUT_SECONDS", 0.5)

    started = time.monotonic()
    assert asyncio.run(worker.run_once(settings, Sleeps(30))) is True
    assert time.monotonic() - started < 10
    assert not retried
    assert len(finished) == 1
    _, _, result, version = finished[0]
    assert version is not None
    assert version.relationships == result.relationships
    assert RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations
    assert worker.RETRIEVAL_TIMEOUT_LIMITATION in version.analysis_limitations
    assert "lease expired" in caplog.text.lower()
