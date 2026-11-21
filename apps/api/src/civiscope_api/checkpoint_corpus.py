"""Authored fictional corpora served locally to the real collector: the development checkpoint.

Each corpus is a manifest plus the directory holding its files. Which corpora exist is trusted
configuration (``FIXTURE_FAMILIES``); a report only names a seed URL, and the seed decides the
family. Neither the corpus, the source policy, the budget nor the boundary is request-controlled.
Nothing here names a page.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from aiohttp import web
from pydantic import Field

from civiscope_api.acquisition import FeedSource, collect, fixture_boundary
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
    SourcePolicyRef,
)
from civiscope_api.contracts.common import (
    ContractModel,
    HttpUrlStr,
    Identifier,
    Sha256Digest,
    ShortText,
    sha256_digest,
)
from civiscope_api.settings import REPO_ROOT

CORPUS_DIR = Path(__file__).with_name("fixtures") / "corpus"
DATA_DIR = REPO_ROOT / "data" / "synthetic"
MANIFEST_NAME = "synthetic-manifest.json"
ALT_MANIFEST_NAME = "dataset_initial.json"
COLLECTION_ID = "checkpoint-fixture"
MAX_DEPTH = 2
BUDGET = AcquisitionBudget(
    max_page_fetches=8,
    max_discovery_requests=2,
    max_elapsed_seconds=10,
    max_response_bytes=100_000,
    max_concurrency=2,
    max_retries_per_url=0,
)


class CorpusDocument(ContractModel):
    """One served file. ``url`` is fictional; ``file`` is relative to the corpus directory."""

    id: Identifier
    url: HttpUrlStr
    file: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*\.(html|xml)$")
    content_type: str = Field(pattern=r"^(text/html|application/(rss|atom)\+xml)$")
    role: Identifier
    declared_published_at: str | None = None
    sha256: Sha256Digest
    expected_links: tuple[HttpUrlStr, ...] = ()
    fixture_http_status: Literal[401] | None = None


class CorpusManifest(ContractModel):
    synthetic: bool
    corpus_id: Identifier
    version: Identifier
    corpus_revision: Identifier | None = None
    description: ShortText
    reuse: ShortText
    family_id: Identifier
    split: Identifier
    allowed_origins: tuple[OriginRule, ...] = Field(min_length=1)
    robots_txt: str
    seed_urls: tuple[HttpUrlStr, ...] = Field(min_length=1)
    feed_urls: tuple[HttpUrlStr, ...] = ()
    documents: tuple[CorpusDocument, ...] = Field(min_length=1)

    @property
    def policy(self) -> SourcePolicy:
        """The reviewed scope. Documents outside it are in the corpus only as negative controls."""
        return SourcePolicy(
            policy_id=self.corpus_id,
            version=self.version,
            description=self.description,
            reuse_purpose=self.reuse,
            allowed_origins=self.allowed_origins,
            discovery_endpoints=tuple(DiscoveryEndpoint(url=url) for url in self.feed_urls),
            min_request_interval_seconds=0,
        )


CONTROL_ROLES = ("out-of-policy-control", "out_of_policy")


def _served_role(intended: str) -> str:
    """Keep only what serving needs. Evaluation labels such as denial or paraphrase stay out."""
    if intended in CONTROL_ROLES:
        return "out-of-policy-control"
    return intended if intended in ("seed", "feed") else "document"


def _contained_file(directory: Path, name: str) -> Path:
    """The file ``name`` directly inside ``directory``, refusing anything that resolves outside."""
    root = directory.resolve()
    path = (directory / name).resolve()
    if path.parent != root:
        raise ValueError(f"corpus file escapes {directory}: {name}")
    if not path.is_file():
        raise ValueError(f"corpus file not found in {directory}: {name}")
    return path


def _resolve_file(directory: Path, raw_path: str) -> str:
    """Accept ``name`` or ``.../<family directory>/name``, never another family's file.

    Manifests give repository-relative paths such as data/synthetic/<family>/<file>. Taking only
    the last component would silently serve a same-named file from the wrong family.
    """
    parts = Path(raw_path).parts
    if (
        not parts
        or Path(raw_path).is_absolute()
        or "\\" in raw_path
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ValueError(f"corpus fixture path is not a plain relative path: {raw_path!r}")
    if len(parts) > 1 and parts[-2] != directory.name:
        raise ValueError(
            f"corpus fixture path {raw_path!r} points outside the family directory {directory.name}"
        )
    _contained_file(directory, parts[-1])
    return parts[-1]


def _scoped_origins(documents: list[dict]) -> list[dict]:
    """One exact path per in-policy document, grouped by origin. Never the whole host.

    A host-wide rule would also permit an excluded control that lives on the same host.
    """
    paths: dict[tuple[str, str, int | None], list[str]] = {}
    for doc in documents:
        if doc["role"] in CONTROL_ROLES:
            continue
        parts = urlsplit(doc["url"])
        if parts.query or parts.fragment:
            raise ValueError(f"corpus document {doc['id']} URL has a query or fragment")
        origin = (parts.scheme, (parts.hostname or "").lower(), parts.port)
        paths.setdefault(origin, [])
        if parts.path not in paths[origin]:
            paths[origin].append(parts.path or "/")
    return [
        {"scheme": scheme, "host": host, "port": port, "path_prefixes": prefixes}
        for (scheme, host, port), prefixes in paths.items()
    ]


def _adapt_manifest(raw: dict, directory: Path) -> dict:
    """Adapt the evaluation dataset manifest (issue #3) to CorpusManifest when needed."""
    if "corpus_id" in raw:
        return raw
    if raw.get("replay_mode", "static_snapshot") != "static_snapshot":
        raise ValueError("checkpoint fixtures only support static_snapshot replay")
    family_id = raw.get("family_id", "synthetic-family")
    revision = raw.get("corpus_revision")
    docs_in = raw.get("documents", ())
    documents: list[dict] = []
    seed_urls: list[str] = list(raw.get("seed_urls", ()))
    feed_urls: list[str] = list(raw.get("feed_urls", ()))
    reuses: list[str] = []

    for item in docs_in:
        doc_id = item.get("id") or item.get("item_id")
        url = item.get("url") or item.get("fictional_source_url")
        raw_file = item.get("file") or item.get("fixture_path")
        if not doc_id or not url or not raw_file:
            raise ValueError("corpus document must specify id/item_id, url and file/fixture_path")
        filename = _resolve_file(directory, raw_file)
        content_type = item.get("content_type") or (
            "application/rss+xml" if filename.endswith(".xml") else "text/html"
        )
        role = _served_role(item.get("role") or item.get("intended_evidence_role", "document"))
        declared = item.get("declared_published_at") or item.get("declared_publication_date")
        expected = item.get("expected_links") or item.get("expected_explicit_links", ())
        digest = item.get("sha256")
        if digest is None:
            if revision is not None:
                raise ValueError(f"versioned corpus document {doc_id} needs a sha256 digest")
            digest = sha256_digest(_contained_file(directory, filename).read_bytes())
        if item.get("reuse_permission"):
            reuses.append(item["reuse_permission"])
        if role == "seed" and url not in seed_urls:
            seed_urls.append(url)
        if role == "feed" and url not in feed_urls:
            feed_urls.append(url)
        documents.append(
            {
                "id": doc_id,
                "url": url,
                "file": filename,
                "content_type": content_type,
                "role": role,
                "declared_published_at": declared,
                "sha256": digest,
                "expected_links": tuple(expected),
                "fixture_http_status": item.get("fixture_http_status"),
            }
        )

    has_default_feed = (directory / "feed.xml").is_file()
    feed_digest = raw.get("feed_sha256")
    if feed_digest is not None and not has_default_feed:
        raise ValueError("feed_sha256 requires a feed.xml file")
    if not any(d["role"] == "feed" for d in documents) and has_default_feed:
        if feed_digest is None:
            if revision is not None:
                raise ValueError("versioned corpus feed.xml needs a feed_sha256 digest")
            feed_digest = sha256_digest(_contained_file(directory, "feed.xml").read_bytes())
        seed_parts = urlsplit(seed_urls[0]) if seed_urls else None
        feed_url = (
            feed_urls[0]
            if feed_urls
            else f"{seed_parts.scheme}://{seed_parts.netloc}/feed.xml"
            if seed_parts and seed_parts.netloc
            else None
        )
        if feed_url:
            if feed_url not in feed_urls:
                feed_urls.append(feed_url)
            documents.append(
                {
                    "id": f"{family_id}-feed",
                    "url": feed_url,
                    "file": "feed.xml",
                    "content_type": "application/rss+xml",
                    "role": "feed",
                    "declared_published_at": None,
                    "sha256": feed_digest,
                    "expected_links": (),
                }
            )

    allowed_origins = raw.get("allowed_origins") or _scoped_origins(documents)

    return {
        "synthetic": raw.get("synthetic", False),
        "corpus_id": raw.get("corpus_id", f"corpus-{family_id}"),
        "version": raw.get("version", "2026-11-16"),
        "corpus_revision": revision,
        "description": raw.get("description", f"Synthetic evaluation corpus family {family_id}."),
        "reuse": raw.get("reuse") or (reuses[0] if reuses else "synthetic_eval_only"),
        "family_id": family_id,
        "split": raw.get("split", "development"),
        "allowed_origins": allowed_origins,
        "robots_txt": raw.get("robots_txt", "User-agent: *\nAllow: /\n"),
        "seed_urls": seed_urls,
        "feed_urls": feed_urls,
        "documents": documents,
    }


def _is_reserved_fixture_host(host: str | None) -> bool:
    return bool(host) and (
        host in ("example", "test") or host.endswith(".example") or host.endswith(".test")
    )


@dataclass(frozen=True)
class FixtureFamily:
    """One corpus: its manifest and the directory its fixture files must stay inside."""

    directory: Path
    manifest: Path

    @classmethod
    def in_directory(cls, directory: Path) -> "FixtureFamily":
        """A corpus whose manifest sits next to its files, like the internal one."""
        for name in (MANIFEST_NAME, ALT_MANIFEST_NAME):
            if (directory / name).is_file():
                return cls(directory, directory / name)
        raise ValueError(f"no corpus manifest in {directory}")


INTERNAL_FAMILY = FixtureFamily(CORPUS_DIR, CORPUS_DIR / MANIFEST_NAME)

# Trusted development configuration: the families whose seeds the checkpoint accepts. Only
# train/development families belong here; held-out families stay unseen until scoring.
FIXTURE_FAMILIES = (
    INTERNAL_FAMILY,
    FixtureFamily(DATA_DIR / "boue_bleue_toxique", DATA_DIR / "dataset_boue_bleue_toxique.json"),
)
SCORING_ONLY_SPLITS = ("held-out", "held_out", "test")


@cache
def load_corpus(family: FixtureFamily = INTERNAL_FAMILY) -> CorpusManifest:
    directory, manifest_path = family.directory, family.manifest
    raw = json.loads(manifest_path.read_text())
    manifest = CorpusManifest.model_validate(_adapt_manifest(raw, directory))
    if not manifest.synthetic:
        raise ValueError("only a corpus marked synthetic may be served")
    for document in manifest.documents:
        host = urlsplit(document.url).hostname
        if not _is_reserved_fixture_host(host):
            raise ValueError(
                f"corpus document {document.id} ({document.file}) in {manifest_path.name} "
                f"must use .example or .test: {document.url}"
            )
        if sha256_digest(_contained_file(directory, document.file).read_bytes()) != document.sha256:
            raise ValueError(f"corpus file does not match its manifest digest: {document.file}")
    for origin in manifest.allowed_origins:
        if not _is_reserved_fixture_host(origin.host):
            raise ValueError(
                f"fixture origin in {manifest_path.name} must use .example or .test: {origin.host}"
            )
    _check_unambiguous(manifest, manifest_path.name)
    return manifest


@cache
def registered_families() -> tuple[FixtureFamily, ...]:
    """Load every configured family once and refuse a registry that is ambiguous."""
    seeds: dict[str, FixtureFamily] = {}
    policies: dict[str, FixtureFamily] = {}
    for family in FIXTURE_FAMILIES:
        manifest = load_corpus(family)
        if manifest.split in SCORING_ONLY_SPLITS:
            raise ValueError(
                f"{family.manifest.name} is split {manifest.split!r}; held-out families are for "
                "scoring only and cannot be served by the checkpoint"
            )
        if manifest.corpus_id in policies:
            raise ValueError(f"two fixture families use the policy ID {manifest.corpus_id}")
        policies[manifest.corpus_id] = family
        for seed in manifest.seed_urls:
            if seed in seeds:
                raise ValueError(f"two fixture families claim the seed {seed}")
            seeds[seed] = family
    return FIXTURE_FAMILIES


def family_for_seed(url: str | None) -> FixtureFamily | None:
    for family in registered_families():
        if url in load_corpus(family).seed_urls:
            return family
    return None


def family_for_policy(ref: SourcePolicyRef) -> FixtureFamily | None:
    for family in registered_families():
        if load_corpus(family).policy.ref == ref:
            return family
    return None


def _check_unambiguous(manifest: CorpusManifest, name: str) -> None:
    """Refuse a manifest whose policy and documents disagree, instead of guessing access."""
    ids = [document.id for document in manifest.documents]
    urls = [document.url for document in manifest.documents]
    for label, values in (("id", ids), ("URL", urls)):
        repeated = sorted({value for value in values if values.count(value) > 1})
        if repeated:
            raise ValueError(f"{name}: document {label} listed more than once: {repeated[0]}")
    served: dict[tuple[str | None, str], str] = {}
    for document in manifest.documents:
        parts = urlsplit(document.url)
        # The fixture server answers by host name and decoded path only. Anything else in a URL
        # (scheme, port, letter case, %-escapes, query) could let two documents share a response.
        if (
            parts.scheme != "http"
            or parts.port is not None
            or parts.query
            or parts.fragment
            or "%" in parts.path
            or normalize_url(document.url) != document.url
        ):
            raise ValueError(
                f"{name}: document {document.id} must use a plain http://host/path URL: "
                f"{document.url}"
            )
        key = (parts.hostname, parts.path)
        if key in served:
            raise ValueError(
                f"{name}: documents {served[key]} and {document.id} would be served at the same "
                f"address ({document.url})"
            )
        served[key] = document.id
    policy = manifest.policy
    for seed in manifest.seed_urls:
        if not policy.permits(seed):
            raise ValueError(f"{name}: seed is outside its own allowed origins: {seed}")
    for document in manifest.documents:
        # An excluded control must stay unreachable, whatever the origin rules say.
        if document.role in CONTROL_ROLES and policy.permits(document.url):
            raise ValueError(
                f"{name}: out-of-policy control {document.id} is permitted by allowed_origins "
                f"({document.url}); narrow the origin paths"
            )
        if document.fixture_http_status is not None and (
            document.url in manifest.seed_urls
            or document.url in manifest.feed_urls
            or document.content_type != "text/html"
            or not policy.permits(document.url)
        ):
            raise ValueError(f"{name}: HTTP 401 requires an in-policy, non-seed HTML document")


def is_seed(url: str | None) -> bool:
    return family_for_seed(url) is not None


# A contribution adds exactly one page: the document itself, with no link following and no feed
# request (#38 decision C).
CONTRIBUTION_BUDGET = BUDGET.model_copy(update={"max_page_fetches": 1, "max_discovery_requests": 0})


def contributable(family: FixtureFamily, url: str | None) -> bool:
    """True for a registered, in-policy HTML document of ``family``: never a feed, a control, a
    page of another family or an arbitrary URL."""
    manifest = load_corpus(family)
    return any(
        document.url == url
        and document.content_type == "text/html"
        and document.role not in CONTROL_ROLES
        and manifest.policy.permits(document.url)
        for document in manifest.documents
    )


def contribution_request(
    job_id: str, investigation_id: str, url: str, family: FixtureFamily
) -> AcquisitionRequest:
    """Depth-0 collection of one contributed page, bound to the investigation's own family."""
    if not contributable(family, url):
        raise ValueError("not a registered in-policy HTML document of the investigation's family")
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=investigation_id,
        seed_url=url,
        source_policy=load_corpus(family).policy.ref,
        max_depth=0,
        budget=CONTRIBUTION_BUDGET,
    )


