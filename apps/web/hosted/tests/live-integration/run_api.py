"""Start the integrated Civiscope open-mode API against a disposable PostgreSQL 17.

Used only by `apps/web/hosted/tests/live-integration/citizen-live-acceptance.mjs`.
"""

import asyncio
import base64
import json
import os
import re
import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import uvicorn
from alembic import command
from alembic.config import Config
from psycopg.conninfo import conninfo_to_dict

REPO_ROOT = Path(__file__).resolve().parents[5]
API_DIR = REPO_ROOT / "apps/api"
GRANTS_SQL = REPO_ROOT / "deploy/hosted-api/hosted-runtime-grants.sql"

from civiscope_api import checkpoint_store, hosted_identity, worker  # noqa: E402
from civiscope_api.hosted.sources import CITIZEN_FIXTURE  # noqa: E402
from civiscope_api.main import create_app  # noqa: E402
from civiscope_api.review.access import validated_version  # noqa: E402
from civiscope_api.review.bootstrap import provision  # noqa: E402
from civiscope_api.settings import Settings  # noqa: E402

PROJECT_ID = os.environ.get("CIVISCOPE_INT_PROJECT_ID", "demo-civiscope")
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"
TERMS = os.environ.get("CIVISCOPE_INT_TERMS", "2026-12-01")
AUTH_EMULATOR_URL = os.environ["CIVISCOPE_INT_AUTH_URL"]
META_FILE = Path(os.environ["CIVISCOPE_INT_META_FILE"])
ADMIN_UID = os.environ["CIVISCOPE_INT_ADMIN_UID"]
API_PORT = int(os.environ.get("CIVISCOPE_INT_API_PORT", "18888"))


def disposable_database_url(db_url: str) -> str:
    """Return the URL shared by migrations, fixtures and the API after the read-only check."""
    if os.environ.get("CIVISCOPE_ALLOW_DISPOSABLE_DB") != "1":
        raise RuntimeError(
            "Set CIVISCOPE_ALLOW_DISPOSABLE_DB=1 explicitly for disposable integration runs."
        )
    if any(key.upper() == "DATABASE_URL" and value != db_url for key, value in os.environ.items()):
        raise RuntimeError("DATABASE_URL conflicts with CIVISCOPE_INT_DB_URL.")
    overrides = set(os.environ) & {
        "PGHOST",
        "PGHOSTADDR",
        "PGPORT",
        "PGDATABASE",
        "PGUSER",
        "PGPASSWORD",
        "PGPASSFILE",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGSYSCONFDIR",
        "PGOPTIONS",
    }
    if overrides:
        names = ", ".join(sorted(overrides))
        raise RuntimeError(f"Unset PostgreSQL overrides for the disposable harness: {names}.")
    if not db_url.startswith(("postgresql://", "postgres://")) or "?" in db_url or "#" in db_url:
        raise RuntimeError("Use a PostgreSQL URL without query parameters or a fragment.")
    try:
        params = conninfo_to_dict(db_url)
    except psycopg.ProgrammingError:
        raise RuntimeError("Invalid PostgreSQL URL for the disposable harness.") from None

    host = params.get("host")
    if host and host.lower() == "localhost":
        host = "127.0.0.1"
    if host not in ("127.0.0.1", "::1"):
        raise RuntimeError("The disposable harness requires exactly one loopback database host.")
    db_name = params.get("dbname", "")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,63}", db_name) or not (
        db_name.startswith(("civiscope_int", "civiscope_test"))
        or db_name.endswith(("_int", "_test"))
    ):
        raise RuntimeError(
            "Refusing non-disposable database name; expected civiscope_int*, civiscope_test*, "
            "*_int or *_test."
        )
    port = params.get("port", "5432")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise RuntimeError("The disposable harness requires a single valid PostgreSQL port.")
    if not params.get("user") or not params.get("password"):
        raise RuntimeError("Provide the disposable database user and password in the URL.")

    # Only the harness may add startup options. Every connection uses the same schema.
    authority = f"[{host}]" if host == "::1" else host
    user = quote(params["user"], safe="")
    password = quote(params["password"], safe="")
    options = urlencode({"options": "-csearch_path=public"})
    validated_url = f"postgresql://{user}:{password}@{authority}:{int(port)}/{db_name}?{options}"
    with psycopg.connect(validated_url, autocommit=True, connect_timeout=2) as conn:
        if (conn.info.hostaddr, conn.info.port, conn.info.dbname) != (host, int(port), db_name):
            raise RuntimeError("PostgreSQL connected to a different target than the validated URL.")
        # Namespace dependencies also catch schemas containing functions or types alone.
        connected_db, schemas, populated_schemas, conflicting_defaults = conn.execute(
            """SELECT pg_catalog.current_database(), pg_catalog.current_schemas(false),
                      ARRAY(
                          SELECT n.nspname FROM pg_catalog.pg_namespace AS n
                          WHERE n.nspname NOT IN ('pg_catalog', 'pg_toast', 'information_schema')
                            AND n.nspname !~ '^pg_(toast_)?temp_[0-9]+$'
                            AND EXISTS (
                                SELECT 1 FROM pg_catalog.pg_depend AS d
                                WHERE d.refclassid = 'pg_catalog.pg_namespace'::pg_catalog.regclass
                                  AND d.refobjid = n.oid
                            )
                          ORDER BY n.nspname
                      ), EXISTS (
                          SELECT 1 FROM pg_catalog.pg_db_role_setting AS s
                          CROSS JOIN LATERAL pg_catalog.unnest(s.setconfig) AS entry(value)
                          WHERE s.setdatabase IN (0, (
                                    SELECT oid FROM pg_catalog.pg_database
                                    WHERE datname = pg_catalog.current_database()
                                ))
                            AND s.setrole IN (0, (
                                    SELECT oid FROM pg_catalog.pg_roles WHERE rolname = CURRENT_USER
                                ))
                            AND entry.value LIKE 'search_path=%'
                            AND entry.value <> 'search_path=public'
                      )"""
        ).fetchone()
        if connected_db != db_name:
            raise RuntimeError("The server reported a different database than the validated URL.")
        if schemas != ["public"]:
            raise RuntimeError("The disposable database must resolve only the public schema.")
        if populated_schemas:
            names = ", ".join(populated_schemas)
            raise RuntimeError(f"Populated application schemas ({names}); use a fresh database.")
        if conflicting_defaults:
            raise RuntimeError("Role or database search_path settings must be public or unset.")
    return validated_url


