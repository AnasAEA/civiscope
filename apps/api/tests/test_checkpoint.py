import asyncio
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_fixture import (
    COLLECTION_ID,
    SEED_URL,
    acquisition_request,
    collect_fixture,
)
from civiscope_api.main import create_app
from civiscope_api.receipts import ReportAccepted, receipt_token, token_digest
from civiscope_api.settings import Settings


def settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        **{
            "database_url": "postgresql://local:placeholder@127.0.0.1:1/local",
            "checkpoint_enabled": True,
            "checkpoint_environment": "test",
            "receipt_signing_key": "synthetic-test-key-which-is-not-a-secret",
            **overrides,
        },
    )


def submission(**overrides) -> dict:
    return {
        "collection_id": COLLECTION_ID,
        "submitted_url": SEED_URL,
        "contributor": {"session_ref": "synthetic-session", "note": "Synthetic observation."},
        "idempotency_key": f"checkpoint-{uuid4()}",
        **overrides,
    }


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({"checkpoint_enabled": False}, 404),
        ({"checkpoint_environment": "hosted"}, 503),
        ({"receipt_signing_key": None}, 503),
    ],
)
def test_checkpoint_requires_explicit_local_configuration(config, expected):
    client = TestClient(create_app(settings(**config)))
    assert client.post("/reports", json=submission()).status_code == expected
    assert client.get(f"/receipts/{uuid4()}").status_code == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"submitted_url": "http://127.0.0.1/internal"},
        {"submitted_url": "https://www.gov.uk/"},
        {"submitted_url": None, "excerpt": "Synthetic context only."},
        {"collection_id": "other-collection"},
        {"connector": "fixture"},
        {"contributor": {"session_ref": "synthetic-session", "email": "not-allowed"}},
    ],
)
def test_invalid_or_out_of_scope_report_never_reaches_persistence(monkeypatch, changes):
    def unexpected(*_):
        pytest.fail("intake must reject before persistence or collection")

    monkeypatch.setattr(checkpoint_store, "submit", unexpected)
    client = TestClient(create_app(settings()))
    assert client.post("/reports", json=submission(**changes)).status_code == 422


def test_intake_returns_202_and_safe_errors(monkeypatch):
    client = TestClient(create_app(settings()))
    accepted = ReportAccepted(receipt_id=uuid4(), private_token="synthetic-private-token")
    monkeypatch.setattr(checkpoint_store, "submit", lambda *_: accepted)
    response = client.post("/reports", json=submission())
    assert response.status_code == 202
    assert response.json() == accepted.model_dump(mode="json")
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Location"] == f"/receipts/{accepted.receipt_id}"

    def conflict(*_):
        raise checkpoint_store.IdempotencyConflict

    monkeypatch.setattr(checkpoint_store, "submit", conflict)
    assert client.post("/reports", json=submission()).status_code == 409

    def unavailable(*_):
        raise psycopg.OperationalError("sensitive connection details")

    monkeypatch.setattr(checkpoint_store, "submit", unavailable)
    response = client.post("/reports", json=submission())
    assert response.status_code == 503
    assert "sensitive" not in response.text


def test_receipt_requires_bearer_and_has_uniform_not_found(monkeypatch):
    client = TestClient(create_app(settings()))
    monkeypatch.setattr(checkpoint_store, "get_receipt", lambda *_: None)
    url = f"/receipts/{uuid4()}"
    assert client.get(url).status_code == 401
    assert client.get(url + "?token=synthetic-token").status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer wrong"}).status_code == 404


def test_receipt_tokens_are_stable_and_specific_to_receipt_and_key():
    receipt_id = uuid4()
    token = receipt_token(receipt_id, "synthetic-key")
    assert receipt_token(receipt_id, "synthetic-key") == token
    assert receipt_token(uuid4(), "synthetic-key") != token
    assert receipt_token(receipt_id, "another-synthetic-key") != token
    assert token_digest(token) != token


def test_fixture_collector_uses_real_local_sockets_and_contracts():
    request = acquisition_request(str(uuid4()), str(uuid4()))
    result = asyncio.run(collect_fixture(request, "test"))
    assert result.status == "complete"
    assert len(result.artifacts) == 1
    assert result.artifacts[0].source_url == SEED_URL
    assert result.artifacts[0].provenance.connector == "fixture"
    assert "fictional" in result.artifacts[0].text
    assert result.budget.page_fetch_attempts == 1


def test_fixture_refuses_hosted_mode_and_changed_request():
    request = acquisition_request(str(uuid4()), str(uuid4()))
    with pytest.raises(ValueError, match="hosted"):
        asyncio.run(collect_fixture(request, "hosted"))
    changed = request.model_copy(update={"seed_url": "https://www.gov.uk/"})
    with pytest.raises(ValueError, match="trusted"):
        asyncio.run(collect_fixture(changed, "test"))


def test_worker_empty_queue_and_hosted_guard(monkeypatch):
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: None)
    assert asyncio.run(worker.run_once(settings())) is False
    with pytest.raises(ValueError):
        asyncio.run(worker.run_once(settings(checkpoint_environment="hosted")))


def test_worker_records_sanitized_exception_and_does_not_finish(monkeypatch, caplog):
    job = {"request": acquisition_request(str(uuid4()), str(uuid4())).model_dump(mode="json")}
    retried = []
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: job)
    monkeypatch.setattr(checkpoint_store, "retry_or_fail", lambda *args: retried.append(args))

    async def broken(*_):
        raise RuntimeError("sensitive source content")

    monkeypatch.setattr(worker, "collect_fixture", broken)
    assert asyncio.run(worker.run_once(settings())) is True
    assert retried == [(settings(), job)]
    assert "sensitive" not in caplog.text
