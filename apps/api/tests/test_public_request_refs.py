"""Public request references (0010) and ``GET /public-requests/{ref}``, as agreed on #76.

Everything runs as the deployment's roles: the operator publishes and withdraws, the API and the
read-only API resolve. The case is a GOV.UK report built by the real worker from the offline
sample run, which leaves two open evidence requests.
"""

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from test_citizen_update_loop_integration import (  # noqa: F401
    as_actor,
    contribution,
    demo,
    get,
    invite,
    path_of,
    work,
)
from test_hosted_api_integration import (  # noqa: F401
    GRANTS_SQL,
    SECOND_PAGE,
    SIGN_IN_REQUIRED,
    WORKLOAD_REFUSED,
    accounts,
    as_user,
    hosted,
    hosted_database,
    hosted_run_for,
    report,
)
from worker_support import as_worker

from civiscope_api import checkpoint_corpus, publication_export, worker
from civiscope_api.checkpoint_store import connection
from civiscope_api.contracts import sha256_digest
from civiscope_api.gaps import store as gaps_store
from civiscope_api.hosted import operator, public_requests
from civiscope_api.hosted.public_requests import REF, new_ref
from civiscope_api.hosted_identity import WORKLOAD_HEADER
from civiscope_api.review import access

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Resource not found"}
UNKNOWN_REQUEST = "erq_" + "0" * 32
ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
REVISION = "0010_public_request_refs"
# Not this revision any more: 0011 sits on top of it.
HEAD = ScriptDirectory.from_config(ALEMBIC).get_current_head()
LOGIN_WALL = "http://premium.eco-lanceur.example/source_cassee.html"


@pytest.fixture
def case(hosted, monkeypatch):  # noqa: F811
    """Alice's GOV.UK case with its first version, a manager who can read and invite on the
    collection, and the contributor enrolled. Returns the case ID and its open request IDs."""

    async def fake_collect_hosted(request, settings, **_):
        return hosted_run_for(request)

    monkeypatch.setattr(worker, "collect_hosted", fake_collect_hosted)
    investigation = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "investigation_id"
    ]
    while asyncio.run(worker.run_once(as_worker(hosted.settings))):
        pass
    contributor = hosted.bundle["principals"]["contributor"]["id"]
    with connection(hosted.operator_settings) as conn:
        manager = UUID(hosted.bundle["principals"]["manager"]["id"])
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, manager, permission, collection_id="govuk-news")
        operator.grant(conn, UUID(contributor), "report:create", collection_id="govuk-news")
    requests = hosted.client.get(
        f"/investigations/{investigation}/evidence-requests", headers=as_user("manager")
    ).json()["requests"]
    open_ids = [r["request_id"] for r in requests if r["gap"]["state"] == "open"]
    assert len(open_ids) == 2
    return investigation, open_ids


def publish(hosted, investigation, request_id) -> str:  # noqa: F811
    with connection(hosted.operator_settings) as conn:
        return operator.publish_request_ref(conn, UUID(investigation), request_id)


def resolve(hosted, ref, user, client=None):  # noqa: F811
    return (client or hosted.client).get(f"/public-requests/{ref}", headers=as_user(user))


