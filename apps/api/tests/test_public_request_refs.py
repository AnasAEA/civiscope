"""Public request references (0011) and ``GET /public-requests/{ref}``, as agreed on #76.

Everything runs as the deployment's roles: the operator publishes and withdraws, the API and the
read-only API resolve. The case is a GOV.UK report built by the real worker from the offline
sample run, which leaves two open evidence requests.
"""

import asyncio
from uuid import UUID, uuid4

import psycopg
import pytest
from test_citizen_update_loop_integration import demo  # noqa: F401
from test_hosted_api_integration import (  # noqa: F401
    SECOND_PAGE,
    SIGN_IN_REQUIRED,
    WORKLOAD_REFUSED,
    accounts,
    as_user,
    hosted,
    hosted_run_for,
    report,
)

from civiscope_api import publication_export, worker
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import operator
from civiscope_api.hosted.public_requests import REF, new_ref
from civiscope_api.hosted_identity import WORKLOAD_HEADER

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Resource not found"}
UNKNOWN_REQUEST = "erq_" + "0" * 32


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
    while asyncio.run(worker.run_once(hosted.settings)):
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
    assert receipt["evidence_request_id"] is None  # the contributor can't read the case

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
