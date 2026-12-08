"""Hosted API against migrated PostgreSQL, run the way it is deployed.

The API and the worker connect as a member of ``civiscope_runtime`` and the operator tool as a
member of ``civiscope_operator``, with the grants from deploy/hosted-api. The app is built by
``create_app`` exactly as in production, so callers go through #75's ``HostedIdentity``. Only
Google's two endpoints are replaced: the workload token check (``verify_oauth2_token``) and
Firebase's ID token check (``auth.verify_id_token``). Everything #75 does with their answers
still runs: exact audience and numeric subject, project, provider, verified e-mail, auth_time.
"""

import asyncio
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import correction_for, demo, work  # noqa: F401
from test_govuk_pilot import _sample_govuk_run
from test_hosted_config import AUDIENCE, PROJECT, WORKLOAD_SUBJECT
from worker_support import as_worker

from civiscope_api import worker
from civiscope_api.acquisition.govuk import GOVUK_PILOT_SEED, GOVUK_POLICY
from civiscope_api.acquisition.network import fixture_boundary
from civiscope_api.checkpoint_store import connection
from civiscope_api.contracts import InvestigationRunResult
from civiscope_api.hosted import operator
from civiscope_api.hosted.enrollment import EnrolledCaller
from civiscope_api.hosted.environment import DatabaseEnvironmentError
from civiscope_api.hosted.http import gate_for
from civiscope_api.hosted.sources import GOVUK_NEWS, GOVUK_NEWS_POLICY, collect_hosted
from civiscope_api.main import create_app
from civiscope_api.review.bootstrap import provision

pytest.importorskip("firebase_admin", exc_type=ImportError)
from civiscope_api import hosted_identity  # noqa: E402
from civiscope_api.hosted_identity import (  # noqa: E402
    WORKLOAD_HEADER,
    HostedIdentity,
    HostedSubject,
)

pytestmark = pytest.mark.integration
ISSUER = f"https://securetoken.google.com/{PROJECT}"
SECOND_PAGE = "https://www.gov.uk/government/speeches/synthetic-second-page-for-unit-test"
PENDING_COLLECTIONS = """SELECT count(*) AS n FROM investigation_jobs
    WHERE kind = 'contribution' AND status IN ('queued', 'running')"""
WORKLOAD_REFUSED = (403, "Workload access required")
SIGN_IN_REQUIRED = (401, "Valid sign-in required")
PARTICIPANT_REQUIRED = (403, "Participant access required")
HOSTED = {
    "checkpoint_enabled": False,
    "development_identity_enabled": False,
    "checkpoint_environment": "hosted",
    "hosted_api_enabled": True,
    "hosted_access_mode": "read_write",
    "hosted_identity_project_id": PROJECT,
    "hosted_workload_audience": AUDIENCE,
    "hosted_workload_subject": WORKLOAD_SUBJECT,
    "hosted_source_profiles": ("govuk-news",),
}
GRANTS_SQL = Path(__file__).resolve().parents[3] / "deploy/hosted-api/hosted-runtime-grants.sql"


def google(token: str, request, audience: str) -> dict:
    """Stand-in for ``verify_oauth2_token``: Google's signature and issuer check. Like the
    library, it refuses a token minted for another audience."""
    claims = {
        "workload.reader.sig": {"sub": WORKLOAD_SUBJECT, "aud": AUDIENCE},
        "workload.other-account.sig": {"sub": "100000000000000000002", "aud": AUDIENCE},
        "workload.other-audience.sig": {"sub": WORKLOAD_SUBJECT, "aud": AUDIENCE + "/other"},
    }.get(token)
    if token == "workload.unreachable.sig":
        raise hosted_identity.TransportError("certificate fetch failed")
    if claims is None or claims["aud"] != audience:
        raise ValueError("Could not verify token")
    return {"iss": "https://accounts.google.com", **claims}


class Accounts:
    """Stand-in for Firebase's ``auth.verify_id_token``: ``user.<subject>.sig`` is a signed
    token for that subject. It returns the claims and #75 checks them."""

    def __init__(self):
        self.calls = 0
        self.started = int(time.time()) - 60
        self.signed_in: dict[str, int] = {}
        self.provider: dict[str, dict] = {}
        self.revoked: set[str] = set()
        self.disabled: set[str] = set()

    def sign_in(self, subject: str, at: int | None = None) -> None:
        """A new sign-in, by default one second from now: after any cut-off set before."""
        self.signed_in[subject] = int(time.time()) + 1 if at is None else at

    def verify_id_token(self, token, *, app, check_revoked, clock_skew_seconds):
        self.calls += 1
        assert check_revoked is True
        kind, subject, _ = token.split(".")
        if kind != "user":
            raise hosted_identity.auth.InvalidIdTokenError("not a user token")
        if subject in self.revoked:
            raise hosted_identity.auth.RevokedIdTokenError("revoked at the provider")
        if subject in self.disabled:
            raise hosted_identity.auth.UserDisabledError("disabled at the provider")
        return {
            "iss": ISSUER,
            "aud": PROJECT,
            "sub": subject,
            "firebase": self.provider.get(subject, {"sign_in_provider": "google.com"}),
            "email_verified": True,
            "auth_time": self.signed_in.get(subject, self.started),
        }


@pytest.fixture
def accounts(monkeypatch):
    for name in (
        "FIREBASE_AUTH_EMULATOR_HOST",
        "GOOGLE_APPLICATION_CREDENTIALS",
        *hosted_identity.METADATA_OVERRIDES,
    ):
        monkeypatch.delenv(name, raising=False)
    hosted_identity._firebase_app.cache_clear()
    monkeypatch.setattr(hosted_identity, "initialize_app", Mock(return_value=object()))
    stand_in = Accounts()
    monkeypatch.setattr(hosted_identity.auth, "verify_id_token", stand_in.verify_id_token)
    monkeypatch.setattr(hosted_identity, "verify_oauth2_token", google)
    yield stand_in
    hosted_identity._firebase_app.cache_clear()


def as_user(subject: str, workload: str = "workload.reader.sig") -> dict:
    """What the reader's server handler sends: the user's Firebase token and its own."""
    return {"Authorization": f"Bearer user.{subject}.sig", WORKLOAD_HEADER: f"Bearer {workload}"}


def report(key: str | None = None, url: str = GOVUK_PILOT_SEED, **fields) -> dict:
    return {
        "collection_id": "govuk-news",
        "submitted_url": url,
        "contributor": {"session_ref": "hosted-test"},
        "idempotency_key": key or uuid4().hex,
        **fields,
    }


