"""Check #135 rules v3 on a saved format-1 public WMO bundle."""

import argparse
import json
from pathlib import Path

from civiscope_api.contracts import InvestigationRunResult
from civiscope_api.contracts.investigation import MachineInvestigationVersion
from civiscope_api.gaps.rules import Publication, derive_requests


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    bundle = json.loads(args.bundle.read_text())
    assert bundle["format"] == 1
    run = InvestigationRunResult.model_validate(bundle["run_result"])
    version = MachineInvestigationVersion.model_validate(bundle["machine_version"])
    publication = Publication(version, run, (), version_record_id=bundle["version_record_id"])
    requests = derive_requests(publication, include_claims=True)
    assert requests.rules.version == "3"
    payload = requests.model_dump(mode="json")
    texts = {artifact.version_id: artifact.text for artifact in run.artifacts}
    for request in payload["requests"]:
        for reference in request["references"]:
            if (span := reference.get("span")) is not None:
                text = texts[reference["artifact_version_id"]]
                start, end = span["start"], span["end"]
                assert 0 <= start < end <= len(text)
                if "quote" in reference:
                    assert text[start:end] == reference["quote"]
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
