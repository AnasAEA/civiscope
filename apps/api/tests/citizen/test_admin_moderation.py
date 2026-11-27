"""Admin moderation queue, resolutions, hide/restore, lock/unlock and action history."""

import threading
import time
from uuid import UUID, uuid4

import psycopg
import pytest
from citizen_platform import make_admin, register, suspend
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import policy
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration


def _ensure_version_id(platform) -> UUID:
    with connection(platform.owner, environment_check=False) as conn:
        row = conn.execute(
            "SELECT version_record_id FROM machine_versions WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()
        if row is not None:
            return row["version_record_id"]
        job_id = conn.execute(
            "SELECT id FROM investigation_jobs WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()["id"]
        version_id = uuid4()
        conn.execute(
            """INSERT INTO machine_versions
                   (version_record_id, investigation_id, sequence, machine_version_id,
                    job_id, input_revision, id_scheme, version)
               VALUES (%s, %s, 1, 'mv-p3-test', %s, 1, 'test', '{}'::jsonb)""",
            (version_id, platform.investigation_id, job_id),
        )
        return version_id


def _insert_comment(platform, author_id: UUID, body: str = "comment body") -> UUID:
    comment_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.settings) as conn:
        conn.execute(
            """INSERT INTO comments
                   (id, investigation_id, author_id, target_kind, version_record_id,
                    stance, body, idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, 'version', %s, 'context', %s, %s, 'fp-c')""",
            (comment_id, platform.investigation_id, author_id, version_id, body, uuid4().hex),
        )
    return comment_id


def _insert_correction(
    platform, author_id: UUID, *, action: str = "reject", prior_id: UUID | None = None
) -> UUID:
    correction_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO corrections
                   (id, investigation_id, action, target_version_record_id, relationship_id,
                    prior_correction_id, reason, author_id, accepted_revision,
                    idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, %s, 'rel-p3-mod', %s,
                       'correction reason', %s, 1, %s, 'fp-corr')""",
            (
                correction_id,
                platform.investigation_id,
                action,
                version_id,
                prior_id,
                author_id,
                uuid4().hex,
            ),
        )
    return correction_id


def test_hide_restore_lock_unlock_and_action_history(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    moderator = make_admin(open_platform, "mod", "admin:moderation")
    keeper = make_admin(open_platform, "keeper", "admin:investigations")
    comment_id = _insert_comment(open_platform, alice, "spam comment text")
    correction_id = _insert_correction(open_platform, alice)

    client = TestClient(create_app(open_platform.settings))

    # Contribution hiding is P1 (422 in P0).
    bad_target = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "contribution", "id": str(uuid4())},
            "action": "hide",
            "reason_code": "spam",
            "note": "not in P0",
        },
    )
    assert bad_target.status_code == 422

    # Lock on a comment is 422.
    bad_lock = client.post(
        "/admin/moderation-actions",
        headers=as_user("keeper"),
        json={
            "target": {"kind": "comment", "id": str(comment_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "cannot lock comment",
        },
    )
    assert bad_lock.status_code == 422

    # Permission separation: mod cannot lock, keeper cannot hide.
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "lock",
                "reason_code": "abuse",
                "note": "wrong perm",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("keeper"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "hide",
                "reason_code": "abuse",
                "note": "wrong perm",
            },
        ).status_code
        == 403
    )

    # Lock investigation (keeper), then hide investigation (mod): both flags stay true.
    r_lock = client.post(
        "/admin/moderation-actions",
        headers=as_user("keeper"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "cooling off",
        },
    )
    assert r_lock.status_code == 201, r_lock.text
    r_hide = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "hide",
            "reason_code": "personal_data",
            "note": "contains personal info",
        },
    )
    assert r_hide.status_code == 201, r_hide.text

    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (True, True)

    # Restore investigation (keeps locked=True), then unlock (keeps hidden=False).
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "restore",
                "reason_code": "other",
                "note": "cleared",
            },
        ).status_code
        == 201
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (False, True)

    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("keeper"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "unlock",
                "reason_code": "other",
                "note": "reopened",
            },
        ).status_code
        == 201
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (False, False)

    # Hide and restore comment and correction.
    for target_kind, target_id in (("comment", comment_id), ("correction", correction_id)):
        assert (
            client.post(
                "/admin/moderation-actions",
                headers=as_user("mod"),
                json={
                    "target": {"kind": target_kind, "id": str(target_id)},
                    "action": "hide",
                    "reason_code": "spam",
                    "note": "hiding item",
                },
            ).status_code
            == 201
        )
        with connection(open_platform.settings) as conn:
            assert policy.content_state(conn, target_kind, target_id).hidden is True
        assert (
            client.post(
                "/admin/moderation-actions",
                headers=as_user("mod"),
                json={
                    "target": {"kind": target_kind, "id": str(target_id)},
                    "action": "restore",
                    "reason_code": "other",
                    "note": "restoring item",
                },
            ).status_code
            == 201
        )
        with connection(open_platform.settings) as conn:
            assert policy.content_state(conn, target_kind, target_id).hidden is False

    # Action history lists actions with target summaries and filters.
    hist = client.get(
        f"/admin/moderation-actions?target_kind=comment&target_id={comment_id}",
        headers=as_user("mod"),
    )
    assert hist.status_code == 200, hist.text
    items = hist.json()["items"]
    assert [i["action"] for i in items] == ["restore", "hide"]
    assert items[0]["actor"]["handle"].startswith("citizen-")
    assert items[0]["target_summary"]["excerpt"] == "spam comment text"
    assert items[0]["target_summary"]["author"]["handle"].startswith("citizen-")

    # Audit events match every action.
    with connection(open_platform.settings) as conn:
        audit_actions = [
            r["action"]
            for r in conn.execute(
                """SELECT action FROM audit_events
                   WHERE actor_principal_id IN (%s, %s)
                     AND action IN ('content.hidden', 'content.restored',
                                    'investigation.locked', 'investigation.unlocked')
                   ORDER BY occurred_at""",
                (moderator, keeper),
            ).fetchall()
        ]
    assert audit_actions == [
        "investigation.locked",
        "content.hidden",
        "content.restored",
        "investigation.unlocked",
        "content.hidden",
        "content.restored",
        "content.hidden",
        "content.restored",
    ]


def _attach_topic_owner(platform, owner_id: UUID, title: str = "Citizen topic title") -> None:
    with connection(platform.settings) as conn:
        contrib = conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO investigation_topics
                   (investigation_id, title, created_by, founding_contribution_id)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (investigation_id) DO NOTHING""",
            (platform.investigation_id, title, owner_id, contrib),
        )


