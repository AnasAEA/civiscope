"""Open participation with a live source profile: only govuk-news, only in the release stage,
only with its recorded approval, retention and egress decisions. Everything else stays refused.

govuk-news ships without an approval. The tests that need one patch in a copy carrying
TEST_ONLY_RECORD, which names no real review: an approval is only ever written in
hosted/sources.py from an independent review's record and the owner's go."""

from dataclasses import replace
from pathlib import Path

import pytest
from citizen_platform import OPEN

from civiscope_api.hosted import sources
from civiscope_api.hosted.approval import (
    MANIFEST_VERSION,
    ProfileApproval,
    approval_problem,
    profile_fingerprint,
)
from civiscope_api.hosted.config import check_mode
from civiscope_api.hosted.sources import (
    CITIZEN_FIXTURE,
    EXTERNAL_PUBLIC_WEB,
    GOVUK_NEWS,
    PROFILES,
    REHEARSAL_FIXTURE,
    HostedProfile,
    collection_kind,
    enabled_profiles,
)
from civiscope_api.settings import Settings

# Synthetic and for tests only: no such issue comment exists.
TEST_ONLY_RECORD = "https://github.com/AnasAEA/civiscope/issues/999999#issuecomment-999999"
# The live switch on top of the open settings. The two references are the same synthetic
# values test_hosted_config.py uses for the release gates.
LIVE = {
    "hosted_source_profiles": (GOVUK_NEWS.name,),
    "hosted_fixture_collection": False,
    "hosted_release_stage": "release",
    "hosted_retention_policy": "retention-review-2026-11",
    "hosted_egress_policy": "vm-egress-allowlist-govuk",
}
SOURCE_TREE = Path(__file__).resolve().parents[2] / "src" / "civiscope_api"


def settings(**overrides) -> Settings:
    values = {
        **OPEN,
        "database_url": "postgresql://civiscope@127.0.0.1:5432/civiscope",
        "receipt_signing_key": "synthetic-hosted-key-not-a-secret-000",
        **LIVE,
        **overrides,
    }
    return Settings(_env_file=None, **values)


def approved(profile: HostedProfile) -> HostedProfile:
    approval = ProfileApproval(
        TEST_ONLY_RECORD, profile_fingerprint(profile), MANIFEST_VERSION, profile.policy.version
    )
    return replace(profile, approval=approval)


@pytest.fixture
def approved_govuk(monkeypatch):
    profile = approved(GOVUK_NEWS)
    monkeypatch.setitem(sources.PROFILES, GOVUK_NEWS.name, profile)
    return profile


def test_govuk_news_is_the_only_profile_open_to_citizens():
    assert [name for name, profile in PROFILES.items() if profile.open_participation] == [
        GOVUK_NEWS.name
    ]


def test_shipped_profiles_carry_no_approval():
    assert {name: profile.approval for name, profile in PROFILES.items()} == dict.fromkeys(PROFILES)
    # Nothing in the application builds one either: an approval is a reviewed code change.
    builders = [
        path.relative_to(SOURCE_TREE).as_posix()
        for path in SOURCE_TREE.rglob("*.py")
        if "ProfileApproval(" in path.read_text()
    ]
    assert builders == []


def test_open_live_govuk_news_needs_its_recorded_approval():
    with pytest.raises(ValueError) as error:
        check_mode(settings())
    assert "source profile govuk-news has no recorded approval" in str(error.value)
    # The approval is the only thing missing: participation itself is no longer the refusal.
    assert "open participation" not in str(error.value)


def test_open_live_govuk_news_starts_once_approved(approved_govuk):
    live = settings()
    check_mode(live)
    assert list(enabled_profiles(live)) == [GOVUK_NEWS.name]
    assert collection_kind(live) == "live"


@pytest.mark.parametrize(
    ("missing", "gap"),
    [
        ("hosted_retention_policy", "HOSTED_RETENTION_POLICY must name"),
        ("hosted_egress_policy", "HOSTED_EGRESS_POLICY must name"),
    ],
)
def test_open_live_govuk_news_still_needs_retention_and_egress(approved_govuk, missing, gap):
    with pytest.raises(ValueError, match=gap):
        check_mode(settings(**{missing: None}))


def test_open_live_govuk_news_never_runs_in_the_rehearsal_stage(approved_govuk):
    with pytest.raises(ValueError, match="govuk-news in the release stage only"):
        check_mode(settings(hosted_release_stage="rehearsal"))


