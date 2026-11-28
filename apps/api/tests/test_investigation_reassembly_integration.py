"""Reassembly (issue #38, part 2) against a real PostgreSQL: V1 → contribution → V2.

Contribution jobs collect; one reassemble job per investigation builds the union of all the
contributions' evidence and is the only job that publishes version records. Decisions A–D are
Anas's 18 November approvals on #38.
"""

import asyncio
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from investigation_steps import (
    EXTRA,
    KNOWN,
    NO_RETRIEVAL,
    assemble,
    claim,
    collect,
    contribute,
    first_version,
    history,
    investigation_of,
    job_row,
    post_report,
    reassemble,
    settle,
)
from psycopg.types.json import Jsonb
from retrieval_doubles import FirstPassages, NeverReturns
from test_checkpoint import SEED_URL, submission
from test_checkpoint_integration import drain, receipt_of

from civiscope_api import checkpoint_store, reassembly, worker
from civiscope_api.checkpoint_corpus import (
    CONTRIBUTION_BUDGET,
    INTERNAL_FAMILY,
    collect_corpus,
    contribution_request,
)
from civiscope_api.contracts import (
    AcquisitionRequest,
    MachineInvestigationVersion,
    ReportSubmission,
)
from civiscope_api.investigation import assemble_investigation
from civiscope_api.investigation.retrieval import SeedAnchoredBM25, with_anchor
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration

ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
FAMILY_SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
V2_PAGE = "http://global-eco.example/english_paraphrase.html"  # decision D


def page_version(database, job_id, url):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            "SELECT version_id FROM run_artifacts WHERE job_id = %s AND requested_url = %s",
            (job_id, url),
        ).fetchone()["version_id"]


def contribution_job(database, accepted):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            """SELECT j.* FROM investigation_jobs j JOIN receipts r ON r.job_id = j.id
               WHERE r.id = %s""",
            (accepted.receipt_id,),
        ).fetchone()


def reassemble_jobs(database, investigation_id):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            """SELECT * FROM investigation_jobs WHERE investigation_id = %s
               AND kind = 'reassemble' ORDER BY created_at""",
            (investigation_id,),
        ).fetchall()


# --- The 20 November gate: V1 → contribution → V2, real worker, BM25 ---------------------------


def test_a_contribution_gives_v2_with_a_diff_and_a_rerun_gives_no_v3(database):
    """Decisions A–D end to end: real API, Postgres queue, worker, BM25 and family corpus."""
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission(submitted_url=FAMILY_SEED)).json()
    assert drain(database) == 2  # the report's collection, then the investigation's reassembly
    investigation_id = receipt_of(client, accepted)["investigation"]["investigation_id"]
    investigation, [v1] = history(database, investigation_id)
    # The receipt keeps its own run's version; the record is the investigation's, same content.
    assert (
        receipt_of(client, accepted)["investigation"]["machine_version_id"]
        == (v1["machine_version_id"])
    )
    assert v1["version"]["changes"] is None
    assert (investigation["revision"], investigation["applied_revision"]) == (2, 2)

    # Decision D: a page the seed run did not collect (its feed item was filtered out).
    assert V2_PAGE not in {a["source_url"] for a in v1["version"]["artifacts"]}
    added = contribute(database, investigation_id, V2_PAGE)
    assert drain(database) == 2  # the contribution's collection, then reassembly

    # Decision C: the contribution fetched that one page at depth 0, nothing else.
    run = contribution_job(database, added)["result"]
    assert [(a["requested_url"], a["depth"]) for a in run["acquisitions"]] == [(V2_PAGE, 0)]
    assert run["budget"]["discovery_requests"] == 0
    assert receipt_of(client, added.model_dump(mode="json"))["status"] == "succeeded"

    investigation, [one, two] = history(database, investigation_id)
    changes = two["version"]["changes"]
    assert changes["previous_version_id"] == one["machine_version_id"]
    new_page = page_version(database, contribution_job(database, added)["id"], V2_PAGE)
    assert changes["added_artifact_versions"] == [new_page]
    assert not changes["removed_artifact_versions"]
    assert two["previous_version_record_id"] == one["version_record_id"]
    assert investigation["current_version_record_id"] == two["version_record_id"]
    assert investigation["revision"] == investigation["applied_revision"] == 4

    # Decision B: BM25 suggestions are ranked against the investigation's own seed page.
    manifest = job_row(database, {"id": two["job_id"]})["assembly_manifest"]
    seed = page_version(database, manifest["contributions"][0]["job_id"], FAMILY_SEED)
    assert manifest["anchor_version_id"] == seed
    inferred = [r for r in two["version"]["relationships"] if r["basis"] == "machine_inferred"]
    assert inferred and all(
        seed in (r["source_version_id"], r["target_version_id"]) for r in inferred
    )

    # The same page again is no new evidence: processed and applied, but no V3.
    contribute(database, investigation_id, V2_PAGE)
    assert drain(database) == 2
    investigation, records = history(database, investigation_id)
    assert len(records) == 2
    assert investigation["revision"] == investigation["applied_revision"] == 5
    assert investigation["applied_job_id"] == reassemble_jobs(database, investigation_id)[-1]["id"]


