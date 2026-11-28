"""The shared open-mode policy (citizen/policy.py, limits.py, controls.py, handles.py) against an
open platform database, as the runtime login."""

import time
from uuid import uuid4

import pytest
from citizen_platform import ISSUER, caller, make_admin, moderate, register, suspend

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import controls, handles, limits, policy
from civiscope_api.hosted import admission
from civiscope_api.review.store import ReviewError

pytestmark = pytest.mark.integration


def refusal(call) -> tuple[int, str]:
    with pytest.raises(ReviewError) as refused:
        call()
    return refused.value.status, refused.value.detail


def load(platform, subject: str, **kwargs):
    identity = kwargs.pop("identity", {})
    with connection(platform.settings) as conn:
        return caller(platform.settings, subject, **identity).load(conn, True, **kwargs)


def test_load_needs_a_registered_active_citizen(open_platform):
    assert refusal(lambda: load(open_platform, "alice")) == (403, "Registration required")
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    assert load(open_platform, "alice")["id"] == alice
    old = int(time.time()) - open_platform.settings.hosted_max_session_age_seconds - 10
    assert refusal(lambda: load(open_platform, "alice", identity={"auth_time": old})) == (
        401,
        "Valid sign-in required",
    )


def test_load_after_a_session_cut_off(open_platform):
    register(open_platform.settings, "alice")
    signed_in = int(time.time()) - 5
    with connection(open_platform.settings) as conn:
        conn.execute("SELECT revoke_own_sessions(%s, 'alice')", (ISSUER,))
    assert refusal(lambda: load(open_platform, "alice", identity={"auth_time": signed_in})) == (
        401,
        "Valid sign-in required",
    )
    assert load(open_platform, "alice", identity={"auth_time": int(time.time()) + 1})


