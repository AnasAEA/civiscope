"""Test-only approvals. TEST_ONLY_RECORD names no real review: an approval is only ever written
in hosted/sources.py from an independent review's record and the owner's go."""

from dataclasses import is_dataclass, replace

from civiscope_api.hosted.approval import (
    MANIFEST_VERSION,
    ProfileApproval,
    fingerprint_tag,
    profile_fingerprint,
)
from civiscope_api.hosted.sources import GOVUK_NEWS, HostedProfile

# Synthetic and for tests only: no such issue comment exists.
TEST_ONLY_RECORD = "https://github.com/AnasAEA/civiscope/issues/999999#issuecomment-999999"


def with_policy(profile: HostedProfile, policy) -> HostedProfile:
    """The profile and its adapter both under this policy, as a reviewed change would do."""
    make = profile.source

    def source(planner):
        adapter = make(planner)
        if is_dataclass(adapter):
            return replace(adapter, policy=policy)
        adapter.policy = policy  # a plain test adapter
        return adapter

    return replace(profile, policy=policy, source=source)


def approved(profile: HostedProfile = GOVUK_NEWS, **fields) -> HostedProfile:
    """The profile as it would ship once approved: its policy version renamed to end with its
    fingerprint's tag, and an approval of that fingerprint. Fields override the approval's."""
    fingerprint = profile_fingerprint(profile)
    version = f"2026-12-01.{fingerprint_tag(fingerprint)}"
    profile = with_policy(profile, profile.policy.model_copy(update={"version": version}))
    assert profile_fingerprint(profile) == fingerprint  # the version is not part of it
    values = {
        "record": TEST_ONLY_RECORD,
        "fingerprint": fingerprint,
        "manifest_version": MANIFEST_VERSION,
        "policy_version": version,
        **fields,
    }
    return replace(profile, approval=ProfileApproval(**values))
