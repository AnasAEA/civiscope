import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from civiscope_api import hosted_identity, worker
from civiscope_api.acquisition.govuk import GOVUK_PILOT_SEED
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import operator
from civiscope_api.main import create_app
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from test_hosted_api_integration import (
    AUDIENCE,
    ISSUER,
    PROJECT,
    WORKLOAD_SUBJECT,
    hosted_run,
    login_roles,
)
from test_hosted_config import hosted_settings

scratch = Path(sys.argv[1])
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pem = key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
)
signer = crypt.RSASigner.from_string(pem)
public = key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
)
certs = [public]


def sign(claims):
    now = int(time.time())
    return jwt.encode(signer, dict(claims, iat=now, exp=now + 900)).decode()


def google(token, request, audience):
    claims = jwt.decode(token, certs, audience=audience)
    if claims["iss"] != "https://accounts.google.com":
        raise ValueError("wrong provider")
    return claims


def firebase(token, *, app, check_revoked, clock_skew_seconds):
    assert check_revoked is True
    return jwt.decode(token, certs, audience=PROJECT)


hosted_identity.verify_oauth2_token = google
hosted_identity.auth.verify_id_token = firebase


async def collect(request, settings, **unused):
    if request.seed_url.endswith("rehearsal-unavailable"):
        raise RuntimeError("offline rehearsal failure")
    return hosted_run(request.run_id, request.investigation_id).model_copy(
        update={"request": request}
    )


worker.collect_hosted = collect


def union_for(settings, job):
    # Let the browser observe the persisted pending state before releasing reassembly.
    deadline = time.monotonic() + 45
    while (scratch / "hold-reassembly").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    return assemble_inputs(settings, job)


assemble_inputs = worker.checkpoint_store.union_for


def work(settings):
    while True:
        if not asyncio.run(worker.run_once(settings)):
            time.sleep(0.2)


if __name__ == "__main__":
    mode = sys.argv[3]
    command.upgrade(Config("alembic.ini"), "head")
    with login_roles(os.environ["DATABASE_URL"]) as roles:
        ops = hosted_settings(database_url=roles["civiscope_operator"])
        read_only = mode == "read-only"
        login = "civiscope_read_only" if read_only else "civiscope_runtime"
        runtime = hosted_settings(database_url=roles[login]).model_copy(
            update={"hosted_access_mode": "read_only" if read_only else "read_write"}
        )
        if read_only:
            runtime = runtime.model_copy(
                update={"hosted_source_profiles": (), "receipt_signing_key": None}
            )
        with connection(ops, environment_check=False) as conn:
            operator.mark_hosted(conn)
            for subject, grants in {
                "alice": ["report:create", "investigation:read"],
                "bob": ["report:create"],
                "manager": ["investigation:read", "invitation:manage"],
                "reviewer": ["investigation:read", "correction:write"],
            }.items():
                principal = operator.bind(conn, ISSUER, subject, subject, verified=True)
                for grant in grants:
                    operator.grant(conn, principal, grant, collection_id="govuk-news")
        tokens = {}
        for subject in ("alice", "bob", "manager", "reviewer", "unenrolled"):
            tokens[subject] = sign(
                {
                    "sub": subject,
                    "iss": ISSUER,
                    "aud": PROJECT,
                    "auth_time": int(time.time()),
                    "firebase": {"sign_in_provider": "google.com"},
                    "email_verified": True,
                }
            )
        tokens["workload"] = sign(
            {"sub": WORKLOAD_SUBJECT, "iss": "https://accounts.google.com", "aud": AUDIENCE}
        )
        tokens["seed"] = GOVUK_PILOT_SEED
        if read_only:
            # Produce the read-only fixtures through a separate disposable writer.
            writer = hosted_settings(database_url=roles["civiscope_runtime"]).model_copy(
                update={"hosted_access_mode": "read_write"}
            )
            with TestClient(create_app(writer)) as client:
                response = client.post(
                    "/reports",
                    headers={
                        "Authorization": f"Bearer {tokens['alice']}",
                        "X-Civiscope-Workload-Authorization": f"Bearer {tokens['workload']}",
                    },
                    json={
                        "collection_id": "govuk-news",
                        "submitted_url": GOVUK_PILOT_SEED,
                        "contributor": {"session_ref": "read-only-rehearsal"},
                        "idempotency_key": "read-only-rehearsal",
                    },
                )
                if response.status_code != 202:
                    raise RuntimeError("Could not produce a private receipt for the read-only run")
                for _ in range(2):
                    if not asyncio.run(worker.run_once(writer)):
                        raise RuntimeError("The rehearsal worker found no work")
                worker._ANALYSIS.stop()
        (scratch / "tokens.json").write_text(json.dumps(tokens))
        if mode == "synthetic-write":
            worker.checkpoint_store.union_for = union_for
            threading.Thread(target=work, args=(runtime,), daemon=True).start()
        uvicorn.run(
            create_app(runtime),
            host="127.0.0.1",
            port=int(sys.argv[2]),
            access_log=False,
            ssl_keyfile=str(scratch / "key.pem"),
            ssl_certfile=str(scratch / "cert.pem"),
        )
