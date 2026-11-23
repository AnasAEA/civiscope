"""Stable request IDs, deterministic output, duplicates, and the published V1/V2/V3 examples."""

import json
import os
from pathlib import Path

import pytest
from conftest import (
    INVESTIGATION,
    LOGIN_WALL,
    PARAPHRASE,
    V1_RECORD,
    V2_RECORD,
    V3_RECORD,
    contribution_run,
    publish,
)
from pydantic import ValidationError

from civiscope_api.contracts.common import canonical_json
from civiscope_api.gaps import (
    AddressedContribution,
    EvidenceRequestSet,
    compare_request_status,
    derive_requests,
)
from civiscope_api.gaps.contracts import request_id_for
from civiscope_api.settings import REPO_ROOT

EXAMPLES = REPO_ROOT / "docs" / "architecture" / "evidence-request-examples"


def dump(value) -> str:
    return canonical_json(value.model_dump(mode="json"))


def test_the_same_publication_gives_the_same_bytes(journey):
    for published in (journey.v1, journey.v2, journey.v3):
        again = derive_requests(published.publication(version_record_id=None))
        first = derive_requests(published.publication(version_record_id=None))
        assert dump(again) == dump(first)


def test_ids_ignore_the_publication_record_and_the_version_hash(journey):
    ids = {r.request_id for r in journey.v2.requests.requests}
    other = derive_requests(
        journey.v2.publication(version_record_id="00000000-0000-4000-8000-00000000ffff")
    )
    assert {r.request_id for r in other.requests} == ids
    assert journey.v1.version.machine_version_id != journey.v2.version.machine_version_id
    assert {r.request_id for r in journey.v1.requests.requests} <= ids


def test_ids_change_only_when_the_gap_is_a_different_one():
    document = request_id_for(INVESTIGATION, "document", LOGIN_WALL)
    assert document == request_id_for(INVESTIGATION, "document", LOGIN_WALL)
    assert document != request_id_for(INVESTIGATION, "document", PARAPHRASE)
    assert document != request_id_for("another-investigation", "document", LOGIN_WALL)
    # Namespaces keep a URL key apart from a passage digest or the reported page.
    assert document != request_id_for(INVESTIGATION, "date_conflict", LOGIN_WALL)
    assert document != request_id_for(INVESTIGATION, "corroboration", LOGIN_WALL)
    # Parts are separated, so shifting text between them gives another ID.
    assert request_id_for("a", "bc") != request_id_for("ab", "c")


def test_a_duplicate_contribution_changes_nothing(journey):
    twice = contribution_run(PARAPHRASE, "job-paraphrase-again")
    addressed = (AddressedContribution(journey.corroboration_id, PARAPHRASE),) * 2
    duplicate = publish(
        [journey.seed, journey.paraphrase, twice],
        "job-v2-duplicate",
        journey.v1.version,
        addressed=addressed,
        record=V2_RECORD,
    )
    # Same content: same machine version (so no new publication), same requests.
    assert duplicate.version.machine_version_id == journey.v2.version.machine_version_id
    assert dump(duplicate.requests) == dump(journey.v2.requests)


def test_a_set_out_of_order_is_refused(journey):
    payload = journey.v1.requests.model_dump(mode="json")
    payload["requests"].reverse()
    with pytest.raises(ValidationError, match="ordered by kind"):
        EvidenceRequestSet.model_validate(payload)


def test_a_resolved_request_must_cite_what_resolved_it(journey):
    payload = journey.v1.requests.model_dump(mode="json")
    payload["requests"][0]["gap"] = {
        "state": "resolved",
        "rule": "document_stored",
        "detail": "Stored.",
    }
    with pytest.raises(ValidationError):
        EvidenceRequestSet.model_validate(payload)


def examples(journey) -> dict[str, object]:
    return {
        "boue-v1.json": journey.v1.requests,
        "boue-v2.json": journey.v2.requests,
        "boue-v3.json": journey.v3.requests,
        "boue-v1-to-v2.json": compare_request_status(journey.v1.requests, journey.v2.requests),
        "boue-v2-to-v3.json": compare_request_status(journey.v2.requests, journey.v3.requests),
    }


def test_published_examples_match_the_engine(journey):
    """The examples in the contract doc are this engine's output. UPDATE_EVIDENCE_EXAMPLES=1
    rewrites them."""
    assert {journey.v1.requests.version_record_id, journey.v3.requests.version_record_id} == {
        V1_RECORD,
        V3_RECORD,
    }
    for name, value in examples(journey).items():
        text = json.dumps(value.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        path = Path(EXAMPLES, name)
        if os.environ.get("UPDATE_EVIDENCE_EXAMPLES") == "1":
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
        # Version hashes include BM25 scores, which may differ in the last bits on another
        # platform. Everything else, request IDs included, must match exactly.
        assert without_hashes(json.loads(path.read_text())) == without_hashes(json.loads(text)), (
            f"{name} is out of date"
        )


def without_hashes(value: dict) -> dict:
    hashes = ("machine_version_id", "previous_machine_version_id", "current_machine_version_id")
    return {key: item for key, item in value.items() if key not in hashes}
