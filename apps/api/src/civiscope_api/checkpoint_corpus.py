"""The authored development corpus: a few fictional linked pages and one feed, served locally.

``fixtures/corpus/synthetic-manifest.json`` is the whole interface. Replacing the directory with
another corpus in the same format changes what the checkpoint explores; nothing here names a page.
Neither the corpus, the source policy, the budget nor the boundary is request-controlled.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from pydantic import Field

from civiscope_api.acquisition import FeedSource, collect, fixture_boundary
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)
from civiscope_api.contracts.common import (
    ContractModel,
    HttpUrlStr,
    Identifier,
    Sha256Digest,
    ShortText,
    sha256_digest,
)

CORPUS_DIR = Path(__file__).with_name("fixtures") / "corpus"
MANIFEST_NAME = "synthetic-manifest.json"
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
    file: str = Field(pattern=r"^synthetic-[a-z0-9-]+\.(html|xml)$")
    content_type: str = Field(pattern=r"^(text/html|application/(rss|atom)\+xml)$")
    role: Identifier
    declared_published_at: str | None = None
    sha256: Sha256Digest
    expected_links: tuple[HttpUrlStr, ...] = ()


class CorpusManifest(ContractModel):
    synthetic: bool
    corpus_id: Identifier
    version: Identifier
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


@cache
def load_corpus(directory: Path = CORPUS_DIR) -> CorpusManifest:
    manifest = CorpusManifest.model_validate(json.loads((directory / MANIFEST_NAME).read_text()))
    if not manifest.synthetic:
        raise ValueError("only a corpus marked synthetic may be served")
    policy = manifest.policy
    for seed in manifest.seed_urls:
        if not policy.permits(seed):
            raise ValueError("corpus seed is outside its own allowed origins")
    for document in manifest.documents:
        if sha256_digest((directory / document.file).read_bytes()) != document.sha256:
            raise ValueError(f"corpus file does not match its manifest digest: {document.file}")
    return manifest


def is_seed(url: str | None) -> bool:
    return url in load_corpus().seed_urls


def acquisition_request(job_id: str, report_id: str, seed_url: str) -> AcquisitionRequest:
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=report_id,
        seed_url=seed_url,
        source_policy=load_corpus().policy.ref,
        max_depth=MAX_DEPTH,
        budget=BUDGET,
    )


@asynccontextmanager
async def corpus_server(
    requested: list[str] | None = None, directory: Path = CORPUS_DIR
) -> AsyncIterator[int]:
    """Serve the corpus on an ephemeral loopback port. ``requested`` records every URL asked for."""
    manifest = load_corpus(directory)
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
        return web.Response(
            body=(directory / document.file).read_bytes(), content_type=document.content_type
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
    request: AcquisitionRequest, environment: str, requested: list[str] | None = None
) -> InvestigationRunResult:
    if environment not in ("development", "test"):
        raise ValueError("checkpoint fixtures are unavailable in hosted environments")
    if not is_seed(request.seed_url) or request != acquisition_request(
        request.run_id, request.investigation_id, request.seed_url
    ):
        raise ValueError("checkpoint request differs from trusted fixture configuration")
    policy = load_corpus().policy
    async with corpus_server(requested) as port:
        return await collect(
            request,
            sources={policy.policy_id: FeedSource(policy)},
            # Only allowlisted hosts are mapped; every other name stays unreachable.
            boundary=fixture_boundary(
                {rule.host: f"127.0.0.1:{port}" for rule in policy.allowed_origins},
                environment=environment,
            ),
        )