# --- Publication by reassembly ------------------------------------------------------------------


def test_the_first_version_is_published_by_the_reassemble_job(database):
    accepted = post_report(database)
    investigation_id = investigation_of(database, accepted)
    collection = claim(database, "contribution")
    assert collect(database, collection) is True
    # Collected, not yet assembled: pending, and the reassemble job was woken in that commit.
    investigation, records = history(database, investigation_id)
    assert records == [] and (investigation["revision"], investigation["applied_revision"]) == (
        1,
        0,
    )
    [queued] = reassemble_jobs(database, investigation_id)
    assert (queued["status"], queued["report_id"], queued["contribution_id"]) == (
        "queued",
        None,
        None,
    )

    job = claim(database, "reassemble")
    manifest = job["assembly_manifest"]
    [entry] = manifest["contributions"]
    assert (entry["job_id"], entry["outcome"]) == (str(collection["id"]), "succeeded")
    assert entry["attribution"]["kind"] == "anonymous"
    assert manifest["anchor_version_id"] == page_version(database, collection["id"], SEED_URL)
    assert manifest["snapshot_revision"] == 1 and manifest["rejected_relationship_ids"] == []
    assert len(manifest["artifacts"]) == 4
    assert all(e["contributor_principal_ids"] == [None] for e in manifest["artifacts"].values())
    assert reassemble(database, job) is True

    investigation, [record] = history(database, investigation_id)
    assert (record["sequence"], record["job_id"], record["input_revision"]) == (1, job["id"], 1)
    assert investigation["current_version_record_id"] == record["version_record_id"]
    assert (investigation["revision"], investigation["applied_revision"]) == (2, 2)
    assert investigation["applied_job_id"] == job["id"]


