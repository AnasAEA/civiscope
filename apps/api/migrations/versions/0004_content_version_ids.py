"""Re-derive stored machine_version_id values from the full content of each version.

Version IDs used to cover artifact versions and relationship IDs only, so a changed span or score
kept the same ID. They now cover every relationship's content. The stored findings do not change;
only their ID is recomputed, so receipts written before this change still pass the integrity check.

Both derivations are copied here on purpose: a migration must keep working when the application
code changes again.
"""

import hashlib
import json

from alembic import op
from sqlalchemy import text

revision = "0004_content_version_ids"
down_revision = "0003_machine_investigation"
branch_labels = None
depends_on = None


def _digest(prefix: str, material: str) -> str:
    return f"{prefix}_{hashlib.sha256(material.encode('utf-8')).hexdigest()[:32]}"


def _fingerprint(prefix: str, value: object) -> str:
    material = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return _digest(prefix, material)


def _relationship_fingerprint(relationship: dict) -> str:
    payload = dict(relationship)
    if "score" in payload:
        payload["score"] = repr(float(payload["score"]) + 0.0)
    return _fingerprint("relc", payload)


def _chronology_entry(entry: dict) -> str:
    material = [entry["version_id"], entry.get("title"), entry.get("declared_published_at")]
    return json.dumps(
        material, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_version_id(version: dict) -> str:
    return _fingerprint(
        "mv",
        {
            "investigation_id": version["investigation_id"],
            "artifact_versions": sorted(a["version_id"] for a in version["artifacts"]),
            "relationships": sorted(_relationship_fingerprint(r) for r in version["relationships"]),
            "methods": sorted([m["name"], m["version"]] for m in version["methods"]),
            "run_status": version["run_status"],
            "stop_reason": version["stop_reason"],
            "coverage_limitations": sorted(
                [c["code"], c["detail"]] for c in version["coverage_limitations"]
            ),
            "analysis_limitations": sorted(version["analysis_limitations"]),
            "suppressed_by_correction": sorted(version["suppressed_by_correction"]),
            "chronology": sorted(_chronology_entry(e) for e in version["chronology"]),
        },
    )


def legacy_version_id(version: dict) -> str:
    def relationship_id(r: dict) -> str:
        parts = (
            r["source_version_id"],
            r["target_version_id"],
            r["relationship_type"],
            r["method"]["name"],
            r["method"]["version"],
        )
        return _digest("rel", "\x1f".join(parts))

    parts = (
        version["investigation_id"],
        *sorted(a["version_id"] for a in version["artifacts"]),
        "|",
        *sorted(relationship_id(r) for r in version["relationships"]),
    )
    return _digest("mv", "\x1f".join(parts))


def _rewrite(derive) -> None:
    connection = op.get_bind()
    rows = connection.execute(
        text("SELECT id, investigation FROM investigation_jobs WHERE investigation IS NOT NULL")
    ).fetchall()
    for job_id, version in rows:
        version_id = derive(version)
        version["machine_version_id"] = version_id
        connection.execute(
            text(
                "UPDATE investigation_jobs SET machine_version_id = :version_id, "
                "investigation = CAST(:investigation AS jsonb) WHERE id = :id"
            ),
            {"version_id": version_id, "investigation": json.dumps(version), "id": job_id},
        )


def upgrade() -> None:
    _rewrite(content_version_id)


def downgrade() -> None:
    _rewrite(legacy_version_id)
