"""Regression tests for the invitation use limit that closes GAP-1 of the abuse audit."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from test_citizen_update_loop_integration import ARCHIVE, ENGLISH, contribution, invite

from civiscope_api import checkpoint_store
from civiscope_api.review.access import MAX_CONTRIBUTIONS_PER_INVITATION

pytestmark = pytest.mark.integration


def keys(count, prefix="use"):
    return [f"{prefix}-{index:04d}" for index in range(count)]


def test_invitation_stops_after_its_use_limit(demo):
    settings, client, bundle = demo
    invitation = invite(client, bundle)
    accepted = [
        contribution(client, bundle, invitation, ENGLISH, idempotency_key=key)
        for key in keys(MAX_CONTRIBUTIONS_PER_INVITATION)
    ]
    assert [r.status_code for r in accepted] == [202] * MAX_CONTRIBUTIONS_PER_INVITATION

    one_more = contribution(client, bundle, invitation, ENGLISH, idempotency_key="use-extra")
    assert one_more.status_code == 401 and one_more.headers["WWW-Authenticate"] == "Bearer"
    assert one_more.json() == {"detail": "Valid invitation required"}
    # A lost response can still be recovered, and a changed body under that key still conflicts.
    replay = contribution(client, bundle, invitation, ENGLISH, idempotency_key="use-0000")
    assert replay.status_code == 202 and replay.json() == accepted[0].json()
    changed = contribution(client, bundle, invitation, ARCHIVE, idempotency_key="use-0000")
    assert changed.status_code == 409
    # The limit is per invitation: the manager can hand out a fresh one.
    fresh = invite(client, bundle)
    assert (
        contribution(client, bundle, fresh, ENGLISH, idempotency_key="use-0000").status_code == 202
    )
    with checkpoint_store.connection(settings) as conn:
        counts = conn.execute(
            """SELECT invitation_id, count(*) AS n FROM contributions
               WHERE invitation_id IS NOT NULL GROUP BY invitation_id"""
        ).fetchall()
    assert sorted(row["n"] for row in counts) == [1, MAX_CONTRIBUTIONS_PER_INVITATION]


def test_concurrent_uses_cannot_go_past_the_limit(demo):
    settings, client, bundle = demo
    invitation = invite(client, bundle)
    attempts = MAX_CONTRIBUTIONS_PER_INVITATION + 4
    with ThreadPoolExecutor(6) as pool:
        responses = list(
            pool.map(
                lambda key: contribution(client, bundle, invitation, ENGLISH, idempotency_key=key),
                keys(attempts, "race"),
            )
        )
    statuses = sorted(r.status_code for r in responses)
    assert statuses == [202] * MAX_CONTRIBUTIONS_PER_INVITATION + [401] * 4
    with checkpoint_store.connection(settings) as conn:
        stored = conn.execute(
            "SELECT count(*) AS n FROM contributions WHERE invitation_id = %s",
            (invitation["invitation_id"],),
        ).fetchone()["n"]
    assert stored == MAX_CONTRIBUTIONS_PER_INVITATION
