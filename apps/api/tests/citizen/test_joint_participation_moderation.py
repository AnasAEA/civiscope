"""Permanent joint P2/P3 regression tests using real HTTP routes.

Covers:
- Exact agreement between P2 moderation-action discovery (GET /me/activity and
  GET /investigations/{id}) and P3 caller authorization (POST /moderation-requests for both
  dispute and flag) across a scripted + seeded random history of admin actions and overturns.
- Route-level concurrency races between admin moderation actions, citizen moderation requests
  and P2 comment writes.
- Replay semantics (POST returns original submission state 'open', GET returns current state)
  and uniform byte-identical 404 refusals.
- Audit-handle coverage across every principal created through a citizen-fixture workflow.
"""

import random
import threading
import time
from uuid import UUID, uuid4

import pytest
from citizen_platform import (
    TERMS,
    make_admin,
    platform_database,
    register,
    run_operator,
    suspend,
)
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import work
from test_hosted_api_integration import as_user
from test_hosted_config import PROJECT

from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted.sources import CITIZEN_FIXTURE
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration

SECRET_NOTE = "JOINTSECRETNOTE"
SECRET_REASON = "JOINTSECRETREASON"
NOT_FOUND = {"detail": "Resource not found"}


def _fixture_urls() -> tuple[str, str]:
    corpus = load_corpus(CITIZEN_FIXTURE.fixture)
    seed_url = sorted(corpus.seed_urls)[0]
    other_url = next(
        doc.url
        for doc in corpus.documents
        if doc.url != seed_url and CITIZEN_FIXTURE.accepts_page(doc.url)
    )
    return seed_url, other_url


@pytest.fixture
def published_open(demo):
    local_settings, _, _ = demo
    work(local_settings)
    with platform_database(demo, open_marker=True) as platform:
        yield platform


def _app(platform):
    # Probing every ID files many requests, so lift the per-account quota (default 5 or 20).
    limits = dict(platform.settings.hosted_open_limits)
    for kind in ("moderation_requests", "contributions", "comments"):
        limits[kind] = (100_000, 100_000)
    settings = platform.settings.model_copy(
        update={
            "hosted_open_limits": limits,
            "hosted_source_profiles": (CITIZEN_FIXTURE.name,),
            "hosted_fixture_collection": True,
        }
    )
    return create_app(settings)


def _act(client, kind, target_id, action, note=None):
    r = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": kind, "id": str(target_id)},
            "action": action,
            "reason_code": SECRET_REASON,
            "note": note or f"{SECRET_NOTE} {action}",
        },
    )
    assert r.status_code == 201, r.text
    return UUID(r.json()["action_id"])


def _request(client, who, kind, action_id, key=None, note=None):
    body = {
        "kind": kind,
        "target": {"kind": "moderation_action", "id": str(action_id)},
        "reason_code": "other",
        "idempotency_key": key or f"jt{uuid4().hex}",
    }
    if note is not None:
        body["note"] = note
    return client.post("/moderation-requests", headers=as_user(who), json=body)


def _resolve(client, request_id, outcome="overturned"):
    return client.post(
        f"/admin/moderation-requests/{request_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": outcome, "note": "resolved in joint regression"},
    )


def _activity(client, who):
    items, texts, before = [], [], None
    while True:
        params = {"limit": 50}
        if before:
            params["before"] = before
        r = client.get("/me/activity", headers=as_user(who), params=params)
        assert r.status_code == 200, r.text
        texts.append(r.text)
        items += r.json()["items"]
        before = r.json()["next_before"]
        if not before:
            return items, texts


