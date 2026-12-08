"""Recorded approvals of hosted source profiles, bound to what was reviewed.

An approval points to the record where an independent reviewer approved a profile (a comment on
this repository's issues or pull requests) and carries the fingerprint of the profile's approval
manifest, as it was reviewed. The manifest is canonical JSON with a version, and it binds what
the profile does when it runs:

* the effective source policy (origins, discovery endpoints, robots, request pacing);
* the publishers and the paths a page may come from, with any alias mapping;
* discovery: the ordered feeds and search indexes, each with its parser mapping and revision,
  and the planner algorithm with its revision and parameters;
* limits: per-query, per-acquisition (budgets, fetch limits, extraction options) and execution
  (worker timeouts, leases, attempts);
* behaviour samples: what the policy, the page check, the planner and each index parser answer
  for fixed inputs, so a change in their code that keeps every number above still shows. Each
  index is sampled with a response in its own mapping, which its parser must turn into results.

The policy is the one the adapter collects under (``source.policy``), which must be the
profile's own: the collector checks pages against the adapter's policy, so that is what gets
reviewed.

If anything in the manifest changes, the fingerprint changes and the release stage refuses the
profile until the approval is recorded again (hosted/config.py). Policy versions are left out of
the fingerprint, because an approved policy version must end with the fingerprint's first 16 hex
characters (``fingerprint_tag``). So a version can only ever stand for one reviewed behaviour:
runs and queued jobs name the policy by ID and version, a job queued under another version finds
no profile and fails without fetching (profile_for_policy, collect()), and stored runs keep the
version, so their provenance names the fingerprint they ran under.

This module never decides that a profile is approved. It only checks that the approval written
in hosted/sources.py matches the profile next to it. What the reviewer reads, and the fingerprint
to copy into the record:

    python -m civiscope_api.hosted.approval govuk-news

Another discovery adapter describes itself with ``approval_scope(budget)``, given the budget the
profile collects with, returning plain JSON (``CrossDomainSource`` in the cross-domain discovery
work does), and the manifest adds behaviour samples of its own: each index's parser on fixed
bodies, its query builder on fixed seeds, and its URL checks. One that can't be described or
sampled is never approvable: the fingerprint refuses it.
"""

import hashlib
import inspect
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

MANIFEST = "civiscope-source-approval"
# Version 1 was the shorter profile summary of the first draft, version 2 the first manifest,
# version 3 sampled every index with one GOV.UK-shaped response; none was ever recorded. Any
# change to what the manifest contains, or how, takes a new version and invalidates earlier
# approvals.
MANIFEST_VERSION = 4
# What every policy version reads as inside the manifest (see the module docstring).
SEALED_VERSION = "named-by-fingerprint"

RECORD = re.compile(
    r"https://github\.com/AnasAEA/civiscope/(issues|pull)/[1-9][0-9]*#issuecomment-[1-9][0-9]*"
)
FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class ProfileApproval:
    # The comment that records the review and the owner's go, never a placeholder.
    record: str
    # profile_fingerprint() of the manifest the record approved.
    fingerprint: str
    # The manifest version that fingerprint was computed with.
    manifest_version: int
    # The source policy version the record approved. Behaviour changes need a new one.
    policy_version: str

    def __post_init__(self) -> None:
        if not RECORD.fullmatch(self.record):
            raise ValueError(
                f"approval record must be a comment on AnasAEA/civiscope, got {self.record!r}"
            )
        if not FINGERPRINT.fullmatch(self.fingerprint):
            raise ValueError(
                f"approval fingerprint must be sha256:<64 hex>, got {self.fingerprint!r}"
            )
        if not isinstance(self.manifest_version, int) or self.manifest_version < 1:
            raise ValueError(
                f"approval manifest version must be >= 1, got {self.manifest_version!r}"
            )
        if not self.policy_version:
            raise ValueError("approval needs the policy version it approved")


