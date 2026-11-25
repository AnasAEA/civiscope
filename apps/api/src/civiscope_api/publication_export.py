"""Project explicitly approved investigation records into a public catalog."""

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from civiscope_api.checkpoint_corpus import family_for_seed, load_corpus
from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion

MAX_CATALOG_BYTES = 512 * 1024
FICTIONAL_SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
Text120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
RequestId = Annotated[str, StringConstraints(pattern=r"^erq_[0-9a-f]{32}$")]
LIMITATIONS = {
    "bounded_scope": "Collection was limited to the approved publisher, paths and depth.",
    "out_of_policy_links": "Some links fell outside the approved source scope and were skipped.",
    "budget_exhausted": "The collection reached its budget. More related pages may exist.",
    "fetch_failures": "Some eligible pages could not be retrieved.",
    "extraction_failures": "Text could not be extracted from every retrieved page.",
    "discovery_unavailable": "A discovery source was unavailable.",
    "missing_dates": "Some documents had no reliable declared publication date.",
    "relevance_filter": "The discovery filter skipped pages with low vocabulary overlap.",
    "trace_truncated": "The discovery record reached its storage limit.",
}


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class PublicationRefusal(ValueError):
    """A fixed refusal message safe to show to an operator."""


class CorrectionApproval(Approval):
    event_id: UUID
    note: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=260)]
        | None
    ) = None


class VersionApproval(Approval):
    record_id: UUID
    source_urls: list[str] = Field(min_length=1, max_length=32)
    relationship_ids: list[str] = Field(max_length=128)
    corrections: list[CorrectionApproval] = Field(default_factory=list, max_length=32)
    request_ids: list[RequestId] = Field(default_factory=list, max_length=25)


class InvestigationApproval(Approval):
    slug: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
    title: Text120
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=460)]
    versions: list[VersionApproval] = Field(min_length=1, max_length=20)


class CatalogApproval(Approval):
    investigations: list[InvestigationApproval] = Field(max_length=24)


def govuk_source(url: str) -> bool:
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc == "www.gov.uk"
        and parts.path.startswith("/government/")
        and not (parts.query or parts.fragment)
    )


def request_projection(
    payload, row, allowed: set[str], approved: list[str], refs: dict[str, str] | None = None
):
    """Project reviewed API output, keeping retrieval gaps and candidate evidence separate.

    ``refs`` maps a request ID to its published ``prq_`` reference. Only approved items get one,
    so a reference is never published for a request outside this version's approved set.
    """
    if not approved:
        return None
    refs = refs or {}
    if (
        not isinstance(payload, dict)
        or payload.get("contract") != "evidence-request-1"
        or payload.get("generated_by") != "machine"
        or payload.get("rules") != {"name": "civiscope-evidence-rules", "version": "1"}
        or payload.get("state") != "available"
        or payload.get("version_record_id") != str(row["id"])
        or payload.get("investigation_id") != str(row["investigation_id"])
        or payload.get("machine_version_id") != row["machine_version_id"]
    ):
        raise PublicationRefusal(
            "approved requests require the matching evidence-request-1 response"
        )
    items = {item["request_id"]: item for item in payload["requests"]}
    requests = []
    for request_id in approved:
        request = items.get(request_id)
        if request is None or (request["target"] is not None and not request["target"]["url"]):
            raise PublicationRefusal("an approved request is missing or its target is withheld")
        references = {
            item["artifact_version_id"]
            for item in request["references"]
            if item["artifact_version_id"] in allowed
        }
        candidates = {
            item["artifact_version_id"]
            for item in request["candidate"]["items"]
            if item["collection"] == "stored" and item["artifact_version_id"] in allowed
        }
        if not references:
            raise PublicationRefusal("an approved request needs a published evidence reference")
        if request["gap"]["state"] == "resolved" and not any(
            item["role"] == "resolving_page" and item["artifact_version_id"] in allowed
            for item in request["references"]
        ):
            raise PublicationRefusal("a resolved request needs its published resolving source")
        item = {
            "kind": request["kind"],
            "gap": request["gap"]["state"],
            "sources": sorted(references),
            "candidates": sorted(candidates),
        }
        if request_id in refs:
            item["ref"] = refs[request_id]
        requests.append(item)
    return {"contract": "evidence-request-1", "items": requests}