def _setup(platform):
    case_url, doc_url = _fixture_urls()
    people = {
        name: register(platform.settings, name)["registered_principal_id"]
        for name in ("alice", "bob", "carol")
    }
    mod = make_admin(platform, "mod", "admin:moderation", "admin:investigations", "admin:accounts")
    app = _app(platform)
    client = TestClient(app)
    i0 = platform.investigation_id

    created = client.post(
        "/investigations",
        headers=as_user("alice"),
        json={
            "collection_id": CITIZEN_FIXTURE.name,
            "submitted_url": case_url,
            "title": "Joint regression case",
            "idempotency_key": "jt_create_01",
        },
    )
    assert created.status_code == 202, created.text
    ia = UUID(created.json()["investigation_id"])

    # Bob's contribution to Alice's case: never inherits the case's hide.
    contrib = client.post(
        f"/investigations/{ia}/contributions",
        headers=as_user("bob"),
        json={
            "submitted_url": doc_url,
            "idempotency_key": "jt_contrib_01",
        },
    )
    assert contrib.status_code == 202, contrib.text

    state = client.get(f"/investigations/{i0}", headers=as_user("bob")).json()
    ver = state["current_version"]
    inferred = next(
        i for i, r in enumerate(ver["version"]["relationships"]) if r["basis"] == "machine_inferred"
    )
    comments = {}
    for who in ("alice", "bob"):
        r = client.post(
            f"/investigations/{i0}/comments",
            headers=as_user(who),
            json={
                "target": {"kind": "version", "version_record_id": ver["version_record_id"]},
                "stance": "context",
                "body": f"{who} comment for joint regression",
                "idempotency_key": f"jt_comment_{who}",
            },
        )
        assert r.status_code == 201, r.text
        comments[who] = UUID(r.json()["comment_id"])

    corr = client.post(
        f"/investigations/{i0}/corrections",
        headers=as_user("bob"),
        json={
            "action": "reject",
            "target_version_record_id": ver["version_record_id"],
            "relationship_id": ver["relationship_refs"][inferred]["relationship_id"],
            "reason": "bob correction for joint regression",
            "expected_machine_version_id": ver["machine_version_id"],
            "expected_revision": state["revision"],
            "idempotency_key": "jt_corr_bob",
        },
    )
    assert corr.status_code == 202, corr.text
    k_bob = UUID(corr.json()["correction"]["correction_id"])

    targets = [
        ("investigation", ia),
        ("investigation", i0),
        ("comment", comments["bob"]),
        ("comment", comments["alice"]),
        ("correction", k_bob),
    ]
    owners = {}
    with connection(platform.owner, environment_check=False) as conn:
        for kind, tid in targets:
            if kind == "investigation":
                row = conn.execute(
                    "SELECT created_by AS o FROM investigation_topics WHERE investigation_id = %s",
                    (tid,),
                ).fetchone()
            else:
                table = "comments" if kind == "comment" else "corrections"
                row = conn.execute(
                    f"SELECT author_id AS o FROM {table} WHERE id = %s", (tid,)
                ).fetchone()
            owners[(kind, tid)] = row["o"] if row else None
        mod_handle = conn.execute(
            "SELECT handle FROM principal_handles WHERE principal_id = %s", (mod,)
        ).fetchone()
    assert owners[("investigation", ia)] == people["alice"]
    return {
        "app": app,
        "client": client,
        "people": people,
        "mod": mod,
        "mod_handle": mod_handle["handle"] if mod_handle else None,
        "ia": ia,
        "i0": i0,
        "targets": targets,
        "owners": owners,
    }


def _oracle(platform):
    """Newest-in-dimension and state, folded from the action history in (created_at, id) order."""
    with connection(platform.owner, environment_check=False) as conn:
        rows = conn.execute(
            """SELECT id, target_kind, target_id, action FROM moderation_actions
               ORDER BY created_at, id"""
        ).fetchall()
        states = conn.execute(
            "SELECT target_kind, target_id, hidden, locked FROM content_states"
        ).fetchall()
    hidden, locked, newest_hide, newest_lock = {}, {}, {}, {}
    for r in rows:
        key = (r["target_kind"], r["target_id"])
        if r["action"] in ("hide", "restore"):
            hidden[key] = r["action"] == "hide"
            newest_hide[key] = r["id"]
        else:
            locked[key] = r["action"] == "lock"
            newest_lock[key] = r["id"]
    for s in states:
        key = (s["target_kind"], s["target_id"])
        assert (hidden.get(key, False), locked.get(key, False)) == (s["hidden"], s["locked"]), key
    return rows, hidden, locked, newest_hide, newest_lock