# Inputs for the behaviour samples. Fixed forever for a manifest version: changing them is a
# manifest change.
_SAMPLE_TIME = datetime(2026, 11, 1, tzinfo=UTC)
_SAMPLE_PATHS = (
    "/",
    "/robots.txt",
    "/government/news",
    "/government/news/",
    "/government/news/a-sample-page",
    "/government/speeches/a-sample-speech",
    "/government/announcements",
    "/search/news-and-communications.atom",
    "/api/search.json?q=sample",
    "/government/news/a-sample-page?utm_source=x",
    "/government/news/../../admin",
    "/government/news/a-sample-page#section",
)
_SAMPLE_HOSTS = ("https://{host}", "http://{host}", "https://{host}:8443", "https://evil.example")
_SAMPLE_SEEDS = (
    ("Ozone hole over Antarctica among the smallest on record in 2024", "Satellite records show "
     "the ozone hole reached its smallest extent since recovery began, scientists said."),
    ("Water notice", "Routine tests found no contamination and tap water remains safe."),
    ("", "x"),
)  # fmt: skip
# Bodies a parser must refuse or tolerate: the outcome is part of its behaviour.
_SAMPLE_ODD_BODIES = (b'{"results": {"link": "/x"}}', b"[]", b"not json")


def _json(value):
    """Plain JSON for dataclasses, pydantic models, tuples and enums, deterministically."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "__dataclass_fields__"):
        return {key: _json(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [_json(item) for item in value]
        return sorted(items, key=json.dumps) if isinstance(value, set | frozenset) else items
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


def _mapped_index_body(index) -> tuple[bytes, str]:
    """A response written in the index's own mapping (results, link, title, summary and date
    keys), so its parser has something to work on whatever the index: links on the index's
    origin, absolute and relative, one elsewhere, a date with and without a time and one that
    isn't a date, items without a link or with one that isn't text, an item that isn't an
    object, and more items than max_results. Returns it with the link a parser must find."""
    parts = urlsplit(index.endpoint)
    origin = f"{parts.scheme}://{parts.netloc}"
    first = f"{origin}/sample/first-result"

    def item(link=None, title=None, summary=None, date=None) -> dict:
        fields = (
            (index.link_key, link),
            (index.title_key, title),
            (index.summary_key, summary),
            (index.date_key, date),
        )
        return {key: value for key, value in fields if value is not None}

    results = [
        item(first, "First sample result", "What the first one is about", "2026-10-30T09:00:00Z"),
        item("/sample/relative-result", "Relative sample result", "A relative link", "2026-10-29"),
        item("https://elsewhere.example/page", "Elsewhere", None, "2026-10-28T08:00:00+01:00"),
        item(f"{origin}/sample/odd-date", "Odd date", "Not a date below", "30 October 2026"),
        item(title="No link"),
        {index.link_key: 42, index.title_key: "A link that isn't text"},
        "not an object",
        *(item(f"{origin}/sample/more-{n}", f"More {n}") for n in range(index.max_results)),
    ]
    return json.dumps({index.results_key: results}).encode(), first


def describe_index(index) -> dict:
    """The index's request and parser mapping, its parser revision, and what the parser does on
    a response in that mapping and on bodies it must refuse or tolerate. An index whose parser
    finds nothing in a response in its own mapping can't be approved: its samples would say
    nothing about it."""
    from civiscope_api.acquisition import planner as planning
    from civiscope_api.acquisition.planner import JsonSearchIndex

    if type(index) is not JsonSearchIndex:
        raise ValueError(f"{type(index).__name__} can't describe itself for an approval")
    sample_url = index.url("sample query")
    mapped, first = _mapped_index_body(index)
    parsed = _parse_samples(index, sample_url, (mapped, *_SAMPLE_ODD_BODIES))
    for sample in parsed[: len(_parse_modes(index))]:
        found = [candidate.get("url") for candidate in sample.get("result") or []]
        if first not in found:
            raise ValueError(
                f"the parser of index {index.endpoint} doesn't find {first} in a response in its "
                f"own mapping (mode {sample['mode']}): {sample.get('refused', 'no such result')}"
            )
    return {
        "kind": "json-search-index",
        "endpoint": index.endpoint,
        "query_param": index.query_param,
        "fixed_params": [list(pair) for pair in index.fixed_params],
        # The parser mapping: which result fields become a candidate.
        "parser": {
            "results_key": index.results_key,
            "link_key": index.link_key,
            "title_key": index.title_key,
            "summary_key": index.summary_key,
            "date_key": index.date_key,
            "max_results": index.max_results,
        },
        "parser_revision": planning.JSON_SEARCH_INDEX_REVISION,
        "samples": {"url": sample_url, "parsed": parsed},
    }


def _outcome(call):
    try:
        return {"result": _json(call())}
    except ValueError as error:
        return {"refused": f"{type(error).__name__}: {error}"}


def _parse_modes(index) -> list[dict]:
    """Each mode the parser has: cross-domain discovery parses strictly."""
    modes = [{}]
    if "strict" in inspect.signature(index.parse).parameters:
        modes.append({"strict": True})
    return modes


def _parse_samples(index, url: str, bodies) -> list[dict]:
    """The parser on each body, in each mode, the first body's outcomes first."""
    modes = _parse_modes(index)
    return [
        {"mode": mode, **_outcome(lambda body=body, mode=mode: index.parse(body, url, **mode))}
        for body in bodies
        for mode in modes
    ]