def bound_invitation(hosted, investigation, request_id) -> dict:  # noqa: F811
    response = hosted.client.post(
        f"/investigations/{investigation}/invitations",
        json={
            "invitation_id": str(uuid4()),
            "recipient_principal_id": hosted.bundle["principals"]["contributor"]["id"],
            "evidence_request_id": request_id,
        },
        headers=as_user("manager"),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_reference_is_random_and_never_reused(hosted, case):  # noqa: F811
    investigation, (request_id, other_id) = case
    assert REF.fullmatch(new_ref()) and new_ref() != new_ref()
    ref = publish(hosted, investigation, request_id)
    assert REF.fullmatch(ref)
    # Nothing in it comes from the case or the request.
    assert investigation.replace("-", "") not in ref and request_id[4:] not in ref
    assert publish(hosted, investigation, request_id) == ref  # one per (case, request)
    assert publish(hosted, investigation, other_id) != ref

    with connection(hosted.operator_settings) as conn:
        operator.withdraw_request_ref(conn, ref)
    with connection(hosted.operator_settings) as conn, pytest.raises(operator.OperatorError):
        operator.publish_request_ref(conn, UUID(investigation), request_id)
    with connection(hosted.operator_settings) as conn, pytest.raises(operator.OperatorError):
        operator.withdraw_request_ref(conn, ref)
    with connection(hosted.operator_settings) as conn:
        actions = [
            row["action"]
            for row in conn.execute(
                """SELECT action FROM audit_events WHERE action LIKE 'reference.%'
                   ORDER BY occurred_at"""
            )
        ]
    assert actions == ["reference.published", "reference.published", "reference.withdrawn"]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE public_request_refs SET withdrawn_at = NULL",
        "UPDATE public_request_refs SET evidence_request_id = 'erq_" + "1" * 32 + "'",
        "DELETE FROM public_request_refs",
        "TRUNCATE public_request_refs",
    ],
)
def test_the_table_only_allows_one_withdrawal(hosted, case, statement):  # noqa: F811
    investigation, (request_id, _) = case
    ref = publish(hosted, investigation, request_id)
    with connection(hosted.operator_settings) as conn:
        operator.withdraw_request_ref(conn, ref)
    # Even the migration owner can't undo, rewrite or remove one.
    with connection(hosted.owner) as conn, pytest.raises(psycopg.errors.RaiseException):
        conn.execute(statement)


@pytest.mark.parametrize(
    ("login", "statement"),
    [
        ("settings", "INSERT INTO public_request_refs VALUES ('{ref}', '{case}', '{req}')"),
        ("settings", "UPDATE public_request_refs SET withdrawn_at = now()"),
        ("read_only_settings", "UPDATE public_request_refs SET withdrawn_at = now()"),
    ],
)
def test_only_the_operator_writes_references(hosted, case, login, statement):  # noqa: F811
    investigation, (request_id, _) = case
    publish(hosted, investigation, request_id)
    sql = statement.format(ref=new_ref(), case=investigation, req=UNKNOWN_REQUEST)
    with (
        connection(getattr(hosted, login)) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(sql)


def test_a_reader_resolves_and_everyone_else_gets_one_404(hosted, case):  # noqa: F811
    investigation, (request_id, _) = case
    ref = publish(hosted, investigation, request_id)
    found = resolve(hosted, ref, "manager")
    assert found.status_code == 200, found.text
    assert found.json() == {
        "ref": ref,
        "investigation_id": investigation,
        "evidence_request_id": request_id,
        "gap": "open",
        "actions": ["read", "invite"],
    }
    # Alice reported the case but can't read it; Bob has nothing to do with it.
    missing = [
        resolve(hosted, ref, "alice"),
        resolve(hosted, ref, "bob"),
        resolve(hosted, new_ref(), "manager"),  # unknown
        resolve(hosted, "prq_short", "manager"),  # malformed: 404, not 422
        resolve(hosted, ref.upper(), "manager"),
        resolve(hosted, "x" * 300, "manager"),
    ]
    assert {(r.status_code, r.text) for r in missing} == {(404, '{"detail":"Resource not found"}')}

    # Sign-in and enrollment come first, before the reference is looked at.
    bare = hosted.client.get(f"/public-requests/{ref}")
    assert (bare.status_code, bare.json()["detail"]) == WORKLOAD_REFUSED
    no_user = hosted.client.get(
        f"/public-requests/{ref}", headers={WORKLOAD_HEADER: "Bearer workload.reader.sig"}
    )
    assert (no_user.status_code, no_user.json()["detail"]) == SIGN_IN_REQUIRED
    unenrolled = resolve(hosted, ref, "stranger")
    assert unenrolled.status_code == 403

    with connection(hosted.operator_settings) as conn:
        operator.withdraw_request_ref(conn, ref)
    withdrawn = resolve(hosted, ref, "manager")
    assert (withdrawn.status_code, withdrawn.json()) == (404, NOT_FOUND)


def test_the_invited_recipient_may_contribute_until_the_invitation_stops(
    hosted,  # noqa: F811
    case,
):
    investigation, (request_id, other_id) = case
    ref = publish(hosted, investigation, request_id)
    other_ref = publish(hosted, investigation, other_id)
    assert resolve(hosted, ref, "contributor").status_code == 404  # no invitation yet
    invitation = bound_invitation(hosted, investigation, request_id)

    found = resolve(hosted, ref, "contributor")
    assert found.status_code == 200, found.text
    assert found.json()["actions"] == ["contribute"]
    assert found.json()["gap"] == "open"
    # Bound to one request: the other request's reference is still not theirs.
    assert resolve(hosted, other_ref, "contributor").status_code == 404
    # The read-only API never reads invitations.
    read_only = hosted.read_only_client_with()
    assert resolve(hosted, ref, "contributor", read_only).status_code == 404
    reader = resolve(hosted, ref, "manager", read_only).json()
    assert reader["actions"] == ["read"]

    # The contribution through that invitation shows the public reference on its receipt.
    accepted = hosted.client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "ref-receipt-0001"},
        headers={**as_user("contributor"), "Civiscope-Invitation": invitation["token"]},
    )
    assert accepted.status_code == 202, accepted.text
    receipt = hosted.client.get(
        f"/receipts/{accepted.json()['receipt_id']}", headers=as_user("contributor")
    ).json()["incorporation"]
    assert receipt["ref"] == ref and receipt["addresses_request"] is True
    assert receipt["reader"] is None  # the contributor can't read the case

    revoked = hosted.client.delete(
        f"/investigations/{investigation}/invitations/{invitation['invitation_id']}",
        headers=as_user("manager"),
    )
    assert revoked.status_code == 204
    assert resolve(hosted, ref, "contributor").status_code == 404