def _expected(env, oracle, who):
    rows, hidden, locked, newest_hide, newest_lock = oracle
    me = env["people"][who]
    accept = set()
    for r in rows:
        key = (r["target_kind"], r["target_id"])
        if r["action"] == "hide":
            if newest_hide.get(key) == r["id"] and hidden[key] and env["owners"].get(key) == me:
                accept.add(r["id"])
        elif (
            r["action"] == "lock"
            and newest_lock.get(key) == r["id"]
            and locked[key]
            and not hidden.get(key, False)
        ):
            accept.add(r["id"])
    return accept


def _exposed(env, who, texts):
    client = env["client"]
    items, activity_texts = _activity(client, who)
    texts += activity_texts
    shown = {UUID(i["moderation_action_id"]) for i in items if i["moderation_action_id"]}
    for i in items:
        if i["kind"] in ("contribution", "moderation_request"):
            assert i["moderation_action_id"] is None, i
    for inv in (env["ia"], env["i0"]):
        r = client.get(f"/investigations/{inv}", headers=as_user(who))
        texts.append(r.text)
        if r.status_code == 200 and r.json()["lock_action_id"]:
            shown.add(UUID(r.json()["lock_action_id"]))
        elif r.status_code != 200:
            assert r.status_code == 404 and r.json() == NOT_FOUND, r.text
    return shown


def _check_agreement(platform, env, step, filed, texts):
    oracle = _oracle(platform)
    client = env["client"]
    for who in ("alice", "bob", "carol"):
        expected = _expected(env, oracle, who)
        shown = _exposed(env, who, texts)
        accepted = {}
        for kind in ("dispute", "flag"):
            accepted[kind] = set()
            for r in oracle[0]:
                answer = _request(client, who, kind, r["id"])
                if answer.status_code == 201:
                    accepted[kind].add(r["id"])
                    filed.setdefault(who, set()).add(answer.json()["request_id"])
                else:
                    assert answer.status_code == 404, (step, who, kind, r, answer.text)
                    assert answer.json() == NOT_FOUND
        assert accepted["dispute"] == accepted["flag"], (step, who)
        assert shown == expected, (step, who, "P2 discovery differs from model")
        assert accepted["dispute"] == expected, (step, who, "P3 authorization differs from model")
    return oracle


def _no_leaks(env, texts):
    joined = "\n".join(texts)
    assert SECRET_NOTE not in joined
    assert SECRET_REASON not in joined
    assert str(env["mod"]) not in joined
    if env["mod_handle"]:
        assert f'"{env["mod_handle"]}"' not in joined


