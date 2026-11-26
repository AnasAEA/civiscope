"""Package 1: the caller's own account (citizen-platform-api.md, "Account").

    POST /me/registration    201 new account, 200 identity already registered
    GET  /me                 active and suspended accounts
    POST /me/sessions/revoke 204, allowed while suspended
    POST /me/close           204, sign-in in the last 5 minutes

The token checks (provider, verified e-mail, the Firebase account record) already ran in the
gate, before this module opens a connection. The account changes go through the 0011
functions, which lock the account themselves: so ``revoke`` and ``close`` load the caller with
``lock=False`` (policy.py, LOCK ORDER).
"""

import time
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Response
from pydantic import BaseModel, ConfigDict, Field

from civiscope_api import checkpoint_store
from civiscope_api.citizen import controls, limits, policy
from civiscope_api.citizen.handles import handles
from civiscope_api.citizen.policy import CitizenCaller
from civiscope_api.hosted import admission
from civiscope_api.hosted.routes import Work, work_of
from civiscope_api.review.store import ReviewError

TERMS_PATTERN = r"^[A-Za-z0-9._-]{1,40}$"


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms_version: str = Field(pattern=TERMS_PATTERN)
    locale: Literal["fr", "en"]


class Registered(BaseModel):
    principal_id: UUID
    handle: str


class Restriction(BaseModel):
    kind: Literal["suspended"]
    reason_code: str
    ends_at: datetime | None


class Limit(BaseModel):
    used: int
    limit: int
    resets_at: datetime | None


class Collection(BaseModel):
    collection_id: str
    work: Work


class Account(BaseModel):
    principal_id: UUID
    handle: str
    # None for an account the operator enrolled (the first administrators): they never went
    # through registration, so they have no citizen profile.
    locale: Literal["fr", "en"] | None
    account_type: Literal["citizen", "administrator"]
    admin_permissions: list[str]
    status: Literal["active", "suspended"]
    restriction: Restriction | None
    trust: Literal["new", "standard"]
    access_mode: Literal["read_only", "read_write"]
    stage: Literal["rehearsal", "release"]
    controls: dict[str, bool]
    limits: dict[str, Limit]
    collections: list[Collection]


class Closing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: Literal["close"]


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def require_session_age(caller: CitizenCaller) -> None:
    """``load`` checks it on every other route. Registration has no account to load yet."""
    if time.time() - caller.identity.auth_time > caller.settings.hosted_max_session_age_seconds:
        raise ReviewError(401, "Valid sign-in required")


def call(conn, query: str, params: tuple) -> dict | None:
    """One 0011 function, with its CV0xx errors turned into the API's answers."""
    try:
        return conn.execute(query, params).fetchone()
    except psycopg.Error as error:
        answer = policy.function_error(error)
        if answer is None:
            raise
        raise answer from None


def suspension(conn, principal_id: UUID) -> dict | None:
    """The suspension in force, the one that lasts longest if there are several."""
    return conn.execute(
        """SELECT kind, reason_code, ends_at FROM account_restrictions
           WHERE principal_id = %s AND kind = 'suspended' AND lifted_at IS NULL
             AND (ends_at IS NULL OR ends_at > now())
           ORDER BY ends_at DESC NULLS FIRST, created_at DESC LIMIT 1""",
        (principal_id,),
    ).fetchone()


def register(conn, settings, caller: CitizenCaller, body: Registration) -> dict:
    """Admission lock first, like every write. A replay (identity already there) skips the
    pause, the terms and the hourly rate: the person already has an account, and a retry of a
    registration that went through must get the same answer. ``register_citizen`` itself
    decides, under its own lock, when two first registrations of one UID race."""
    identity = caller.identity
    admission.lock(conn)
    known = conn.execute(
        "SELECT 1 FROM principal_identities WHERE issuer = %s AND subject = %s",
        (identity.issuer, identity.subject),
    ).fetchone()
    if known is None:
        controls.require_enabled(conn, settings, "registration")
        if body.terms_version != settings.hosted_terms_version:
            raise ReviewError(409, "Terms changed")
        try:
            limits.admit_registration(conn, settings)
        except admission.AdmissionRefused:
            raise ReviewError(429, admission.REFUSED_DETAIL) from None
    return call(
        conn,
        "SELECT * FROM register_citizen(%s, %s, %s, %s)",
        (identity.issuer, identity.subject, body.terms_version, body.locale),
    )


