"""Run the optional comparison on one stored public-web demo bundle."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from civiscope_api.claim_comparison import (
    MAX_CANDIDATES,
    ClaimComparisons,
    ComparisonClaim,
    EvidenceCandidate,
    compare_claim,
)
from civiscope_api.contracts import (
    ArtifactVersion,
    EvidenceSpan,
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.contracts.investigation import ArtifactRef


@dataclass(frozen=True, slots=True)
class DemoBundle:
    record_id: str
    machine_version_id: str
    artifacts: dict[str, ArtifactVersion]
    requests: dict

    @classmethod
    def load(cls, path: Path) -> "DemoBundle":
        bundle = json.loads(path.read_bytes())
        if bundle.get("format") != 1 or not bundle.get("version_record_id"):
            raise ValueError("a published format-1 demo bundle is required")
        version = MachineInvestigationVersion.model_validate(bundle["machine_version"])
        run = InvestigationRunResult.model_validate(bundle["run_result"])
        if (run.run_id, run.request.investigation_id) != (version.run_id, version.investigation_id):
            raise ValueError("capture run does not match the publication")
        artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
        published = {}
        for ref in version.artifacts:
            artifact = artifacts.get(ref.version_id)
            if artifact is None or ref != ArtifactRef.model_validate(
                artifact, from_attributes=True
            ):
                raise ValueError(f"missing or mismatched publication artifact {ref.version_id}")
            published[ref.version_id] = artifact
        return cls(
            bundle["version_record_id"],
            version.machine_version_id,
            published,
            bundle.get("evidence_requests") or {},
        )

    def passage(self, selector: str) -> EvidenceCandidate:
        version_id, separator, passage_id = selector.partition(":")
        artifact = self.artifacts.get(version_id)
        if not separator or artifact is None:
            raise ValueError(f"expected a publication artifact ID and passage ID, got {selector}")
        for passage in artifact.passages:
            if passage.passage_id == passage_id:
                return EvidenceCandidate(span=artifact.span(passage.start, passage.end))
        raise ValueError(f"passage {passage_id} is absent from {version_id}")

    def _span(self, reference: dict) -> EvidenceSpan:
        ref = reference["span"]
        artifact = self.artifacts[reference["artifact_version_id"]]
        span = artifact.span(ref["start"], ref["end"])
        if reference.get("quote") is not None and reference["quote"] != span.quote:
            raise ValueError("request quote does not match stored text")
        return span

    def compare_requests(self, response: dict) -> ClaimComparisons:
        if (
            response.get("contract") != "evidence-request-1"
            or response.get("version_record_id") != self.record_id
            or response.get("machine_version_id") != self.machine_version_id
        ):
            raise ValueError("evidence requests must come from the same publication")
        results = []
        for request in response["requests"]:
            if request["kind"] != "claim_primary_evidence":
                continue
            refs = request["references"]
            claim_refs = [ref for ref in refs if ref["role"] == "claim_passage"]
            if len(claim_refs) != 1 or claim_refs[0].get("quote") is None:
                raise ValueError("a claim request must contain one exact claim quote")
            span = self._span(claim_refs[0])
            claim = ComparisonClaim(
                claim_id=request["request_id"],
                request_id=request["request_id"],
                text=span.quote,
                span=span,
            )
            candidates = [
                EvidenceCandidate(
                    span=self._span(ref), repeated_claim=ref["role"] == "repeated_claim"
                )
                for ref in refs
                if ref["role"] in ("related_passage", "repeated_claim")
            ]
            results.append(compare_claim(claim, candidates, self.artifacts))
        return ClaimComparisons(version_record_id=self.record_id, comparisons=tuple(results))

    def compare_control(self, claim: ComparisonClaim, passages: Sequence[str]) -> ClaimComparisons:
        if len(passages) > MAX_CANDIDATES:
            raise ValueError(f"choose up to {MAX_CANDIDATES} passages")
        result = compare_claim(claim, [self.passage(ref) for ref in passages], self.artifacts)
        return ClaimComparisons(version_record_id=self.record_id, comparisons=(result,))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--claim", help="compare one supplied claim")
    mode.add_argument(
        "--requests",
        type=Path,
        nargs="?",
        const=Path("-"),
        help="compare stored #135 requests, optionally from a separate projection",
    )
    parser.add_argument("--passage", action="append", default=[], metavar="ARTIFACT_ID:PASSAGE_ID")
    args = parser.parse_args()
    if args.requests and args.passage:
        parser.error("--passage applies only to --claim")
    try:
        bundle = DemoBundle.load(args.bundle)
        if args.claim:
            comparison = bundle.compare_control(
                ComparisonClaim(claim_id="demo-claim", text=args.claim), args.passage
            )
        else:
            response = (
                bundle.requests
                if args.requests == Path("-")
                else json.loads(args.requests.read_bytes())
            )
            comparison = bundle.compare_requests(response)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(comparison.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