def correction_projection(conn, row, approved: list[CorrectionApproval]):
    corrections = []
    active = set(row["active_corrections"] or ())
    prior_active = set(row["previous_corrections"] or ())
    for entry in approved:
        correction = conn.execute(
            """
            SELECT c.action, c.created_at, c.prior_correction_id, target.sequence
              FROM corrections c
              JOIN machine_versions target
                ON target.version_record_id = c.target_version_record_id
               AND target.investigation_id = c.investigation_id
             WHERE c.id = %s AND c.investigation_id = %s AND c.created_at <= %s
            """,
            (entry.event_id, row["investigation_id"], row["created_at"]),
        ).fetchone()
        if not correction:
            raise PublicationRefusal(
                "approved correction does not belong to this version's history"
            )
        included = str(entry.event_id) in active
        if correction["action"] == "withdraw":
            previous = str(correction["prior_correction_id"])
            included = previous in prior_active and previous not in active
        projected = {
            "action": correction["action"],
            "state": "included" if included else "recorded",
            "at": correction["created_at"].isoformat(),
            "target": correction["sequence"],
        }
        if entry.note is not None:
            projected["note"] = entry.note
        corrections.append(projected)
    return corrections


def published_refs(conn, row, approval: VersionApproval) -> dict[str, str]:
    """Live public references of this version's approved requests, read in the export's own
    read-only transaction. The export never creates one: the operator tool does."""
    if not approval.request_ids:
        return {}
    return {
        ref["evidence_request_id"]: ref["ref"]
        for ref in conn.execute(
            """SELECT evidence_request_id, ref FROM public_request_refs
               WHERE investigation_id = %s AND evidence_request_id = ANY(%s)
                 AND withdrawn_at IS NULL""",
            (row["investigation_id"], approval.request_ids),
        )
    }


def project_version(conn, row, approval: VersionApproval, requests, *, fictional: bool = False):
    version = MachineInvestigationVersion.model_validate(row["version"])
    run = InvestigationRunResult.model_validate(row["result"])
    policy = run.request.source_policy
    fixture_urls = set()
    if fictional:
        family = family_for_seed(FICTIONAL_SEED)
        if family is None:
            raise PublicationRefusal("the fictional training family is unavailable")
        fixture = load_corpus(family)
        if (
            fixture.split != "train"
            or run.connector.value != "fixture"
            or policy != fixture.policy.ref
        ):
            raise PublicationRefusal("the showcase requires the registered fictional training run")
        fixture_urls = {doc.url for doc in fixture.documents}
    elif run.connector.value != "public" or policy.policy_id not in (
        "govuk-news",
        "govuk-drought-demo",
    ):
        raise PublicationRefusal("record is outside the approved public-source publication profile")
    if (
        version.machine_version_id != row["machine_version_id"]
        or version.investigation_id != str(row["investigation_id"])
        or version.run_id != run.run_id
        or version.run_status.value not in ("complete", "partial")
    ):
        raise PublicationRefusal("record is outside the approved public-source publication profile")

    stored = {artifact.version_id: artifact for artifact in run.artifacts}
    references = {ref.version_id: ref for ref in version.artifacts}
    urls = set(approval.source_urls)
    selected = {
        key: artifact
        for key, artifact in stored.items()
        if artifact.source_url in urls and key in references
    }
    if {a.source_url for a in selected.values()} != urls:
        raise PublicationRefusal("approved source URLs must belong to the actual publication")
    sources = []
    for key, artifact in selected.items():
        ref = references[key]
        if (
            artifact.source_url != ref.source_url
            or artifact.text_digest != ref.text_digest
            or artifact.provenance.connector != run.connector
            or (fictional and artifact.source_url not in fixture_urls)
            or (not fictional and not govuk_source(artifact.source_url))
        ):
            raise PublicationRefusal("approved source failed provenance validation")
        declared = artifact.declared_published_at
        policy = artifact.provenance.source_policy
        sources.append(
            {
                "id": key,
                "url": artifact.source_url,
                "title": artifact.title
                or ("Fictional document" if fictional else "GOV.UK document"),
                "publisher": (
                    "Fictional training source"
                    if fictional
                    else (
                        "Environment Agency"
                        if policy.policy_id == "govuk-drought-demo"
                        else "GOV.UK"
                    )
                ),
                "collected_at": artifact.provenance.collected_at.isoformat(),
                "declared_at": declared.parsed.isoformat()
                if declared and declared.parsed
                else None,
                "policy": f"{policy.policy_id}@{policy.version}",
                "discovery": artifact.provenance.discovery_method.value,
                "text_digest": artifact.text_digest,
            }
        )

    relationships = []
    approved = set(approval.relationship_ids)
    for item in version.relationships:
        if item.relationship_id not in approved:
            continue
        if not {item.source_version_id, item.target_version_id} <= selected.keys():
            raise PublicationRefusal("approved relationship has an unapproved endpoint")
        citations = []
        for span in item.supporting_spans:
            artifact = selected.get(span.artifact_version_id)
            if artifact is None or artifact.text[span.start : span.end] != span.quote:
                raise PublicationRefusal("approved quotation does not match the stored evidence")
            citations.append(
                {
                    "source": span.artifact_version_id,
                    "start": span.start,
                    "end": span.end,
                    "quote": span.quote,
                }
            )
        relationships.append(
            {
                "id": item.relationship_id,
                "from": item.source_version_id,
                "to": item.target_version_id,
                "kind": item.relationship_type.value,
                "basis": item.basis,
                "method": f"{item.method.name} ({item.method.version})",
                "citations": citations,
            }
        )
    if {item["id"] for item in relationships} != approved:
        raise PublicationRefusal("approved relationship is absent from this version")

    codes = {"bounded_scope", *(entry.code.value for entry in version.coverage_limitations)}
    return {
        "number": row["sequence"],
        "published_at": row["created_at"].isoformat(),
        "machine_id": version.machine_version_id,
        "status": version.run_status.value,
        "sources": sources,
        "relationships": relationships,
        "limitations": [detail for code, detail in LIMITATIONS.items() if code in codes],
        "corrections": correction_projection(conn, row, approval.corrections),
        # The fictional showcase never carries a public reference: the web contract refuses one.
        "requests": request_projection(
            requests,
            row,
            set(selected),
            approval.request_ids,
            {} if fictional else published_refs(conn, row, approval),
        ),
    }