def describe_planner(planner) -> dict:
    from civiscope_api.acquisition import planner as planning
    from civiscope_api.acquisition.planner import (
        CandidateSummary,
        GapQueryPlanner,
        PlannerState,
        identify_gap,
    )

    if type(planner) is not GapQueryPlanner:
        raise ValueError(f"{type(planner).__name__} can't describe itself for an approval")
    terms = ("ozone", "hole", "antarctic", "recovery", "satellite", "record", "smallest")
    states = [
        PlannerState(
            seed_title="Sample",
            seed_terms=terms,
            seed_declared_at=_SAMPLE_TIME,
            candidates=candidates,
            gap=identify_gap(candidates, _SAMPLE_TIME),
            previous_queries=previous,
            rounds_left=rounds,
        )
        for candidates, previous, rounds in (
            ((), (), 2),
            ((), ("ozone hole antarctic recovery",), 1),
            ((), (), 0),
            (
                tuple(
                    CandidateSummary(
                        url=f"https://example.invalid/{n}",
                        method="feed",
                        hint="ozone hole",
                        relevance=0.6,
                    )
                    for n in range(4)
                ),
                (),
                2,
            ),  # fmt: skip
        )
    ]
    return {
        "algorithm": "civiscope-gap-query-planner",
        "revision": planning.GAP_QUERY_PLANNER_REVISION,
        "parameters": {
            "max_rounds": planning.MAX_ROUNDS,
            "strongly_related": planning.STRONGLY_RELATED,
            "enough_related": planning.ENOUGH_RELATED,
            "query_terms": planning.QUERY_TERMS,
        },
        "samples": [_json(planner.propose(state)) for state in states],
    }


def describe_source(source, budget) -> dict:
    """The discovery side of a manifest. The built-in adapter is described here; another one
    provides ``approval_scope(budget)``: its publishers and aliases, its indexes in order with
    their response mappings, its planner version and bounds, its redirect scopes and the fetch
    limits it derives from the budget."""
    from civiscope_api.acquisition import planner as planning
    from civiscope_api.acquisition.collector import MIN_DISCOVERY_RELEVANCE
    from civiscope_api.acquisition.planner import PlannedSource
    from civiscope_api.acquisition.rank import SEED_TERM_LIMIT

    if hasattr(source, "approval_scope"):
        return {
            "adapter": type(source).__name__,
            "scope": _json(source.approval_scope(budget)),
            "samples": _adapter_samples(source),
        }
    if type(source) is not PlannedSource:
        raise ValueError(f"{type(source).__name__} can't describe itself for an approval")
    return {
        "adapter": "planned-source",
        "revision": planning.PLANNED_SOURCE_REVISION,
        # Feeds come from the policy's discovery endpoints, in order, then the indexes, in order.
        "feeds": [endpoint.url for endpoint in source.policy.discovery_endpoints],
        "indexes": [describe_index(source.index)],
        "planner": describe_planner(source.planner),
        "query_limits": {
            "max_rounds": source.max_rounds,
            "seed_terms": planning.PLANNER_SEED_TERMS,
            "hint_characters": planning.PLANNER_HINT_CHARACTERS,
            "seed_term_limit": SEED_TERM_LIMIT,
            "min_discovery_relevance": MIN_DISCOVERY_RELEVANCE,
        },
    }