def test_a_request_gone_from_the_current_version_is_withdrawn(hosted, case):  # noqa: F811
    investigation, _ = case
    ref = publish(hosted, investigation, UNKNOWN_REQUEST)
    found = resolve(hosted, ref, "manager").json()
    assert found["gap"] == "withdrawn" and found["actions"] == ["read"]  # no invite


def test_the_export_puts_refs_on_approved_requests_only(hosted, case):  # noqa: F811
    investigation, (request_id, other_id) = case
    ref = publish(hosted, investigation, request_id)
    publish(hosted, investigation, other_id)
    with connection(hosted.owner) as conn:
        current = conn.execute(
            "SELECT current_version_record_id FROM investigations WHERE id = %s",
            (investigation,),
        ).fetchone()["current_version_record_id"]
        row = {"investigation_id": UUID(investigation), "id": current}
        approval = publication_export.VersionApproval(
            record_id=current,
            source_urls=["https://www.gov.uk/x"],
            relationship_ids=[],
            request_ids=[request_id],
        )
        assert publication_export.published_refs(conn, row, approval) == {request_id: ref}
        with connection(hosted.operator_settings) as operator_conn:
            operator.withdraw_request_ref(operator_conn, ref)
        assert publication_export.published_refs(conn, row, approval) == {}


# Acceptance on main: the migration chain, the roles, and every way an invitation stops.


def test_the_chain_has_one_head_on_the_hosted_revision():
    script = ScriptDirectory.from_config(ALEMBIC)
    # Still one head: the citizen platform (0011) sits directly on this revision.
    assert script.get_heads() == ["0011_citizen_platform"]
    assert script.get_revision("0011_citizen_platform").down_revision == REVISION
    assert script.get_revision(REVISION).down_revision == "0009_hosted_identity"
    # Nothing waits for a portal revision that doesn't exist.
    assert all("portal" not in str(revision.down_revision) for revision in script.walk_revisions())