def test_discovery_and_authorization_agree_through_a_random_history(published_open, firebase):
    env = _setup(published_open)
    client = env["client"]
    ia, i0 = env["ia"], env["i0"]
    c_bob, c_alice, k_bob = env["targets"][2][1], env["targets"][3][1], env["targets"][4][1]
    filed, texts = {}, []

    scripted = [
        ("investigation", ia, "hide"),
        ("investigation", ia, "lock"),
        ("investigation", ia, "restore"),
        ("comment", c_bob, "hide"),
        ("investigation", i0, "hide"),
        ("comment", c_bob, "hide"),
        ("investigation", i0, "lock"),
        ("investigation", i0, "restore"),
        ("correction", k_bob, "hide"),
        ("investigation", ia, "lock"),
        ("investigation", ia, "unlock"),
        ("comment", c_alice, "hide"),
    ]
    rng = random.Random(104103)
    choices = []
    for _ in range(18):
        kind, tid = rng.choice(env["targets"])
        actions = (
            ["hide", "restore", "lock", "unlock"]
            if kind == "investigation"
            else ["hide", "restore"]
        )
        choices.append((kind, tid, rng.choice(actions)))
    steps = scripted + choices

    for step, (kind, tid, action) in enumerate(steps):
        _act(client, kind, tid, action)
        oracle = _check_agreement(published_open, env, step, filed, texts)
        if step in (13, 21, 27):
            for who in ("alice", "bob", "carol"):
                usable = sorted(_expected(env, oracle, who))
                if usable:
                    r = _request(client, who, "dispute", usable[0])
                    assert r.status_code == 201, r.text
                    filed.setdefault(who, set()).add(r.json()["request_id"])
                    assert _resolve(client, r.json()["request_id"]).status_code == 204
                    _check_agreement(published_open, env, f"{step}-overturn", filed, texts)
                    break

    _no_leaks(env, texts)
    for who in ("alice", "bob", "carol"):
        items, _ = _activity(client, who)
        seen = {i["id"] for i in items}
        others = set().union(*(ids for name, ids in filed.items() if name != who))
        assert not (seen & others), who


def _install_pause(platform):
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            """CREATE FUNCTION jt_pause() RETURNS trigger LANGUAGE plpgsql AS $$
               BEGIN
                   IF NEW.note LIKE 'JTPAUSE%' THEN PERFORM pg_sleep(2); END IF;
                   RETURN NEW;
               END $$"""
        )
        conn.execute(
            """CREATE TRIGGER jt_pause_action AFTER INSERT ON moderation_actions
               FOR EACH ROW EXECUTE FUNCTION jt_pause()"""
        )
        conn.execute(
            """CREATE TRIGGER jt_pause_request BEFORE INSERT ON moderation_requests
               FOR EACH ROW EXECUTE FUNCTION jt_pause()"""
        )


def _together(app, *calls, gap=0.6):
    out = [None] * len(calls)
    started = [0.0] * len(calls)
    finished = [0.0] * len(calls)
    errors = []

    def run(index, call):
        started[index] = time.monotonic()
        try:
            out[index] = call(TestClient(app))
        except BaseException as error:  # noqa: BLE001
            errors.append((index, repr(error)))
        finished[index] = time.monotonic()

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
        time.sleep(gap)
    for thread in threads:
        thread.join(40)
    assert not any(t.is_alive() for t in threads), "a request never finished (deadlock?)"
    assert not errors, errors
    # Verify genuine overlap: every subsequent thread started before the paused first thread
    # finished, so the concurrency race was actually exercised.
    for index in range(1, len(calls)):
        assert started[index] < finished[0], (
            f"thread {index} started after thread 0 finished ({started[index]} >= {finished[0]})"
        )
    return out


def _requests_on(platform, action_id):
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            "SELECT id, kind, created_at FROM moderation_requests WHERE target_id = %s",
            (action_id,),
        ).fetchall()


