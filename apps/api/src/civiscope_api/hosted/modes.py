"""What a hosted API serves in each access mode (``HOSTED_ACCESS_MODE``).

    closed      /health and /ready only. The default: a hosted API whose mode was never set
                serves nothing private.
    read_only   also sign-in, /me, the investigations the caller may read and the caller's own
                receipts. No write, no collection, no worker.
    read_write  every hosted route, with the worker and at least one source profile.

Two checks, each enough on its own:

1. ``install`` adds a middleware that compares each request with the routes listed for the
   mode and refuses everything else: any other path, and any method but GET. It runs before
   the workload and user tokens are read and before any database access, so the write
   handlers never run. A route added later is refused until someone lists it here.
2. ``check_login`` (on every connection, with the hosted marker): read-only mode refuses a
   database login that can insert, delete or update anything, or execute a SECURITY DEFINER
   function (those write with their owner's rights). A route listed here by mistake or a read
   that writes still can't change a row.

The open citizen platform (``HOSTED_PARTICIPATION=open``) adds its own reads. They are only
listed in open mode, so an invited API in read-only mode refuses exactly what it refused before.
No admin route is ever served in read-only mode.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PUBLIC_ROUTES = frozenset({"/health", "/ready"})
READ_ONLY_ROUTES = frozenset(
    {
        "/me",
        "/me/receipts",
        "/receipts/{receipt_id}",
        "/receipts/{receipt_id}/artifacts/{version_id}",
        # Read access only: the invitation half needs read-write (hosted/public_requests.py).
        "/public-requests/{ref}",
        "/investigations/{investigation_id}",
        "/investigations/{investigation_id}/corrections",
        "/investigations/{investigation_id}/corrections/{correction_id}",
        "/investigations/{investigation_id}/evidence-requests",
        "/investigations/{investigation_id}/versions",
        "/investigations/{investigation_id}/versions/{version_record_id}",
        "/investigations/{investigation_id}/versions/{version_record_id}/evidence-requests",
        "/investigations/{investigation_id}/versions/{version_record_id}"
        "/artifacts/{artifact_version_id}",
    }
)
# Not in READ_ONLY_ROUTES on purpose: /investigations/{id}/recipients is a read, but it only
# serves to pick who to invite, and it lists participants.
OPEN_READ_ONLY_ROUTES = frozenset(
    {
        "/investigations",
        "/investigations/{investigation_id}/comments",
        "/me/follows",
        "/me/activity",
        "/me/moderation-requests",
    }
)
CLOSED = (503, "Hosted access is closed")
READ_ONLY = (403, "Hosted access is read-only")

# Row locks (FOR SHARE) need UPDATE on one column. These key columns can never change (fixed-key
# triggers in migration 0009), so UPDATE on them is good for locking and nothing else.
LOCK_ONLY_COLUMNS = frozenset(
    {
        ("investigations", "id"),
        ("principals", "id"),
        ("principal_permissions", "id"),
        ("principal_identities", "subject"),
    }
)


def allowed_routes(mode: str, participation: str = "invited") -> frozenset[str] | None:
    """None: every installed route."""
    if mode == "read_write":
        return None
    if mode == "read_only":
        if participation == "open":
            return PUBLIC_ROUTES | READ_ONLY_ROUTES | OPEN_READ_ONLY_ROUTES
        return PUBLIC_ROUTES | READ_ONLY_ROUTES
    return PUBLIC_ROUTES


def listed(templates: frozenset[str], path: str) -> bool:
    """``path`` fills one of the templates: same segments, a non-empty value for each {name}.
    Compared by hand instead of asking the router, so it doesn't depend on how FastAPI stores
    its routes, and a path the router would never reach is simply refused."""
    got = path.split("/")
    for template in templates:
        want = template.split("/")
        if len(want) == len(got) and all(
            w == g or (w.startswith("{") and w.endswith("}") and g != "")
            for w, g in zip(want, got, strict=True)
        ):
            return True
    return False


def install(app: FastAPI, mode: str, participation: str = "invited") -> None:
    allowed = allowed_routes(mode, participation)
    if allowed is None:
        return
    status, detail = CLOSED if mode == "closed" else READ_ONLY

    @app.middleware("http")
    async def hosted_access_mode(request: Request, call_next):
        if request.method == "GET" and listed(allowed, request.scope["path"]):
            return await call_next(request)
        return JSONResponse(
            status_code=status, content={"detail": detail}, headers={"Cache-Control": "no-store"}
        )


def writable_tables(conn) -> list[str]:
    """Tables of the current schema this login could change: insert, delete, truncate, or update
    a column that is not a lock-only key. Ownership and superuser show up here too."""
    rows = conn.execute(
        """SELECT c.relname,
                  has_table_privilege(c.oid, 'INSERT') OR has_table_privilege(c.oid, 'DELETE')
                      OR has_table_privilege(c.oid, 'TRUNCATE') AS changes_rows,
                  ARRAY(SELECT a.attname::text FROM pg_attribute a
                        WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                          AND has_column_privilege(c.oid, a.attnum, 'UPDATE')) AS updatable
           FROM pg_class c
           WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
             AND c.relkind IN ('r', 'p')"""
    ).fetchall()
    return sorted(
        row["relname"]
        for row in rows
        if row["changes_rows"]
        or any((row["relname"], column) not in LOCK_ONLY_COLUMNS for column in row["updatable"])
    )


def executable_definer_functions(conn) -> list[str]:
    """SECURITY DEFINER functions this login could execute, in any schema it can reach. Such a
    function writes with its owner's rights, so being able to call it is a way to write.

    Checked for every role the login is a member of, not only through inherited privileges: a
    membership without INHERIT can still SET ROLE and call the function. PUBLIC's EXECUTE shows
    up through the login itself."""
    rows = conn.execute(
        """SELECT DISTINCT p.oid::regprocedure::text AS name
           FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
           JOIN pg_roles r ON pg_has_role(current_user, r.oid, 'MEMBER')
           WHERE p.prosecdef
             AND has_schema_privilege(r.oid, n.oid, 'USAGE')
             AND has_function_privilege(r.oid, p.oid, 'EXECUTE')"""
    ).fetchall()
    return sorted(row["name"] for row in rows)


def check_login(conn, settings) -> str | None:
    """The problem with this connection's login for the configured mode, or None."""
    if settings.hosted_access_mode != "read_only":
        return None
    writable = writable_tables(conn) + executable_definer_functions(conn)
    if writable:
        return f"read-only mode needs a database login that cannot write ({', '.join(writable)})"
    return None