def owner_counts(hosted):  # noqa: F811
    with connection(hosted.owner) as conn:
        return conn.execute(
            """SELECT (SELECT count(*) FROM investigations) AS investigations,
                      (SELECT count(*) FROM machine_versions) AS versions,
                      (SELECT count(*) FROM invitation_capabilities) AS invitations,
                      (SELECT count(*) FROM contributions) AS contributions,
                      (SELECT count(*) FROM audit_events) AS audit,
                      (SELECT version_num FROM alembic_version) AS revision,
                      to_regclass('public_request_refs') IS NOT NULL AS has_refs"""
        ).fetchone()


def reapply_grants(hosted):  # noqa: F811
    """What the deployment does after every ``alembic upgrade head``."""
    with psycopg.connect(str(hosted.local_settings.database_url), autocommit=True) as conn:
        conn.execute(GRANTS_SQL.read_text())


def test_a_populated_hosted_database_upgrades_from_0009(hosted, case):  # noqa: F811
    investigation, (request_id, _) = case
    bound_invitation(hosted, investigation, request_id)
    command.downgrade(ALEMBIC, "0009_hosted_identity")  # no reference yet: no override needed
    at_0009 = owner_counts(hosted)
    assert at_0009["revision"] == "0009_hosted_identity" and not at_0009["has_refs"]

    command.upgrade(ALEMBIC, "head")
    reapply_grants(hosted)
    at_head = owner_counts(hosted)
    assert at_head["revision"] == HEAD and at_head["has_refs"]
    for column in ("investigations", "versions", "invitations", "contributions", "audit"):
        assert at_head[column] == at_0009[column], column

    ref = publish(hosted, investigation, request_id)
    assert resolve(hosted, ref, "manager").json()["gap"] == "open"
    assert resolve(hosted, ref, "contributor").json()["actions"] == ["contribute"]


@pytest.mark.parametrize(
    "override", [None, "1", "0009_hosted_identity", "0008_evidence_request_id"]
)
def test_the_downgrade_refuses_while_references_exist(
    hosted,  # noqa: F811
    case,
    monkeypatch,
    override,
):
    investigation, (request_id, _) = case
    ref = publish(hosted, investigation, request_id)
    if override is None:
        monkeypatch.delenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", raising=False)
    else:
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", override)
    with pytest.raises(RuntimeError, match=f"CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE={REVISION}"):
        command.downgrade(ALEMBIC, "0009_hosted_identity")
    # Refused as a whole: the database stays at head.
    assert owner_counts(hosted)["revision"] == HEAD
    assert resolve(hosted, ref, "manager").status_code == 200

    # Its own name, and only that, lets it through.
    monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", REVISION)
    command.downgrade(ALEMBIC, "0009_hosted_identity")
    assert not owner_counts(hosted)["has_refs"]
    command.upgrade(ALEMBIC, "head")
    with connection(hosted.owner) as conn:
        assert conn.execute("SELECT count(*) AS n FROM public_request_refs").fetchone()["n"] == 0