def _sample_urls(policy) -> list[str]:
    """For each origin: a page under each prefix and the prefix itself, then the root and a path
    outside every prefix. A prefix may or may not end with a slash, so pages are joined with one:
    "/news" + "sample-page" would be outside "/news" and every answer about it the same."""
    urls = []
    for rule in sorted(policy.allowed_origins, key=lambda rule: (rule.host, rule.scheme)):
        base = f"{rule.scheme}://{rule.host}"
        for prefix in sorted(rule.path_prefixes):
            page = f"{base}{prefix.rstrip('/')}/sample-page"
            urls += [f"{base}{prefix}", page, f"{page}?q=1"]
        urls += [f"{base}/sample-page", f"{base}/outside-every-prefix"]
    return urls


def _adapter_samples(source) -> dict:
    """What another adapter does on fixed inputs, through the methods discovery calls: each
    index's parser, the query builder, and the publisher and search URL checks. Its own
    approval_scope binds the numbers; these bind the code."""
    from civiscope_api.contracts import ArtifactVersion

    indexes = tuple(getattr(source, "indexes", ()))
    queries = getattr(source, "queries", None)
    if not indexes or queries is None:
        raise ValueError(
            f"{type(source).__name__} has no indexes or query builder to sample for an approval"
        )
    urls = _sample_urls(source.policy)
    urls += [index.url("sample query") for index in indexes]
    samples = {
        "indexes": [describe_index(index) for index in indexes],
        "queries": [
            _outcome(
                lambda title=title, text=text: queries(
                    ArtifactVersion.model_construct(title=title, text=text)
                )
            )
            for title, text in _SAMPLE_SEEDS
        ],
    }
    for name in ("publisher_for", "permits_search"):
        check = getattr(source, name, None)
        if check is not None:
            samples[name] = [[url, _json(check(url))] for url in urls]
    return samples


def _publishers(profile, discovery: dict) -> list[dict]:
    if "publishers" in discovery.get("scope", {}):
        return discovery["scope"]["publishers"]
    # One publisher per origin, no aliases: the built-in adapters take pages from the policy's
    # own origins only.
    return [
        {"origin": _json(rule), "aliases": [], "page_prefixes": list(profile.page_prefixes)}
        for rule in profile.policy.allowed_origins
    ]


def _execution_limits() -> dict:
    from civiscope_api import checkpoint_store, worker

    return {
        "live_collection_timeout_seconds": worker.LIVE_COLLECTION_TIMEOUT_SECONDS,
        "analysis_timeout_seconds": worker.ANALYSIS_TIMEOUT_SECONDS,
        "finish_margin_seconds": worker.FINISH_MARGIN_SECONDS,
        "lease_seconds": checkpoint_store.LEASE_SECONDS,
        "live_lease_seconds": checkpoint_store.LIVE_LEASE_SECONDS,
        "max_attempts": checkpoint_store.MAX_ATTEMPTS,
    }


def _behaviour(profile, policy) -> dict:
    hosts = sorted({rule.host for rule in policy.allowed_origins})
    urls = [
        pattern.format(host=host) + path
        for host in hosts
        for pattern in _SAMPLE_HOSTS
        for path in _SAMPLE_PATHS
    ]
    return {
        "policy_permits": [url for url in urls if policy.permits(url)],
        "accepts_page": [url for url in urls if profile.accepts_page(url)],
    }


