"""Connection checks for the local integration harness and its test fixtures."""

import os
import re
from urllib.parse import quote, unquote, urlencode, urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict


def local_postgres_url(db_url: str) -> str:
    """Resolve an explicit loopback connection without libpq routing overrides."""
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
        raise RuntimeError(f"Unset PostgreSQL connection overrides: {names}.")
    if not db_url.startswith(("postgresql://", "postgres://")) or "?" in db_url or "#" in db_url:
        raise RuntimeError("Use a PostgreSQL URL without query parameters or a fragment.")
    try:
        params = conninfo_to_dict(db_url)
    except psycopg.ProgrammingError:
        raise RuntimeError("Invalid PostgreSQL URL.") from None

    host = params.get("host")
    if host and host.lower() == "localhost":
        host = "127.0.0.1"
    if host not in ("127.0.0.1", "::1"):
        raise RuntimeError("Use exactly one loopback database host.")
    port = params.get("port", "5432")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise RuntimeError("Use a single valid PostgreSQL port.")
    if not all(params.get(key) for key in ("user", "password", "dbname")):
        raise RuntimeError("Provide the PostgreSQL user, password and database name in the URL.")

    authority = f"[{host}]" if host == "::1" else host
    user = quote(params["user"], safe="")
    password = quote(params["password"], safe="")
    db_name = quote(params["dbname"], safe="")
    return f"postgresql://{user}:{password}@{authority}:{int(port)}/{db_name}"


def disposable_database_url(db_url: str) -> str:
    """Return the URL shared by migrations, fixtures and the API after the read-only check."""
    if os.environ.get("CIVISCOPE_ALLOW_DISPOSABLE_DB") != "1":
        raise RuntimeError(
            "Set CIVISCOPE_ALLOW_DISPOSABLE_DB=1 explicitly for disposable integration runs."
        )
    if any(key.upper() == "DATABASE_URL" and value != db_url for key, value in os.environ.items()):
        raise RuntimeError("DATABASE_URL conflicts with CIVISCOPE_INT_DB_URL.")
    local_url = local_postgres_url(db_url)
    parts = urlsplit(local_url)
    db_name = unquote(parts.path[1:])
    if not re.fullmatch(r"[A-Za-z0-9_]{1,63}", db_name) or not (
        db_name.startswith(("civiscope_int", "civiscope_test"))
        or db_name.endswith(("_int", "_test"))
    ):
        raise RuntimeError(
            "Refusing non-disposable database name; expected civiscope_int*, civiscope_test*, "
            "*_int or *_test."
        )

    # Only the harness may add startup options. Every connection uses the same schema.
    options = urlencode({"options": "-csearch_path=public"})
    validated_url = f"{local_url}?{options}"
    with psycopg.connect(validated_url, autocommit=True, connect_timeout=2) as conn:
        if (conn.info.hostaddr, conn.info.port, conn.info.dbname) != (
            parts.hostname,
            parts.port,
            db_name,
        ):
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
