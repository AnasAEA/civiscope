"""Regression tests for the invitation limits that close GAP-5 and GAP-2 of the abuse audit."""

from secrets import token_urlsafe
from uuid import uuid4

import pytest
from test_citizen_update_loop_integration import (
    ARCHIVE,
    ENGLISH,
    as_actor,
    auth,
    contribution,
    invite,
    path_of,
)

from civiscope_api import checkpoint_store
from civiscope_api.receipts import token_digest

pytestmark = pytest.mark.integration


def ask(client, bundle, **body):
    return client.post(
        path_of(bundle) + "/invitations",
        json={"invitation_id": str(uuid4()), **body},
        headers=as_actor(bundle, "manager"),
    )


def give(settings, bundle, name, permission, *, collection=False):
    with checkpoint_store.connection(settings) as conn:
        scope = conn.execute(
            "SELECT id, collection_id FROM investigations WHERE id = %s",
            (bundle["investigation_id"],),
        ).fetchone()
        conn.execute(
            """INSERT INTO principal_permissions
                   (id, principal_id, permission, investigation_id, collection_id)
               VALUES (%s, %s, %s, %s, %s)""",
            (
                uuid4(),
                bundle["principals"][name]["id"],
                permission,
                None if collection else scope["id"],
                scope["collection_id"] if collection else None,
            ),
        )


def invitation_count(settings):
    with checkpoint_store.connection(settings) as conn:
        return conn.execute("SELECT count(*) AS n FROM invitation_capabilities").fetchone()["n"]


def test_invitation_without_recipient_is_refused(demo):
    settings, client, bundle = demo
    response = ask(client, bundle)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid checkpoint request"}
    assert invitation_count(settings) == 0


@pytest.mark.parametrize("collection", [False, True], ids=["investigation", "collection"])
@pytest.mark.parametrize(
    "permission", ["correction:write", "endorsement:write", "invitation:manage"]
)
def test_recipient_with_review_or_manage_rights_is_refused(demo, permission, collection):
    settings, client, bundle = demo
    give(settings, bundle, "contributor", permission, collection=collection)
    response = ask(client, bundle, recipient_principal_id=bundle["principals"]["contributor"]["id"])
    assert response.status_code == 422
    assert response.json() == {"detail": "Invitation recipient is unavailable"}
    assert invitation_count(settings) == 0


@pytest.mark.parametrize("name", ["manager", "reviewer"])
def test_issuer_cannot_name_itself_or_the_reviewer(demo, name):
    settings, client, bundle = demo
    response = ask(client, bundle, recipient_principal_id=bundle["principals"][name]["id"])
    assert response.status_code == 422
    assert invitation_count(settings) == 0


def test_read_only_recipient_is_still_a_contributor(demo):
    settings, client, bundle = demo
    give(settings, bundle, "contributor", "investigation:read")
    invitation = invite(client, bundle)
    assert contribution(client, bundle, invitation, ENGLISH).status_code == 202


@pytest.mark.parametrize(
    "lose_contributor_status",
    [
        "grant_review",
        "UPDATE principals SET enabled = false WHERE id = %(recipient)s",
        "UPDATE principals SET identity_verified = false WHERE id = %(recipient)s",
    ],
    ids=["review_granted", "disabled", "unverified"],
)
def test_invitation_stops_when_its_recipient_is_no_longer_a_contributor(
    demo, lose_contributor_status
):
    settings, client, bundle = demo
    invitation = invite(client, bundle)
    first = contribution(client, bundle, invitation, ENGLISH, idempotency_key="recipient-0001")
    assert first.status_code == 202, first.text
    if lose_contributor_status == "grant_review":
        give(settings, bundle, "contributor", "correction:write")
    else:
        with checkpoint_store.connection(settings) as conn:
            conn.execute(
                lose_contributor_status, {"recipient": bundle["principals"]["contributor"]["id"]}
            )

    refused = contribution(client, bundle, invitation, ARCHIVE, idempotency_key="recipient-0002")
    replay = contribution(client, bundle, invitation, ENGLISH, idempotency_key="recipient-0001")
    # Same answer as a revoked invitation, including for a retry of the accepted key.
    for response in (refused, replay):
        assert response.status_code == 401 and response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json() == {"detail": "Valid invitation required"}
    with checkpoint_store.connection(settings) as conn:
        kept = conn.execute(
            "SELECT contributor_principal_id FROM contributions WHERE invitation_id = %s",
            (invitation["invitation_id"],),
        ).fetchall()
    # The page accepted before keeps its attribution.
    assert [str(row["contributor_principal_id"]) for row in kept] == [
        bundle["principals"]["contributor"]["id"]
    ]


def test_invitation_left_without_recipient_is_refused_at_use(demo):
    """A row issued before the recipient was required (the column stays nullable, no migration)."""
    settings, client, bundle = demo
    secret = "inv_" + token_urlsafe(32)
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            """INSERT INTO invitation_capabilities
                   (id, investigation_id, issued_by_principal_id, token_digest, expires_at)
               VALUES (%s, %s, %s, %s, clock_timestamp() + interval '1 hour')""",
            (
                uuid4(),
                bundle["investigation_id"],
                bundle["principals"]["manager"]["id"],
                token_digest(secret),
            ),
        )
    response = client.post(
        path_of(bundle) + "/contributions",
        json={"submitted_url": ENGLISH, "idempotency_key": "legacy-0001"},
        headers=auth(secret),
    )
    assert response.status_code == 401
    with checkpoint_store.connection(settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM contributions").fetchone()["n"] == 1
