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


def work(settings):
    while True:
        if not asyncio.run(worker.run_once(settings)):
            time.sleep(0.2)


if __name__ == "__main__":
    mode = sys.argv[3]
    command.upgrade(Config("alembic.ini"), "head")
    with login_roles(os.environ["DATABASE_URL"]) as roles:
        ops = hosted_settings(database_url=roles["civiscope_operator"])
        runtime = hosted_settings(database_url=roles["civiscope_runtime"])
        field = os.environ.get("REHEARSAL_API_WRITES_FIELD")
        if mode == "read-only" and not field:
            raise ValueError("Point REHEARSAL_API_WRITES_FIELD at the frozen API's write gate")
        if field:
            if field not in type(runtime).model_fields:
                raise ValueError("The write gate is not present in this API checkout")
            runtime = runtime.model_copy(update={field: mode == "synthetic-write"})
        if mode == "read-only":
            runtime = runtime.model_copy(update={"hosted_source_profiles": ()})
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
        (scratch / "tokens.json").write_text(json.dumps(tokens))
        if mode == "synthetic-write":
            threading.Thread(target=work, args=(runtime,), daemon=True).start()
        uvicorn.run(
            create_app(runtime),
            host="127.0.0.1",
            port=int(sys.argv[2]),
            access_log=False,
            ssl_keyfile=str(scratch / "key.pem"),
            ssl_certfile=str(scratch / "cert.pem"),
        )
