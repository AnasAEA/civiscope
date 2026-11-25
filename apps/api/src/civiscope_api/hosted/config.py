"""Startup checks that keep hosted mode and the local demo apart, and the release gates."""

from civiscope_api.hosted.sources import PROFILES


def check_mode(settings) -> None:
    """Raise ValueError for any combination the contract forbids. Called by the API and worker."""
    if not settings.hosted_api_enabled:
        return
    mode = settings.hosted_access_mode
    writes = mode == "read_write"
    problems = []
    if settings.checkpoint_environment != "hosted":
        problems.append("CHECKPOINT_ENVIRONMENT must be hosted")
    if settings.checkpoint_enabled:
        problems.append("CHECKPOINT_ENABLED must be false (it opens the local demo routes)")
    if settings.development_identity_enabled:
        problems.append("development identity can never run in hosted mode")
    if settings.live_pilot_enabled:
        problems.append("the live pilot can never run in hosted mode")
    if writes and settings.receipt_signing_key is None:
        problems.append("RECEIPT_SIGNING_KEY is required")
    if settings.hosted_identity_project_id is None:
        problems.append("HOSTED_IDENTITY_PROJECT_ID is required")
    if settings.hosted_workload_audience is None or settings.hosted_workload_subject is None:
        problems.append("HOSTED_WORKLOAD_AUDIENCE and HOSTED_WORKLOAD_SUBJECT are required")
    unknown = [name for name in settings.hosted_source_profiles if name not in PROFILES]
    if unknown:
        problems.append(f"unknown source profiles: {', '.join(sorted(unknown))}")
    if writes and not settings.hosted_source_profiles:
        problems.append("HOSTED_SOURCE_PROFILES must enable at least one profile")
    if not writes and settings.hosted_source_profiles:
        # Nothing collects in this mode, so a profile here means someone expects collection.
        problems.append(f"HOSTED_SOURCE_PROFILES must be empty in {mode} mode (no collection)")
    if settings.hosted_release_stage == "release":
        if not writes:
            # What a read-only release may show depends on the approvals of the data it holds,
            # which the code can't see. Not defined yet, so refused.
            problems.append(f"the release stage runs in read_write mode only, not {mode}")
        problems.extend(release_gaps(settings))
    if problems:
        raise ValueError("Hosted mode refused: " + "; ".join(problems))


def release_gaps(settings) -> list[str]:
    """Release gates the code can see. Each needs a recorded decision, not just a value: the
    reference names the review that approved it."""
    gaps = [
        f"source profile {name} has no recorded approval"
        for name in settings.hosted_source_profiles
        if name in PROFILES and PROFILES[name].approval is None
    ]
    if settings.hosted_retention_policy is None:
        gaps.append("HOSTED_RETENTION_POLICY must name the approved retention decision")
    if settings.hosted_egress_policy is None:
        gaps.append("HOSTED_EGRESS_POLICY must name the network-level egress rule in place")
    return gaps
