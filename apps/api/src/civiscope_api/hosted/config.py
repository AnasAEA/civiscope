"""Startup checks that keep hosted mode and the local demo apart, and the release gates."""

from civiscope_api.hosted.sources import PROFILES, REHEARSAL_FIXTURE


def check_mode(settings) -> None:
    """Raise ValueError for any combination the contract forbids. Called by the API and worker."""
    if not settings.hosted_api_enabled:
        if settings.hosted_participation != "invited":
            raise ValueError("HOSTED_PARTICIPATION=open needs the hosted configuration")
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
    problems.extend(fixture_problems(settings))
    problems.extend(participation_problems(settings))
    if settings.hosted_release_stage == "release":
        if not writes:
            # What a read-only release may show depends on the approvals of the data it holds,
            # which the code can't see. Not defined yet, so refused.
            problems.append(f"the release stage runs in read_write mode only, not {mode}")
        problems.extend(release_gaps(settings))
    if problems:
        raise ValueError("Hosted mode refused: " + "; ".join(problems))


def fixture_problems(settings) -> list[str]:
    """Fixture collection takes two explicit switches, in a read-write rehearsal, and never shares
    a deployment with a live profile. So a rehearsal that uses it has nothing outside to fetch."""
    named = [PROFILES[name] for name in settings.hosted_source_profiles if name in PROFILES]
    fixture = any(profile.fixture is not None for profile in named)
    live = any(profile.fixture is None for profile in named)
    switched_on = settings.hosted_fixture_collection
    if not (fixture or switched_on):
        return []
    problems = []
    if fixture and not switched_on:
        problems.append("rehearsal-fixture also needs HOSTED_FIXTURE_COLLECTION=true")
    if switched_on and not fixture:
        problems.append("HOSTED_FIXTURE_COLLECTION=true needs rehearsal-fixture in the profiles")
    if live:
        problems.append("fixture and live source profiles never run in the same deployment")
    if settings.hosted_access_mode != "read_write":
        problems.append("fixture collection runs in read_write mode only")
    if settings.hosted_release_stage != "rehearsal":
        problems.append("fixture collection only runs in the rehearsal stage")
    return problems


def participation_problems(settings) -> list[str]:
    """The open citizen platform (docs/architecture/citizen-platform.md). Its database checks
    (marked open, issuer listed) are in hosted/environment.py."""
    if settings.hosted_participation != "open":
        problems = []
        if settings.hosted_registration_enabled:
            problems.append("HOSTED_REGISTRATION_ENABLED needs HOSTED_PARTICIPATION=open")
        if "password" in settings.hosted_sign_in_providers:
            # Invited sign-in is Google only in hosted_identity, so this would read as allowed
            # when it isn't.
            problems.append("password sign-in in HOSTED_SIGN_IN_PROVIDERS needs open participation")
        return problems
    problems = []
    if settings.hosted_registration_enabled and settings.hosted_terms_version is None:
        problems.append("HOSTED_REGISTRATION_ENABLED needs HOSTED_TERMS_VERSION")
    named = [PROFILES[name] for name in settings.hosted_source_profiles if name in PROFILES]
    live = sorted(profile.name for profile in named if profile.fixture is None)
    if live:
        # Anyone can sign up, so nothing collected here may come from outside: synthetic
        # fixtures only until live sources have their own review (citizen-platform.md, later).
        problems.append(
            f"open participation never runs with a live source profile ({', '.join(live)})"
        )
    if REHEARSAL_FIXTURE.name in settings.hosted_source_profiles:
        # The rehearsal fixture assumes invited participants and their grants. A fixture made
        # for citizens (package 2) goes through fixture_problems like any other.
        problems.append(f"{REHEARSAL_FIXTURE.name} runs with invited participation only")
    return problems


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