@contextmanager
def login_roles(owner_url: str, seed=None):
    """The deployment's grants applied to this test schema, and one login role per group."""
    logins = {}
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(GRANTS_SQL.read_text())
        if seed:
            seed(conn)
        for group in ("civiscope_runtime", "civiscope_operator", "civiscope_read_only"):
            name, password = f"{group}_{uuid4().hex[:8]}", uuid4().hex
            conn.execute(
                psycopg.sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                    psycopg.sql.Identifier(name),
                    psycopg.sql.Literal(password),
                    psycopg.sql.Identifier(group),
                )
            )
            parts = urlsplit(owner_url)
            host = parts.netloc.rsplit("@", 1)[1]
            logins[group] = (name, urlunsplit(parts._replace(netloc=f"{name}:{password}@{host}")))
    try:
        yield {group: url for group, (_, url) in logins.items()}
    finally:
        with psycopg.connect(owner_url, autocommit=True) as conn:
            for name, _ in logins.values():
                conn.execute(
                    psycopg.sql.SQL("DROP ROLE IF EXISTS {}").format(psycopg.sql.Identifier(name))
                )


@contextmanager
def hosted_database(demo, accounts, *, with_versions: bool = False):  # noqa: F811
    local_settings, local_client, bundle = demo
    if with_versions:
        # The local worker builds the demo's first versions before the database turns hosted.
        work(local_settings)
    owner = local_settings.model_copy(update=HOSTED)
    with connection(owner, environment_check=False) as conn:
        # Written directly: mark-hosted rightly refuses a database that ran the local demo.
        conn.execute("INSERT INTO database_environment (environment) VALUES ('hosted')")
        # The demo's people sign in with the hosted provider now. Same principals and grants.
        for name in ("manager", "reviewer", "contributor", "reporter"):
            conn.execute(
                """INSERT INTO principal_identities (issuer, subject, principal_id, label)
                   VALUES (%s, %s, %s, %s)""",
                (ISSUER, name, bundle["principals"][name]["id"], name),
            )
    with login_roles(str(local_settings.database_url)) as urls:
        runtime = owner.model_copy(update={"database_url": urls["civiscope_runtime"]})
        operator_settings = owner.model_copy(update={"database_url": urls["civiscope_operator"]})
        participants = {}
        with connection(operator_settings) as conn:
            for name in ("alice", "bob"):
                participants[name] = operator.bind(conn, ISSUER, name, name, verified=True)
                operator.grant(
                    conn, participants[name], "report:create", collection_id="govuk-news"
                )

        # The read-only API's own deployment: its login can't write, no source, no signing key.
        read_only = owner.model_copy(
            update={
                "database_url": urls["civiscope_read_only"],
                "hosted_access_mode": "read_only",
                "hosted_source_profiles": (),
                "receipt_signing_key": None,
            }
        )

        def settings_with(**overrides):
            return runtime.model_copy(update=overrides)

        def client_with(**overrides):
            return TestClient(create_app(settings_with(**overrides)))

        def read_only_client_with(**overrides):
            return TestClient(create_app(read_only.model_copy(update=overrides)))

        yield SimpleNamespace(
            settings=runtime,
            operator_settings=operator_settings,
            read_only_settings=read_only,
            read_only_client_with=read_only_client_with,
            owner=owner,
            settings_with=settings_with,
            client=client_with(),
            client_with=client_with,
            local_settings=local_settings,
            local_client=local_client,
            bundle=bundle,
            accounts=accounts,
            participants=participants,
            investigation=f"/investigations/{bundle['investigation_id']}",
        )


@pytest.fixture
def hosted(demo, accounts):  # noqa: F811
    with hosted_database(demo, accounts) as environment:
        yield environment


@pytest.fixture
def hosted_with_versions(demo, accounts):  # noqa: F811
    with hosted_database(demo, accounts, with_versions=True) as environment:
        yield environment


def audit_actions(settings) -> list[str]:
    with connection(settings) as conn:
        rows = conn.execute("SELECT action FROM audit_events ORDER BY occurred_at, id").fetchall()
    return [row["action"] for row in rows]


def test_the_api_runs_as_the_restricted_runtime_role(hosted):
    """Every test with the ``hosted`` fixture talks to an API and worker that use this role."""
    with connection(hosted.settings) as conn:
        row = conn.execute(
            """SELECT pg_has_role(current_user, 'civiscope_runtime', 'MEMBER') AS runtime,
                      r.rolsuper, r.rolcreaterole, r.rolbypassrls
               FROM pg_roles r WHERE r.rolname = current_user"""
        ).fetchone()
    assert dict(row) == {
        "runtime": True,
        "rolsuper": False,
        "rolcreaterole": False,
        "rolbypassrls": False,
    }


def test_requests_need_the_reader_and_an_enrolled_user(hosted):
    client, bundle = hosted.client, hosted.bundle
    manager_prn = bundle["principals"]["manager"]["credential"]
    reader = {WORKLOAD_HEADER: "Bearer workload.reader.sig"}
    cases = [
        ({}, WORKLOAD_REFUSED),
        ({"Authorization": "Bearer user.manager.sig"}, WORKLOAD_REFUSED),
        (as_user("manager", "workload.other-account.sig"), WORKLOAD_REFUSED),
        (as_user("manager", "workload.other-audience.sig"), WORKLOAD_REFUSED),
        (as_user("manager", "forged.workload.sig"), WORKLOAD_REFUSED),
        # A development credential is neither a workload token nor a hosted sign-in.
        (as_user("manager", manager_prn), WORKLOAD_REFUSED),
        (as_user("manager", "workload.unreachable.sig"), (503, "Hosted identity is unavailable")),
        (reader, SIGN_IN_REQUIRED),
        ({**reader, "Authorization": f"Bearer {manager_prn}"}, SIGN_IN_REQUIRED),
        ({**reader, "Authorization": "Bearer workload.reader.sig"}, SIGN_IN_REQUIRED),
        (as_user("stranger"), PARTICIPANT_REQUIRED),
    ]
    for headers, expected in cases:
        for path in ("/me", hosted.investigation, "/me/receipts"):
            response = client.get(path, headers=headers)
            assert (response.status_code, response.json()["detail"]) == expected, (path, headers)
            assert response.headers["Cache-Control"] == "no-store"
    me = client.get("/me", headers=as_user("manager"))
    assert me.status_code == 200
    assert me.json()["principal_id"] == bundle["principals"]["manager"]["id"]
    # The local demo's receipt token opens nothing in hosted mode, with or without the reader.
    receipt = bundle["receipt"]
    path = f"/receipts/{receipt['receipt_id']}"
    token = {"Authorization": f"Bearer {receipt['private_token']}"}
    response = client.get(path, headers=token)
    assert (response.status_code, response.json()["detail"]) == WORKLOAD_REFUSED
    response = client.get(path, headers={**reader, **token})
    assert (response.status_code, response.json()["detail"]) == SIGN_IN_REQUIRED


