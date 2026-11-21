"""Provision the first report and scoped principals in a fresh local fixture database."""

import argparse
import json
import os
from ipaddress import ip_address
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import COLLECTION_ID, is_seed
from civiscope_api.contracts import ReportSubmission
from civiscope_api.receipts import token_digest
from civiscope_api.settings import REPO_ROOT, Settings, get_settings

SEED_URL = "http://eco-lanceur.example/scandale_boue_bleue.html"
GRANTS = {
    "reporter": (),
    "contributor": (),
    "manager": ("investigation:read", "invitation:manage"),
    "reviewer": ("investigation:read", "correction:write"),
    "independent_reviewer": (),
}


def _check_local(settings: Settings) -> None:
    if (
        not settings.checkpoint_enabled
        or not settings.development_identity_enabled
        or settings.checkpoint_environment not in ("development", "test")
        or settings.receipt_signing_key is None
    ):
        raise ValueError("Bootstrap requires explicitly enabled local development/test identity")
    hosts = settings.database_url.hosts()
    # Require a numeric loopback target with no libpq host/address override in the query string.
    if (
        len(hosts) != 1
        or not ip_address((hosts[0]["host"] or "").strip("[]")).is_loopback
        or {key for key, _ in settings.database_url.query_params()}
        & {"host", "hostaddr", "service"}
    ):
        raise ValueError("Bootstrap requires a numeric loopback database address")
    if not is_seed(SEED_URL):
        raise ValueError("The local review fixture seed is not registered")


def provision(settings: Settings, bundle_path: Path) -> None:
    _check_local(settings)
    bundle_path = bundle_path.expanduser()
    if bundle_path.resolve().is_relative_to(REPO_ROOT):
        raise ValueError("Keep the local credential bundle outside the checkout")
    if bundle_path.parent.stat().st_mode & 0o077:
        raise ValueError("Credential bundle directory must be private (0700)")
    fd = os.open(bundle_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w") as bundle, checkpoint_store.connection(settings) as conn:
            tables = (
                "reports",
                "principals",
                "investigations",
                "contributions",
                "investigation_jobs",
                "receipts",
                "artifact_versions",
                "run_artifacts",
                "principal_permissions",
                "invitation_capabilities",
                "corrections",
                "machine_versions",
            )
            # API/worker credentials have no bootstrap privileges.
            conn.execute("LOCK TABLE " + ", ".join(tables) + " IN ACCESS EXCLUSIVE MODE")
            if conn.execute(
                "SELECT "
                + " OR ".join(f"EXISTS (SELECT 1 FROM {table})" for table in tables)
                + " AS occupied"
            ).fetchone()["occupied"]:
                raise ValueError("Bootstrap requires a fresh, empty fixture schema")
            actors = {name: (uuid4(), "prn_" + token_urlsafe(32)) for name in GRANTS}
            conn.cursor().executemany(
                """INSERT INTO principals (id, kind, credential_digest, identity_verified)
                   VALUES (%s, 'human', %s, true)""",
                [(actor_id, token_digest(secret)) for actor_id, secret in actors.values()],
            )
            report = ReportSubmission(
                collection_id=COLLECTION_ID,
                submitted_url=SEED_URL,
                contributor={"session_ref": "local-fixture-reporter"},
                idempotency_key=str(uuid4()),
            )
            receipt = checkpoint_store.intake(
                conn,
                report,
                settings.receipt_signing_key.get_secret_value(),
                attribution=checkpoint_store.BootstrapAttribution(
                    actors["reporter"][0], actors["manager"][0]
                ),
            )
            investigation_id = conn.execute(
                "SELECT report_id FROM receipts WHERE id = %s", (receipt.receipt_id,)
            ).fetchone()["report_id"]
            conn.cursor().executemany(
                """INSERT INTO principal_permissions
                       (id, principal_id, permission, investigation_id)
                   VALUES (%s, %s, %s, %s)""",
                [
                    (uuid4(), actors[name][0], permission, investigation_id)
                    for name, grants in GRANTS.items()
                    for permission in grants
                ],
            )
            json.dump(
                {
                    "investigation_id": str(investigation_id),
                    "receipt": receipt.model_dump(mode="json"),
                    "principals": {
                        name: {"id": str(actor_id), "credential": secret}
                        for name, (actor_id, secret) in actors.items()
                    },
                },
                bundle,
                indent=2,
            )
            bundle.flush()
            os.fsync(bundle.fileno())
    except BaseException:
        bundle_path.unlink()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up the private local review fixture")
    parser.add_argument("bundle", type=Path)
    provision(get_settings(), parser.parse_args().bundle)


if __name__ == "__main__":
    main()