def test_moderation_queue_and_resolution_including_correction_dispute_409(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    _attach_topic_owner(open_platform, alice)
    make_admin(open_platform, "mod", "admin:moderation")
    make_admin(open_platform, "supermod", "admin:moderation", "admin:investigations")
    correction_id = _insert_correction(open_platform, alice)

    client = TestClient(create_app(open_platform.settings))

    # 1. Citizen flags investigation; moderator resolves as actioned (and invalid outcome is 422).
    flag_resp = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "spam",
            "note": "looks spammy",
            "idempotency_key": "q-flag-0001",
        },
    )
    assert flag_resp.status_code == 201
    flag_id = flag_resp.json()["request_id"]

    queue = client.get("/admin/moderation-requests?state=open&kind=flag", headers=as_user("mod"))
    assert queue.status_code == 200
    assert len(queue.json()["items"]) == 1
    assert queue.json()["items"][0]["request_id"] == flag_id
    assert queue.json()["items"][0]["reporter"]["handle"].startswith("citizen-")

    # 'upheld' does not apply to a flag.
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "upheld", "note": "wrong outcome"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "actioned", "note": "handled"},
        ).status_code
        == 204
    )
    # Resolving twice returns 409.
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "dismissed", "note": "too late"},
        ).status_code
        == 409
    )

    # 2. Correction dispute cannot be overturned while correction is active (409).
    dispute_corr = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(correction_id)},
            "reason_code": "wrong_correction",
            "note": "should be withdrawn",
            "idempotency_key": "q-dispute-corr-01",
        },
    )
    assert dispute_corr.status_code == 201
    dispute_corr_id = dispute_corr.json()["request_id"]

    still_active = client.post(
        f"/admin/moderation-requests/{dispute_corr_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "overturning"},
    )
    assert still_active.status_code == 409
    assert still_active.json() == {"detail": "Correction is still active"}

    # Verify P3 did NOT touch the corrections table.
    with connection(open_platform.settings) as conn:
        corr_count = conn.execute("SELECT count(*) AS n FROM corrections").fetchone()["n"]
    assert corr_count == 1

    # Once withdrawn (as P2's withdraw route does), overturned succeeds!
    _insert_correction(open_platform, alice, action="withdraw", prior_id=correction_id)
    overturned = client.post(
        f"/admin/moderation-requests/{dispute_corr_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "withdrawn first, now resolved"},
    )
    assert overturned.status_code == 204

    # 3. Overturning a hide moderation_action dispute writes the reversing restore action.
    hide_action = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "hide",
            "reason_code": "spam",
            "note": "hidden by mistake",
        },
    )
    assert hide_action.status_code == 201
    hide_action_id = hide_action.json()["action_id"]

    dispute_hide = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": hide_action_id},
            "reason_code": "other",
            "note": "please restore",
            "idempotency_key": "q-dispute-hide-01",
        },
    )
    assert dispute_hide.status_code == 201
    dispute_hide_id = dispute_hide.json()["request_id"]

    rev = client.post(
        f"/admin/moderation-requests/{dispute_hide_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "restoring case"},
    )
    assert rev.status_code == 204
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
        assert st.hidden is False

    # 4. Overturning a lock action dispute needs admin:investigations too.
    lock_action = client.post(
        "/admin/moderation-actions",
        headers=as_user("supermod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "locked temporarily",
        },
    )
    assert lock_action.status_code == 201
    lock_action_id = lock_action.json()["action_id"]

    dispute_lock = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": lock_action_id},
            "reason_code": "other",
            "note": "please unlock",
            "idempotency_key": "q-dispute-lock-01",
        },
    )
    assert dispute_lock.status_code == 201
    dispute_lock_id = dispute_lock.json()["request_id"]

    # mod (admin:moderation only) cannot overturn a lock action.
    assert (
        client.post(
            f"/admin/moderation-requests/{dispute_lock_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "overturned", "note": "no lock perm"},
        ).status_code
        == 403
    )
    # supermod (both permissions) can overturn it, unlocking the investigation.
    assert (
        client.post(
            f"/admin/moderation-requests/{dispute_lock_id}/resolve",
            headers=as_user("supermod"),
            json={"outcome": "overturned", "note": "unlocked on appeal"},
        ).status_code
        == 204
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
        assert st.locked is False


def test_direct_runtime_mutations_and_suspended_moderator_refused(open_platform, firebase):
    acct_admin = make_admin(open_platform, "acct-admin", "admin:accounts")
    mod = make_admin(open_platform, "mod", "admin:moderation")
    client = TestClient(create_app(open_platform.settings))

    # Stale sign-in (>1h) refused for moderation write.
    firebase.account("mod", auth_time=int(time.time()) - 61 * 60)
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "hide",
                "reason_code": "spam",
                "note": "stale session",
            },
        ).status_code
        == 403
    )

    # Operator revokes grant, then acct-admin suspends the former moderator: direct DB insert fails.
    with connection(open_platform.operator_settings) as conn:
        conn.execute("UPDATE admin_grants SET revoked_at = now() WHERE principal_id = %s", (mod,))
    suspend(open_platform, acct_admin, mod)
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="admin:moderation"),
    ):
        conn.execute(
            """INSERT INTO moderation_actions
                   (id, target_kind, target_id, investigation_id, action, reason_code, note,
                    actor_id)
               VALUES (%s, 'investigation', %s, %s, 'hide', 'spam', 'direct bypass', %s)""",
            (uuid4(), open_platform.investigation_id, open_platform.investigation_id, mod),
        )