def test_workspace_shows_actions_and_synthetic_scope(hosted):
    client, bundle = hosted.client, hosted.bundle
    reviewer = client.get("/me", headers=as_user("reviewer")).json()
    assert reviewer["stage"] == "rehearsal" and reviewer["can_act"] is True
    assert reviewer["access_mode"] == "read_write"
    assert reviewer["collections"] == []
    assert reviewer["investigations"] == [
        {
            "investigation_id": bundle["investigation_id"],
            "collection_id": "checkpoint-fixture",
            "work": "synthetic",
            "actions": ["correct", "read"],
        }
    ]
    alice = client.get("/me", headers=as_user("alice")).json()
    assert alice["collections"] == [
        {"collection_id": "govuk-news", "work": "real", "actions": ["report"]}
    ]
    assert alice["investigations"] == []


def test_reports_are_scoped_replayable_and_admitted_once(hosted):
    client = hosted.client
    first = client.post("/reports", json=report("alice-key-0001"), headers=as_user("alice"))
    assert first.status_code == 202, first.text
    accepted = first.json()
    assert set(accepted) == {"receipt_id", "investigation_id"}
    assert first.headers["Location"] == f"/receipts/{accepted['receipt_id']}"

    # Same key and payload: the same receipt, even now that Alice is at her active limit.
    replay = client.post("/reports", json=report("alice-key-0001"), headers=as_user("alice"))
    assert (replay.status_code, replay.json()) == (202, accepted)
    conflict = client.post(
        "/reports", json=report("alice-key-0001", url=SECOND_PAGE), headers=as_user("alice")
    )
    assert conflict.status_code == 409
    # One active report per person: a new one waits until the first collection finishes.
    busy = client.post("/reports", json=report(), headers=as_user("alice"))
    assert (busy.status_code, busy.json()) == (429, {"detail": "Admission limit reached"})
    assert busy.headers["Retry-After"] == "60"

    # Bob picking the same key gets his own report, not Alice's receipt.
    bob = client.post("/reports", json=report("alice-key-0001"), headers=as_user("bob"))
    assert bob.status_code == 202 and bob.json()["receipt_id"] != accepted["receipt_id"]

    refusals = [
        (report(excerpt="Pasted text nobody collected."), "alice", 422),
        (report(url="https://www.gov.uk/guidance/synthetic-page"), "alice", 422),
        (report(url="https://example.org/government/news/x"), "alice", 422),
        ({**report(), "collection_id": "checkpoint-fixture"}, "alice", 422),
        (report(), "contributor", 403),  # enrolled, but no report:create grant
    ]
    for body, who, status in refusals:
        assert client.post("/reports", json=body, headers=as_user(who)).status_code == status
    # Two accepted reports, two audit rows: replays and refusals record nothing.
    assert audit_actions(hosted.settings).count("report.accepted") == 2


def test_daily_report_limit(hosted):
    client = hosted.client_with(hosted_active_reports_per_principal=10)
    for _ in range(2):
        assert client.post("/reports", json=report(), headers=as_user("alice")).status_code == 202
    assert client.post("/reports", json=report(), headers=as_user("alice")).status_code == 429
    assert client.post("/reports", json=report(), headers=as_user("bob")).status_code == 202


def test_parallel_reports_cannot_both_take_the_last_queue_place(hosted):
    with connection(hosted.settings) as conn:
        pending = conn.execute(PENDING_COLLECTIONS).fetchone()["n"]
    people = [f"racer-{index}" for index in range(6)]
    with connection(hosted.operator_settings) as conn:
        for name in people:
            principal = operator.bind(conn, ISSUER, name, None, verified=True)
            operator.grant(conn, principal, "report:create", collection_id="govuk-news")
    client = hosted.client_with(hosted_max_pending_jobs=pending + 2)
    barrier = threading.Barrier(len(people))
    statuses = []

    def submit(name):
        barrier.wait()
        statuses.append(client.post("/reports", json=report(), headers=as_user(name)).status_code)

    threads = [threading.Thread(target=submit, args=(name,)) for name in people]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(statuses) == [202, 202, 429, 429, 429, 429]
    with connection(hosted.settings) as conn:
        assert conn.execute(PENDING_COLLECTIONS).fetchone()["n"] == pending + 2


def test_receipts_belong_to_their_owner(hosted):
    client = hosted.client_with(hosted_active_reports_per_principal=10)
    receipts = [
        client.post("/reports", json=report(), headers=as_user("alice")).json()["receipt_id"]
        for _ in range(2)
    ]
    own = client.get(f"/receipts/{receipts[0]}", headers=as_user("alice"))
    assert own.status_code == 200 and own.json()["status"] == "queued"
    for path in (f"/receipts/{receipts[0]}", f"/receipts/{receipts[0]}/artifacts/v1"):
        response = client.get(path, headers=as_user("bob"))
        assert response.status_code == 404, path

    page = client.get("/me/receipts?limit=1", headers=as_user("alice")).json()
    assert [item["receipt_id"] for item in page["items"]] == [receipts[1]]
    assert page["items"][0]["kind"] == "report" and page["items"][0]["work"] == "real"
    rest = client.get(
        f"/me/receipts?limit=1&before={page['next_before']}", headers=as_user("alice")
    ).json()
    assert [item["receipt_id"] for item in rest["items"]] == [receipts[0]]
    assert rest["next_before"] is None
    assert client.get("/me/receipts", headers=as_user("bob")).json()["items"] == []
    # Someone else's receipt as a cursor gives an empty page, not Alice's history.
    stolen = client.get(f"/me/receipts?before={receipts[1]}", headers=as_user("bob")).json()
    assert stolen["items"] == []


