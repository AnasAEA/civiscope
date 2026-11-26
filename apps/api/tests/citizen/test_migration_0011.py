"""Migration 0011 up and down on a database that already holds invited (rehearsal) data.

The downgrade guard has to tell the five seeded ``platform_controls`` rows (configuration that
0011 writes itself) from anything a person or the operator created.
"""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config

from civiscope_api.checkpoint_store import connection

pytestmark = pytest.mark.integration

ALEMBIC = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
OVERRIDE = "CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE"
ISSUER = "https://securetoken.google.com/civiscope-test"


def owner(demo):
    settings, _, bundle = demo
    return settings, bundle


def execute(settings, statement: str, params=()):
    with connection(settings, environment_check=False) as conn:
        return conn.execute(statement, params)


def new_principal(settings, *, enrollment: str = "self_service") -> str:
    principal_id = uuid4()
    execute(
        settings,
        """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified,
                                   enrollment)
           VALUES (%s, 'human', NULL, true, true, %s)""",
        (principal_id, enrollment),
    )
    return principal_id


def citizen_contribution(settings, investigation_id: str, principal_id) -> str:
    report_id, contribution_id = uuid4(), uuid4()
    execute(
        settings,
        """INSERT INTO reports (id, collection_id, idempotency_key, payload_fingerprint, submission)
           VALUES (%s, 'govuk-news', %s, 'fp', '{}')""",
        (report_id, uuid4().hex),
    )
    execute(
        settings,
        """INSERT INTO contributions (id, investigation_id, report_id, contributor_principal_id,
               attribution_kind, attributed_by_principal_id, attributed_at, idempotency_key,
               payload_fingerprint, accepted_revision)
           VALUES (%s, %s, %s, %s, 'citizen', %s, now(), %s, 'fp', 1)""",
        (contribution_id, investigation_id, report_id, principal_id, principal_id, uuid4().hex),
    )
    return contribution_id


def admin_with_changed_control(settings) -> None:
    """What an administrator pausing comments leaves behind (the owner stands in for the
    operator and the runtime here)."""
    admin = new_principal(settings, enrollment="operator")
    execute(
        settings,
        "INSERT INTO principal_identities (issuer, subject, principal_id) VALUES (%s, 'a', %s)",
        (ISSUER, admin),
    )
    execute(
        settings,
        "INSERT INTO admin_grants (principal_id, permission) VALUES (%s, 'admin:config')",
        (admin,),
    )
    execute(
        settings,
        "UPDATE platform_controls SET enabled = false, updated_by = %s WHERE key = 'comments'",
        (admin,),
    )


REAL_DATA = {
    "open marker": lambda s, b: execute(s, "INSERT INTO platform_mode (mode) VALUES ('open')"),
    "issuer": lambda s, b: execute(
        s, "INSERT INTO identity_issuers (issuer, label) VALUES (%s, 'x')", (ISSUER,)
    ),
    "self-service principal": lambda s, b: new_principal(s),
    "closed principal": lambda s, b: execute(
        s,
        "UPDATE principals SET enabled = false, closed_at = now() WHERE id = %s",
        (new_principal(s, enrollment="operator"),),
    ),
    "follow": lambda s, b: execute(
        s,
        "INSERT INTO investigation_follows (principal_id, investigation_id) VALUES (%s, %s)",
        (new_principal(s, enrollment="operator"), b["investigation_id"]),
    ),
    "citizen contribution": lambda s, b: citizen_contribution(
        s, b["investigation_id"], new_principal(s)
    ),
    "changed control": lambda s, b: admin_with_changed_control(s),
}


def test_seeded_controls_alone_do_not_block_the_downgrade(demo, monkeypatch):
    settings, _ = owner(demo)
    monkeypatch.delenv(OVERRIDE, raising=False)
    command.downgrade(ALEMBIC, "0010_public_request_refs")
    command.upgrade(ALEMBIC, "head")
    seeded = execute(settings, "SELECT key, enabled, updated_by FROM platform_controls").fetchall()
    assert len(seeded) == 5
    assert all(row["enabled"] and row["updated_by"] is None for row in seeded)


@pytest.mark.parametrize("case", REAL_DATA)
def test_downgrade_refuses_real_citizen_data(demo, monkeypatch, case):
    settings, bundle = owner(demo)
    REAL_DATA[case](settings, bundle)
    monkeypatch.delenv(OVERRIDE, raising=False)
    with pytest.raises(RuntimeError, match="Refusing destructive downgrade of 0011"):
        command.downgrade(ALEMBIC, "0010_public_request_refs")
    # Another revision's name is not an override for this one.
    monkeypatch.setenv(OVERRIDE, "0010_public_request_refs")
    with pytest.raises(RuntimeError, match="Refusing destructive downgrade of 0011"):
        command.downgrade(ALEMBIC, "0010_public_request_refs")


def test_override_keeps_contributions_and_disables_self_registered_accounts(demo, monkeypatch):
    settings, bundle = owner(demo)
    citizen = new_principal(settings)
    contribution = citizen_contribution(settings, bundle["investigation_id"], citizen)
    monkeypatch.setenv(OVERRIDE, "0011_citizen_platform")
    command.downgrade(ALEMBIC, "0010_public_request_refs")
    row = execute(
        settings,
        "SELECT attribution_kind, contributor_principal_id FROM contributions WHERE id = %s",
        (contribution,),
    ).fetchone()
    assert (row["attribution_kind"], row["contributor_principal_id"]) == ("anonymous", None)
    assert not execute(
        settings, "SELECT enabled FROM principals WHERE id = %s", (citizen,)
    ).fetchone()["enabled"]
    command.upgrade(ALEMBIC, "head")


def test_upgrade_keeps_invited_data(demo, monkeypatch):
    """A rehearsal database at 0010, with hosted bindings and contributions, goes to 0011 and
    keeps everything as it was. Its principals all count as operator-enrolled."""
    settings, bundle = owner(demo)
    monkeypatch.delenv(OVERRIDE, raising=False)
    command.downgrade(ALEMBIC, "0010_public_request_refs")
    invited = uuid4()
    execute(
        settings,
        """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified)
           VALUES (%s, 'human', NULL, true, true)""",
        (invited,),
    )
    execute(
        settings,
        """INSERT INTO principal_identities (issuer, subject, principal_id, label)
           VALUES ('https://securetoken.google.com/some-rehearsal', 'alice', %s, 'alice')""",
        (invited,),
    )
    query = """SELECT (SELECT count(*) FROM principals) AS principals,
                      (SELECT count(*) FROM principal_identities) AS identities,
                      (SELECT count(*) FROM contributions) AS contributions,
                      (SELECT count(*) FROM principal_permissions) AS grants"""
    before = execute(settings, query).fetchone()
    command.upgrade(ALEMBIC, "head")
    assert execute(settings, query).fetchone() == before
    rows = execute(settings, "SELECT DISTINCT enrollment, closed_at FROM principals").fetchall()
    assert rows == [{"enrollment": "operator", "closed_at": None}]
    # Still no open marker, so an unlisted issuer keeps binding like before.
    second = uuid4()
    execute(
        settings,
        """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified)
           VALUES (%s, 'human', NULL, true, true)""",
        (second,),
    )
    execute(
        settings,
        """INSERT INTO principal_identities (issuer, subject, principal_id)
           VALUES ('https://securetoken.google.com/some-rehearsal', 'bob', %s)""",
        (second,),
    )