def _act(client, who: str, kind: str, target_id: UUID, action: str, request_id: str | None = None):
    payload: dict = {
        "target": {"kind": kind, "id": str(target_id)},
        "action": action,
        "reason_code": "abuse",
        "note": f"{action} by {who}",
    }
    if request_id is not None:
        payload["request_id"] = request_id
    return client.post("/admin/moderation-actions", headers=as_user(who), json=payload)


def _dispute(client, who: str, target_kind: str, target_id: UUID, key: str) -> str:
    r = client.post(
        "/moderation-requests",
        headers=as_user(who),
        json={
            "kind": "dispute",
            "target": {"kind": target_kind, "id": str(target_id)},
            "reason_code": "other",
            "idempotency_key": key,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def _overturn(client, who: str, request_id: str):
    return client.post(
        f"/admin/moderation-requests/{request_id}/resolve",
        headers=as_user(who),
        json={"outcome": "overturned", "note": "overturned on appeal"},
    )


def test_overturning_superseded_or_already_reversed_moderation_actions(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    make_admin(open_platform, "mod", "admin:moderation")
    comment_rehidden = _insert_comment(open_platform, alice, "contains a phone number")
    comment_restored = _insert_comment(open_platform, alice, "already restored comment")
    client = TestClient(create_app(open_platform.settings))

    # Case 1 (B1): hide A1 -> dispute A1 -> restore A2 -> hide A3 -> overturn A1 gets 409.
    first_hide = UUID(_act(client, "mod", "comment", comment_rehidden, "hide").json()["action_id"])
    dispute = _dispute(client, "alice", "moderation_action", first_hide, "b1-superseded-01")
    assert _act(client, "mod", "comment", comment_rehidden, "restore").status_code == 201
    assert _act(client, "mod", "comment", comment_rehidden, "hide").status_code == 201

    answer = _overturn(client, "mod", dispute)
    assert answer.status_code == 409, answer.text
    assert answer.json() == {"detail": "Moderation action was superseded"}
    with connection(open_platform.settings) as conn:
        assert policy.content_state(conn, "comment", comment_rehidden).hidden is True
        res_count = conn.execute(
            "SELECT count(*) AS n FROM moderation_resolutions WHERE request_id = %s",
            (UUID(dispute),),
        ).fetchone()["n"]
    assert res_count == 0

    # Case 2 (B1): hide A1 -> dispute A1 -> restore A2 -> overturn A1 gives 204, no new action.
    hide_once = UUID(_act(client, "mod", "comment", comment_restored, "hide").json()["action_id"])
    dispute2 = _dispute(client, "alice", "moderation_action", hide_once, "b1-already-rev-01")
    assert _act(client, "mod", "comment", comment_restored, "restore").status_code == 201

    answer2 = _overturn(client, "mod", dispute2)
    assert answer2.status_code == 204, answer2.text
    with connection(open_platform.settings) as conn:
        assert policy.content_state(conn, "comment", comment_restored).hidden is False
        action_count = conn.execute(
            "SELECT count(*) AS n FROM moderation_actions WHERE target_id = %s",
            (comment_restored,),
        ).fetchone()["n"]
    assert action_count == 2


def test_overturning_hide_after_later_lock_restores_only_hide(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    _attach_topic_owner(open_platform, alice)
    make_admin(open_platform, "boss", "admin:moderation", "admin:investigations")
    case = open_platform.investigation_id
    client = TestClient(create_app(open_platform.settings))

    hide = UUID(_act(client, "boss", "investigation", case, "hide").json()["action_id"])
    dispute = _dispute(client, "alice", "moderation_action", hide, "b1-dimension-01")
    assert _act(client, "boss", "investigation", case, "lock").status_code == 201

    assert _overturn(client, "boss", dispute).status_code == 204
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", case)
    assert (st.hidden, st.locked) == (False, True)


def test_overturning_superseded_correction_follows_successor_chain(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    register(open_platform.settings, "bob")
    make_admin(open_platform, "mod", "admin:moderation")
    c1 = _insert_correction(open_platform, alice)
    c2 = _insert_correction(open_platform, alice, action="supersede", prior_id=c1)
    client = TestClient(create_app(open_platform.settings))

    # C1 was superseded by C2 (still active): overturning dispute on C1 must return 409.
    dispute = _dispute(client, "bob", "correction", c1, "b2-chain-01")
    answer = _overturn(client, "mod", dispute)
    assert answer.status_code == 409, answer.text
    assert answer.json() == {"detail": "Correction is still active"}

    # Once C2 is withdrawn by C3, the chain head is withdrawn and overturning C1 succeeds.
    _insert_correction(open_platform, alice, action="withdraw", prior_id=c2)
    assert _overturn(client, "mod", dispute).status_code == 204


def test_concurrent_overturn_of_one_dispute_writes_one_reversal(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    make_admin(open_platform, "mod1", "admin:moderation")
    make_admin(open_platform, "mod2", "admin:moderation")
    comment = _insert_comment(open_platform, alice, "disputed comment")
    app = create_app(open_platform.settings)
    setup = TestClient(app)
    hide = UUID(_act(setup, "mod1", "comment", comment, "hide").json()["action_id"])
    dispute = _dispute(setup, "alice", "moderation_action", hide, "b1-concurrent-01")

    blocker = psycopg.connect(str(open_platform.owner.database_url))
    blocker.execute(
        "SELECT 1 FROM content_states WHERE target_kind = 'comment' AND target_id = %s FOR UPDATE",
        (comment,),
    )
    statuses: list[int] = []

    def resolve(who: str) -> None:
        statuses.append(_overturn(TestClient(app), who, dispute).status_code)

    threads = [threading.Thread(target=resolve, args=(who,)) for who in ("mod1", "mod2")]
    for thread in threads:
        thread.start()
    time.sleep(1.5)
    blocker.rollback()
    blocker.close()
    for thread in threads:
        thread.join(30)

    assert sorted(statuses) == [204, 409]
    with connection(open_platform.owner, environment_check=False) as conn:
        counts = conn.execute(
            """SELECT
                 (SELECT count(*) FROM moderation_resolutions WHERE request_id = %(r)s)
                     AS resolutions,
                 (SELECT count(*) FROM moderation_actions WHERE target_id = %(c)s) AS actions,
                 (SELECT count(*) FROM audit_events WHERE action = 'request.resolved'
                     AND object_id = %(r)s) AS resolved_audit,
                 (SELECT count(*) FROM audit_events WHERE action = 'content.restored'
                     AND detail->>'target_id' = %(cs)s) AS restored_audit,
                 (SELECT hidden FROM content_states
                     WHERE target_kind = 'comment' AND target_id = %(c)s) AS hidden""",
            {"r": UUID(dispute), "c": comment, "cs": str(comment)},
        ).fetchone()
    assert dict(counts) == {
        "resolutions": 1,
        "actions": 2,
        "resolved_audit": 1,
        "restored_audit": 1,
        "hidden": False,
    }


def test_moderation_action_request_id_must_match_target(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    make_admin(open_platform, "mod", "admin:moderation")
    comment_a = _insert_comment(open_platform, alice, "comment A")
    comment_b = _insert_comment(open_platform, alice, "comment B")
    with connection(open_platform.settings) as conn:
        contribution_id = conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s LIMIT 1",
            (open_platform.investigation_id,),
        ).fetchone()["id"]
    client = TestClient(create_app(open_platform.settings))

    flag_a = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "comment", "id": str(comment_a)},
            "reason_code": "spam",
            "idempotency_key": "req-match-a-01",
        },
    ).json()["request_id"]
    flag_contrib = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "contribution", "id": str(contribution_id)},
            "reason_code": "spam",
            "idempotency_key": "req-match-contrib-01",
        },
    ).json()["request_id"]

    # Unrelated target (flag_a is on comment_a, action targets comment_b) is refused with 422.
    bad = _act(client, "mod", "comment", comment_b, "hide", request_id=flag_a)
    assert bad.status_code == 422
    assert bad.json() == {"detail": "Moderation request does not match target"}

    # Exact target match succeeds.
    assert _act(client, "mod", "comment", comment_a, "hide", request_id=flag_a).status_code == 201

    # P0 contribution flag allows hiding its parent investigation.
    ok_contrib = _act(
        client,
        "mod",
        "investigation",
        open_platform.investigation_id,
        "hide",
        request_id=flag_contrib,
    )
    assert ok_contrib.status_code == 201


