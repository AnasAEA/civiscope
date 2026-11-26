"""Other people appear only as ``{"handle": "citizen-..."}``, never as a principal ID.

Every principal of an open database has a handle: ``register_citizen`` creates it, and the
operator's ``bind`` does in an open database. A missing one is a broken database, so the answer
is 503 rather than an empty or made-up handle.
"""

from collections.abc import Iterable
from uuid import UUID

from civiscope_api.review.store import ReviewError


def handles(conn, principal_ids: Iterable[UUID]) -> dict[UUID, str]:
    wanted = set(principal_ids)
    if not wanted:
        return {}
    rows = conn.execute(
        "SELECT principal_id, handle FROM principal_handles WHERE principal_id = ANY(%s)",
        (list(wanted),),
    ).fetchall()
    found = {row["principal_id"]: row["handle"] for row in rows}
    if set(found) != wanted:
        raise ReviewError(503, "Stored account failed validation")
    return found


def author(conn, principal_id: UUID) -> dict[str, str]:
    """The public shape of one person, for a response field like ``author`` or ``created_by``."""
    return {"handle": handles(conn, [principal_id])[principal_id]}
