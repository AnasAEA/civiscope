"""Hosted access modes against migrated PostgreSQL: closed, read-only and read-write.

Same harness as test_hosted_api_integration.py. The read-only API runs as a member of
``civiscope_read_only`` with the grants from deploy/hosted-api, no source profile and no receipt
signing key, the way staging is meant to run it.
"""

import asyncio
from uuid import UUID, uuid4

import psycopg
import pytest
from test_citizen_update_loop_integration import demo  # noqa: F401
from test_hosted_api_integration import (  # noqa: F401
    ISSUER,
    PARTICIPANT_REQUIRED,
    SECOND_PAGE,
    SIGN_IN_REQUIRED,
    accounts,
    as_user,
    hosted,
    hosted_run,
    hosted_with_versions,
    report,
    roles,
)
from worker_support import as_worker

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition.govuk import GOVUK_PILOT_SEED
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import modes, operator
from civiscope_api.hosted.environment import DatabaseEnvironmentError
from civiscope_api.hosted.sources import GOVUK_NEWS, collect_hosted
from civiscope_api.main import create_app
from civiscope_api.review.store import ReviewError
from civiscope_api.settings import get_settings

pytest.importorskip("firebase_admin", exc_type=ImportError)
from civiscope_api import hosted_identity  # noqa: E402

pytestmark = pytest.mark.integration
CLOSED = modes.CLOSED
READ_ONLY = modes.READ_ONLY
WRITE_TABLES = (
    "reports",
    "receipts",
    "contributions",
    "corrections",
    "invitation_capabilities",
    "investigation_jobs",
    "audit_events",
)
PATH_VALUES = {
    "receipt_id": uuid4(),
    "version_id": "av_" + "0" * 24,
    "correction_id": uuid4(),
    "invitation_id": uuid4(),
    "version_record_id": uuid4(),
    "artifact_version_id": "av_" + "0" * 24,
    "ref": "prq_" + "a" * 26,
}


def answer(response) -> tuple[int, str | None]:
    return response.status_code, response.json().get("detail")


def row_counts(settings) -> dict[str, int]:
    with connection(settings) as conn:
        return {
            table: conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
            for table in WRITE_TABLES
        }


def hosted_routes(app) -> list[tuple[str, str]]:
    """Every (method, path) the app documents, except liveness and readiness."""
    return sorted(
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path not in modes.PUBLIC_ROUTES
        for method in operations
    )


def write_request(env, method: str, path: str) -> dict:
    """A request that passes validation, so it would reach the handler if nothing stopped it."""
    investigation = env.bundle["investigation_id"]
    bodies = {
        "/reports": report(),
        "/investigations/{investigation_id}/corrections": {
            "action": "reject",
            "target_version_record_id": str(uuid4()),
            "relationship_id": "rel_" + "0" * 24,
            "reason": "The passages overlap but the suggested connection is incorrect.",
            "expected_machine_version_id": "mv_" + "0" * 24,
            "expected_revision": 0,
            "idempotency_key": "review-reject-01",
        },
        "/investigations/{investigation_id}/invitations": {
            "invitation_id": str(uuid4()),
            "recipient_principal_id": env.bundle["principals"]["contributor"]["id"],
        },
        "/investigations/{investigation_id}/contributions": {
            "submitted_url": SECOND_PAGE,
            "idempotency_key": "contribution-0001",
        },
    }
    headers = as_user("manager")
    if path.endswith("/contributions"):
        headers["Civiscope-Invitation"] = "inv_" + "A" * 43
    request = {
        "method": method,
        "url": path.format(investigation_id=investigation, **PATH_VALUES),
        "headers": headers,
    }
    if method == "POST":
        request["json"] = bodies[path]  # a new POST route needs a body here
    return request


def test_closed_mode_serves_only_liveness_and_readiness(hosted):  # noqa: F811
    client = hosted.client_with(hosted_access_mode="closed", hosted_source_profiles=())
    before = row_counts(hosted.settings)
    requests = [write_request(hosted, *route) for route in hosted_routes(client.app)]
    requests += [
        {"method": "GET", "url": url, "headers": as_user("manager")}
        for url in ("/docs", "/openapi.json", "/not-a-route", "/me/")
    ]
    for request in requests:
        response = client.request(**request)
        assert answer(response) == CLOSED, request["url"]
        assert response.headers["Cache-Control"] == "no-store"
    assert hosted.accounts.calls == 0  # no token was even read
    assert row_counts(hosted.settings) == before
    assert client.get("/health").status_code == 200
    closed_ready = client.get("/ready").json()
    assert (closed_ready["access_mode"], closed_ready["collection"]) == ("closed", "none")


