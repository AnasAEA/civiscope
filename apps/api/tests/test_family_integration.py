"""One training family through the real API, Postgres queue, worker, BM25 and private receipt.

Gold labels are read here, on the test side only, to check that BM25's suggestions point at
documents the corpus author related to the seed. Nothing here tells the collector or retrieval
which documents or relationships to expect.
"""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from retrieval_doubles import Raises
from test_checkpoint import submission

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import DATA_DIR, collect_corpus, family_for_seed, load_corpus
from civiscope_api.contracts import (
    AcquisitionRequest,
    MachineInvestigationVersion,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.investigation import investigate
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION
from civiscope_api.investigation.retrieval import (
    BM25_SCORE_LIMITATION,
    NO_RETRIEVAL_LIMITATION,
    SeedAnchoredBM25,
)
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration

FAMILY = "boue_bleue_toxique"
SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
GOLD_KEYS = {"ground_truth_relations", "intended_evidence_role", "source_item", "target_item"}


def gold_manifest() -> dict:
    return json.loads((DATA_DIR / f"dataset_{FAMILY}.json").read_text())


def keys_in(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_in(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_in(item)}
    return set()


def submit(client, **overrides):
    response = client.post("/reports", json=submission(submitted_url=SEED, **overrides))
    assert response.status_code == 202
    return response.json()


def bearer(accepted) -> dict:
    return {"Authorization": f"Bearer {accepted['private_token']}"}


def read_receipt(client, accepted) -> dict:
    response = client.get(f"/receipts/{accepted['receipt_id']}", headers=bearer(accepted))
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def job_row(database, accepted) -> dict:
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            """SELECT j.* FROM investigation_jobs j JOIN receipts c ON c.job_id = j.id
               WHERE c.id = %s""",
            (accepted["receipt_id"],),
        ).fetchone()


def test_a_training_family_report_gets_bm25_suggestions_in_its_private_receipt(database):
    assert database.retrieval_mode == "bm25"  # server configuration, not the caller
    client = TestClient(create_app(database))
    payload = submission(submitted_url=SEED)
    accepted = client.post("/reports", json=payload).json()
    # A retry with the same idempotency key is the same report.
    assert client.post("/reports", json=payload).json() == accepted
    assert asyncio.run(worker.run_once(database)) is True
    assert asyncio.run(worker.run_once(database)) is True  # the investigation's reassembly
    assert asyncio.run(worker.run_once(database)) is False

    receipt = read_receipt(client, accepted)
    assert receipt["status"] == "succeeded"
    version = MachineInvestigationVersion.model_validate(receipt["investigation"])
    job = job_row(database, accepted)

    # Only the submitted URL is initial evidence; the rest was found by the run.
    request = AcquisitionRequest.model_validate(job["request"])
    assert request.seed_url == SEED
    assert request.source_policy == load_corpus(family_for_seed(SEED)).policy.ref
    pages = receipt["machine_version"]["pages"]
    seeds = [page for page in pages if page["discovery_method"] == "seed"]
    assert [page["requested_url"] for page in seeds] == [SEED]
    assert len(pages) > 1
    assert {"hyperlink", "feed"} <= {page["discovery_method"] for page in pages}

    # No evaluation label went to the collector or came back out of it.
    assert not GOLD_KEYS & (keys_in(job["request"]) | keys_in(job["result"]))
    roles = {d["intended_evidence_role"] for d in gold_manifest()["documents"]} - {"seed"}
    assert not any(role in json.dumps(job["request"]) for role in roles)

    # Provenance and limitations are recorded with the version.
    with checkpoint_store.connection(database) as conn:
        stored = conn.execute(
            "SELECT count(*) AS n FROM run_artifacts WHERE job_id = %s", (job["id"],)
        ).fetchone()["n"]
    assert stored == len(version.artifacts) == len(pages)
    assert BM25_SCORE_LIMITATION in version.analysis_limitations
    assert NO_RETRIEVAL_LIMITATION not in version.analysis_limitations  # no silent NoRetrieval
    assert "bm25s-lucene" in {method.name for method in version.methods}

    # Observed and inferred findings are told apart, and BM25 only claims topical similarity.
    observed = [r for r in version.relationships if r.basis == "observed"]
    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert observed and inferred
    assert all("score" not in r.model_dump() for r in observed)
    for relationship in inferred:
        assert relationship.method.name == "bm25s-lucene"
        assert relationship.relationship_type is RelationshipType.TOPICAL_SIMILARITY
        assert relationship.score_semantics is ScoreSemantics.LEXICAL_BM25

    # Every quoted span resolves against the text the run stored, served to the token holder.
    texts = {}
    for ref in version.artifacts:
        response = client.get(
            f"/receipts/{accepted['receipt_id']}/artifacts/{ref.version_id}",
            headers=bearer(accepted),
        )
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        artifact = response.json()
        assert artifact["provenance"]["run_id"] == version.run_id
        texts[ref.version_id] = artifact["text"]
    for relationship in version.relationships:
        for span in relationship.supporting_spans:
            assert texts[span.artifact_version_id][span.start : span.end] == span.quote

    # At least one suggestion links documents the corpus author related (gold read here only).
    gold = gold_manifest()
    url_of = {d["item_id"]: d["fictional_source_url"] for d in gold["documents"]}
    version_of = {page["requested_url"]: page["version_id"] for page in pages}
    gold_pairs = {
        frozenset(
            (version_of.get(url_of[r["source_item"]]), version_of.get(url_of[r["target_item"]]))
        )
        for r in gold["ground_truth_relations"]
    }
    assert {frozenset((r.source_version_id, r.target_version_id)) for r in inferred} & gold_pairs

    # Chronology covers every version, with declared dates where a source gave one.
    assert {entry.version_id for entry in version.chronology} == set(texts)
    assert any(entry.declared_published_at for entry in version.chronology)


def test_a_failing_provider_still_gives_an_observed_only_version(database):
    client = TestClient(create_app(database))
    accepted = submit(client)
    assert asyncio.run(worker.run_once(database, Raises())) is True
    receipt = read_receipt(client, accepted)
    assert receipt["status"] == "succeeded"
    version = MachineInvestigationVersion.model_validate(receipt["investigation"])
    assert version.relationships
    assert {r.basis for r in version.relationships} == {"observed"}
    assert RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations


def test_finish_stores_everything_or_nothing(database, monkeypatch):
    client = TestClient(create_app(database))
    submit(client)
    job = checkpoint_store.claim(database)
    run = asyncio.run(collect_corpus(AcquisitionRequest.model_validate(job["request"]), "test"))
    version = investigate(run, SeedAnchoredBM25())

    def broken(result):
        raise RuntimeError("failure after the artifacts were written")

    # finish() writes artifact versions first, then run pages: break it between the two.
    monkeypatch.setattr(checkpoint_store, "stored_pages", broken)
    with pytest.raises(RuntimeError):
        checkpoint_store.finish(database, job, run, version)

    def counts():
        with checkpoint_store.connection(database) as conn:
            return (
                conn.execute("SELECT count(*) AS n FROM artifact_versions").fetchone()["n"],
                conn.execute("SELECT count(*) AS n FROM run_artifacts").fetchone()["n"],
                conn.execute(
                    "SELECT status, investigation FROM investigation_jobs "
                    "WHERE kind = 'contribution'"
                ).fetchone(),
            )

    assert counts() == (0, 0, {"status": "running", "investigation": None})
    monkeypatch.undo()
    assert checkpoint_store.finish(database, job, run, version) is True
    artifacts, pages, row = counts()
    assert artifacts == pages == len(run.artifacts)
    assert row["status"] == "succeeded"


def test_receipts_and_their_evidence_need_their_own_token(database):
    client = TestClient(create_app(database))
    family = submit(client)
    town = client.post("/reports", json=submission()).json()  # the internal Town A seed
    for _ in range(4):
        assert asyncio.run(worker.run_once(database)) is True
    family_versions = [
        ref["version_id"] for ref in read_receipt(client, family)["investigation"]["artifacts"]
    ]
    town_versions = [
        ref["version_id"] for ref in read_receipt(client, town)["investigation"]["artifacts"]
    ]
    assert not set(family_versions) & set(town_versions)

    own = f"/receipts/{family['receipt_id']}/artifacts/{family_versions[0]}"
    assert client.get(own).status_code == 401
    assert client.get(own, headers={"Authorization": "Bearer wrong"}).status_code == 404
    assert client.get(own, headers=bearer(town)).status_code == 404
    assert client.get(own, headers=bearer(family)).status_code == 200
    # A real version from another run, with this receipt's valid token: same 404.
    other = f"/receipts/{family['receipt_id']}/artifacts/{town_versions[0]}"
    response = client.get(other, headers=bearer(family))
    assert response.status_code == 404
    assert response.json() == {"detail": "Artifact not found"}
    unknown = f"/receipts/{town['receipt_id'][:-1]}0/artifacts/{family_versions[0]}"
    assert client.get(unknown, headers=bearer(family)).status_code == 404
