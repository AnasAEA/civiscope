"""Project explicitly approved investigation records into a public catalog."""

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from civiscope_api.acquisition.external import is_public_external_url
from civiscope_api.checkpoint_corpus import family_for_seed, load_corpus
from civiscope_api.contracts import (
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.contracts.common import HttpUrlStr
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION
from civiscope_api.investigation.retrieval import NO_RETRIEVAL_LIMITATION
from civiscope_api.reassembly import ANCHOR_MISSING_LIMITATION
from civiscope_api.worker import (
    RETRIEVAL_PROCESS_LIMITATION,
    RETRIEVAL_SKIPPED_LIMITATION,
    RETRIEVAL_TIMEOUT_LIMITATION,
)

MAX_CATALOG_BYTES = 512 * 1024
# Rules versions whose reviewed responses can be exported. Version 2 changed roles and wording
# only; kinds, gap states, references, candidates and request IDs are read the same way.
EVIDENCE_RULES = (
    {"name": "civiscope-evidence-rules", "version": "1"},
    {"name": "civiscope-evidence-rules", "version": "2"},
)
FICTIONAL_SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
GOVUK_OGL_NAME = "Open Government Licence v3.0"
GOVUK_OGL_URL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
Text80 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Text120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
JurisdictionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)
]
RequestId = Annotated[str, StringConstraints(pattern=r"^erq_[0-9a-f]{32}$")]
SourceType = Literal[
    "institutional",
    "journalistic",
    "scientific",
    "open_data",
    "civil_society",
    "legal_record",
    "other",
]
RedistributionMode = Literal["excerpts_allowed", "link_only"]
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

# Explicit allowlist of user-facing analysis fallback limitations that may enter the public
# catalog. Arbitrary or unknown strings in ``version.analysis_limitations`` are never exported.
_SPECIFIC_ANALYSIS_LIMITATIONS: tuple[tuple[str, str], ...] = (
    (
        RETRIEVAL_TIMEOUT_LIMITATION,
        "Automated suggestion analysis timed out before finishing; only directly observed links "
        "and passages are shown for this version.",
    ),
    (
        RETRIEVAL_SKIPPED_LIMITATION,
        "Automated suggestion analysis was skipped because collection used most of the run's time "
        "budget; only directly observed links and passages are shown.",
    ),
    (
        RETRIEVAL_PROCESS_LIMITATION,
        "Automated suggestion analysis stopped unexpectedly and was discarded; only directly "
        "observed links and passages are shown.",
    ),
    (
        ANCHOR_MISSING_LIMITATION,
        "The investigation's seed page was not collected, so automated suggestion analysis did "
        "not run for this version.",
    ),
    (
        NO_RETRIEVAL_LIMITATION,
        "Automated suggestion analysis was disabled for this run; only directly observed links "
        "and passages are shown.",
    ),
)
_GENERIC_ANALYSIS_FAILURE_NOTE = (
    "Automated suggestion analysis could not complete for this version; only directly observed "
    "links and passages are shown."
)


def public_analysis_limitations(raw_limitations: tuple[str, ...] | list[str]) -> list[str]:
    """Project only allowlisted analysis degradation notices into safe public catalog text."""
    present = set(raw_limitations)
    projected = [
        public_text
        for source_text, public_text in _SPECIFIC_ANALYSIS_LIMITATIONS
        if source_text in present
    ]
    if not projected and RETRIEVAL_FAILED_LIMITATION in present:
        projected.append(_GENERIC_ANALYSIS_FAILURE_NOTE)
    return projected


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


class SourceApproval(Approval):
    """Explicit editorial and licensing approval for one public source in a version."""

    url: str
    publisher: Text80
    source_type: SourceType = "institutional"
    jurisdiction: JurisdictionText | None = None
    license_name: Text120 | None = None
    license_url: HttpUrlStr | None = None
    redistribution: RedistributionMode


class VersionApproval(Approval):
    record_id: UUID
    source_urls: list[str] = Field(default_factory=list, max_length=32)
    sources: list[SourceApproval] = Field(default_factory=list, max_length=32)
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


def public_source_url(url: str) -> bool:
    """True for any normalized public ``https://`` URL eligible for live public catalog export."""
    return is_public_external_url(url)


def _approved_source_map(approval: VersionApproval) -> tuple[set[str], dict[str, SourceApproval]]:
    explicit: dict[str, SourceApproval] = {}
    for entry in approval.sources:
        if entry.url in explicit:
            raise PublicationRefusal(f"duplicate SourceApproval entry for {entry.url}")
        explicit[entry.url] = entry
    urls = set(approval.source_urls) | set(explicit)
    if not urls:
        raise PublicationRefusal(
            "version approval must select at least one source via sources or source_urls"
        )
    if len(urls) > 32:
        raise PublicationRefusal("version approval exceeds the maximum of 32 approved sources")
    return urls, explicit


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
        or payload.get("rules") not in EVIDENCE_RULES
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