def run_migrations(settings: Settings) -> None:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    # Alembic's env.py reads application Settings, independent of sqlalchemy.url.
    with patch("civiscope_api.settings.get_settings", return_value=settings):
        command.upgrade(cfg, "head")


def decode_jwt_payload(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))


def lookup_emulator_user(id_token: str) -> dict:
    req = urllib.request.Request(
        f"{AUTH_EMULATOR_URL}/identitytoolkit.googleapis.com/v1/accounts:lookup?key=demo-civiscope-api-key",
        data=json.dumps({"idToken": id_token}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    users = data.get("users") or []
    if not users:
        raise hosted_identity.auth.UserNotFoundError("no such user")
    return users[0]


class EmulatorBridge:
    """Bridges Firebase Auth Emulator JWTs into HostedIdentity for local integration."""

    def __init__(self) -> None:
        self.tokens_by_uid: dict[str, str] = {}

    def verify_id_token(self, token: str, *, app, check_revoked: bool, clock_skew_seconds: int):
        claims = decode_jwt_payload(token)
        uid = claims.get("sub") or claims.get("user_id")
        if not uid:
            raise hosted_identity.auth.InvalidIdTokenError("missing sub")
        self.tokens_by_uid[uid] = token
        return claims

    def get_user(self, uid: str, app=None):
        token = self.tokens_by_uid.get(uid)
        if not token:
            raise hosted_identity.auth.UserNotFoundError("no such user")
        user = lookup_emulator_user(token)
        data = {
            "localId": user["localId"],
            "email": user.get("email", ""),
            "emailVerified": bool(user.get("emailVerified", False)),
            "disabled": bool(user.get("disabled", False)),
            "providerUserInfo": user.get("providerUserInfo", []),
        }
        if user.get("validSince") is not None:
            data["validSince"] = str(user["validSince"])
        return hosted_identity.auth.UserRecord(data)


def main() -> None:
    db_url = disposable_database_url(os.environ["CIVISCOPE_INT_DB_URL"])
    local_settings = Settings(
        database_url=db_url,
        checkpoint_enabled=True,
        checkpoint_environment="test",
        development_identity_enabled=True,
        receipt_signing_key="a" * 64,
    )
    run_migrations(local_settings)
    with tempfile.TemporaryDirectory() as td:
        os.chmod(td, 0o700)
        bundle_path = Path(td) / "fixture.json"
        provision(local_settings, bundle_path)
        bundle = json.loads(bundle_path.read_text())

    for _ in range(2):
        assert asyncio.run(worker.run_once(local_settings))
    assert not asyncio.run(worker.run_once(local_settings))
    worker._ANALYSIS.stop()

    inv_id = bundle["investigation_id"]

    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute(GRANTS_SQL.read_text())
        conn.execute("INSERT INTO database_environment (environment) VALUES ('hosted')")

        role_urls: dict[str, str] = {}
        parts = urlsplit(db_url)
        host = parts.netloc.rsplit("@", 1)[1]
        for group in ("civiscope_runtime", "civiscope_operator"):
            name, password = f"{group}_{uuid4().hex[:8]}", uuid4().hex
            conn.execute(
                psycopg.sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                    psycopg.sql.Identifier(name),
                    psycopg.sql.Literal(password),
                    psycopg.sql.Identifier(group),
                )
            )
            # Replace credentials only. Keep the validated database and startup search_path.
            role_urls[group] = urlunsplit(parts._replace(netloc=f"{name}:{password}@{host}"))

    operator_settings = Settings(
        database_url=role_urls["civiscope_operator"],
        checkpoint_enabled=False,
        development_identity_enabled=False,
        checkpoint_environment="hosted",
        hosted_api_enabled=True,
        hosted_access_mode="read_write",
        hosted_participation="open",
        hosted_registration_enabled=True,
        hosted_terms_version=TERMS,
        hosted_identity_project_id=PROJECT_ID,
        hosted_workload_audience="https://api.example.invalid",
        hosted_workload_subject="123456789012345678901",
        hosted_source_profiles=(CITIZEN_FIXTURE.name,),
        hosted_fixture_collection=True,
        receipt_signing_key="a" * 64,
    )

    with checkpoint_store.connection(operator_settings, environment_check=False) as conn:
        conn.execute("INSERT INTO platform_mode (mode) VALUES ('open')")
        conn.execute(
            "INSERT INTO identity_issuers (issuer, label) VALUES (%s, 'emulator integration')",
            (ISSUER,),
        )
        admin_principal_id = uuid4()
        conn.execute(
            """INSERT INTO principals (id, kind, enabled, identity_verified, enrollment)
               VALUES (%s, 'human', true, true, 'operator')""",
            (admin_principal_id,),
        )
        conn.execute(
            """INSERT INTO principal_identities (principal_id, issuer, subject)
               VALUES (%s, %s, %s)""",
            (admin_principal_id, ISSUER, ADMIN_UID),
        )
        conn.execute(
            """INSERT INTO principal_handles (principal_id, handle)
               VALUES (%s, 'citizen-admin001')""",
            (admin_principal_id,),
        )
        for perm in (
            "admin:accounts",
            "admin:moderation",
            "admin:investigations",
            "admin:audit",
            "admin:config",
        ):
            conn.execute(
                """INSERT INTO admin_grants (principal_id, permission)
                   VALUES (%s, %s)""",
                (admin_principal_id, perm),
            )

    runtime_settings = operator_settings.model_copy(
        update={
            "database_url": role_urls["civiscope_runtime"],
            "hosted_open_limits": {
                "investigations": (50, 50),
                "contributions": (50, 50),
                "corrections": (50, 50),
                "comments": (50, 50),
                "moderation_requests": (50, 50),
            },
        }
    )

    with checkpoint_store.connection(runtime_settings) as conn:
        contrib_row = conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s "
            "ORDER BY created_at ASC LIMIT 1",
            (inv_id,),
        ).fetchone()
        conn.execute(
            """INSERT INTO investigation_topics
                   (investigation_id, title, created_by, founding_contribution_id)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (investigation_id) DO NOTHING""",
            (inv_id, "Integrated synthetic dossier", admin_principal_id, contrib_row["id"]),
        )
        ver_row = conn.execute(
            """SELECT * FROM machine_versions
               WHERE investigation_id = %s ORDER BY sequence DESC LIMIT 1""",
            (inv_id,),
        ).fetchone()
        version_record_id = str(ver_row["version_record_id"])
        machine_version_id = str(ver_row["machine_version_id"])
        inv_row = conn.execute(
            "SELECT revision FROM investigations WHERE id = %s",
            (inv_id,),
        ).fetchone()
        revision = int(inv_row["revision"])
        version = validated_version(ver_row, inv_id)
        inferred = [
            r.relationship_id
            for r in version.relationships
            if getattr(r, "basis", None) == "machine_inferred"
        ]
        rel_ids = inferred[:2]

    bridge = EmulatorBridge()
    hosted_identity._firebase_app.cache_clear()
    hosted_identity.initialize_app = Mock(return_value=object())
    hosted_identity.auth.verify_id_token = bridge.verify_id_token
    hosted_identity.auth.get_user = bridge.get_user
    hosted_identity.verify_oauth2_token = lambda token, req, audience=None: {
        "iss": "https://accounts.google.com",
        "aud": runtime_settings.hosted_workload_audience,
        "sub": runtime_settings.hosted_workload_subject,
    }
    hosted_identity.TOKEN_RE = hosted_identity.re.compile(
        r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"
    )
    orig_authenticate = hosted_identity.HostedIdentity.authenticate

    def emulator_authenticate(self, headers):
        patched = dict(headers)
        patched.setdefault(hosted_identity.WORKLOAD_HEADER, "Bearer emu.workload.sig")
        return orig_authenticate(self, patched)

    hosted_identity.HostedIdentity.authenticate = emulator_authenticate

    app = create_app(runtime_settings)

    META_FILE.write_text(
        json.dumps(
            {
                "investigation_id": inv_id,
                "version_record_id": version_record_id,
                "machine_version_id": machine_version_id,
                "revision": revision,
                "relationship_ids": rel_ids,
                "admin_principal_id": str(admin_principal_id),
            },
            indent=2,
        )
    )
    print(f"LIVE_API_READY http://127.0.0.1:{API_PORT} inv={inv_id}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="warning")


if __name__ == "__main__":
    main()
