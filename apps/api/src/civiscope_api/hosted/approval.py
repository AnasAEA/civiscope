"""Recorded approvals of hosted source profiles, bound to what was reviewed.

An approval points to the record where an independent reviewer approved a profile (a comment on
this repository's issues or pull requests) and carries the fingerprint of the profile as it was
reviewed: origins, page prefixes, discovery, depth, budget and participation. If any of these
change, the fingerprint changes and the release stage refuses the profile until the approval is
recorded again (hosted/config.py).

This module never decides that a profile is approved. It only checks that the approval written
in hosted/sources.py matches the profile next to it. What the reviewer checks, and the
fingerprint to copy into the record:

    python -m civiscope_api.hosted.approval govuk-news
"""

import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass, is_dataclass

RECORD = re.compile(
    r"https://github\.com/AnasAEA/civiscope/(issues|pull)/[1-9][0-9]*#issuecomment-[1-9][0-9]*"
)
FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class ProfileApproval:
    # The comment that records the review and the owner's go, never a placeholder.
    record: str
    # profile_fingerprint() of the profile the record approved.
    fingerprint: str

    def __post_init__(self) -> None:
        if not RECORD.fullmatch(self.record):
            raise ValueError(
                f"approval record must be a comment on AnasAEA/civiscope, got {self.record!r}"
            )
        if not FINGERPRINT.fullmatch(self.fingerprint):
            raise ValueError(
                f"approval fingerprint must be sha256:<64 hex>, got {self.fingerprint!r}"
            )


def profile_summary(profile) -> dict:
    """Everything an approval covers, as plain JSON. Feeds and the search index included: they
    decide which pages a run can discover."""
    source = profile.source(None) if profile.fixture is None else None
    index = getattr(source, "index", None)
    return {
        "name": profile.name,
        "policy": profile.policy.model_dump(mode="json"),
        "page_prefixes": list(profile.page_prefixes),
        "max_depth": profile.max_depth,
        "budget": profile.budget.model_dump(mode="json"),
        "contribution_budget": profile.contribution_budget.model_dump(mode="json"),
        "search_index": asdict(index) if is_dataclass(index) else None,
        "open_participation": profile.open_participation,
        "dynamic_external": profile.dynamic_external,
        "fixture": profile.fixture is not None,
    }


def profile_fingerprint(profile) -> str:
    canonical = json.dumps(profile_summary(profile), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def approval_problem(profile) -> str | None:
    """Why the release stage can't run this profile yet, or None."""
    if profile.approval is None:
        return f"source profile {profile.name} has no recorded approval"
    current = profile_fingerprint(profile)
    if profile.approval.fingerprint != current:
        return (
            f"source profile {profile.name} changed since its approval "
            f"(approved {profile.approval.fingerprint}, now {current})"
        )
    return None


def main(argv=None) -> int:
    from civiscope_api.hosted.sources import PROFILES

    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in PROFILES:
        print(f"usage: python -m civiscope_api.hosted.approval {{{','.join(PROFILES)}}}")
        return 2
    profile = PROFILES[args[0]]
    print(
        json.dumps(
            {
                "profile": profile_summary(profile),
                "fingerprint": profile_fingerprint(profile),
                "recorded_approval": asdict(profile.approval) if profile.approval else None,
                "approval_problem": approval_problem(profile),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