@pytest.mark.parametrize("mode", ["closed", "read_only"])
def test_open_live_release_stage_stays_read_write_only(approved_govuk, mode):
    with pytest.raises(ValueError, match=f"runs in read_write mode only, not {mode}"):
        check_mode(settings(hosted_access_mode=mode, hosted_source_profiles=()))


def test_open_live_govuk_news_never_runs_next_to_a_fixture(approved_govuk):
    with pytest.raises(ValueError) as error:
        check_mode(
            settings(
                hosted_source_profiles=(CITIZEN_FIXTURE.name, GOVUK_NEWS.name),
                hosted_fixture_collection=True,
            )
        )
    assert "fixture and live source profiles never run in the same deployment" in str(error.value)
    assert "fixture collection only runs in the rehearsal" in str(error.value)


@pytest.mark.parametrize(
    "profiles",
    [
        (EXTERNAL_PUBLIC_WEB.name,),
        (GOVUK_NEWS.name, EXTERNAL_PUBLIC_WEB.name),
    ],
)
def test_external_public_web_never_runs_open_even_when_approved(
    approved_govuk, monkeypatch, profiles
):
    monkeypatch.setitem(sources.PROFILES, EXTERNAL_PUBLIC_WEB.name, approved(EXTERNAL_PUBLIC_WEB))
    with pytest.raises(ValueError) as error:
        check_mode(settings(hosted_source_profiles=profiles))
    assert "open participation never runs the live source profile external-public-web" in str(
        error.value
    )
    assert "govuk-news" not in str(error.value)


def test_rehearsal_fixture_stays_invited_only(approved_govuk):
    with pytest.raises(ValueError, match="rehearsal-fixture runs with invited participation"):
        check_mode(settings(hosted_source_profiles=(REHEARSAL_FIXTURE.name, GOVUK_NEWS.name)))


@pytest.mark.parametrize(
    "change",
    [
        {"open_participation": True, "dynamic_external": True},
        {"open_participation": True, "fixture": CITIZEN_FIXTURE.fixture},
    ],
)
def test_only_a_fixed_origin_live_profile_can_be_open(change):
    base = EXTERNAL_PUBLIC_WEB if change.get("dynamic_external") else CITIZEN_FIXTURE
    with pytest.raises(ValueError, match="only a live profile with fixed origins"):
        replace(base, **change)


@pytest.mark.parametrize(
    "change",
    [
        {"page_prefixes": ("/government/news/", "/government/speeches/", "/guidance/")},
        {"max_depth": 3},
        {"budget": GOVUK_NEWS.budget.model_copy(update={"max_page_fetches": 80})},
        {"open_participation": False},
        {"policy": GOVUK_NEWS.policy.model_copy(update={"min_request_interval_seconds": 0.1})},
    ],
)
def test_an_approval_covers_only_the_profile_it_fingerprinted(monkeypatch, change):
    changed = replace(approved(GOVUK_NEWS), **change)
    assert approval_problem(changed).startswith("source profile govuk-news changed since")
    monkeypatch.setitem(sources.PROFILES, GOVUK_NEWS.name, changed)
    with pytest.raises(ValueError, match="changed since its approval"):
        check_mode(settings(hosted_participation="invited", hosted_registration_enabled=False))


@pytest.mark.parametrize(
    ("record", "fingerprint"),
    [
        ("TBD", profile_fingerprint(GOVUK_NEWS)),
        ("pending owner review", profile_fingerprint(GOVUK_NEWS)),
        ("https://github.com/AnasAEA/civiscope/issues/1", profile_fingerprint(GOVUK_NEWS)),
        (
            "https://github.com/someone/else/issues/1#issuecomment-1",
            profile_fingerprint(GOVUK_NEWS),
        ),
        ("https://example.org/approval#issuecomment-1", profile_fingerprint(GOVUK_NEWS)),
        (TEST_ONLY_RECORD, "sha256:tbd"),
        (TEST_ONLY_RECORD, profile_fingerprint(GOVUK_NEWS).upper()),
    ],
)
def test_an_approval_is_a_review_record_and_a_fingerprint(record, fingerprint):
    with pytest.raises(ValueError, match="approval (record|fingerprint) must be"):
        ProfileApproval(record, fingerprint, MANIFEST_VERSION, GOVUK_NEWS.policy.version)


def test_retrieval_and_storage_defaults_are_unchanged_by_the_live_switch():
    plain = Settings(_env_file=None, database_url="postgresql://civiscope@127.0.0.1/civiscope")
    for configured in (plain, settings()):
        assert configured.retrieval_mode == "bm25"
        assert configured.retrieval_passage_filter == "none"
        assert configured.run_result_format == 1