def test_revocation_takes_effect_on_the_next_request(hosted):
    """Each operator change, seen through /me (EnrolledCaller.load) and through the
    investigation (#75's authorize_hosted_scope with our binding loader): same answers."""
    client, accounts = hosted.client, hosted.accounts
    reviewer = UUID(hosted.bundle["principals"]["reviewer"]["id"])

    def answers(who="reviewer"):
        return [
            (response.status_code, response.json().get("detail"))
            for response in (
                client.get("/me", headers=as_user(who)),
                client.get(hosted.investigation, headers=as_user(who)),
            )
        ]

    def operate(change):
        with connection(hosted.operator_settings) as conn:
            change(conn)

    ok = (200, None)
    assert answers() == [ok, ok]
    operate(lambda conn: operator.revoke_sessions(conn, ISSUER, "reviewer"))
    assert answers() == [SIGN_IN_REQUIRED, SIGN_IN_REQUIRED]  # signed in before the cut-off
    accounts.sign_in("reviewer")
    assert answers() == [ok, ok]  # signing in again is enough, no operator step
    operate(lambda conn: operator.set_enabled(conn, reviewer, False))
    assert answers() == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]
    operate(lambda conn: operator.set_enabled(conn, reviewer, True))
    assert answers() == [ok, ok]
    operate(
        lambda conn: operator.revoke_grant(
            conn, reviewer, "investigation:read", investigation_id=hosted.bundle["investigation_id"]
        )
    )
    assert answers() == [ok, (404, "Resource not found")]
    operate(lambda conn: operator.unbind(conn, ISSUER, "reviewer"))
    assert answers() == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]
    with pytest.raises(operator.OperatorError, match="stay retired"):
        operate(lambda conn: operator.bind(conn, ISSUER, "reviewer", None, verified=True))
    assert answers("stranger") == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]

    # The provider side, checked by #75 before the database is asked.
    accounts.revoked.add("manager")
    assert answers("manager") == [SIGN_IN_REQUIRED, SIGN_IN_REQUIRED]
    accounts.disabled.add("contributor")
    assert answers("contributor") == [PARTICIPANT_REQUIRED, PARTICIPANT_REQUIRED]

    assert audit_actions(hosted.settings)[-5:] == [
        "sessions.revoked",
        "principal.disabled",
        "principal.enabled",
        "grant.removed",
        "identity.unbound",
    ]
    with connection(hosted.settings) as conn:
        roles = conn.execute(
            "SELECT DISTINCT actor_kind, actor_role IS NOT NULL AS has_role FROM audit_events "
            "WHERE action <> 'report.accepted'"
        ).fetchall()
    assert [dict(row) for row in roles] == [{"actor_kind": "operator", "has_role": True}]


def test_session_cut_off_uses_the_signed_auth_time(hosted):
    """The cut-off is rounded up to whole seconds, like auth_time: a sign-in in the same second
    may have come before it, so only the next second is accepted."""
    with connection(hosted.owner) as conn:
        conn.execute(
            "UPDATE principal_identities SET tokens_valid_after = to_timestamp(1700000000.4) "
            "WHERE subject = 'reviewer'"
        )
    for auth_time, expected in ((1_699_999_999, 401), (1_700_000_000, 401), (1_700_000_001, 200)):
        hosted.accounts.sign_in("reviewer", at=auth_time)
        for path in ("/me", hosted.investigation):
            response = hosted.client.get(path, headers=as_user("reviewer"))
            assert response.status_code == expected, (auth_time, path)


def test_hosted_reviewer_can_only_reject_machine_suggestions(hosted_with_versions):
    """GAP-3: a hosted correction cannot hide a hyperlink or shared text that was collected."""
    hosted = hosted_with_versions
    client = hosted.client_with(hosted_corrections_per_principal_per_day=1)
    state = client.get(hosted.investigation, headers=as_user("reviewer")).json()
    relationships = state["current_version"]["version"]["relationships"]
    observed = next(i for i, r in enumerate(relationships) if r["basis"] != "machine_inferred")
    corrections = hosted.investigation + "/corrections"

    refused = client.post(
        corrections, json=correction_for(state, observed), headers=as_user("reviewer")
    )
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Only machine suggestions can be rejected",
    )
    accepted = client.post(corrections, json=correction_for(state), headers=as_user("reviewer"))
    assert accepted.status_code == 202, accepted.text
    # Replaying it is free; a new correction is over the reviewer's daily limit.
    replay = client.post(corrections, json=correction_for(state), headers=as_user("reviewer"))
    assert replay.status_code == 202
    again = {**correction_for(state, observed), "idempotency_key": "review-reject-02"}
    assert client.post(corrections, json=again, headers=as_user("reviewer")).status_code == 429
    assert audit_actions(hosted.settings).count("correction.accepted") == 1


def invite(client, investigation, recipient, manager="manager"):
    response = client.post(
        f"/investigations/{investigation}/invitations",
        json={"invitation_id": str(uuid4()), "recipient_principal_id": recipient},
        headers=as_user(manager),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_invited_contributions_are_bound_to_the_signed_in_recipient(hosted):
    """GAP-6: a stolen invitation is useless, and one recipient cannot flood the queue."""
    client, bundle, settings = hosted.client, hosted.bundle, hosted.settings
    investigation = client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "investigation_id"
    ]
    manager = UUID(bundle["principals"]["manager"]["id"])
    contributor = bundle["principals"]["contributor"]["id"]
    with connection(hosted.operator_settings) as conn:
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, manager, permission, collection_id="govuk-news")
        operator.grant(conn, UUID(contributor), "report:create", collection_id="govuk-news")
    names = client.get(
        f"/investigations/{investigation}/recipients", headers=as_user("manager")
    ).json()["items"]
    assert {item["label"] for item in names} == {"alice", "bob", "contributor"}

    invitation = invite(client, investigation, contributor)
    path = f"/investigations/{investigation}/contributions"
    body = {"submitted_url": SECOND_PAGE, "idempotency_key": "contribution-0001"}
    secret = {"Civiscope-Invitation": invitation["token"]}

    refused = (403, "Invitation is not usable")
    missing = client.post(path, json=body, headers=as_user("contributor"))
    assert (missing.status_code, missing.json()["detail"]) == refused
    # Bob is enrolled and holds the secret, but the invitation names someone else.
    stolen = client.post(path, json=body, headers={**as_user("bob"), **secret})
    assert (stolen.status_code, stolen.json()["detail"]) == refused
    # The secret alone, as the old bearer token, is not a hosted credential, and it is not a
    # sign-in either when the reader passes it on.
    bare = {"Authorization": f"Bearer {invitation['token']}"}
    response = client.post(path, json=body, headers=bare)
    assert (response.status_code, response.json()["detail"]) == WORKLOAD_REFUSED
    response = client.post(
        path, json=body, headers={**bare, WORKLOAD_HEADER: "Bearer workload.reader.sig"}
    )
    assert (response.status_code, response.json()["detail"]) == SIGN_IN_REQUIRED

    accepted = client.post(path, json=body, headers={**as_user("contributor"), **secret})
    assert accepted.status_code == 202, accepted.text
    assert "private_token" not in accepted.json()
    replay = client.post(path, json=body, headers={**as_user("contributor"), **secret})
    assert replay.json() == accepted.json()
    receipt = accepted.json()["receipt_id"]
    assert client.get(f"/receipts/{receipt}", headers=as_user("contributor")).status_code == 200
    assert client.get(f"/receipts/{receipt}", headers=as_user("alice")).status_code == 404
    mine = client.get("/me/receipts", headers=as_user("contributor")).json()["items"]
    assert [(item["receipt_id"], item["kind"]) for item in mine] == [(receipt, "contribution")]

    # Alice's report and this contribution fill the investigation's two pending places.
    flood = client.post(
        path,
        json={**body, "idempotency_key": "contribution-0002"},
        headers={**as_user("contributor"), **secret},
    )
    assert flood.status_code == 429 and flood.headers["Retry-After"] == "60"

    revoked = client.delete(
        f"/investigations/{investigation}/invitations/{invitation['invitation_id']}",
        headers=as_user("manager"),
    )
    assert revoked.status_code == 204
    after = client.post(path, json=body, headers={**as_user("contributor"), **secret})
    assert (after.status_code, after.json()["detail"]) == refused
    actions = audit_actions(settings)
    for action in ("invitation.issued", "contribution.accepted", "invitation.revoked"):
        assert actions.count(action) == 1, action


