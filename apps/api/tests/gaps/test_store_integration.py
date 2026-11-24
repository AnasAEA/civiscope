"""The requests read back from PostgreSQL after the product path: report, worker jobs,
contributions and reassembly, on boue_bleue_toxique."""

import psycopg
import pytest
from conftest import LOGIN_WALL, PARAPHRASE, SEED
from fastapi.testclient import TestClient
from investigation_steps import contribute, history, investigation_of, settle
from test_checkpoint import submission

from civiscope_api import checkpoint_store
from civiscope_api.contracts.common import canonical_json
from civiscope_api.gaps import GapState, RequestChange, RequestKind, compare_request_status
from civiscope_api.gaps.contracts import AttemptOutcome, ReferenceRole, request_id_for
from civiscope_api.gaps.store import read_current_requests, read_requests
from civiscope_api.investigation.retrieval import provider_for_mode
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration
BM25 = provider_for_mode("bm25")


def kinds(requests) -> list[RequestKind]:
    return [r.kind for r in requests.requests]


def dump(requests) -> str:
    return canonical_json(requests.model_dump(mode="json"))


def test_requests_follow_the_stored_publications_from_v1_to_v3(database):
    response = TestClient(create_app(database)).post(
        "/reports", json=submission(submitted_url=SEED)
    )
    assert response.status_code == 202
    investigation_id = investigation_of(database, response.json())
    settle(database, BM25)
    contribute(database, investigation_id, PARAPHRASE)
    settle(database, BM25)
    contribute(database, investigation_id, LOGIN_WALL)
    settle(database, BM25)
    _, records = history(database, investigation_id)
    assert [r["sequence"] for r in records] == [1, 2, 3]
    v1, v2, v3 = (r["version_record_id"] for r in records)

    with checkpoint_store.connection(database) as conn:
        first = read_requests(conn, investigation_id, v1)
        second = read_requests(conn, investigation_id, v2)
        third = read_requests(conn, investigation_id, v3)
        current, current_record_id, _ = read_current_requests(conn, investigation_id)
        changes = compare_request_status(second, third)
        again = read_requests(conn, investigation_id, v1)

    assert current_record_id == v3
    assert dump(current) == dump(third)

    corroboration = request_id_for(str(investigation_id), "corroboration", SEED)
    assert first.version_record_id == str(v1)
    assert kinds(first) == [
        RequestKind.CONFLICTING_PUBLICATION_DATE,
        RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION,
    ]
    assert first.get(corroboration) is not None
    assert {r.request_id for r in first.requests} == {r.request_id for r in second.requests}

    # No contribution field names a request yet, so V2 lists the article without a candidate.
    request = second.get(corroboration)
    assert request.candidate.state == "none" and request.gap.state is GapState.OPEN
    assert ReferenceRole.UNCONNECTED_PAGE in {r.role for r in request.references}

    [inaccessible] = [r for r in third.requests if r.kind is RequestKind.INACCESSIBLE_DOCUMENT]
    assert inaccessible.request_id == request_id_for(str(investigation_id), "document", LOGIN_WALL)
    # Shown, because the included seed run's trace saw it in the publisher's feed.
    assert inaccessible.target.url == LOGIN_WALL
    assert [(a.outcome, a.http_status) for a in inaccessible.attempts] == [
        (AttemptOutcome.LOGIN_REQUIRED, 401)
    ]
    assert {t.kind: t.change for t in changes.transitions} == {
        RequestKind.INACCESSIBLE_DOCUMENT: RequestChange.OPENED,
        RequestKind.CONFLICTING_PUBLICATION_DATE: RequestChange.UNCHANGED,
        RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION: RequestChange.UNCHANGED,
    }
    assert dump(again) == dump(first)


def test_the_inputs_of_a_publication_cannot_change_after_it(database):
    response = TestClient(create_app(database)).post(
        "/reports", json=submission(submitted_url=SEED)
    )
    investigation_id = investigation_of(database, response.json())
    settle(database, BM25)
    _, [record] = history(database, investigation_id)

    with checkpoint_store.connection(database) as conn:
        assert read_requests(conn, investigation_id, investigation_id) is None
        # The rules read the publishing job's run. The store freezes it once the job finished,
        # so a historical publication always derives the same requests.
        with pytest.raises(psycopg.errors.RaiseException, match="frozen"):
            conn.execute(
                "UPDATE investigation_jobs SET result = NULL WHERE id = %s", (record["job_id"],)
            )