@pytest.mark.parametrize(
    ("login", "statement"),
    [
        # The operator: only the three fixed columns on insert, only withdrawn_at on update.
        ("operator_settings", "UPDATE public_request_refs SET ref = '{ref}'"),
        ("operator_settings", "UPDATE public_request_refs SET investigation_id = '{case}'"),
        ("operator_settings", "UPDATE public_request_refs SET evidence_request_id = '{req}'"),
        ("operator_settings", "UPDATE public_request_refs SET created_at = now()"),
        (
            "operator_settings",
            "INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id, "
            "withdrawn_at) VALUES ('{ref}', '{case}', '{req}', now())",
        ),
        (
            "operator_settings",
            "INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id, "
            "created_at) VALUES ('{ref}', '{case}', '{req}', now() - interval '1 year')",
        ),
        ("operator_settings", "DELETE FROM public_request_refs"),
        ("operator_settings", "TRUNCATE public_request_refs"),
        ("settings", "DELETE FROM public_request_refs"),
        ("settings", "TRUNCATE public_request_refs"),
        (
            "read_only_settings",
            "INSERT INTO public_request_refs VALUES ('{ref}', '{case}', '{req}')",
        ),
        ("read_only_settings", "DELETE FROM public_request_refs"),
    ],
)
def test_each_role_has_only_its_own_privilege(hosted, case, login, statement):  # noqa: F811
    investigation, (request_id, _) = case
    publish(hosted, investigation, request_id)
    sql = statement.format(ref=new_ref(), case=investigation, req=UNKNOWN_REQUEST)
    with (
        connection(getattr(hosted, login)) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(sql)


def test_one_reference_per_request_and_per_value(hosted, case):  # noqa: F811
    investigation, (request_id, other_id) = case
    ref = publish(hosted, investigation, request_id)
    insert = """INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id)
                VALUES (%s, %s, %s)"""
    with (
        connection(hosted.operator_settings) as conn,
        pytest.raises(psycopg.errors.UniqueViolation),
    ):
        conn.execute(insert, (new_ref(), investigation, request_id))  # same request, new value
    with (
        connection(hosted.operator_settings) as conn,
        pytest.raises(psycopg.errors.UniqueViolation),
    ):
        conn.execute(insert, (ref, investigation, other_id))  # same value, other request
    with connection(hosted.operator_settings) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(insert, ("prq_" + "1" * 26, investigation, other_id))  # not base32


def test_an_expired_or_used_up_invitation_stops_resolving(hosted, case, monkeypatch):  # noqa: F811
    investigation, (request_id, _) = case
    ref = publish(hosted, investigation, request_id)
    expiring = bound_invitation(hosted, investigation, request_id)
    assert resolve(hosted, ref, "contributor").json()["actions"] == ["contribute"]
    with connection(hosted.owner) as conn:
        conn.execute(
            """UPDATE invitation_capabilities SET expires_at = created_at + interval '1 microsecond'
               WHERE id = %s""",
            (expiring["invitation_id"],),
        )
    assert (
        resolve(hosted, ref, "contributor").status_code,
        resolve(hosted, ref, "contributor").json(),
    ) == (404, NOT_FOUND)

    # A cap of one, for both the contribution route and the resolver, so the test needs one use.
    monkeypatch.setattr(access, "MAX_CONTRIBUTIONS_PER_INVITATION", 1)
    monkeypatch.setattr(public_requests, "MAX_CONTRIBUTIONS_PER_INVITATION", 1)
    fresh = bound_invitation(hosted, investigation, request_id)
    assert resolve(hosted, ref, "contributor").json()["actions"] == ["contribute"]
    used = hosted.client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "ref-used-up-0001"},
        headers={**as_user("contributor"), "Civiscope-Invitation": fresh["token"]},
    )
    assert used.status_code == 202, used.text
    assert resolve(hosted, ref, "contributor").status_code == 404
    # The route agrees: the next use of that invitation is refused too.
    again = hosted.client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "ref-used-up-0002"},
        headers={**as_user("contributor"), "Civiscope-Invitation": fresh["token"]},
    )
    assert again.status_code == 403