def hosted_run(run_id: str, investigation_id: str) -> InvestigationRunResult:
    """The pilot's offline sample run, relabelled with the hosted profile's policy."""
    sample = _sample_govuk_run(run_id, investigation_id).model_dump(mode="json")
    pilot, profile = (
        GOVUK_POLICY.ref.model_dump(mode="json"),
        GOVUK_NEWS_POLICY.ref.model_dump(mode="json"),
    )

    def relabel(value):
        if value == pilot:
            return profile
        if isinstance(value, dict):
            return {key: relabel(item) for key, item in value.items()}
        if isinstance(value, list):
            return [relabel(item) for item in value]
        return value

    sample = relabel(sample)
    sample["request"] = GOVUK_NEWS.seed_request(
        run_id, investigation_id, GOVUK_PILOT_SEED
    ).model_dump(mode="json")
    return InvestigationRunResult.model_validate(sample)


def hosted_run_for(request) -> InvestigationRunResult:
    """The sample's pages as the answer to ``request`` itself. ``finish()`` refuses a run made
    for another request, so a contribution (its own seed URL) needs this, not ``hosted_run``."""
    sample = hosted_run(request.run_id, request.investigation_id).model_dump(mode="json")
    return InvestigationRunResult.model_validate(
        {**sample, "request": request.model_dump(mode="json")}
    )


def test_hosted_worker_runs_profile_jobs_only(hosted, monkeypatch):
    client = hosted.client
    accepted = client.post("/reports", json=report(), headers=as_user("alice")).json()
    calls = []

    async def fake_collect_hosted(request, settings, **_):
        calls.append(request.run_id)
        assert GOVUK_NEWS.trusted(request) and settings.hosted_api_enabled
        return hosted_run(request.run_id, request.investigation_id)

    monkeypatch.setattr(worker, "collect_hosted", fake_collect_hosted)
    # Alice's collection, then its reassembly. The local demo's queued job is never claimed.
    assert asyncio.run(worker.run_once(as_worker(hosted.settings))) is True
    assert asyncio.run(worker.run_once(as_worker(hosted.settings))) is True
    assert asyncio.run(worker.run_once(as_worker(hosted.settings))) is False
    assert len(calls) == 1
    with connection(hosted.settings) as conn:
        demo_job = conn.execute(
            "SELECT status FROM investigation_jobs WHERE investigation_id = %s",
            (hosted.bundle["investigation_id"],),
        ).fetchone()
    assert demo_job["status"] == "queued"

    receipt = client.get(f"/receipts/{accepted['receipt_id']}", headers=as_user("alice")).json()
    assert receipt["status"] == "succeeded"
    version_id = receipt["investigation"]["artifacts"][0]["version_id"]
    artifact = f"/receipts/{accepted['receipt_id']}/artifacts/{version_id}"
    assert client.get(artifact, headers=as_user("alice")).status_code == 200
    assert client.get(artifact, headers=as_user("bob")).status_code == 404
    # Alice's first report finished, so she may send her second one today.
    assert client.post("/reports", json=report(), headers=as_user("alice")).status_code == 202


def test_hosted_collection_refuses_tampered_requests_and_fixture_network(hosted):
    request = GOVUK_NEWS.seed_request(str(uuid4()), str(uuid4()), GOVUK_PILOT_SEED)
    deeper = request.model_copy(update={"max_depth": 5})
    with pytest.raises(ValueError, match="differs from its source profile"):
        asyncio.run(collect_hosted(deeper, hosted.settings))
    with pytest.raises(ValueError, match="public network boundary"):
        asyncio.run(
            collect_hosted(
                request,
                hosted.settings,
                boundary=fixture_boundary({"town-a.example": "127.0.0.1:8901"}, environment="test"),
            )
        )
    with pytest.raises(ValueError, match="not enabled"):
        asyncio.run(collect_hosted(request, hosted.settings_with(hosted_source_profiles=())))
    with pytest.raises(ValueError, match="requires hosted mode"):
        asyncio.run(collect_hosted(request, hosted.local_settings))


def test_audit_trail_is_append_only(hosted):
    hosted.client.post("/reports", json=report(), headers=as_user("alice"))
    for statement in (
        "UPDATE audit_events SET action = 'report.hidden'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ):
        # Even the owner: the trigger refuses, not just the runtime grants.
        with pytest.raises(psycopg.errors.RaiseException), connection(hosted.owner) as conn:
            conn.execute(statement)


def test_downgrade_override_names_the_hosted_revision(hosted, monkeypatch):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    # The old generic value on purpose: it must not be enough.
    monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "1")
    with pytest.raises(RuntimeError, match="0009_hosted_identity"):
        command.downgrade(config, "0008_evidence_request_id")
    monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0009_hosted_identity")
    command.downgrade(config, "0008_evidence_request_id")
    with connection(hosted.settings, environment_check=False) as conn:
        disabled = conn.execute(
            "SELECT count(*) AS n FROM principals WHERE credential_digest LIKE 'hosted-disabled:%'"
        ).fetchone()["n"]
    assert disabled == 2  # Alice and Bob had no other credential
    command.upgrade(config, "head")


# Regression tests for the independent review of the hosted boundary, one block per finding.


def test_workload_is_checked_before_the_user_token(hosted):
    """Finding 7: without the reader's own credential, the user's token is never even read."""
    for headers in (
        {"Authorization": "Bearer user.manager.sig"},
        as_user("manager", "workload.other-account.sig"),
        as_user("manager", "workload.other-audience.sig"),
        as_user("manager", "forged.workload.sig"),
        {**as_user("manager"), WORKLOAD_HEADER: "Basic workload.reader.sig"},
        # The layout this PR used before #75's interface: workload token in Authorization.
        {"Authorization": "Bearer workload.reader.sig", "Civiscope-Identity": "user.manager.sig"},
    ):
        response = hosted.client.get("/me", headers=headers)
        assert (response.status_code, response.json()["detail"]) == WORKLOAD_REFUSED
    assert hosted.accounts.calls == 0