def test_read_only_mode_refuses_every_write_before_authentication(hosted):  # noqa: F811
    """Called directly, like a client that skips the web app's own write switch."""
    client = hosted.read_only_client_with()
    before = row_counts(hosted.settings)
    refused = [
        route
        for route in hosted_routes(client.app)
        if route[0] != "GET" or route[1] not in modes.READ_ONLY_ROUTES
    ]
    # Every write the API has, and the recipient list that only serves to invite.
    assert {path for _, path in refused} == {
        "/reports",
        "/investigations/{investigation_id}/corrections",
        "/investigations/{investigation_id}/invitations",
        "/investigations/{investigation_id}/invitations/{invitation_id}",
        "/investigations/{investigation_id}/contributions",
        "/investigations/{investigation_id}/recipients",
    }
    for method, path in refused:
        for headers in (None, {}):  # signed in as the manager, then with no credential at all
            request = write_request(hosted, method, path)
            if headers is not None:
                request["headers"] = headers
            response = client.request(**request)
            assert answer(response) == READ_ONLY, (method, path)
            assert response.headers["Cache-Control"] == "no-store"
    # Another method on a read route is refused too, whatever it is.
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for url in ("/me", hosted.investigation, f"{hosted.investigation}/corrections"):
            response = client.request(method, url, headers=as_user("manager"), json={})
            assert answer(response) == READ_ONLY, (method, url)
    assert hosted.accounts.calls == 0
    assert row_counts(hosted.settings) == before


def test_read_only_mode_serves_scoped_reads_and_own_receipts(
    hosted_with_versions,  # noqa: F811
    monkeypatch,
):
    hosted = hosted_with_versions  # noqa: F811
    # Alice's report is collected while the API still takes writes.
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()

    async def fake_collect_hosted(request, settings, **_):
        return hosted_run(request.run_id, request.investigation_id)

    monkeypatch.setattr(worker, "collect_hosted", fake_collect_hosted)
    while asyncio.run(worker.run_once(as_worker(hosted.settings))):
        pass

    client = hosted.read_only_client_with()
    reviewer = client.get("/me", headers=as_user("reviewer")).json()
    assert reviewer["access_mode"] == "read_only" and reviewer["can_act"] is True
    assert [item["actions"] for item in reviewer["investigations"]] == [["read"]]
    alice = client.get("/me", headers=as_user("alice")).json()
    assert alice["collections"] == [{"collection_id": "govuk-news", "work": "real", "actions": []}]

    path = hosted.investigation
    state = client.get(path, headers=as_user("reviewer"))
    assert state.status_code == 200, state.text
    record = state.json()["current_version"]
    version = f"{path}/versions/{record['version_record_id']}"
    artifact = record["version"]["artifacts"][0]["version_id"]
    for url in (
        f"{path}/corrections",
        f"{path}/evidence-requests",
        f"{path}/versions",
        version,
        f"{version}/evidence-requests",
        f"{version}/artifacts/{artifact}",
    ):
        response = client.get(url, headers=as_user("reviewer"))
        assert response.status_code == 200, (url, response.text)
    # Not granted on the demo investigation: the same 404 as a missing one.
    assert answer(client.get(path, headers=as_user("alice"))) == (404, "Resource not found")
    assert answer(client.get(f"/investigations/{uuid4()}", headers=as_user("reviewer"))) == (
        404,
        "Resource not found",
    )

    receipt = f"/receipts/{accepted['receipt_id']}"
    own = client.get(receipt, headers=as_user("alice")).json()
    assert own["status"] == "succeeded"
    collected = own["investigation"]["artifacts"][0]["version_id"]
    assert client.get(f"{receipt}/artifacts/{collected}", headers=as_user("alice")).status_code == (
        200
    )
    for url in (receipt, f"{receipt}/artifacts/{collected}"):
        assert client.get(url, headers=as_user("bob")).status_code == 404
        assert client.get(url, headers=as_user("reviewer")).status_code == 404
    listed = client.get("/me/receipts", headers=as_user("alice")).json()["items"]
    assert [item["receipt_id"] for item in listed] == [accepted["receipt_id"]]
    assert client.get("/me/receipts", headers=as_user("bob")).json()["items"] == []