def test_a_rerun_without_new_evidence_adds_no_record(database):
    investigation_id, first = first_version(database)
    with checkpoint_store.connection(database) as conn:  # e.g. a correction's wakeup
        conn.execute("SELECT 1 FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,))
        assert checkpoint_store.request_reassembly(conn, investigation_id, 2) == 3
    job = claim(database, "reassemble")
    union, version = assemble(database, job)
    assert version.changes.is_empty
    assert checkpoint_store.finish(database, job, union, version) is True
    investigation, records = history(database, investigation_id)
    assert len(records) == 1
    assert (investigation["revision"], investigation["applied_revision"]) == (3, 3)
    assert investigation["applied_job_id"] == job["id"] != first["id"]  # applied, no record


def test_reassembly_waits_until_every_contribution_has_collected(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    contribute(database, investigation_id, KNOWN)
    assert collect(database, claim(database, "contribution")) is True  # wakes reassembly
    slow = claim(database, "contribution")
    assert claim(database) is None  # the reassemble job is queued but deferred
    assert collect(database, slow) is True
    job = claim(database, "reassemble")
    assert len(job["assembly_manifest"]["contributions"]) == 3


def test_a_contribution_accepted_during_reassembly_requeues_it_and_both_are_included(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, version = assemble(database, job)
    contribute(database, investigation_id, KNOWN)  # revision moves after the claim

    assert checkpoint_store.finish(database, job, union, version) is False
    row = job_row(database, job)
    assert (row["status"], row["attempts"], row["assembly_manifest"]) == ("queued", 0, None)
    investigation, records = history(database, investigation_id)
    assert len(records) == 1 and investigation["applied_revision"] < investigation["revision"]

    settle(database)  # the new contribution collects, then the requeued job assembles both
    investigation, [_, two] = history(database, investigation_id)
    assert two["job_id"] == job["id"]
    included = job_row(database, job)["assembly_manifest"]["contributions"]
    assert len(included) == 3 and {c["outcome"] for c in included} == {"succeeded"}
    assert investigation["revision"] == investigation["applied_revision"]


def test_a_stale_reassembly_cannot_replace_the_applied_job(database):
    investigation_id, first = first_version(database)
    with checkpoint_store.connection(database) as conn:
        conn.execute("SELECT 1 FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,))
        checkpoint_store.request_reassembly(conn, investigation_id, 2)
    job = claim(database, "reassemble")
    assert job["snapshot_applied_job_id"] == first["id"]
    union, version = assemble(database, job)
    # Another job applied a result meanwhile, moving neither revision nor pointer.
    with checkpoint_store.connection(database) as conn:
        collection = conn.execute(
            """SELECT id FROM investigation_jobs WHERE investigation_id = %s
               AND kind = 'contribution'""",
            (investigation_id,),
        ).fetchone()["id"]
        conn.execute(
            "UPDATE investigations SET applied_job_id = %s WHERE id = %s",
            (collection, investigation_id),
        )
    assert checkpoint_store.finish(database, job, union, version) is False
    assert job_row(database, job)["status"] == "queued"
    assert history(database, investigation_id)[0]["applied_job_id"] == collection


def test_a_version_not_compared_with_the_current_one_is_refused(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, version = assemble(database, job, compare=False)
    with pytest.raises(ValueError, match="not compared"):
        checkpoint_store.finish(database, job, union, version)
    assert job_row(database, job)["result"] is None
    assert len(history(database, investigation_id)[1]) == 1


def test_a_version_not_built_from_the_manifest_is_refused(database):
    post_report(database)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, _ = assemble(database, job)
    fewer = union.model_copy(update={"artifacts": union.artifacts[:-1], "relationships": ()})
    version = assemble_investigation(fewer, reassembly.unanchored_analysis(fewer, NO_RETRIEVAL))
    with pytest.raises(ValueError, match="manifest"):
        checkpoint_store.finish(database, job, union, version)


def test_the_manifest_check_does_not_depend_on_jsonb_key_order(database):
    # IDs are opaque: nothing promises they all have the same length. JSONB returns object keys
    # shortest first, so a longer ID that sorts first comes back last.
    manifest = {"artifacts": {"av_aaa": {}, "av_zz": {}}}
    with checkpoint_store.connection(database) as conn:
        stored = conn.execute("SELECT %s::jsonb AS m", (Jsonb(manifest),)).fetchone()["m"]
    assert list(stored["artifacts"]) == ["av_zz", "av_aaa"]
    assert checkpoint_store._manifest_artifact_ids(stored) == ["av_aaa", "av_zz"]


def test_a_run_not_built_from_the_manifest_is_refused(database):
    # The test above this pair hands finish() the full run and a smaller version, so the version
    # check catches it. Here the run itself is missing an artifact.
    post_report(database)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, _ = assemble(database, job)
    fewer = union.model_copy(update={"artifacts": union.artifacts[:-1], "relationships": ()})
    with pytest.raises(ValueError, match="the run was not built from the job's manifest"):
        checkpoint_store.finish(database, job, fewer)


def test_finish_compares_the_run_with_the_sorted_manifest(database, monkeypatch):
    # Artifact version IDs are all 35 characters today, so JSONB key order happens to be sorted
    # and no real run can tell the two apart. This checks finish() goes through the helper that
    # the JSONB test covers.
    real = checkpoint_store._manifest_artifact_ids
    calls = []

    def spy(manifest):
        calls.append(manifest)
        return real(manifest)

    monkeypatch.setattr(checkpoint_store, "_manifest_artifact_ids", spy)
    post_report(database)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, version = assemble(database, job)
    assert checkpoint_store.finish(database, job, union, version) is True
    run_ids = sorted(a.version_id for a in union.artifacts)
    assert [sorted(m["artifacts"]) for m in calls] == [run_ids]


def test_publication_is_all_or_nothing(database, monkeypatch):
    investigation_id = investigation_of(database, post_report(database))
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, version = assemble(database, job)
    publish = checkpoint_store._publish

    def fail_after_the_last_write(*args):
        publish(*args)
        raise RuntimeError("failure after the pointer moved")

    monkeypatch.setattr(checkpoint_store, "_publish", fail_after_the_last_write)
    with pytest.raises(RuntimeError):
        checkpoint_store.finish(database, job, union, version)
    investigation, records = history(database, investigation_id)
    assert records == [] and investigation["current_version_record_id"] is None
    assert (investigation["revision"], investigation["applied_revision"]) == (1, 0)
    row = job_row(database, job)
    assert (row["status"], row["result"]) == ("running", None)


def test_a_finished_jobs_inputs_are_frozen(database):
    _, job = first_version(database)
    with (
        pytest.raises(psycopg.errors.RaiseException, match="frozen"),
        checkpoint_store.connection(database) as conn,
    ):
        conn.execute(
            "UPDATE investigation_jobs SET assembly_manifest = '{}' WHERE id = %s", (job["id"],)
        )


def test_reassemble_jobs_coalesce_into_one(database):
    investigation_id, _ = first_version(database)
    with checkpoint_store.connection(database) as conn:
        conn.execute("SELECT 1 FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,))
        assert checkpoint_store.request_reassembly(conn, investigation_id, 2) == 3
        assert checkpoint_store.request_reassembly(conn, investigation_id, 3) == 4
        with pytest.raises(checkpoint_store.StaleRevision):
            checkpoint_store.request_reassembly(conn, investigation_id, 3)
    queued = [j for j in reassemble_jobs(database, investigation_id) if j["status"] == "queued"]
    assert len(queued) == 1
    with (
        pytest.raises(psycopg.errors.UniqueViolation),
        checkpoint_store.connection(database) as conn,
    ):
        conn.execute(
            """INSERT INTO investigation_jobs (id, request, investigation_id, kind)
               SELECT gen_random_uuid(), request, investigation_id, 'reassemble'
               FROM investigation_jobs WHERE id = %s""",
            (queued[0]["id"],),
        )


# --- Terminal failures and incomplete evidence (audit P1) --------------------------------------


def test_a_terminal_contribution_failure_still_reassembles_and_is_never_called_complete(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    failing = claim(database, "contribution")
    with checkpoint_store.connection(database) as conn:  # its last attempt
        conn.execute("UPDATE investigation_jobs SET attempts = 3 WHERE id = %s", (failing["id"],))
    checkpoint_store.retry_or_fail(database, failing)
    assert job_row(database, failing)["status"] == "failed"

    job = claim(database, "reassemble")  # woken by the failure, not left pending
    [_, entry] = job["assembly_manifest"]["contributions"]
    assert (entry["outcome"], entry["artifact_version_ids"]) == ("failed", [])
    assert reassemble(database, job) is True
    investigation, [one, two] = history(database, investigation_id)
    assert investigation["revision"] == investigation["applied_revision"]
    assert two["version"]["run_status"] == "partial"  # never "complete" with a page missing
    assert one["version"]["run_status"] == "complete"
    assert {a["version_id"] for a in two["version"]["artifacts"]} == {
        a["version_id"] for a in one["version"]["artifacts"]
    }  # earlier evidence kept
    details = [c["detail"] for c in two["version"]["coverage_limitations"]]
    assert any("1 contribution(s) could not be collected" in d for d in details)


def test_an_expired_last_lease_on_a_contribution_also_wakes_reassembly(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    crashed = claim(database, "contribution")
    with checkpoint_store.connection(database) as conn:
        conn.execute(
            """UPDATE investigation_jobs SET attempts = 3,
               lease_until = now() - interval '1 second' WHERE id = %s""",
            (crashed["id"],),
        )
    assert claim(database, "reassemble")["assembly_manifest"]["contributions"][1]["outcome"] == (
        "failed"
    )


def test_unprocessed_evidence_is_never_marked_applied(database):
    investigation_id = investigation_of(database, post_report(database))
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union, version = assemble(database, job)
    # An input recorded without moving the revision (a faulty path): finish must still see it.
    report = ReportSubmission.model_validate(submission())
    with checkpoint_store.connection(database) as conn:
        report_id = uuid4()
        conn.execute(
            """INSERT INTO reports (id, collection_id, idempotency_key, payload_fingerprint,
                   submission) VALUES (%s, %s, %s, %s, '{}')""",
            (report_id, report.collection_id, report.idempotency_key, report.payload_fingerprint()),
        )
        conn.execute(
            "INSERT INTO contributions (id, investigation_id, report_id) VALUES (%s, %s, %s)",
            (uuid4(), investigation_id, report_id),
        )
    assert checkpoint_store.finish(database, job, union, version) is False
    assert history(database, investigation_id)[1] == []
    assert claim(database) is None  # deferred: that contribution has no finished collection


def test_without_the_original_page_there_are_no_suggestions_but_still_a_version(database):
    investigation_id = investigation_of(database, post_report(database))
    failing = claim(database, "contribution")
    with checkpoint_store.connection(database) as conn:
        conn.execute("UPDATE investigation_jobs SET attempts = 3 WHERE id = %s", (failing["id"],))
    checkpoint_store.retry_or_fail(database, failing)
    # Nothing collected: processed, but no version is invented.
    empty = claim(database, "reassemble")
    assert reassemble(database, empty) is True
    investigation, records = history(database, investigation_id)
    assert records == [] and investigation["revision"] == investigation["applied_revision"] == 1
    assert job_row(database, empty)["status"] == "failed"

    contribute(database, investigation_id, EXTRA)
    settle(database, FirstPassages())
    _, [record] = history(database, investigation_id)
    version = record["version"]
    assert (
        job_row(database, {"id": record["job_id"]})["assembly_manifest"]["anchor_version_id"]
        is None
    )
    assert reassembly.ANCHOR_MISSING_LIMITATION in version["analysis_limitations"]
    assert {r["basis"] for r in version["relationships"]} <= {"observed"}
    assert version["run_status"] == "partial"


# --- Decision B: the BM25 anchor ---------------------------------------------------------------


def test_bm25_ranks_against_the_named_anchor_not_the_first_page_collected_as_a_seed(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    union = checkpoint_store.union_for(database, job)
    anchor = job["assembly_manifest"]["anchor_version_id"]
    # Two pages were collected as the seed of their own run; put the contributed one first.
    contributed = next(a for a in union.artifacts if a.source_url == EXTRA)
    assert contributed.provenance.discovery_method.value == "seed"
    reordered = (contributed, *(a for a in union.artifacts if a is not contributed))

    def pairs(relationships):
        return {frozenset((r.source_version_id, r.target_version_id)) for r in relationships}

    guessed = SeedAnchoredBM25().related(reordered)
    named = with_anchor(SeedAnchoredBM25(), anchor).related(reordered)
    assert guessed and all(
        contributed.version_id in (r.source_version_id, r.target_version_id) for r in guessed
    )
    assert named and all(anchor in (r.source_version_id, r.target_version_id) for r in named)
    assert pairs(named) != pairs(guessed)


# --- Decision C: what a contribution may add ----------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://checkpoint.example/news/feed.xml",  # a feed, not an HTML document
        "http://checkpoint.example/internal/water-notice-draft",  # out-of-policy control
        FAMILY_SEED,  # another family's page
        "http://checkpoint.example/news/unregistered",
        "https://www.gov.uk/",
    ],
)
def test_a_contribution_must_be_a_registered_html_page_of_the_family(database, url):
    investigation_id, _ = first_version(database)
    with pytest.raises(ValueError, match="registered"):
        contribute(database, investigation_id, url)
    assert history(database, investigation_id)[0]["revision"] == 2


def test_contributions_are_idempotent_per_investigation(database):
    investigation_id, _ = first_version(database)
    other_id, _ = first_version(database)
    first = contribute(database, investigation_id, EXTRA, key="client-key-1")
    assert contribute(database, investigation_id, EXTRA, key="client-key-1") == first
    with pytest.raises(checkpoint_store.IdempotencyConflict):
        contribute(database, investigation_id, KNOWN, key="client-key-1")
    # The same client key in another investigation is another contribution.
    assert contribute(database, other_id, EXTRA, key="client-key-1") != first
    assert history(database, investigation_id)[0]["revision"] == 3
    with pytest.raises(LookupError):
        contribute(database, uuid4(), EXTRA)
    report = ReportSubmission.model_validate(submission(collection_id="other-collection"))
    with (
        pytest.raises(ValueError, match="collection"),
        checkpoint_store.connection(database) as conn,
    ):
        checkpoint_store.contribute(conn, investigation_id, report, "key-not-used")


def test_a_contribution_request_is_one_page_at_depth_zero():
    request = contribution_request(str(uuid4()), str(uuid4()), EXTRA, INTERNAL_FAMILY)
    assert (request.max_depth, request.budget) == (0, CONTRIBUTION_BUDGET)
    assert (CONTRIBUTION_BUDGET.max_page_fetches, CONTRIBUTION_BUDGET.max_discovery_requests) == (
        1,
        0,
    )
    requested: list[str] = []
    result = asyncio.run(collect_corpus(request, "test", requested))
    assert [url for url in requested if not url.endswith("/robots.txt")] == [EXTRA]
    assert [a.requested_url for a in result.acquisitions] == [EXTRA]
    # Anything else at depth 0 is refused before any fetch.
    tampered = [
        request.model_copy(
            update={"seed_url": "http://checkpoint.example/internal/water-notice-draft"}
        ),
        request.model_copy(
            update={"budget": CONTRIBUTION_BUDGET.model_copy(update={"max_page_fetches": 2})}
        ),
    ]
    for bad in tampered:
        with pytest.raises(ValueError, match="trusted"):
            asyncio.run(collect_corpus(AcquisitionRequest.model_validate(bad.model_dump()), "test"))


# --- #18 integration hooks and worker suppression -----------------------------------------------


def test_attribution_of_every_supplier_is_kept_through_deduplication(database):
    reporter, contributor, operator = uuid4(), uuid4(), uuid4()
    with checkpoint_store.connection(database) as conn:
        conn.cursor().executemany(
            "INSERT INTO principals (id, kind, credential_digest) VALUES (%s, 'human', %s)",
            [(principal, str(principal)) for principal in (reporter, contributor, operator)],
        )
    report = ReportSubmission.model_validate(submission())
    with checkpoint_store.connection(database) as conn:
        accepted = checkpoint_store.intake(
            conn,
            report,
            database.receipt_signing_key.get_secret_value(),
            attribution=checkpoint_store.BootstrapAttribution(reporter, operator),
        )
    investigation_id = investigation_of(database, accepted.model_dump(mode="json"))
    settle(database)
    trusted = checkpoint_store.BootstrapAttribution(contributor, operator)
    contribute(database, investigation_id, EXTRA, attribution=trusted)
    contribute(database, investigation_id, KNOWN, attribution=trusted)  # already supplied by R
    settle(database)

    with checkpoint_store.connection(database) as conn:
        applied = conn.execute(
            "SELECT applied_job_id FROM investigations WHERE id = %s", (investigation_id,)
        ).fetchone()["applied_job_id"]
        loaded = checkpoint_store.load_attributions(conn, investigation_id, applied)
        contributions = {row["id"] for row in conn.execute("SELECT id FROM contributions")}
        with pytest.raises(LookupError):
            checkpoint_store.load_attributions(conn, uuid4(), applied)
    assert (loaded.investigation_id, loaded.applied_job_id) == (investigation_id, applied)
    assert loaded.contribution_ids == contributions
    suppliers = loaded.artifact_contributors
    with checkpoint_store.connection(database) as conn:
        by_url = {
            row["requested_url"]: row["version_id"]
            for row in conn.execute("SELECT requested_url, version_id FROM run_artifacts")
        }
    assert suppliers[by_url[SEED_URL]] == {reporter}
    assert suppliers[by_url[EXTRA]] == {contributor}
    assert suppliers[by_url[KNOWN]] == {reporter, contributor}  # deduplicated, both kept


def test_request_reassembly_writes_nothing_until_its_caller_commits(database):
    investigation_id, _ = first_version(database)
    with checkpoint_store.connection(database) as conn:
        conn.execute("SELECT 1 FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,))
        checkpoint_store.request_reassembly(conn, investigation_id, 2)
        conn.rollback()
    assert history(database, investigation_id)[0]["revision"] == 2
    assert [j["status"] for j in reassemble_jobs(database, investigation_id)] == ["succeeded"]


def test_rejections_are_frozen_in_the_manifest_and_a_withdrawal_restores_the_content(
    database, monkeypatch
):
    """Worker suppression through the #18 hook: A → B (rejected) → A again, three records."""
    investigation_id, _ = first_version(database)
    _, [v1] = history(database, investigation_id)
    version = MachineInvestigationVersion.model_validate(v1["version"])
    [inferred] = [r for r in version.relationships if r.basis == "machine_inferred"]
    rejected = inferred.relationship_id

    def rerun(rejections):
        events = dict.fromkeys(rejections, uuid4())
        monkeypatch.setattr(checkpoint_store, "active_rejections", lambda conn, i: events)
        with checkpoint_store.connection(database) as conn:
            revision = conn.execute(
                "SELECT revision FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,)
            ).fetchone()["revision"]
            checkpoint_store.request_reassembly(conn, investigation_id, revision)
        settle(database)

    rerun(frozenset({rejected}))
    _, [_, v2] = history(database, investigation_id)
    assert v2["version"]["suppressed_by_correction"] == [rejected]
    kept = MachineInvestigationVersion.model_validate(v2["version"]).relationships
    assert rejected not in {r.relationship_id for r in kept}
    manifest = job_row(database, {"id": v2["job_id"]})["assembly_manifest"]
    assert manifest["rejected_relationship_ids"] == [rejected]

    rerun(frozenset())  # withdrawn: the candidate is recomputed from evidence, not from V2
    investigation, [one, two, three] = history(database, investigation_id)
    assert three["machine_version_id"] == one["machine_version_id"]
    assert three["previous_version_record_id"] == two["version_record_id"]
    assert investigation["revision"] == investigation["applied_revision"]


# --- The real worker and the migration --------------------------------------------------------


def test_a_fallback_version_also_lists_what_changed(database, monkeypatch):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    try:  # the contribution's collection only; its reassembly comes next
        assert asyncio.run(worker.run_once(database, FirstPassages())) is True
    finally:
        worker._ANALYSIS.stop()
    monkeypatch.setattr(worker, "ANALYSIS_TIMEOUT_SECONDS", 0.5)
    drain(database, NeverReturns())  # retrieval times out: observed-only fallback
    _, [v1, v2] = history(database, investigation_id)
    assert v2["version"]["changes"]["previous_version_id"] == v1["machine_version_id"]
    assert worker.RETRIEVAL_TIMEOUT_LIMITATION in v2["version"]["analysis_limitations"]


def test_downgrading_0006_drops_the_history_published_by_reassembly(database):
    investigation_id, _ = first_version(database)
    contribute(database, investigation_id, EXTRA)
    settle(database)
    assert len(history(database, investigation_id)[1]) == 2

    command.downgrade(ALEMBIC, "0005_investigation_records")
    investigation, records = history(database, investigation_id)
    assert records == []  # documented data loss
    assert investigation["current_version_record_id"] is None
    assert (investigation["applied_job_id"], investigation["applied_revision"]) == (None, 0)
    with checkpoint_store.connection(database) as conn:
        kinds = {row["kind"] for row in conn.execute("SELECT kind FROM investigation_jobs")}
        assert kinds == {"contribution"}
        receipts = conn.execute("SELECT count(*) AS n FROM receipts").fetchone()["n"]
    assert receipts == 2  # contributions, their runs and receipts are kept
    command.upgrade(ALEMBIC, "head")
