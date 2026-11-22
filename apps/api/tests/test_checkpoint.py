import asyncio
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import (
    COLLECTION_ID,
    CORPUS_DIR,
    FixtureFamily,
    acquisition_request,
    collect_corpus,
    load_corpus,
)
from civiscope_api.contracts import DiscoveryMethod, FrontierDecision
from civiscope_api.main import create_app
from civiscope_api.receipts import ReportAccepted, receipt_token, token_digest
from civiscope_api.settings import Settings

CORPUS = load_corpus()
SEED_URL = CORPUS.seed_urls[0]
NEWS = "http://checkpoint.example/news"


def request():
    return acquisition_request(str(uuid4()), str(uuid4()), SEED_URL)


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
        {"submitted_url": f"{NEWS}/water-sampling-results"},
        {"submitted_url": "http://checkpoint.example/internal/water-notice-draft"},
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


def test_report_validation_error_lists_fields_without_submitted_values(monkeypatch):
    monkeypatch.setattr(checkpoint_store, "submit", lambda *_: pytest.fail("reached intake"))
    client = TestClient(create_app(settings()))
    response = client.post(
        "/reports",
        json=submission(
            submitted_url="javascript:private-value-1",
            contributor={"session_ref": "synthetic-session", "note": "private-value-2" * 400},
            private_key_name="private-value-3",
        ),
    )
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    # A list, like FastAPI's default, so the web form still names the field (#62 had a string).
    assert response.json() == {
        "detail": [
            {"type": "value_error", "loc": ["body", "submitted_url"]},
            {"type": "string_too_long", "loc": ["body", "contributor", "note"]},
            {"type": "extra_forbidden", "loc": ["body"]},
        ]
    }
    assert "private" not in response.text

    broken = client.post(
        "/reports",
        content=b'{"note": "private-value-4',
        headers={"content-type": "application/json"},
    )
    assert broken.status_code == 422
    assert broken.json()["detail"][0]["type"] == "json_invalid"
    assert "private" not in broken.text


def test_investigation_validation_error_stays_generic():
    client = TestClient(
        create_app(settings(development_identity_enabled=True)), client=("127.0.0.1", 50100)
    )
    response = client.post(
        f"/investigations/{uuid4()}/contributions",
        json={"submitted_url": "private-value-5", "unexpected": "private-value-6"},
        headers={"Authorization": "Bearer inv_" + "a" * 43},
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid checkpoint request"}
    assert response.headers["Cache-Control"] == "no-store"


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


def test_corpus_manifest_is_synthetic_and_matches_its_files():
    assert CORPUS.synthetic is True
    files = {document.file for document in CORPUS.documents}
    assert files | {"synthetic-manifest.json"} == {path.name for path in CORPUS_DIR.iterdir()}
    for document in CORPUS.documents:
        body = (CORPUS_DIR / document.file).read_text()
        assert "invented development fixture" in body.lower()
        assert urlsplit(document.url).hostname.endswith(".example")
        for link in document.expected_links:
            assert urlsplit(link).path in body
    assert all(CORPUS.policy.permits(url) for url in (*CORPUS.seed_urls, *CORPUS.feed_urls))


def test_run_discovers_pages_beyond_the_submission_through_links_and_the_feed():
    requested: list[str] = []
    result = asyncio.run(collect_corpus(request(), "test", requested))
    assert result.status == "complete"
    assert result.request.max_depth >= 1
    found = {a.requested_url: a for a in result.acquisitions}
    assert set(found) == {
        SEED_URL,
        f"{NEWS}/water-sampling-results",
        f"{NEWS}/water-lab-method",
        f"{NEWS}/water-supply-denial",
    }
    assert len(result.artifacts) == len(found) == 4
    linked, deeper, fed = (
        found[f"{NEWS}/water-sampling-results"],
        found[f"{NEWS}/water-lab-method"],
        found[f"{NEWS}/water-supply-denial"],
    )
    assert (linked.discovery_method, linked.discovery_parent_url, linked.depth) == (
        DiscoveryMethod.HYPERLINK,
        SEED_URL,
        1,
    )
    assert (deeper.discovery_parent_url, deeper.depth) == (linked.requested_url, 2)
    assert (fed.discovery_method, fed.discovery_parent_url) == (
        DiscoveryMethod.FEED,
        CORPUS.feed_urls[0],
    )
    # Every stored version carries the digest of the bytes the corpus manifest declares.
    declared = {document.url: document.sha256 for document in CORPUS.documents}
    for artifact in result.artifacts:
        assert artifact.provenance.connector == "fixture"
        assert artifact.content_digest == declared[artifact.source_url]
    assert result.budget.discovery_requests == 1
    assert result.budget.page_fetch_attempts == 4


def test_links_outside_the_allowlist_are_recorded_and_never_requested():
    requested: list[str] = []
    result = asyncio.run(collect_corpus(request(), "test", requested))
    decisions = {event.url: event.decision for event in result.discovery_trace}
    refused = (
        "http://checkpoint.example/internal/water-notice-draft",
        "http://rumour-board.example/threads/town-a-water",
    )
    for url in refused:
        assert decisions[url] is FrontierDecision.SKIPPED_OUT_OF_POLICY
        assert url not in requested
    # The corpus really serves the internal page: only the source policy keeps the run out.
    assert any(document.url == refused[0] for document in CORPUS.documents)
    assert all(CORPUS.policy.permits(url) or url.endswith("/robots.txt") for url in requested)
    assert all(urlsplit(url).hostname == "checkpoint.example" for url in requested)
    assert decisions[f"{NEWS}/market-day-programme"] is FrontierDecision.SKIPPED_LOW_RELEVANCE
    assert "out_of_policy_links" in {item.code for item in result.coverage_limitations}


def test_corpus_refuses_hosted_mode_and_changed_request():
    with pytest.raises(ValueError, match="hosted"):
        asyncio.run(collect_corpus(request(), "hosted"))
    for change in (
        {"seed_url": "https://www.gov.uk/"},
        {"seed_url": f"{NEWS}/water-sampling-results"},
        {"max_depth": 3},
        {"budget": request().budget.model_copy(update={"max_page_fetches": 50})},
    ):
        with pytest.raises(ValueError, match="trusted"):
            asyncio.run(collect_corpus(request().model_copy(update=change), "test"))


def test_worker_empty_queue_and_hosted_guard(monkeypatch):
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: None)
    assert asyncio.run(worker.run_once(settings())) is False
    with pytest.raises(ValueError):
        asyncio.run(worker.run_once(settings(checkpoint_environment="hosted")))