def test_read_only_mode_keeps_every_identity_requirement(hosted):  # noqa: F811
    client = hosted.read_only_client_with()
    reviewer = UUID(hosted.bundle["principals"]["reviewer"]["id"])

    def answers(who="reviewer", **headers):
        return [
            answer(client.get(path, headers={**as_user(who), **headers}))
            for path in ("/me", hosted.investigation)
        ]

    def operate(change):
        with connection(hosted.operator_settings) as conn:
            change(conn)

    ok = (200, None)
    assert answers() == [ok, ok]
    workload = {"x-civiscope-workload-authorization": "Bearer workload.other-account.sig"}
    assert answers(**workload) == [(403, "Workload access required")] * 2
    operate(lambda conn: operator.revoke_sessions(conn, ISSUER, "reviewer"))
    assert answers() == [SIGN_IN_REQUIRED, SIGN_IN_REQUIRED]
    hosted.accounts.sign_in("reviewer")
    assert answers() == [ok, ok]
    operate(lambda conn: operator.set_enabled(conn, reviewer, False))
    assert answers() == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]
    operate(lambda conn: operator.set_enabled(conn, reviewer, True))
    operate(lambda conn: operator.unbind(conn, ISSUER, "reviewer"))
    assert answers() == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]
    assert answers("stranger") == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]
    hosted.accounts.revoked.add("manager")
    assert answers("manager") == [SIGN_IN_REQUIRED, SIGN_IN_REQUIRED]
    hosted.accounts.provider["alice"] = {"sign_in_provider": "password"}
    assert answers("alice") == [SIGN_IN_REQUIRED, SIGN_IN_REQUIRED]


def test_read_only_mode_needs_a_login_that_cannot_write(hosted):  # noqa: F811
    # The read-write runtime login and the schema owner can both write: refused at startup.
    for login in (hosted.settings.database_url, hosted.owner.database_url):
        with pytest.raises(DatabaseEnvironmentError, match="cannot write"):
            create_app(hosted.read_only_settings.model_copy(update={"database_url": login}))
    client = hosted.read_only_client_with()
    assert client.get("/ready").json() == {
        "status": "ready",
        "check": "readiness",
        "checks": {"database": "ok", "environment": "ok"},
        "access_mode": "read_only",
        "collection": "none",
    }
    # Someone grants the read-only group a write after startup: the next request refuses.
    with connection(hosted.owner) as conn:
        conn.execute("GRANT INSERT ON reports TO civiscope_read_only")
    try:
        response = client.get("/me", headers=as_user("reviewer"))
        assert answer(response) == (503, "Database environment mismatch")
        ready = client.get("/ready")
        assert ready.status_code == 503
        assert ready.json()["checks"] == {"database": "ok", "environment": "mismatch"}
    finally:
        with connection(hosted.owner) as conn:
            conn.execute("REVOKE INSERT ON reports FROM civiscope_read_only")
    assert client.get("/me", headers=as_user("reviewer")).status_code == 200


def test_read_only_mode_runs_no_worker_and_no_collection(hosted):  # noqa: F811
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice"))
    assert accepted.status_code == 202
    read_only = hosted.read_only_settings
    with pytest.raises(ValueError, match="only runs in read_write mode"):
        asyncio.run(worker.run_once(as_worker(read_only)))
    with pytest.raises(ValueError, match="only runs in read_write mode"):
        asyncio.run(worker.serve(as_worker(read_only), once=True))
    request = GOVUK_NEWS.seed_request(str(uuid4()), str(uuid4()), GOVUK_PILOT_SEED)
    with pytest.raises(ValueError, match="only runs in read_write mode"):
        asyncio.run(collect_hosted(request, read_only))
    # Past those checks, its login still can't take a job off the queue.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        checkpoint_store.claim(read_only)
    with connection(hosted.settings) as conn:
        statuses = conn.execute(
            "SELECT status FROM investigation_jobs WHERE kind = 'contribution'"
        ).fetchall()
    assert {row["status"] for row in statuses} == {"queued"}