def account(conn, settings, caller: CitizenCaller) -> Account:
    principal = caller.load(conn, False, allow_suspended=True)
    principal_id = principal["id"]
    profile = conn.execute(
        "SELECT locale FROM citizen_profiles WHERE principal_id = %s", (principal_id,)
    ).fetchone()
    permissions = sorted(policy.admin_permissions(conn, principal_id))
    restriction = suspension(conn, principal_id) if principal["suspended"] else None
    mode = settings.hosted_access_mode
    return Account(
        principal_id=principal_id,
        handle=handles(conn, [principal_id])[principal_id],
        locale=profile["locale"] if profile else None,
        account_type="administrator" if permissions else "citizen",
        admin_permissions=permissions,
        status="suspended" if principal["suspended"] else "active",
        restriction=Restriction(**restriction) if restriction else None,
        trust=policy.trust(principal),
        access_mode=mode,
        stage=settings.hosted_release_stage,
        controls=controls.controls(conn),
        limits={
            kind: Limit(used=usage.used, limit=usage.limit, resets_at=usage.resets_at)
            for kind, usage in limits.usage(conn, settings, principal).items()
        },
        # Where a new investigation can start: the profiles this deployment collects with.
        # Nothing in read-only mode, which collects nothing.
        collections=[
            Collection(collection_id=name, work=work_of(name))
            for name in (settings.hosted_source_profiles if mode == "read_write" else ())
        ],
    )


def revoke(conn, caller: CitizenCaller) -> None:
    """Suspended accounts too: a stolen session must stop."""
    caller.load(conn, False, allow_suspended=True)
    identity = caller.identity
    call(conn, "SELECT revoke_own_sessions(%s, %s)", (identity.issuer, identity.subject))


def close(conn, caller: CitizenCaller) -> None:
    """The cheap refusals first, so nobody reauthenticates only to hear that the operator has to
    do it. The function checks everything again under its locks."""
    principal = caller.load(conn, False)
    if principal["enrollment"] != "self_service" or policy.holds_admin_grant(conn, principal["id"]):
        raise ReviewError(403, "Account closure needs the operator")
    policy.require_recent_sign_in(caller.identity, policy.CLOSE_SIGN_IN_SECONDS)
    identity = caller.identity
    call(conn, "SELECT close_citizen_account(%s, %s)", (identity.issuer, identity.subject))


def install(app: FastAPI, settings, caller_dependency) -> None:
    """Install this package's routes. Called only with HOSTED_PARTICIPATION=open."""
    Caller = Annotated[CitizenCaller, Depends(caller_dependency)]
    router = APIRouter()

    @router.post("/me/registration", status_code=201)
    def registration(body: Registration, caller: Caller, response: Response) -> Registered:
        require_session_age(caller)
        with checkpoint_store.connection(settings) as conn:
            row = register(conn, settings, caller, body)
        no_store(response)
        if not row["created"]:
            response.status_code = 200
        return Registered(
            principal_id=row["registered_principal_id"], handle=row["registered_handle"]
        )

    @router.get("/me")
    def me(caller: Caller, response: Response) -> Account:
        with checkpoint_store.connection(settings) as conn:
            answer = account(conn, settings, caller)
        no_store(response)
        return answer

    @router.post("/me/sessions/revoke", status_code=204)
    def revoke_sessions(caller: Caller) -> Response:
        with checkpoint_store.connection(settings) as conn:
            revoke(conn, caller)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    @router.post("/me/close", status_code=204)
    def close_account(body: Closing, caller: Caller) -> Response:
        with checkpoint_store.connection(settings) as conn:
            close(conn, caller)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    app.include_router(router)
