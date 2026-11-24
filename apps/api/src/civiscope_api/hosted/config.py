"""Startup checks that keep hosted mode and the local demo apart, and the release gates."""

from civiscope_api.hosted.sources import PROFILES


def check_mode(settings) -> None:
    """Raise ValueError for any combination the contract forbids. Called by the API and worker."""
    if not settings.hosted_api_enabled:
        return
    problems = []
    if settings.checkpoint_environment != "hosted":
        problems.append("CHECKPOINT_ENVIRONMENT must be hosted")
    if settings.checkpoint_enabled:
        problems.append("CHECKPOINT_ENABLED must be false (it opens the local demo routes)")
    if settings.development_identity_enabled:
        problems.append("development identity can never run in hosted mode")
    if settings.live_pilot_enabled:
        problems.append("the live pilot can never run in hosted mode")
    if settings.receipt_signing_key is None:
        problems.append("RECEIPT_SIGNING_KEY is required")
    if settings.hosted_identity_project_id is None:
        problems.append("HOSTED_IDENTITY_PROJECT_ID is required")
    if settings.hosted_api_audience is None or settings.hosted_workload_service_account is None:
        problems.append("HOSTED_API_AUDIENCE and HOSTED_WORKLOAD_SERVICE_ACCOUNT are required")
    unknown = [name for name in settings.hosted_source_profiles if name not in PROFILES]
    if unknown:
        problems.append(f"unknown source profiles: {', '.join(sorted(unknown))}")
    if not settings.hosted_source_profiles:
        problems.append("HOSTED_SOURCE_PROFILES must enable at least one profile")
    if settings.hosted_release_stage == "release":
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