def test_startup_without_live_source_configuration(hosted):  # noqa: F811
    # Read-only: no profile and no signing key, it starts and answers.
    client = hosted.read_only_client_with()
    assert client.get("/me", headers=as_user("alice")).status_code == 200
    with pytest.raises(ValueError, match="must be empty in read_only mode"):
        hosted.read_only_client_with(hosted_source_profiles=("govuk-news",))
    # Read-write still refuses to start without one.
    with pytest.raises(ValueError, match="must enable at least one profile"):
        hosted.client_with(hosted_source_profiles=())


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO reports (id) VALUES (gen_random_uuid())",
        "UPDATE investigations SET revision = revision + 1",
        "UPDATE investigation_jobs SET status = 'failed'",
        "DELETE FROM receipts",
        "UPDATE principals SET enabled = false",
        "UPDATE principal_identities SET revoked_at = now()",
        "INSERT INTO audit_events (action) VALUES ('report.hidden')",
        "SELECT * FROM audit_events",
        "SELECT token_digest FROM invitation_capabilities",
        "UPDATE invitation_capabilities SET revoked_at = now()",
        "CREATE TABLE escalation (id int)",
    ],
)
def test_read_only_login_can_lock_but_never_write(roles, statement):  # noqa: F811
    with psycopg.connect(roles["civiscope_read_only"], autocommit=True) as conn:
        conn.execute("SELECT id FROM investigations FOR SHARE")
        conn.execute("SELECT id FROM principals FOR SHARE")
        conn.execute("SELECT subject FROM principal_identities FOR SHARE")
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE investigations SET id = gen_random_uuid()")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_every_hosted_route_uses_the_shared_principal_step(hosted, monkeypatch):  # noqa: F811
    """/me, reports and receipts (EnrolledCaller.load) and the investigation routes (#75's
    authorize_hosted_scope) all end in #75's load_hosted_principal, and nothing else decides."""
    reached = []

    def shared_step(conn, identity, load_binding, lock):
        reached.append(identity.subject)
        raise ReviewError(403, "shared principal step")

    monkeypatch.setattr(hosted_identity, "load_hosted_principal", shared_step)
    client = hosted.client
    routes = hosted_routes(client.app)
    for method, path in routes:
        response = client.request(**write_request(hosted, method, path))
        assert answer(response) == (403, "shared principal step"), (method, path)
    assert reached == ["manager"] * len(routes)


def test_readiness_names_the_mode(hosted):  # noqa: F811
    live_ready = hosted.client.get("/ready").json()
    assert (live_ready["access_mode"], live_ready["collection"]) == ("read_write", "live")
    # The local demo's readiness is unchanged.
    local_ready = hosted.local_client.get("/ready").json()
    assert "access_mode" not in local_ready
    assert "collection" not in local_ready


def test_operator_tool_works_while_the_api_is_read_only(hosted, monkeypatch, capsys):  # noqa: F811
    """Staging binds people and cuts sessions while the API is read-only. The operator session
    may reuse the API's configuration, but it connects with its own login, which can write."""
    environment = {
        "DATABASE_URL": str(hosted.operator_settings.database_url),
        "CHECKPOINT_ENVIRONMENT": "hosted",
        "CHECKPOINT_ENABLED": "false",
        "HOSTED_API_ENABLED": "true",
        "HOSTED_ACCESS_MODE": "read_only",
        "HOSTED_IDENTITY_PROJECT_ID": hosted.settings.hosted_identity_project_id,
    }
    # Its own context: the database fixture's teardown still needs its own DATABASE_URL.
    try:
        with monkeypatch.context() as patch:
            for name, value in environment.items():
                patch.setenv(name, value)
            get_settings.cache_clear()
            assert operator.main(["bind", "--subject", "staging-user", "--verified"]) == 0
            principal = capsys.readouterr().out.strip()
            assert operator.main(["revoke-sessions", "--subject", "staging-user"]) == 0
    finally:
        get_settings.cache_clear()
    client = hosted.read_only_client_with()
    response = client.get("/me", headers=as_user("staging-user"))
    assert answer(response) == SIGN_IN_REQUIRED  # signed in before the cut-off
    hosted.accounts.sign_in("staging-user")
    assert client.get("/me", headers=as_user("staging-user")).json()["principal_id"] == principal


def test_hosted_api_publishes_no_schema_or_docs(hosted):  # noqa: F811
    """They answered without the workload token. Closed and read-only refuse them anyway."""
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert hosted.client.get(path).status_code == 404, path
    assert hosted.local_client.get("/openapi.json").status_code == 200