_WORD_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)


def _normalize_tokens(text: str) -> list[str]:
    return _WORD_RE.findall(unicodedata.normalize("NFKC", text).casefold())


def _contains_link_only_excerpt(
    editorial_text: str,
    artifact_text: str,
    *,
    min_words: int = 8,
    min_chars: int = 45,
) -> bool:
    """Deterministic normalized overlap guardrail for ``link_only`` sources.

    Returns True when ``editorial_text`` reproduces either a contiguous sequence of at least
    ``min_words`` normalized words or a contiguous word-aligned span of at least ``min_chars``
    normalized characters from ``artifact_text`` (ignoring case, punctuation and whitespace).

    This is an automated guardrail against accidental verbatim copying, backed by explicit
    editorial approval; text matching is not a complete legal guarantee against close
    paraphrasing or other rights restrictions.
    """
    ed_tokens = _normalize_tokens(editorial_text)
    body_tokens = _normalize_tokens(artifact_text)
    if not ed_tokens or not body_tokens:
        return False
    if len(ed_tokens) >= min_words and len(body_tokens) >= min_words:
        body_shingles = {
            tuple(body_tokens[i : i + min_words]) for i in range(len(body_tokens) - min_words + 1)
        }
        for i in range(len(ed_tokens) - min_words + 1):
            if tuple(ed_tokens[i : i + min_words]) in body_shingles:
                return True
    norm_body = " ".join(body_tokens)
    if len(norm_body) < min_chars:
        return False
    # Also catch shorter verbatim sentences made of fewer than min_words long words.
    for start in range(len(ed_tokens)):
        span = ""
        for end in range(start, len(ed_tokens)):
            span = ed_tokens[end] if not span else f"{span} {ed_tokens[end]}"
            if len(span) >= min_chars:
                if f" {span} " in f" {norm_body} ":
                    return True
                break
    return False