def test_resolution_follows_grants_as_they_change(hosted, case):  # noqa: F811
    investigation, (request_id, _) = case
    ref = publish(hosted, investigation, request_id)
    bound_invitation(hosted, investigation, request_id)
    manager = UUID(hosted.bundle["principals"]["manager"]["id"])
    contributor = UUID(hosted.bundle["principals"]["contributor"]["id"])
    assert resolve(hosted, ref, "contributor").json()["actions"] == ["contribute"]

    # A review grant makes the recipient ineligible while it lasts.
    with connection(hosted.operator_settings) as conn:
        operator.grant(conn, contributor, "correction:write", investigation_id=UUID(investigation))
    assert resolve(hosted, ref, "contributor").status_code == 404
    with connection(hosted.operator_settings) as conn:
        operator.revoke_grant(
            conn, contributor, "correction:write", investigation_id=UUID(investigation)
        )
    assert resolve(hosted, ref, "contributor").json()["actions"] == ["contribute"]

    # The issuer loses invitation:manage: no invite for them, no contribute for the recipient.
    with connection(hosted.operator_settings) as conn:
        operator.revoke_grant(conn, manager, "invitation:manage", collection_id="govuk-news")
    assert resolve(hosted, ref, "manager").json()["actions"] == ["read"]
    assert resolve(hosted, ref, "contributor").status_code == 404

    # Then investigation:read: the manager is like anyone else.
    with connection(hosted.operator_settings) as conn:
        operator.revoke_grant(conn, manager, "investigation:read", collection_id="govuk-news")
    assert (
        resolve(hosted, ref, "manager").status_code,
        resolve(hosted, ref, "manager").json(),
    ) == (404, NOT_FOUND)

    # Enrollment comes before the reference: a disabled participant gets the generic 403.
    with connection(hosted.operator_settings) as conn:
        operator.set_enabled(conn, contributor, False)
    assert resolve(hosted, ref, "contributor").status_code == 403


def test_references_stay_inside_their_case(hosted, case):  # noqa: F811
    investigation, (request_id, _) = case
    other_case = hosted.client.post(
        "/reports", json=report(url=SECOND_PAGE), headers=as_user("bob")
    ).json()["investigation_id"]
    while asyncio.run(worker.run_once(as_worker(hosted.settings))):
        pass
    assert other_case != investigation
    other_requests = hosted.client.get(
        f"/investigations/{other_case}/evidence-requests", headers=as_user("manager")
    ).json()["requests"]
    other_request = next(r["request_id"] for r in other_requests if r["gap"]["state"] == "open")
    assert other_request != request_id  # request IDs are per case

    ref = publish(hosted, investigation, request_id)
    other_ref = publish(hosted, other_case, other_request)
    # A reference naming one case with another case's request (an operator's slip).
    crossed = publish(hosted, investigation, other_request)
    invitation = bound_invitation(hosted, other_case, other_request)

    assert resolve(hosted, other_ref, "contributor").json()["actions"] == ["contribute"]
    assert resolve(hosted, ref, "contributor").status_code == 404
    assert resolve(hosted, crossed, "contributor").status_code == 404
    slip = resolve(hosted, crossed, "manager").json()
    assert (slip["investigation_id"], slip["gap"], slip["actions"]) == (
        investigation,
        "withdrawn",
        ["read"],
    )

    accepted = hosted.client.post(
        f"/investigations/{other_case}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "ref-cross-case-0001"},
        headers={**as_user("contributor"), "Civiscope-Invitation": invitation["token"]},
    )
    assert accepted.status_code == 202, accepted.text
    receipt = hosted.client.get(
        f"/receipts/{accepted.json()['receipt_id']}", headers=as_user("contributor")
    ).json()["incorporation"]
    assert receipt["ref"] == other_ref
    # The owner can't read the other owner's receipt, reference or not.
    assert (
        hosted.client.get(
            f"/receipts/{accepted.json()['receipt_id']}", headers=as_user("alice")
        ).status_code
        == 404
    )
    # A withdrawn reference disappears from the receipt too.
    with connection(hosted.operator_settings) as conn:
        operator.withdraw_request_ref(conn, other_ref)
    receipt = hosted.client.get(
        f"/receipts/{accepted.json()['receipt_id']}", headers=as_user("contributor")
    ).json()["incorporation"]
    assert receipt["ref"] is None