@pytest.mark.parametrize(
    "provider",
    [
        {"sign_in_provider": "custom"},
        {"sign_in_provider": "anonymous"},
        {"sign_in_provider": "password"},
        {"sign_in_provider": "phone"},
        {"sign_in_provider": "github.com"},
        {"sign_in_provider": "google.com", "tenant": "another-tenant"},
        {},
    ],
)
def test_only_google_sign_in_reaches_the_api(hosted, provider):
    """Finding 8, through the full stack and #75's verifier."""
    client = hosted.client
    assert client.get("/me", headers=as_user("alice")).status_code == 200
    hosted.accounts.provider["alice"] = provider
    response = client.get("/me", headers=as_user("alice"))
    assert (response.status_code, response.json()["detail"]) == SIGN_IN_REQUIRED


def test_production_wiring_uses_the_shared_identity(hosted):
    """Finding 2: hosted mode builds #75's HostedIdentity from the settings, and the workload
    must match that exact audience and numeric subject."""
    assert isinstance(gate_for(hosted.settings).identity, HostedIdentity)
    for overrides in (
        {"hosted_workload_subject": "100000000000000000002"},
        {"hosted_workload_audience": AUDIENCE + "/staging"},
    ):
        response = hosted.client_with(**overrides).get("/me", headers=as_user("alice"))
        assert (response.status_code, response.json()["detail"]) == WORKLOAD_REFUSED