def _seal(value):
    """The manifest with every policy version replaced: an approved version names the
    fingerprint, so it can't be part of it."""
    if isinstance(value, dict):
        sealed = {key: _seal(item) for key, item in value.items()}
        if "policy_id" in sealed and "version" in sealed:
            sealed["version"] = SEALED_VERSION
        return sealed
    if isinstance(value, list):
        return [_seal(item) for item in value]
    return value


def approval_manifest(profile) -> dict:
    """Everything an approval covers, as plain JSON."""
    from civiscope_api.acquisition.collector import AcquisitionOptions
    from civiscope_api.acquisition.fetch import FetchLimits

    policy = profile.policy
    if profile.fixture is not None or profile.dynamic_external:
        # Fixtures never run live and the per-URL profile is never open: nothing to approve.
        discovery = {"adapter": "fixture" if profile.fixture is not None else "dynamic-external"}
    else:
        source = profile.source(None)
        # The collector checks every request against the adapter's policy, not the profile's.
        policy = source.policy
        if policy != profile.policy:
            raise ValueError(
                f"{type(source).__name__} collects under another policy than profile "
                f"{profile.name} names"
            )
        discovery = describe_source(source, profile.budget)
    return _seal(
        {
            "manifest": MANIFEST,
            "manifest_version": MANIFEST_VERSION,
            "profile": {
                "name": profile.name,
                "open_participation": profile.open_participation,
                "dynamic_external": profile.dynamic_external,
                "fixture": profile.fixture is not None,
            },
            "policy": _json(policy),
            "publishers": _publishers(profile, discovery),
            "documents": {
                "page_prefixes": list(profile.page_prefixes),
                "max_depth": profile.max_depth,
            },
            "discovery": discovery,
            "limits": {
                "acquisition": {
                    "budget": _json(profile.budget),
                    "contribution_budget": _json(profile.contribution_budget),
                    "fetch": _json(FetchLimits()),
                    "options": _json(AcquisitionOptions()),
                },
                "execution": _execution_limits(),
            },
            "behaviour": _behaviour(profile, policy),
        }
    )


def canonical(manifest: dict) -> str:
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def profile_fingerprint(profile) -> str:
    return "sha256:" + hashlib.sha256(canonical(approval_manifest(profile)).encode()).hexdigest()


def fingerprint_tag(fingerprint: str) -> str:
    """What an approved policy version ends with, after a dot."""
    return fingerprint.removeprefix("sha256:")[:16]


def approval_problem(profile) -> str | None:
    """Why the release stage can't run this profile yet, or None."""
    approval = profile.approval
    if approval is None:
        return f"source profile {profile.name} has no recorded approval"
    if approval.manifest_version != MANIFEST_VERSION:
        return (
            f"source profile {profile.name} was approved with manifest version "
            f"{approval.manifest_version}, this build uses {MANIFEST_VERSION}: review it again"
        )
    try:
        current = profile_fingerprint(profile)
    except ValueError as error:
        return f"source profile {profile.name} can't be fingerprinted: {error}"
    version = profile.policy.version
    if approval.policy_version != version:
        return (
            f"source profile {profile.name} was approved as policy version "
            f"{approval.policy_version}, it is now {version}: review it again"
        )
    if approval.fingerprint != current:
        return (
            f"source profile {profile.name} changed since its approval (approved "
            f"{approval.fingerprint}, now {current}): review it again under a new policy version "
            f"ending .{fingerprint_tag(current)}"
        )
    if not version.endswith(f".{fingerprint_tag(current)}"):
        return (
            f"source profile {profile.name} has policy version {version}, which doesn't name its "
            f"fingerprint: an approved version ends with .{fingerprint_tag(current)}, so one "
            "version always means one reviewed behaviour"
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
                "manifest": approval_manifest(profile),
                "fingerprint": profile_fingerprint(profile),
                "policy_version": profile.policy.version,
                "approved_policy_version_ends_with": "."
                + fingerprint_tag(profile_fingerprint(profile)),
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
