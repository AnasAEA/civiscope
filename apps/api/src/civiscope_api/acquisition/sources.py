"""Source adapters: how additional candidate URLs are discovered for one source policy.

An adapter can only propose candidates and can only reach the network through the context it is
given, which enforces the policy, the network boundary and the discovery budget. Hyperlink
discovery is done by the collector itself for every adapter.
"""

from dataclasses import dataclass
from typing import Protocol

from civiscope_api.acquisition.feeds import FeedError, parse_feed
from civiscope_api.acquisition.fetch import FEED_TYPES
from civiscope_api.contracts import ArtifactVersion, DeclaredDate, DiscoveryMethod, SourcePolicy


@dataclass(frozen=True)
class Candidate:
    """A URL proposed for collection, with whatever came with it."""

    url: str
    method: DiscoveryMethod
    parent_url: str
    hint: str = ""
    declared_published_at: DeclaredDate | None = None
    index_timestamp: DeclaredDate | None = None


class DiscoveryContext(Protocol):
    seed: ArtifactVersion
    seed_feed_urls: tuple[str, ...]
    vocabulary: frozenset[str]

    @property
    def discovery_requests_left(self) -> int: ...

    async def fetch(self, url: str, *, accept: frozenset[str]) -> bytes | None:
        """Fetch one discovery document within policy and budget. None when it is unavailable."""
        ...

    def note_unavailable(self, url: str, reason: str) -> None:
        """Record that a discovery document could not be used."""
        ...


class SourceAdapter(Protocol):
    policy: SourcePolicy

    async def discover(self, context: DiscoveryContext) -> list[Candidate]: ...


@dataclass(frozen=True)
class FeedSource:
    """Discovers candidates from the policy's feeds and from feeds the seed page advertises."""

    policy: SourcePolicy

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        feed_urls = [endpoint.url for endpoint in self.policy.discovery_endpoints]
        feed_urls += [url for url in context.seed_feed_urls if self.policy.permits(url)]
        candidates: list[Candidate] = []
        for feed_url in dict.fromkeys(feed_urls):
            body = await context.fetch(feed_url, accept=FEED_TYPES)
            if body is None:
                continue
            try:
                entries = parse_feed(body, base_url=feed_url)
            except FeedError as error:
                context.note_unavailable(feed_url, str(error))
                continue
            candidates += [
                Candidate(
                    url=entry.url,
                    method=DiscoveryMethod.FEED,
                    parent_url=feed_url,
                    hint=f"{entry.title} {entry.summary}".strip(),
                    declared_published_at=entry.declared_published_at,
                )
                for entry in entries
            ]
        return candidates