@pytest.mark.parametrize("path", ["load", "authorize"])
def test_binding_and_principal_stay_locked_until_the_write_commits(hosted, path):
    """Finding 1: an operator change waits for the write that already checked the account, on
    both hosted paths, and the runtime role can take those locks."""
    caller = EnrolledCaller(HostedSubject(ISSUER, "reviewer", int(time.time())))
    reviewer = hosted.bundle["principals"]["reviewer"]["id"]
    with connection(hosted.settings) as writer:
        if path == "load":
            caller.load(writer, lock=True)
        else:
            caller.authorize(writer, UUID(hosted.bundle["investigation_id"]), "correction:write")
        for statement, args in (
            (
                "UPDATE principal_identities SET revoked_at = now() WHERE subject = %s",
                ("reviewer",),
            ),
            (
                "UPDATE principal_identities SET tokens_valid_after = now() WHERE subject = %s",
                ("reviewer",),
            ),
            ("UPDATE principals SET enabled = false WHERE id = %s", (reviewer,)),
        ):
            with connection(hosted.operator_settings) as operator_conn:
                operator_conn.execute("SET lock_timeout = '200ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    operator_conn.execute(statement, args)
    # Once the write is over, the unbind goes through and the next request sees it.
    with connection(hosted.operator_settings) as conn:
        operator.unbind(conn, ISSUER, "reviewer")
    response = hosted.client.get(hosted.investigation, headers=as_user("reviewer"))
    assert (response.status_code, response.json()["detail"]) == PARTICIPANT_REQUIRED


def test_one_idempotency_key_never_crosses_accounts(hosted):
    """Finding 5: same key, same payload, two people: two reports, each attributed and owned."""
    client = hosted.client
    body = report("shared-key-0001")
    alice = client.post("/reports", json=body, headers=as_user("alice")).json()
    bob = client.post("/reports", json=body, headers=as_user("bob")).json()
    assert alice["receipt_id"] != bob["receipt_id"]
    assert alice["investigation_id"] != bob["investigation_id"]
    # Bob replaying the key gets his own receipt back, never Alice's.
    assert client.post("/reports", json=body, headers=as_user("bob")).json() == bob
    with connection(hosted.settings) as conn:
        rows = conn.execute(
            """SELECT n.attribution_kind, n.contributor_principal_id,
                      n.attributed_by_principal_id, r.idempotency_key
               FROM receipts c JOIN contributions n ON n.report_id = c.report_id
               JOIN reports r ON r.id = c.report_id WHERE c.id = ANY(%s)
               ORDER BY c.created_at""",
            ([UUID(alice["receipt_id"]), UUID(bob["receipt_id"])],),
        ).fetchall()
    assert [(row["attribution_kind"], row["contributor_principal_id"]) for row in rows] == [
        ("hosted_identity", hosted.participants["alice"]),
        ("hosted_identity", hosted.participants["bob"]),
    ]
    assert all(row["attributed_by_principal_id"] == row["contributor_principal_id"] for row in rows)
    # The stored key is scoped and does not contain the key the client chose.
    assert len({row["idempotency_key"] for row in rows}) == 2
    assert not any("shared-key-0001" in row["idempotency_key"] for row in rows)


@pytest.fixture
def roles(demo):  # noqa: F811
    def seed(conn):
        # One binding, so the statements below have a row to try their changes on.
        conn.execute(
            """INSERT INTO principal_identities (issuer, subject, principal_id)
               VALUES (%s, 'reviewer', %s) ON CONFLICT DO NOTHING""",
            (ISSUER, demo[2]["principals"]["reviewer"]["id"]),
        )

    with login_roles(str(demo[0].database_url), seed) as urls:
        yield urls


@pytest.mark.parametrize(
    ("statement", "error"),
    [
        ("UPDATE principals SET enabled = true", "InsufficientPrivilege"),
        ("UPDATE principals SET identity_verified = true", "InsufficientPrivilege"),
        ("UPDATE principals SET kind = 'service'", "InsufficientPrivilege"),
        ("UPDATE principals SET id = gen_random_uuid()", "RaiseException"),
        (
            "UPDATE principal_permissions SET permission = 'invitation:manage'",
            "InsufficientPrivilege",
        ),
        ("UPDATE principal_permissions SET collection_id = 'govuk-news'", "InsufficientPrivilege"),
        (
            "INSERT INTO principal_permissions (id, principal_id, permission, collection_id) "
            "SELECT gen_random_uuid(), id, 'correction:write', 'govuk-news' FROM principals",
            "InsufficientPrivilege",
        ),
        ("DELETE FROM principal_permissions", "InsufficientPrivilege"),
        ("UPDATE principal_identities SET revoked_at = NULL", "InsufficientPrivilege"),
        ("UPDATE principal_identities SET tokens_valid_after = NULL", "InsufficientPrivilege"),
        ("UPDATE principal_identities SET subject = 'manager'", "RaiseException"),
        (
            "INSERT INTO principal_identities (issuer, subject, principal_id) "
            "SELECT 'x', 'y', id FROM principals LIMIT 1",
            "InsufficientPrivilege",
        ),
        (
            "INSERT INTO principals (id, kind) VALUES (gen_random_uuid(), 'human')",
            "InsufficientPrivilege",
        ),
        ("UPDATE audit_events SET action = 'report.hidden'", "InsufficientPrivilege"),
        ("DELETE FROM audit_events", "InsufficientPrivilege"),
        ("DELETE FROM database_environment", "InsufficientPrivilege"),
        ("INSERT INTO database_environment VALUES ('hosted')", "InsufficientPrivilege"),
        ("UPDATE corrections SET reason = 'rewritten'", "InsufficientPrivilege"),
        ("DELETE FROM contributions", "InsufficientPrivilege"),
        (
            "UPDATE invitation_capabilities SET expires_at = now() + interval '1 year'",
            "InsufficientPrivilege",
        ),
        ("CREATE TABLE escalation (id int)", "InsufficientPrivilege"),
        ("ALTER TABLE principals DISABLE TRIGGER principals_fixed_key", "InsufficientPrivilege"),
    ],
)
def test_runtime_role_can_lock_but_never_change_authority(roles, statement, error):
    """Finding 3: the API's role can't enroll, enable, grant, unrevoke or rewrite history."""
    with psycopg.connect(roles["civiscope_runtime"], autocommit=True) as conn:
        # Locks are what the column grant is for, and they work.
        conn.execute("SELECT id FROM principals FOR SHARE")
        conn.execute("SELECT subject FROM principal_identities FOR SHARE")
        conn.execute("UPDATE principals SET id = id")  # a no-op key write is all it allows
        with pytest.raises(getattr(psycopg.errors, error)):
            conn.execute(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE principals SET kind = 'service'",
        "UPDATE principal_identities SET principal_id = gen_random_uuid()",
        "UPDATE audit_events SET action = 'grant.hidden'",
        "DELETE FROM audit_events",
        "UPDATE investigations SET revision = revision + 1",
        "UPDATE corrections SET reason = 'rewritten'",
        "CREATE TABLE escalation (id int)",
    ],
)
def test_operator_role_only_manages_enrollment(roles, statement):
    with (
        psycopg.connect(roles["civiscope_operator"], autocommit=True) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(statement)


SHADOWS = {
    # A temp table is searched before pg_catalog unless the function sets its own path.
    "pg_roles": (
        "CREATE TEMP TABLE pg_roles (rolname name, oid oid)",
        "INSERT INTO pg_roles SELECT 'civiscope_operator', oid FROM pg_catalog.pg_roles "
        "WHERE rolname = current_user",
    ),
    "pg_class": (
        "CREATE TEMP TABLE pg_class (oid oid, relowner oid)",
        "INSERT INTO pg_class SELECT c.oid, r.oid FROM pg_catalog.pg_class c, "
        "pg_catalog.pg_roles r WHERE c.relname = 'audit_events' AND r.rolname = current_user",
    ),
}


@pytest.mark.parametrize("shadow", sorted(SHADOWS))
def test_runtime_cannot_pass_for_the_operator_through_a_temp_table(roles, shadow):
    """Acceptance of 3af7c25: the runtime could write an operator audit row by shadowing the
    catalog tables the trigger reads."""
    with psycopg.connect(roles["civiscope_runtime"], autocommit=True) as conn:
        for statement in SHADOWS[shadow]:
            conn.execute(statement)
        with pytest.raises(psycopg.errors.RaiseException, match="operator role only"):
            conn.execute(
                """INSERT INTO audit_events (id, actor_kind, actor_role, action)
                   VALUES (gen_random_uuid(), 'operator', 'civiscope_operator', 'grant.added')"""
            )
        # Dropped in this session, not left to its end: a backend drops its temp tables while it
        # exits, after close() has returned, so DROP ROLE in login_roles could still find the
        # role owning one.
        conn.execute(
            psycopg.sql.SQL("DROP TABLE pg_temp.{}").format(psycopg.sql.Identifier(shadow))
        )


def test_whole_hosted_flow_end_to_end(hosted_with_versions, monkeypatch):
    """The grants are enough for real work: enrollment by the operator role, then reports,
    receipts, corrections, invitations, contributions and the worker as the runtime role."""
    hosted = hosted_with_versions
    with connection(hosted.operator_settings) as conn:
        carol = operator.bind(conn, ISSUER, "carol", "carol", verified=True)
        operator.grant(conn, carol, "report:create", collection_id="govuk-news")
        manager = UUID(hosted.bundle["principals"]["manager"]["id"])
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, manager, permission, collection_id="govuk-news")
    client = hosted.client

    accepted = client.post("/reports", json=report(), headers=as_user("carol"))
    assert accepted.status_code == 202, accepted.text
    receipt = accepted.json()["receipt_id"]
    assert client.get(f"/receipts/{receipt}", headers=as_user("carol")).status_code == 200
    assert len(client.get("/me/receipts", headers=as_user("carol")).json()["items"]) == 1

    state = client.get(hosted.investigation, headers=as_user("reviewer")).json()
    corrected = client.post(
        hosted.investigation + "/corrections",
        json=correction_for(state),
        headers=as_user("reviewer"),
    )
    assert corrected.status_code == 202, corrected.text

    investigation = accepted.json()["investigation_id"]
    contributor = hosted.bundle["principals"]["contributor"]["id"]
    with connection(hosted.operator_settings) as conn:
        operator.grant(conn, UUID(contributor), "report:create", collection_id="govuk-news")
    invitation = invite(client, investigation, contributor)
    contributed = client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "runtime-contribution"},
        headers={**as_user("contributor"), "Civiscope-Invitation": invitation["token"]},
    )
    assert contributed.status_code == 202, contributed.text
    revoked = client.delete(
        f"/investigations/{investigation}/invitations/{invitation['invitation_id']}",
        headers=as_user("manager"),
    )
    assert revoked.status_code == 204

    async def fake_collect_hosted(request, settings, **_):
        return hosted_run_for(request)

    monkeypatch.setattr(worker, "collect_hosted", fake_collect_hosted)
    while asyncio.run(worker.run_once(as_worker(hosted.settings))):
        pass
    # Both inputs were collected, and the update applied last lists both, as the runtime role.
    for user, accepted_receipt in (
        ("contributor", contributed.json()["receipt_id"]),
        ("carol", receipt),
    ):
        found = client.get(f"/receipts/{accepted_receipt}", headers=as_user(user)).json()
        assert found["status"] == "succeeded", (user, found["status"], found["failure_reason"])
        assert found["machine_version"]["pages"], user
        # Neither can read the case: the receipt only says the input reached it.
        assert found["incorporation"]["state"] == "included", user
    with connection(hosted.settings) as conn:
        applied = conn.execute(
            """SELECT j.assembly_manifest FROM investigations i
               JOIN investigation_jobs j ON j.id = i.applied_job_id WHERE i.id = %s""",
            (investigation,),
        ).fetchone()["assembly_manifest"]
    assert len(applied["contributions"]) == 2
    assert {c["outcome"] for c in applied["contributions"]} == {"succeeded"}