def test_a_case_with_no_version_yet_resolves_as_unknown(hosted, case):  # noqa: F811
    queued = hosted.client.post(
        "/reports", json=report(url=SECOND_PAGE), headers=as_user("bob")
    ).json()["investigation_id"]
    ref = publish(hosted, queued, UNKNOWN_REQUEST)
    found = resolve(hosted, ref, "manager").json()
    assert (found["gap"], found["actions"]) == ("unknown", ["read"])


def test_a_reference_follows_its_request_from_open_to_resolved(demo, accounts):  # noqa: F811
    """A real transition: the demo's login-wall page opens an inaccessible-document request in
    V2, the reference is published while it is open, and the page arriving in V3 resolves it.
    The same reference then resolves to the new state, and publishing again gives the same one."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    assert (
        contribution(
            client, bundle, invite(client, bundle), LOGIN_WALL, idempotency_key="ref-login-wall"
        ).status_code
        == 202
    )
    work(settings)
    requests = get(client, f"{path}/evidence-requests", reviewer)["requests"]
    wall = next(r for r in requests if r["kind"] == "inaccessible_document")
    assert wall["gap"]["state"] == "open"
    ref = new_ref()
    with connection(settings) as conn:
        # The migration owner, before the database turns hosted (the operator role comes with it).
        conn.execute(
            """INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id)
               VALUES (%s, %s, %s)""",
            (ref, bundle["investigation_id"], wall["request_id"]),
        )
        stored, _, _ = gaps_store.read_current_requests(conn, UUID(bundle["investigation_id"]))
    assert (
        next(r for r in stored.requests if r.request_id == wall["request_id"]).gap.state == "open"
    )

    bound = client.post(
        path + "/invitations",
        json={
            "invitation_id": str(uuid4()),
            "recipient_principal_id": bundle["principals"]["contributor"]["id"],
            "evidence_request_id": wall["request_id"],
        },
        headers=as_actor(bundle, "manager"),
    ).json()
    # Unlocked, the URL serves a readable article: the wall's own markup is a password form,
    # which the collector reports as a sign-in page even when it comes with HTTP 200.
    family = checkpoint_corpus.FIXTURE_FAMILIES[1]
    manifest = checkpoint_corpus.load_corpus(family)
    readable = "dementi_officiel.html"
    unlocked = manifest.model_copy(
        update={
            "documents": tuple(
                doc.model_copy(
                    update={
                        "fixture_http_status": None,
                        "file": readable,
                        "sha256": sha256_digest((family.directory / readable).read_bytes()),
                    }
                )
                if doc.url == LOGIN_WALL
                else doc
                for doc in manifest.documents
            )
        }
    )
    original_load = checkpoint_corpus.load_corpus
    checkpoint_corpus.load_corpus = lambda fam=checkpoint_corpus.INTERNAL_FAMILY: (
        unlocked if fam == family else original_load(fam)
    )
    try:
        resolving = contribution(
            client,
            bundle,
            bound,
            LOGIN_WALL,
            idempotency_key="ref-resolve-login-wall",
            evidence_request_id=wall["request_id"],
        )
        assert resolving.status_code == 202, resolving.text
        work(settings)
    finally:
        checkpoint_corpus.load_corpus = original_load
    requests = get(client, f"{path}/evidence-requests", reviewer)["requests"]
    assert next(r for r in requests if r["request_id"] == wall["request_id"])["gap"]["state"] == (
        "resolved"
    )

    with hosted_database(demo, accounts) as environment:
        manager = resolve(environment, ref, "manager")
        assert manager.status_code == 200, manager.text
        assert (manager.json()["gap"], manager.json()["actions"]) == ("resolved", ["read"])
        # Still the named recipient of a usable invitation, but nothing left to contribute.
        recipient = resolve(environment, ref, "contributor")
        assert recipient.status_code == 200, recipient.text
        assert (recipient.json()["gap"], recipient.json()["actions"]) == ("resolved", [])
        assert publish(environment, bundle["investigation_id"], wall["request_id"]) == ref