def _trusted(request: AcquisitionRequest, family: FixtureFamily) -> bool:
    """The request is exactly what trusted configuration builds: a seed run or a contribution."""
    if request.max_depth == 0:
        if not contributable(family, request.seed_url):
            return False
        return request == contribution_request(
            request.run_id, request.investigation_id, request.seed_url, family
        )
    return request.seed_url in load_corpus(family).seed_urls and request == acquisition_request(
        request.run_id, request.investigation_id, request.seed_url, family
    )


def acquisition_request(
    job_id: str, report_id: str, seed_url: str, family: FixtureFamily | None = None
) -> AcquisitionRequest:
    family = family or family_for_seed(seed_url)
    if family is None:
        raise ValueError("the seed URL is not part of a configured fixture family")
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=report_id,
        seed_url=seed_url,
        source_policy=load_corpus(family).policy.ref,
        max_depth=MAX_DEPTH,
        budget=BUDGET,
    )


@asynccontextmanager
async def corpus_server(
    requested: list[str] | None = None, family: FixtureFamily = INTERNAL_FAMILY
) -> AsyncIterator[int]:
    """Serve the corpus on an ephemeral loopback port. ``requested`` records every URL asked for."""
    manifest = load_corpus(family)
    if manifest.split in SCORING_ONLY_SPLITS:
        raise ValueError(
            "held-out families are for scoring only and cannot be served by the checkpoint"
        )
    documents = {
        (urlsplit(document.url).hostname, urlsplit(document.url).path): document
        for document in manifest.documents
    }

    async def serve(request: web.Request) -> web.Response:
        host = request.host.rsplit(":", 1)[0]
        if requested is not None:
            requested.append(f"http://{host}{request.path}")
        if request.path == "/robots.txt":
            return web.Response(text=manifest.robots_txt)
        document = documents.get((host, request.path))
        if document is None:
            raise web.HTTPNotFound
        if document.fixture_http_status == 401:
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="fixture"'})
        return web.Response(
            body=_contained_file(family.directory, document.file).read_bytes(),
            content_type=document.content_type,
        )

    app = web.Application()
    app.router.add_get("/{path:.*}", serve)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


async def collect_corpus(
    request: AcquisitionRequest,
    environment: str,
    requested: list[str] | None = None,
    family: FixtureFamily | None = None,
) -> InvestigationRunResult:
    """Collect one fixture run. ``family`` is for tests; the worker lets the policy decide."""
    if environment not in ("development", "test"):
        raise ValueError("checkpoint fixtures are unavailable in hosted environments")
    family = family or family_for_policy(request.source_policy)
    if family is None or not _trusted(request, family):
        raise ValueError("checkpoint request differs from trusted fixture configuration")
    policy = load_corpus(family).policy
    async with corpus_server(requested, family) as port:
        return await collect(
            request,
            sources={policy.policy_id: FeedSource(policy)},
            # Only allowlisted hosts are mapped; every other name stays unreachable.
            boundary=fixture_boundary(
                {rule.host: f"127.0.0.1:{port}" for rule in policy.allowed_origins},
                environment=environment,
            ),
        )