def test_suspended_and_closed_accounts(open_platform):
    admin = make_admin(open_platform, "admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    restriction = suspend(open_platform, admin, bob)
    assert refusal(lambda: load(open_platform, "bob")) == (403, "Account suspended")
    assert load(open_platform, "bob", allow_suspended=True)["suspended"]
    with connection(open_platform.settings) as conn:
        conn.execute(
            "UPDATE account_restrictions SET lifted_at = now(), lifted_by = %s WHERE id = %s",
            (admin, restriction),
        )
    assert not load(open_platform, "bob")["suspended"]
    # Expired suspensions stop counting by themselves.
    suspend(open_platform, admin, bob, ends_at="2000-01-01T00:00:00Z")
    assert not load(open_platform, "bob")["suspended"]
    register(open_platform.settings, "carol")
    with connection(open_platform.settings) as conn:
        conn.execute("SELECT close_citizen_account(%s, 'carol')", (ISSUER,))
    assert refusal(lambda: load(open_platform, "carol")) == (403, "Account closed")


def authorize(platform, subject: str, permission: str | None, settings=None):
    settings = settings or platform.settings
    with connection(settings) as conn:
        return caller(settings, subject).authorize(conn, platform.investigation_id, permission)


def test_every_citizen_reads_and_writes_by_policy(open_platform):
    register(open_platform.settings, "alice")
    _, principal, permissions = authorize(open_platform, "alice", "contribution:write")
    assert permissions == {"investigation:read"} | policy.CITIZEN_WRITES
    assert principal["enrollment"] == "self_service"
    assert refusal(lambda: authorize(open_platform, "alice", "invitation:manage")) == (
        403,
        "Operation permission required",
    )
    missing = open_platform
    with connection(missing.settings) as conn:
        assert refusal(
            lambda: caller(missing.settings, "alice").authorize(conn, uuid4(), None)
        ) == (404, "Resource not found")


def test_read_only_mode_gives_no_writes(open_platform):
    register(open_platform.settings, "alice")
    # The read-only API's own login: the runtime's is refused in read-only mode.
    _, _, permissions = authorize(open_platform, "alice", None, open_platform.read_only_settings)
    assert permissions == {"investigation:read"}


def test_hidden_investigations_are_not_found_and_locked_ones_refuse_writes(open_platform):
    register(open_platform.settings, "alice")
    keeper = make_admin(open_platform, "keeper", "admin:investigations")
    moderator = make_admin(open_platform, "moderator", "admin:moderation")
    moderate(open_platform, keeper, "investigation", open_platform.investigation_id, "lock")
    assert refusal(lambda: authorize(open_platform, "alice", "comment:write")) == (
        409,
        "Investigation is locked",
    )
    assert authorize(open_platform, "alice", None)
    moderate(open_platform, moderator, "investigation", open_platform.investigation_id, "hide")
    assert refusal(lambda: authorize(open_platform, "alice", None)) == (404, "Resource not found")


def test_admin_permissions_need_a_recent_sign_in(open_platform):
    make_admin(open_platform, "admin", "admin:audit")
    register(open_platform.settings, "alice")
    with connection(open_platform.settings) as conn:
        assert refusal(
            lambda: policy.require_admin(
                conn, caller(open_platform.settings, "alice"), "admin:audit", write=False
            )
        ) == (403, "Administrator access required")
        assert policy.require_admin(
            conn, caller(open_platform.settings, "admin"), "admin:audit", write=True
        )
        two_hours = int(time.time()) - 2 * 3600
        stale = caller(open_platform.settings, "admin", auth_time=two_hours)
        assert refusal(lambda: policy.require_admin(conn, stale, "admin:audit", write=True)) == (
            403,
            "Recent sign-in required",
        )
        assert policy.require_admin(conn, stale, "admin:audit", write=False)


def request_flag(conn, requester, investigation_id) -> None:
    conn.execute(
        """INSERT INTO moderation_requests (id, kind, requester_id, target_kind, target_id,
               investigation_id, reason_code, idempotency_key, payload_fingerprint)
           VALUES (%s, 'flag', %s, 'investigation', %s, %s, 'spam', %s, 'fp')""",
        (uuid4(), requester, investigation_id, investigation_id, uuid4().hex),
    )


def test_limits_count_inside_the_admission_lock(open_platform):
    register(open_platform.settings, "alice")
    principal = load(open_platform, "alice")
    with connection(open_platform.settings) as conn:
        usage = limits.usage(conn, open_platform.settings, principal)
        assert usage["moderation_requests"] == limits.Usage(0, 5, None)  # new account
        with pytest.raises(RuntimeError, match="admission.lock"):
            limits.admit(conn, open_platform.settings, principal, "moderation_requests")
    for _ in range(5):
        with connection(open_platform.settings) as conn:
            admission.lock(conn)
            limits.admit(conn, open_platform.settings, principal, "moderation_requests")
            request_flag(conn, principal["id"], open_platform.investigation_id)
    with connection(open_platform.settings) as conn:
        admission.lock(conn)
        with pytest.raises(admission.AdmissionRefused):
            limits.admit(conn, open_platform.settings, principal, "moderation_requests")
        usage = limits.usage(conn, open_platform.settings, principal)["moderation_requests"]
    assert (usage.used, usage.limit) == (5, 5) and usage.resets_at is not None


def test_controls_pause_writes(open_platform):
    admin = make_admin(open_platform, "admin", "admin:config")
    with connection(open_platform.settings) as conn:
        assert controls.controls(conn) == dict.fromkeys(controls.KEYS, True)
        controls.require_enabled(conn, open_platform.settings, "registration")
        closed = open_platform.settings.model_copy(update={"hosted_registration_enabled": False})
        assert refusal(lambda: controls.require_enabled(conn, closed, "registration")) == (
            403,
            "Registration is closed",
        )
        conn.execute(
            "UPDATE platform_controls SET enabled = false, updated_by = %s WHERE key = 'comments'",
            (admin,),
        )
        assert refusal(
            lambda: controls.require_enabled(conn, open_platform.settings, "comments")
        ) == (403, "Paused by administrators")


def test_handles_never_fall_back_to_ids(open_platform):
    alice = register(open_platform.settings, "alice")
    with connection(open_platform.settings) as conn:
        found = handles.handles(conn, [alice["registered_principal_id"]])
        assert found == {alice["registered_principal_id"]: alice["registered_handle"]}
        assert refusal(lambda: handles.handles(conn, [uuid4()])) == (
            503,
            "Stored account failed validation",
        )


def test_function_errors_map_to_api_answers(open_platform):
    with connection(open_platform.settings) as conn, pytest.raises(Exception) as raised:
        conn.execute("SELECT revoke_own_sessions(%s, 'nobody')", (ISSUER,))
    answer = policy.function_error(raised.value)
    assert (answer.status, answer.detail) == (403, "Registration required")
    assert policy.function_error(ValueError("other")) is None
