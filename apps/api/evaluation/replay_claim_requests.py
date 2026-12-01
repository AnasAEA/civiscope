"""Replay claim requests from acquired public-web bundles without fetching any pages."""

import argparse
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from civiscope_api.contracts import (
    BudgetConsumption,
    EvidenceSpan,
    InvestigationRunResult,
    MachineInvestigationVersion,
    RunStatus,
    StopReason,
)
from civiscope_api.gaps import (
    AddressedContribution,
    Publication,
    compare_request_status,
    derive_requests,
)
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import provider_for_mode, with_anchor
from civiscope_api.reassembly import ContributionInput, union_run
from civiscope_api.review.requests import EvidenceRequestsResponse, _references_within_publication


def load_bundle(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["format"] != 1:
        raise ValueError(f"expected a format-1 acquisition bundle in {path}")
    run = InvestigationRunResult.model_validate(data["run_result"])
    version = MachineInvestigationVersion.model_validate(data["machine_version"])
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for relation in version.relationships:
        if not all(
            artifacts[span.artifact_version_id].supports(span) for span in relation.supporting_spans
        ):
            raise ValueError(f"relationship span mismatch in {path}")
    for example in data["review_spans"]:
        span = EvidenceSpan.model_validate(example["span"])
        artifact = artifacts[span.artifact_version_id]
        if artifact.source_url != example["source_url"] or not artifact.supports(span):
            raise ValueError(f"review span mismatch in {path}")
    return data, run, version


def split_capture(run: InvestigationRunResult, contribution_url: str):
    """Hold one captured artifact out of V1 and return it for the addressed contribution."""
    (contributed,) = (
        artifact for artifact in run.artifacts if artifact.source_url == contribution_url
    )
    if contribution_url == run.request.seed_url:
        raise ValueError("a contribution must not remove the reported page from V1")
    kept = {artifact.version_id for artifact in run.artifacts if artifact != contributed}

    def select(ids, acquisitions, request, status, stop_reason):
        return InvestigationRunResult.model_validate(
            {
                **run.model_dump(),
                "request": request,
                "status": status,
                "stop_reason": stop_reason,
                "artifacts": tuple(item for item in run.artifacts if item.version_id in ids),
                "acquisitions": acquisitions,
                "passage_structure": tuple(
                    item for item in run.passage_structure if item.version_id in ids
                ),
                "document_metadata": tuple(
                    item
                    for item in run.document_metadata
                    if item.version_id in ids
                    and (item.duplicate_of is None or item.duplicate_of in ids)
                ),
                "relationships": tuple(
                    rel
                    for rel in run.relationships
                    if {rel.source_version_id, rel.target_version_id} <= ids
                ),
                "discovery_trace": (),
                # HTTP metadata on the acquisition rows still describes the original capture.
                "budget": BudgetConsumption(
                    page_fetch_attempts=0,
                    discovery_requests=0,
                    retries=0,
                    bytes_received=0,
                    elapsed_seconds=0,
                ),
            }
        )

    initial = select(
        kept,
        tuple(
            item for item in run.acquisitions if item.artifact_version_id != contributed.version_id
        ),
        run.request,
        run.status,
        run.stop_reason,
    )
    added = select(
        {contributed.version_id},
        tuple(
            item for item in run.acquisitions if item.artifact_version_id == contributed.version_id
        ),
        run.request.model_copy(
            update={"run_id": f"{run.run_id}-contribution", "seed_url": contribution_url}
        ),
        RunStatus.COMPLETE,
        StopReason.FRONTIER_EXHAUSTED,
    )
    return initial, added


def assemble(run, previous=None):
    seed = next(
        artifact for artifact in run.artifacts if artifact.source_url == run.request.seed_url
    )
    provider = with_anchor(provider_for_mode("bm25"), seed.version_id)
    return assemble_investigation(
        run, analyze(run, provider), previous=previous, now=lambda: run.finished_at
    )


def requests(run, version, record_id, addressed=()):
    result = derive_requests(
        Publication(version, run, (run,), addressed=addressed, version_record_id=record_id),
        include_claims=True,
    )
    if result.state != "available" or not _references_within_publication(result, version, run):
        raise ValueError("request references do not match the stored publication")
    return result


def replay(run, contribution_url, claim_start):
    initial, added = split_capture(run, contribution_url)
    v1 = assemble(initial)
    first = requests(initial, v1, str(uuid5(NAMESPACE_URL, f"{run.run_id}:claim-replay:v1")))
    (claim,) = (
        item
        for item in first.requests
        if any(
            ref.role == "claim_passage" and ref.span.start == claim_start for ref in item.references
        )
    )
    merged = union_run(
        run.request.model_copy(update={"run_id": f"{run.run_id}-replay"}),
        (
            ContributionInput("report", initial.run_id, initial.status.value, initial),
            ContributionInput("contribution", added.run_id, added.status.value, added),
        ),
    )
    v2 = assemble(merged, v1)
    current = requests(
        merged,
        v2,
        str(uuid5(NAMESPACE_URL, f"{run.run_id}:claim-replay:v2")),
        (AddressedContribution(claim.request_id, contribution_url),),
    )
    comparison = compare_request_status(first, current)
    transition = next(t for t in comparison.transitions if t.request_id == claim.request_id)
    if transition.change != "candidate_received" or transition.current_gap != "open":
        raise ValueError("expected a stored candidate and an open gap after replay")
    return (initial, v1, first), (merged, v2, current), claim.request_id


def write_bundle(path, run, version, result, *, previous=None, revision=1, review_spans=()):
    response = EvidenceRequestsResponse(
        **result.model_dump(),
        applied_revision=revision,
        comparison=compare_request_status(previous, result),
    )
    with path.open("x", encoding="utf-8") as output:
        path.chmod(0o600)
        artifact_ids = {artifact.version_id for artifact in run.artifacts}
        json.dump(
            {
                "format": 1,
                "offline_replay": True,
                "version_record_id": result.version_record_id,
                "machine_version": version.model_dump(mode="json"),
                "run_result": run.model_dump(mode="json"),
                "evidence_requests": response.model_dump(mode="json"),
                "review_spans": [
                    ref
                    for ref in review_spans
                    if ref["span"]["artifact_version_id"] in artifact_ids
                ],
            },
            output,
            ensure_ascii=False,
        )
    claim_refs = [
        ref
        for item in result.requests
        if item.kind == "claim_primary_evidence"
        for ref in item.references
    ]
    print(
        f"{path.name}: {len(run.artifacts)} artifacts, "
        + ", ".join(
            f"{sum(ref.role == role for ref in claim_refs)} {role}"
            for role in ("claim_passage", "related_passage", "repeated_claim")
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="+", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--contribute", help="Source URL to hold out from the first bundle's V1")
    parser.add_argument("--claim-start", type=int, help="Code-point start of the addressed claim")
    args = parser.parse_args()
    if (args.contribute is None) != (args.claim_start is None):
        parser.error("--contribute and --claim-start must be given together")
    args.output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    for index, path in enumerate(args.bundle):
        data, run, version = load_bundle(path)
        result = requests(run, version, data["version_record_id"])
        spans = data["review_spans"]
        write_bundle(
            args.output_dir / f"{path.stem}-claims.json", run, version, result, review_spans=spans
        )
        if index == 0 and args.contribute:
            first, current, request_id = replay(run, args.contribute, args.claim_start)
            write_bundle(args.output_dir / f"{path.stem}-v1.json", *first, review_spans=spans)
            write_bundle(
                args.output_dir / f"{path.stem}-v2.json",
                *current,
                previous=first[2],
                revision=2,
                review_spans=spans,
            )
            print(f"{request_id}: candidate_received, open")


if __name__ == "__main__":
    main()
