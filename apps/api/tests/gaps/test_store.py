"""The loader's refusals, on rows PostgreSQL itself would not let us create any more."""

from uuid import UUID

from conftest import INVESTIGATION, V1_RECORD

from civiscope_api.gaps import Unavailable
from civiscope_api.gaps.store import read_requests

JOB = "5e2b0c1d-0000-4a41-8e41-0000000000aa"


class Rows:
    """Answers each query in order with the given rows, like a psycopg dict cursor."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def execute(self, query, params=()):
        return Answer(self.answers.pop(0))


class Answer:
    def __init__(self, rows):
        self.rows = rows if isinstance(rows, list) else [rows]

    def fetchone(self):
        return self.rows[0] if self.rows and self.rows[0] is not None else None

    def __iter__(self):
        return iter(self.rows)


def record(journey, **changes) -> dict:
    return {
        "version_record_id": UUID(V1_RECORD),
        "machine_version_id": journey.v1.version.machine_version_id,
        "id_scheme": "mv-content-1",
        "version": journey.v1.version.model_dump(mode="json"),
        "job_id": UUID(JOB),
        **changes,
    }


def job(journey, **changes) -> dict:
    return {
        "kind": "reassemble",
        "result": journey.v1.union.model_dump(mode="json"),
        "assembly_manifest": {"contributions": [{"job_id": "seed-job"}]},
        **changes,
    }


def read(conn):
    return read_requests(conn, UUID(INVESTIGATION), UUID(V1_RECORD))


def test_another_id_scheme_is_a_legacy_publication(journey):
    result = read(Rows(record(journey, id_scheme="mv-legacy-0")))
    assert result.unavailable_reason is Unavailable.LEGACY_PUBLICATION
    assert result.version_record_id == V1_RECORD


def test_a_version_that_does_not_match_its_row_is_refused(journey):
    result = read(Rows(record(journey, machine_version_id="mv_" + "0" * 32)))
    assert result.unavailable_reason is Unavailable.PROVENANCE_MISMATCH


def test_a_publication_without_its_run_is_refused(journey):
    for stored in (job(journey, result=None), job(journey, result={"not": "a run"}), None):
        result = read(Rows(record(journey), stored))
        assert result.unavailable_reason is Unavailable.PROVENANCE_MISSING


def test_an_included_run_that_cannot_be_loaded_only_marks_the_set_incomplete(journey):
    seed = {"id": "seed-job", "result": {"not": "a run"}}
    result = read(Rows(record(journey), job(journey), [seed]))
    assert result.state == "available"
    assert [i.value for i in result.incomplete] == ["discovery_trace_unavailable"]
    assert [r.request_id for r in result.requests] == [
        r.request_id for r in journey.v1.requests.requests
    ]


def test_a_backfilled_publication_reads_its_own_run(journey):
    # Migration 0005 published the first versions from the contribution job itself.
    result = read(Rows(record(journey), job(journey, kind="contribution", assembly_manifest=None)))
    assert result.incomplete == ()
    assert [r.request_id for r in result.requests] == [
        r.request_id for r in journey.v1.requests.requests
    ]