def test_worker_records_sanitized_exception_and_does_not_finish(monkeypatch, caplog):
    job = {"request": request().model_dump(mode="json")}
    retried = []
    monkeypatch.setattr(checkpoint_store, "claim", lambda *_: job)
    monkeypatch.setattr(checkpoint_store, "retry_or_fail", lambda *args: retried.append(args))

    async def broken(*_):
        raise RuntimeError("sensitive source content")

    monkeypatch.setattr(worker, "collect_corpus", broken)
    assert asyncio.run(worker.run_once(settings())) is True
    assert retried == [(settings(), job)]
    assert "sensitive" not in caplog.text


def test_manifest_adapter_loads_evaluation_dataset_and_enforces_reserved_hosts(tmp_path):
    import json

    # Manifests name files as data/synthetic/<family>/<file>; the directory must be that family.
    tmp_path = tmp_path / "ville_a"
    tmp_path.mkdir()

    (tmp_path / "original.html").write_text(
        '<!DOCTYPE html><html lang="fr"><head><meta name="publication_date" '
        'content="2026-11-14T19:00:00Z"><title>Original</title></head><body><main>'
        '<p>Synthetic blackout notice in Ville A. See <a href="http://blog.example/rumeur.html">'
        "rumour</a>.</p></main></body></html>"
    )
    (tmp_path / "rumeur.html").write_text(
        '<!DOCTYPE html><html lang="fr"><head><meta name="publication_date" '
        'content="2026-11-14T19:45:00Z"><title>Rumeur</title></head><body><main>'
        "<p>Synthetic blackout rumour in Ville A.</p></main></body></html>"
    )
    (tmp_path / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        "<title>Synthetic</title><link>http://ville-a.example/</link><item>"
        "<title>Blackout Ville A</title><link>http://blog.example/rumeur.html</link>"
        "<description>Synthetic blackout rumour in Ville A.</description></item></channel></rss>"
    )
    dataset = {
        "family_id": "villeA_blackout",
        "split": "development",
        "synthetic": True,
        "documents": [
            {
                "item_id": "doc_01_original",
                "fictional_source_url": "http://ville-a.example/original.html",
                "fixture_path": "data/synthetic/ville_a/original.html",
                "declared_publication_date": "2026-11-14T19:00:00Z",
                "intended_evidence_role": "seed",
                "expected_explicit_links": ["http://blog.example/rumeur.html"],
                "reuse_permission": "synthetic_eval_only",
            },
            {
                "item_id": "doc_02_rumeur",
                "fictional_source_url": "http://blog.example/rumeur.html",
                "fixture_path": "data/synthetic/ville_a/rumeur.html",
                "declared_publication_date": "2026-11-14T19:45:00Z",
                "intended_evidence_role": "opposing_cause",
                "expected_explicit_links": [],
                "reuse_permission": "synthetic_eval_only",
            },
        ],
    }
    (tmp_path / "dataset_initial.json").write_text(json.dumps(dataset))
    loaded = load_corpus(FixtureFamily.in_directory(tmp_path))
    assert loaded.family_id == "villeA_blackout"
    assert loaded.seed_urls == ("http://ville-a.example/original.html",)
    assert loaded.feed_urls == ("http://ville-a.example/feed.xml",)
    req = acquisition_request(
        str(uuid4()),
        str(uuid4()),
        "http://ville-a.example/original.html",
        FixtureFamily.in_directory(tmp_path),
    )
    result = asyncio.run(collect_corpus(req, "test", family=FixtureFamily.in_directory(tmp_path)))
    assert result.status == "complete"
    assert len(result.artifacts) == 2
    assert all(a.declared_published_at is not None for a in result.artifacts)
    assert all(a.declared_published_at.parsed is not None for a in result.artifacts)

    bad_dir = tmp_path.parent / "bad" / "ville_a"
    bad_dir.mkdir(parents=True)
    (bad_dir / "original.html").write_text((tmp_path / "original.html").read_text())
    bad_dataset = {
        **dataset,
        "documents": [
            {
                **dataset["documents"][0],
                "fictional_source_url": "http://ville-a.example.com/original.html",
            }
        ],
    }
    (bad_dir / "dataset_initial.json").write_text(json.dumps(bad_dataset))
    with pytest.raises(ValueError, match=r"original\.html.*\.example or \.test"):
        load_corpus(FixtureFamily.in_directory(bad_dir))