def test_invitation_failures_all_look_the_same(hosted):
    """Finding 4: a signed-in caller never gets a 401 for an invitation problem, and every
    reason gives the same answer."""
    client, bundle = hosted.client, hosted.bundle
    manager = UUID(bundle["principals"]["manager"]["id"])
    contributor = bundle["principals"]["contributor"]["id"]
    investigations = [
        client.post("/reports", json=report(), headers=as_user(name)).json()["investigation_id"]
        for name in ("alice", "bob")
    ]
    with connection(hosted.operator_settings) as conn:
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, manager, permission, collection_id="govuk-news")
    body = {"submitted_url": SECOND_PAGE, "idempotency_key": "contribution-0001"}

    def attempt(investigation, token, who="contributor"):
        headers = as_user(who)
        if token is not None:
            headers["Civiscope-Invitation"] = token
        response = client.post(
            f"/investigations/{investigation}/contributions", json=body, headers=headers
        )
        return response.status_code, response.json().get("detail")

    refused = (403, "Invitation is not usable")
    first, second = investigations
    usable = invite(client, first, contributor)["token"]
    other = invite(client, second, contributor)["token"]
    assert attempt(first, None) == refused
    assert attempt(first, "not-an-invitation") == refused
    assert attempt(first, "inv_" + "A" * 43) == refused
    assert attempt(first, other) == refused  # issued for another investigation
    assert attempt(first, usable, who="bob") == refused  # names someone else
    expired = invite(client, first, contributor)
    with connection(hosted.owner) as conn:
        conn.execute(
            "UPDATE invitation_capabilities SET created_at = created_at - interval '2 days', "
            "expires_at = created_at - interval '1 day' WHERE id = %s",
            (expired["invitation_id"],),
        )
    assert attempt(first, expired["token"]) == refused
    # The recipient became a reviewer here: an invitation is for contributors only.
    with connection(hosted.operator_settings) as conn:
        operator.grant(conn, UUID(contributor), "correction:write", investigation_id=first)
    assert attempt(first, usable) == refused
    with connection(hosted.operator_settings) as conn:
        operator.revoke_grant(conn, UUID(contributor), "correction:write", investigation_id=first)
        # The issuer lost the right to invite.
        operator.revoke_grant(conn, manager, "invitation:manage", collection_id="govuk-news")
    assert attempt(first, usable) == refused
    with connection(hosted.operator_settings) as conn:
        operator.grant(conn, manager, "invitation:manage", collection_id="govuk-news")
    assert attempt(first, usable)[0] == 202


def test_local_tools_refuse_a_hosted_database(hosted, tmp_path):
    """Finding 6: the demo, the bootstrap and the local worker check the database itself, so a
    tunnel that makes the hosted database look local changes nothing."""
    local = hosted.local_settings
    # A demo process started before the marker refuses on its next request.
    reviewer = hosted.bundle["principals"]["reviewer"]["credential"]
    response = hosted.local_client.get(
        hosted.investigation, headers={"Authorization": f"Bearer {reviewer}"}
    )
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "Database environment mismatch"},
    )
    with pytest.raises(DatabaseEnvironmentError, match="marked hosted"):
        create_app(local)
    tmp_path.chmod(0o700)
    with pytest.raises(DatabaseEnvironmentError, match="marked hosted"):
        provision(local, tmp_path / "bundle.json")
    assert not (tmp_path / "bundle.json").exists()
    with pytest.raises(DatabaseEnvironmentError):
        asyncio.run(worker.run_once(local))
    with pytest.raises(SystemExit, match="marked hosted"):
        asyncio.run(worker.serve(local, once=True))
    with pytest.raises(psycopg.errors.RaiseException), connection(hosted.owner) as conn:
        conn.execute("DELETE FROM database_environment")


def test_hosted_mode_needs_a_marked_database(database, accounts):
    """Finding 6: a hosted process refuses an unmarked database, and the marker is written once
    by the operator role on a database without development credentials."""
    with login_roles(str(database.database_url)) as urls:
        settings = database.model_copy(update={**HOSTED, "database_url": urls["civiscope_runtime"]})
        operator_settings = settings.model_copy(update={"database_url": urls["civiscope_operator"]})
        with pytest.raises(DatabaseEnvironmentError, match="needs a database marked hosted"):
            create_app(settings)
        with pytest.raises(SystemExit, match="needs a database marked hosted"):
            asyncio.run(worker.serve(as_worker(settings), once=True))
        with connection(operator_settings, environment_check=False) as conn:
            operator.mark_hosted(conn)
        with (
            connection(operator_settings, environment_check=False) as conn,
            pytest.raises(operator.OperatorError, match="already marked"),
        ):
            operator.mark_hosted(conn)
        client = TestClient(create_app(settings))
        response = client.get("/me", headers=as_user("nobody"))
        assert (response.status_code, response.json()["detail"]) == PARTICIPANT_REQUIRED
        assert audit_actions(settings) == ["environment.marked"]


def test_a_database_that_ran_the_demo_cannot_be_marked_hosted(demo):  # noqa: F811
    settings, _, _ = demo
    with login_roles(str(settings.database_url)) as urls:
        operator_settings = settings.model_copy(
            update={**HOSTED, "database_url": urls["civiscope_operator"]}
        )
        with (
            connection(operator_settings, environment_check=False) as conn,
            pytest.raises(operator.OperatorError, match="development credentials"),
        ):
            operator.mark_hosted(conn)


def test_operator_role_can_mark_and_enroll_a_fresh_database(database):
    """Found in the rehearsal: the operator role must be able to run every command it owns."""
    with login_roles(str(database.database_url)) as urls:
        settings = database.model_copy(
            update={**HOSTED, "database_url": urls["civiscope_operator"]}
        )
        with connection(settings, environment_check=False) as conn:
            operator.mark_hosted(conn)
        with connection(settings) as conn:
            principal = operator.bind(conn, ISSUER, "first-user", "first", verified=True)
            operator.grant(conn, principal, "report:create", collection_id="govuk-news")
            operator.revoke_sessions(conn, ISSUER, "first-user")
            operator.revoke_sessions(conn, ISSUER, "first-user", clear=True)
            operator.set_enabled(conn, principal, False)
            operator.revoke_grant(conn, principal, "report:create", collection_id="govuk-news")
            operator.unbind(conn, ISSUER, "first-user")
        runtime = settings.model_copy(update={"database_url": urls["civiscope_runtime"]})
        assert audit_actions(runtime) == [
            "environment.marked",
            "identity.bound",
            "grant.added",
            "sessions.revoked",
            "sessions.revoked",
            "principal.disabled",
            "grant.removed",
            "identity.unbound",
        ]