def export_catalog(
    conn, approval: CatalogApproval, requests: dict, *, fictional: bool = False
) -> dict:
    """Read only explicitly selected publication records on the caller's read-only connection."""
    investigations = []
    seen_slugs = set()
    for item in approval.investigations:
        if item.slug in seen_slugs:
            raise PublicationRefusal("an investigation slug appears twice")
        seen_slugs.add(item.slug)
        versions = []
        investigation_id = None
        for approved in item.versions:
            row = conn.execute(
                """
                SELECT v.version_record_id AS id, v.investigation_id, v.sequence, v.created_at,
                       v.machine_version_id, v.version, j.result,
                       j.assembly_manifest->'active_correction_ids' AS active_corrections,
                       parent_job.assembly_manifest->'active_correction_ids' AS previous_corrections
                  FROM machine_versions v
                  JOIN investigation_jobs j
                    ON j.id = v.job_id AND j.investigation_id = v.investigation_id
                  LEFT JOIN machine_versions parent
                    ON parent.version_record_id = v.previous_version_record_id
                  LEFT JOIN investigation_jobs parent_job ON parent_job.id = parent.job_id
                 WHERE v.version_record_id = %s AND j.kind = 'reassemble'
                """,
                (approved.record_id,),
            ).fetchone()
            if not row or (
                investigation_id is not None and investigation_id != row["investigation_id"]
            ):
                raise PublicationRefusal(
                    "approved versions must be stored publications of one investigation"
                )
            if versions and row["sequence"] <= versions[-1]["number"]:
                raise PublicationRefusal("approved versions must be listed in increasing order")
            investigation_id = row["investigation_id"]
            versions.append(
                project_version(
                    conn, row, approved, requests.get(str(approved.record_id)), fictional=fictional
                )
            )
        investigations.append(
            {
                "slug": item.slug,
                "title": item.title,
                "question": item.question,
                "summary": item.summary,
                "versions": versions,
            }
        )
    if fictional:
        return {
            "contract": "civiscope-fictional-showcase-1",
            "material": "fictional",
            "investigations": investigations,
        }
    return {"contract": "civiscope-publication-1", "investigations": investigations}


def write_catalog(output: Path, catalog: dict) -> None:
    body = (json.dumps(catalog, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    if len(body) > MAX_CATALOG_BYTES:
        raise PublicationRefusal("the public catalog exceeds its size limit")
    with NamedTemporaryFile(dir=output.parent, mode="wb", delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(body)
            temp.close()
            temp_path.replace(output)
        finally:
            temp_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument(
        "--requests", type=Path, help="Reviewed API responses keyed by version record UUID"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--fictional-showcase", action="store_true", help="Export the local training case"
    )
    options = parser.parse_args()
    dsn = os.environ.get("CIVISCOPE_EXPORT_DATABASE_URL")
    if not dsn:
        parser.error("CIVISCOPE_EXPORT_DATABASE_URL is required")
    try:
        approval = CatalogApproval.model_validate_json(options.approval.read_bytes())
        requests = json.loads(options.requests.read_text()) if options.requests else {}
        with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            catalog = export_catalog(conn, approval, requests, fictional=options.fictional_showcase)
        write_catalog(options.output, catalog)
    except (ValidationError, KeyError, TypeError, ValueError, psycopg.Error, OSError) as error:
        if isinstance(error, PublicationRefusal):
            parser.exit(1, f"Export refused. {error}\n")
        parser.exit(1, f"Export refused ({type(error).__name__}).\n")


if __name__ == "__main__":
    main()