def test_e2e_admin_withdrawal_then_overturn_across_p1_p2_p3(demo, firebase):
    """End-to-end correction reject -> supersede -> dispute -> 409 -> P2 admin withdraw
    (with recent sign-in) -> P3 overturn, using only HTTP routes."""
    from citizen_platform import platform_database
    from test_citizen_update_loop_integration import work

    local_settings, _, _ = demo
    work(local_settings)
    with platform_database(demo, open_marker=True) as platform:
        register(platform.settings, "bob")
        register(platform.settings, "carol")
        mod_id = make_admin(platform, "mod", "admin:moderation")
        inv_id = platform.investigation_id
        client = TestClient(create_app(platform.settings))

        # 1. Read published version and locate a machine_inferred relationship.
        state = client.get(f"/investigations/{inv_id}", headers=as_user("bob")).json()
        version_rec = state["current_version"]
        assert version_rec is not None
        inferred_idx = next(
            i
            for i, rel in enumerate(version_rec["version"]["relationships"])
            if rel["basis"] == "machine_inferred"
        )
        rel_id = version_rec["relationship_refs"][inferred_idx]["relationship_id"]
        base_req = {
            "target_version_record_id": version_rec["version_record_id"],
            "expected_machine_version_id": version_rec["machine_version_id"],
        }

        # 2. Bob rejects the relationship (C1), then supersedes it (C2) via P2 routes.
        r_c1 = client.post(
            f"/investigations/{inv_id}/corrections",
            headers=as_user("bob"),
            json={
                **base_req,
                "expected_revision": state["revision"],
                "action": "reject",
                "relationship_id": rel_id,
                "reason": "Initial citizen rejection",
                "idempotency_key": "e2e-withdraw-c1",
            },
        )
        assert r_c1.status_code == 202, r_c1.text
        c1_id = r_c1.json()["correction"]["correction_id"]
        rev_after_c1 = r_c1.json()["correction"]["accepted_revision"]

        r_c2 = client.post(
            f"/investigations/{inv_id}/corrections",
            headers=as_user("bob"),
            json={
                **base_req,
                "expected_revision": rev_after_c1,
                "action": "supersede",
                "relationship_id": rel_id,
                "prior_correction_id": c1_id,
                "reason": "Refined citizen rejection",
                "idempotency_key": "e2e-withdraw-c2",
            },
        )
        assert r_c2.status_code == 202, r_c2.text
        c2_id = r_c2.json()["correction"]["correction_id"]
        rev_after_c2 = r_c2.json()["correction"]["accepted_revision"]

        # 3. Carol disputes C1 via P3 POST /moderation-requests.
        dispute_id = _dispute(client, "carol", "correction", UUID(c1_id), "e2e-dispute-c1")

        # 4. Overturning C1 fails with 409 because its successor C2 is still active.
        blocked = _overturn(client, "mod", dispute_id)
        assert blocked.status_code == 409
        assert blocked.json() == {"detail": "Correction is still active"}

        # 5. Stale moderator (>1h) cannot withdraw C2 through P2; fresh moderator can.
        now = int(time.time())
        firebase.account("mod", auth_time=now - 61 * 60)
        stale_withdraw = client.post(
            f"/investigations/{inv_id}/corrections",
            headers=as_user("mod"),
            json={
                **base_req,
                "expected_revision": rev_after_c2,
                "action": "withdraw",
                "relationship_id": rel_id,
                "prior_correction_id": c2_id,
                "reason": "Moderator withdrawing disputed rejection",
                "idempotency_key": "e2e-withdraw-stale",
            },
        )
        assert stale_withdraw.status_code == 403
        assert stale_withdraw.json() == {"detail": "Recent sign-in required"}

        firebase.account("mod", auth_time=now - 60)
        ok_withdraw = client.post(
            f"/investigations/{inv_id}/corrections",
            headers=as_user("mod"),
            json={
                **base_req,
                "expected_revision": rev_after_c2,
                "action": "withdraw",
                "relationship_id": rel_id,
                "prior_correction_id": c2_id,
                "reason": "Moderator withdrawing disputed rejection",
                "idempotency_key": "e2e-withdraw-ok",
            },
        )
        assert ok_withdraw.status_code == 202, ok_withdraw.text

        # 6. Now overturning the dispute on C1 succeeds through P3!
        assert _overturn(client, "mod", dispute_id).status_code == 204

        # 7. Verify P2 correction state, P3 personal tracking, and audit trail.
        c2_read = client.get(
            f"/investigations/{inv_id}/corrections/{c2_id}", headers=as_user("carol")
        )
        assert c2_read.status_code == 200
        assert c2_read.json()["active"] is False

        carol_reqs = client.get("/me/moderation-requests", headers=as_user("carol")).json()["items"]
        assert carol_reqs[0]["request_id"] == dispute_id
        assert carol_reqs[0]["state"] == "overturned"

        with connection(platform.settings) as conn:
            actions = [
                row["action"]
                for row in conn.execute(
                    """SELECT action FROM audit_events
                       WHERE actor_principal_id = %s
                         AND action IN ('correction.accepted', 'request.resolved')
                       ORDER BY occurred_at""",
                    (mod_id,),
                ).fetchall()
            ]
        assert actions == ["correction.accepted", "request.resolved"]