def _actions_on(platform, target_id):
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT id, action, created_at FROM moderation_actions WHERE target_id = %s
               ORDER BY created_at, id""",
            (target_id,),
        ).fetchall()


def test_races_between_admin_actions_and_requests_through_routes(published_open, firebase):
    env = _setup(published_open)
    _install_pause(published_open)
    app, client, ia = env["app"], env["client"], env["ia"]

    # A. Restore holds content_states FOR UPDATE; owner's dispute waits and sees restore -> 404.
    hide_a = _act(client, "investigation", ia, "hide")
    _restore, dispute = _together(
        app,
        lambda c: _act(c, "investigation", ia, "restore", note="JTPAUSE restore"),
        lambda c: _request(c, "alice", "dispute", hide_a),
    )
    assert dispute.status_code == 404 and dispute.json() == NOT_FOUND, dispute.text
    assert _requests_on(published_open, hide_a) == []
    items, _ = _activity(client, "alice")
    assert next(i for i in items if i["kind"] == "investigation")["moderation_action_id"] is None

    # B. Dispute holds FOR SHARE; restore waits and lands after. Overturning writes no new action.
    hide_b = _act(client, "investigation", ia, "hide")
    dispute, _restore = _together(
        app,
        lambda c: _request(c, "alice", "dispute", hide_b, note="JTPAUSE dispute"),
        lambda c: _act(c, "investigation", ia, "restore"),
    )
    assert dispute.status_code == 201, dispute.text
    filed = _requests_on(published_open, hide_b)
    history = _actions_on(published_open, ia)
    assert history[-1]["action"] == "restore" and history[-1]["created_at"] > filed[0]["created_at"]
    assert _resolve(client, dispute.json()["request_id"]).status_code == 204
    assert len(_actions_on(published_open, ia)) == len(history)

    # C. Cross-dimension: hide in flight makes waiting lock flag see hidden case -> 404.
    lock_1 = _act(client, "investigation", ia, "lock")
    assert client.get(f"/investigations/{ia}", headers=as_user("carol")).json()[
        "lock_action_id"
    ] == str(lock_1)
    _hide_c, flag = _together(
        app,
        lambda c: _act(c, "investigation", ia, "hide", note="JTPAUSE hide"),
        lambda c: _request(c, "carol", "flag", lock_1),
    )
    assert flag.status_code == 404, flag.text
    _act(client, "investigation", ia, "restore")
    assert _request(client, "carol", "flag", lock_1).status_code == 201

    # D. Lock dispute holds FOR SHARE; superseding lock lands after it.
    flag, lock_2 = _together(
        app,
        lambda c: _request(c, "carol", "dispute", lock_1, note="JTPAUSE lock dispute"),
        lambda c: _act(c, "investigation", ia, "lock"),
    )
    assert flag.status_code == 201, flag.text
    assert _request(client, "carol", "dispute", lock_1).status_code == 404
    assert client.get(f"/investigations/{ia}", headers=as_user("bob")).json()[
        "lock_action_id"
    ] == str(lock_2)

    # E. Three-way race with a P2 comment write on published case i0.
    i0 = env["i0"]
    version_id = client.get(f"/investigations/{i0}", headers=as_user("bob")).json()[
        "current_version"
    ]["version_record_id"]

    def comment(c, key):
        return c.post(
            f"/investigations/{i0}/comments",
            headers=as_user("bob"),
            json={
                "target": {"kind": "version", "version_record_id": version_id},
                "stance": "context",
                "body": f"race comment {key}",
                "idempotency_key": key,
            },
        )

    lock_i0 = _act(client, "investigation", i0, "lock")
    held, _unlock, posted = _together(
        app,
        lambda c: _request(c, "carol", "flag", lock_i0, note="JTPAUSE three way"),
        lambda c: _act(c, "investigation", i0, "unlock"),
        lambda c: comment(c, "jt_race_comment_01"),
        gap=0.4,
    )
    assert held.status_code == 201, held.text
    assert posted.status_code in (201, 409), posted.text
    lock_i0_b, posted_2, late_flag = _together(
        app,
        lambda c: _act(c, "investigation", i0, "lock", note="JTPAUSE lock three"),
        lambda c: comment(c, "jt_race_comment_02"),
        lambda c: _request(c, "carol", "flag", lock_i0),
        gap=0.4,
    )
    assert posted_2.status_code == 409, posted_2.text
    assert late_flag.status_code == 404, late_flag.text
    assert _request(client, "carol", "flag", lock_i0_b).status_code == 201


def test_replay_and_uniform_refusals(published_open, firebase):
    env = _setup(published_open)
    client, ia = env["client"], env["ia"]
    c_bob = env["targets"][2][1]

    hide = _act(client, "investigation", ia, "hide")
    first = _request(client, "alice", "dispute", hide, key="jt_replay_alice_01")
    assert first.status_code == 201
    request_id = first.json()["request_id"]
    _act(client, "investigation", ia, "restore")

    # Authorized replay after the action was reversed returns original submission state ('open').
    again = _request(client, "alice", "dispute", hide, key="jt_replay_alice_01")
    assert again.status_code == 201
    assert again.json() == {"request_id": request_id, "state": "open"}

    # Same key in another citizen's namespace is authorized afresh -> 404.
    other = _request(client, "carol", "dispute", hide, key="jt_replay_alice_01")
    assert other.status_code == 404 and other.json() == NOT_FOUND

    # Same key, different payload -> 409.
    assert _request(client, "alice", "flag", hide, key="jt_replay_alice_01").status_code == 409

    # Replay after resolution: POST keeps original state ('open'), GET shows 'overturned'.
    assert _resolve(client, request_id).status_code == 204
    resolved = _request(client, "alice", "dispute", hide, key="jt_replay_alice_01")
    assert resolved.status_code == 201
    assert resolved.json() == {"request_id": request_id, "state": "open"}
    mine = client.get("/me/moderation-requests", headers=as_user("alice")).json()["items"]
    assert next(i["state"] for i in mine if i["request_id"] == request_id) == "overturned"

    # A suspended owner cannot replay.
    suspend(published_open, env["mod"], env["people"]["alice"])
    blocked = _request(client, "alice", "dispute", hide, key="jt_replay_alice_01")
    assert blocked.status_code == 403, blocked.text

    # Lock replay survives a later hide of the case.
    lock = _act(client, "investigation", ia, "lock")
    flag = _request(client, "carol", "flag", lock, key="jt_replay_carol_01")
    assert flag.status_code == 201
    _act(client, "investigation", ia, "hide")
    replay = _request(client, "carol", "flag", lock, key="jt_replay_carol_01")
    assert replay.status_code == 201 and replay.json() == flag.json()
    assert _request(client, "carol", "flag", lock).status_code == 404

    # Uniform byte-identical 404 refusals across all five refusal reasons.
    restore = _act(client, "investigation", ia, "restore")
    hide_1 = _act(client, "comment", c_bob, "hide")
    hide_2 = _act(client, "comment", c_bob, "hide")
    _act(client, "investigation", ia, "hide")
    cases = {
        "unknown": uuid4(),
        "restore": restore,
        "others_hide": hide_2,
        "superseded_own": hide_1,
        "hidden_lock": lock,
    }
    answers = {}
    for name, action_id in cases.items():
        who = "bob" if name == "superseded_own" else "carol"
        r = _request(client, who, "dispute", action_id)
        headers = {k.lower(): v for k, v in r.headers.items() if k.lower() != "date"}
        answers[name] = (r.status_code, r.text, headers)
    first_answer = answers["unknown"]
    for name, answer in answers.items():
        assert answer == first_answer, (name, answer, first_answer)
    assert _request(client, "bob", "dispute", hide_2).status_code == 201


def test_audit_handle_coverage_for_citizen_fixture_principals(fresh_platform, firebase):
    """Every principal created in a fresh open citizen-fixture database has a handle, and
    GET /admin/audit paginates cleanly with 200 across every audit event."""
    assert run_operator(fresh_platform, "mark-open") == 0
    assert (
        run_operator(fresh_platform, "add-issuer", "--project", PROJECT, "--label", "citizen-test")
        == 0
    )

    settings = fresh_platform.settings.model_copy(
        update={
            "hosted_source_profiles": (CITIZEN_FIXTURE.name,),
            "hosted_fixture_collection": True,
        }
    )
    client = TestClient(create_app(settings))

    # Citizens register through P1's real registration route.
    for subject in ("alice", "bob"):
        reg = client.post(
            "/me/registration",
            headers=as_user(subject),
            json={"terms_version": TERMS, "locale": "fr"},
        )
        assert reg.status_code == 201, reg.text

    # Operator binds and grants an administrator (all permissions).
    assert (
        run_operator(
            fresh_platform,
            "bind",
            "--subject",
            "auditor-admin",
            "--label",
            "auditor",
            "--verified",
        )
        == 0
    )
    with connection(fresh_platform.operator_settings) as conn:
        admin_id = conn.execute(
            "SELECT principal_id FROM principal_identities WHERE subject = 'auditor-admin'"
        ).fetchone()["principal_id"]
    for perm in (
        "admin:accounts",
        "admin:moderation",
        "admin:investigations",
        "admin:audit",
        "admin:config",
    ):
        assert (
            run_operator(
                fresh_platform, "grant-admin", "--principal", str(admin_id), "--permission", perm
            )
            == 0
        )

    case_url, doc_url = _fixture_urls()
    inv_res = client.post(
        "/investigations",
        headers=as_user("alice"),
        json={
            "collection_id": CITIZEN_FIXTURE.name,
            "submitted_url": case_url,
            "title": "Audit handle coverage case",
            "idempotency_key": "audit_cov_inv_01",
        },
    )
    assert inv_res.status_code == 202, inv_res.text
    inv_id = inv_res.json()["investigation_id"]

    contrib_res = client.post(
        f"/investigations/{inv_id}/contributions",
        headers=as_user("bob"),
        json={"submitted_url": doc_url, "idempotency_key": "audit_cov_contrib_01"},
    )
    assert contrib_res.status_code == 202, contrib_res.text

    flag_res = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": inv_id},
            "reason_code": "spam",
            "idempotency_key": "audit_cov_flag_01",
        },
    )
    assert flag_res.status_code == 201, flag_res.text

    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("auditor-admin"),
            json={
                "target": {"kind": "investigation", "id": inv_id},
                "action": "lock",
                "reason_code": "abuse",
                "note": "lock for audit check",
            },
        ).status_code
        == 201
    )
    assert (
        client.put(
            "/admin/controls/comments",
            headers=as_user("auditor-admin"),
            json={"enabled": False},
        ).status_code
        == 204
    )

    # Every principal in the database has a handle.
    with connection(fresh_platform.owner, environment_check=False) as conn:
        missing = conn.execute(
            """SELECT p.id FROM principals p
               LEFT JOIN principal_handles h ON h.principal_id = p.id
               WHERE h.principal_id IS NULL"""
        ).fetchall()
    assert missing == []

    # Paginate through ALL audit events via GET /admin/audit: never 503, proper actor attribution.
    events, before = [], None
    while True:
        params = {"limit": 5}
        if before:
            params["before"] = before
        page = client.get("/admin/audit", headers=as_user("auditor-admin"), params=params)
        assert page.status_code == 200, page.text
        data = page.json()
        events.extend(data["items"])
        before = data["next_before"]
        if not before:
            break

    actions = {e["action"] for e in events}
    assert {
        "platform.marked",
        "issuer.added",
        "identity.registered",
        "identity.bound",
        "admin.granted",
        "investigation.created",
        "contribution.accepted",
        "flag.created",
        "investigation.locked",
        "controls.changed",
    }.issubset(actions)
    for event in events:
        if event["action"] in (
            "platform.marked",
            "issuer.added",
            "identity.bound",
            "admin.granted",
        ):
            assert event["actor"] == "operator", event
        else:
            assert isinstance(event["actor"], dict) and event["actor"]["handle"].startswith(
                "citizen-"
            ), event

    # Pagination completeness and uniqueness: no duplicated or skipped audit events across pages.
    ids = [e["event_id"] for e in events]
    with connection(fresh_platform.owner, environment_check=False) as conn:
        total = conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"]
    assert len(ids) == len(set(ids)) == total