def project_version(
    conn,
    row,
    approval: VersionApproval,
    requests,
    *,
    fictional: bool = False,
    investigation_summary: str | None = None,
    editorial_fields: dict[str, str] | None = None,
):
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
    elif run.connector.value != "public":
        raise PublicationRefusal(
            f"live publication requires connector 'public', got '{run.connector.value}'"
        )
    if version.machine_version_id != row["machine_version_id"]:
        raise PublicationRefusal("stored machine_version_id does not match the version payload")
    if version.investigation_id != str(row["investigation_id"]):
        raise PublicationRefusal("stored investigation_id does not match the version payload")
    if version.run_id != run.run_id:
        raise PublicationRefusal("version run_id does not match the stored acquisition run")
    if version.run_status.value not in ("complete", "partial"):
        raise PublicationRefusal(
            f"version run_status '{version.run_status.value}' is not publishable "
            "(only 'complete' or 'partial' versions may be published)"
        )

    stored = {artifact.version_id: artifact for artifact in run.artifacts}
    references = {ref.version_id: ref for ref in version.artifacts}
    urls, explicit_sources = _approved_source_map(approval)
    selected = {
        key: artifact
        for key, artifact in stored.items()
        if artifact.source_url in urls and key in references
    }
    if {a.source_url for a in selected.values()} != urls:
        missing = sorted(urls - {a.source_url for a in selected.values()})
        raise PublicationRefusal(
            f"approved source URLs must belong to the actual publication (missing: {missing[0]})"
        )
    sources = []
    redistribution_by_id: dict[str, RedistributionMode] = {}
    url_by_id: dict[str, str] = {}
    for key, artifact in selected.items():
        ref = references[key]
        if (
            artifact.source_url != ref.source_url
            or artifact.text_digest != ref.text_digest
            or artifact.provenance.connector != run.connector
        ):
            raise PublicationRefusal(
                f"approved source {artifact.source_url} failed digest or connector provenance check"
            )
        if fictional and artifact.source_url not in fixture_urls:
            raise PublicationRefusal(
                f"fictional showcase source {artifact.source_url} is not in the registered fixture"
            )
        if not fictional and not public_source_url(artifact.source_url):
            raise PublicationRefusal(
                f"source URL {artifact.source_url} is not a normalized public https URL"
            )
        declared = artifact.declared_published_at
        source_policy = artifact.provenance.source_policy
        meta = explicit_sources.get(artifact.source_url)
        if fictional:
            source_entry = {
                "id": key,
                "url": artifact.source_url,
                "title": artifact.title or "Fictional document",
                "publisher": "Fictional training source",
                "collected_at": artifact.provenance.collected_at.isoformat(),
                "declared_at": declared.parsed.isoformat()
                if declared and declared.parsed
                else None,
                "policy": f"{source_policy.policy_id}@{source_policy.version}",
                "discovery": artifact.provenance.discovery_method.value,
                "text_digest": artifact.text_digest,
            }
            redistribution_by_id[key] = "excerpts_allowed"
        else:
            if meta is None:
                if govuk_source(artifact.source_url):
                    publisher = (
                        "Environment Agency"
                        if source_policy.policy_id == "govuk-drought-demo"
                        else "GOV.UK"
                    )
                    meta = SourceApproval(
                        url=artifact.source_url,
                        publisher=publisher,
                        source_type="institutional",
                        jurisdiction="UK",
                        license_name=GOVUK_OGL_NAME,
                        license_url=GOVUK_OGL_URL,
                        redistribution="excerpts_allowed",
                    )
                else:
                    raise PublicationRefusal(
                        f"external source {artifact.source_url} requires explicit SourceApproval "
                        "metadata and redistribution permission"
                    )
            if meta.redistribution == "excerpts_allowed" and not meta.license_name:
                raise PublicationRefusal(
                    f"redistribution 'excerpts_allowed' requires an explicit license_name for "
                    f"{artifact.source_url}"
                )
            if meta.license_url is not None and not is_public_external_url(meta.license_url):
                raise PublicationRefusal(
                    f"license_url {meta.license_url} for {artifact.source_url} must be a "
                    "normalized public https URL"
                )
            source_entry = {
                "id": key,
                "url": artifact.source_url,
                "title": artifact.title or f"{meta.publisher} document",
                "publisher": meta.publisher,
                "source_type": meta.source_type,
                "license_name": meta.license_name,
                "license_url": meta.license_url,
                "redistribution": meta.redistribution,
                "collected_at": artifact.provenance.collected_at.isoformat(),
                "declared_at": declared.parsed.isoformat()
                if declared and declared.parsed
                else None,
                "policy": f"{source_policy.policy_id}@{source_policy.version}",
                "discovery": artifact.provenance.discovery_method.value,
                "text_digest": artifact.text_digest,
            }
            if meta.jurisdiction is not None:
                source_entry["jurisdiction"] = meta.jurisdiction
            redistribution_by_id[key] = meta.redistribution
            if meta.redistribution == "link_only":
                checked_fields: list[tuple[str, str]] = []
                if editorial_fields:
                    checked_fields.extend(
                        (name, value) for name, value in editorial_fields.items() if value
                    )
                elif investigation_summary:
                    checked_fields.append(("investigation summary", investigation_summary))
                for entry in approval.corrections:
                    if entry.note:
                        checked_fields.append((f"correction note ({entry.event_id})", entry.note))
                for field_name, field_value in checked_fields:
                    if _contains_link_only_excerpt(field_value, artifact.text):
                        raise PublicationRefusal(
                            f"{field_name} overlaps verbatim text from link_only source "
                            f"{artifact.source_url}"
                        )
        url_by_id[key] = artifact.source_url
        sources.append(source_entry)

    relationships = []
    approved = set(approval.relationship_ids)
    for item in version.relationships:
        if item.relationship_id not in approved:
            continue
        if not {item.source_version_id, item.target_version_id} <= selected.keys():
            raise PublicationRefusal(
                f"approved relationship {item.relationship_id} has an unapproved endpoint"
            )
        citations = []
        for span in item.supporting_spans:
            artifact = selected.get(span.artifact_version_id)
            if artifact is None or artifact.text[span.start : span.end] != span.quote:
                raise PublicationRefusal(
                    f"approved quotation in {item.relationship_id} does not match stored evidence"
                )
            if redistribution_by_id.get(span.artifact_version_id) == "link_only":
                raise PublicationRefusal(
                    f"cannot redistribute verbatim quote from link_only source "
                    f"{url_by_id[span.artifact_version_id]}"
                )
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
    limitations = [detail for code, detail in LIMITATIONS.items() if code in codes]
    limitations.extend(public_analysis_limitations(version.analysis_limitations))
    return {
        "number": row["sequence"],
        "published_at": row["created_at"].isoformat(),
        "machine_id": version.machine_version_id,
        "status": version.run_status.value,
        "sources": sources,
        "relationships": relationships,
        "limitations": limitations,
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
                    conn,
                    row,
                    approved,
                    requests.get(str(approved.record_id)),
                    fictional=fictional,
                    editorial_fields={
                        "investigation title": item.title,
                        "investigation question": item.question,
                        "investigation summary": item.summary,
                    },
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
