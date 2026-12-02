"""Job-scoped admission for the disposable public link demonstration."""

from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

from civiscope_api.acquisition.external import (
    EXTENDED_EXTERNAL_URL_LENGTH,
    external_url_policy,
    is_public_external_url,
)
from civiscope_api.acquisition.rank import MIN_DISCOVERY_RELEVANCE, relevance, url_words
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.urls import origin_of, site_key_of
from civiscope_api.contracts import OriginRule, OutgoingLink, SourcePolicy

MAX_ORIGINS = 5
MAX_DOCUMENTS = 20


@dataclass(frozen=True)
class PublicLinkSource:
    seed_url: str
    policy: SourcePolicy
    allow_safe_query: bool = False
    max_url_length: int = 300
    context_window: int = 0
    use_site_diversity: bool = False
    max_per_site: int | None = None
    max_seed_site_followups: int | None = None

    @classmethod
    def for_seed(
        cls,
        seed_url: str,
        *,
        allow_safe_query: bool = False,
        max_url_length: int = 300,
        context_window: int = 0,
        use_site_diversity: bool = False,
        max_per_site: int | None = None,
        max_seed_site_followups: int | None = None,
    ) -> "PublicLinkSource":
        if not is_public_external_url(
            seed_url, allow_safe_query=allow_safe_query, max_length=max_url_length
        ):
            raise ValueError("the demo needs a canonical public HTTPS article URL")
        return cls(
            seed_url,
            external_url_policy(
                seed_url,
                policy_id="public-link-demo",
                version="2",
                max_requests_per_host=6,
                allow_safe_query=allow_safe_query,
                max_url_length=max_url_length,
            ),
            allow_safe_query=allow_safe_query,
            max_url_length=max_url_length,
            context_window=context_window,
            use_site_diversity=use_site_diversity,
            max_per_site=max_per_site,
            max_seed_site_followups=max_seed_site_followups,
        )

    @classmethod
    def for_seed_candidate(cls, seed_url: str) -> "PublicLinkSource":
        """Opt-in candidate profile with site-level diversity, context scoring, and safe queries."""
        return cls.for_seed(
            seed_url,
            allow_safe_query=True,
            max_url_length=EXTENDED_EXTERNAL_URL_LENGTH,
            context_window=120,
            use_site_diversity=True,
            max_per_site=2,
            max_seed_site_followups=1,
        )

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        return []

    def publisher_for(self, url: str) -> str:
        return site_key_of(url) if self.use_site_diversity else origin_of(url)

    def admit_links(
        self,
        links: tuple[OutgoingLink, ...],
        parent_url: str,
        vocabulary: frozenset[str],
        admitted: set[str],
        *,
        parent_text: str = "",
    ) -> list[tuple[str, OriginRule]]:
        parent_pub = self.publisher_for(parent_url)
        seed_pub = self.publisher_for(self.seed_url)
        seen_mirror_paths = (
            {(site_key_of(url), urlsplit(url).path) for url in admitted}
            if self.use_site_diversity
            else set()
        )
        choices = set()
        for link in links:
            if (
                link.url in admitted
                or link.span is None
                or not is_public_external_url(
                    link.url,
                    allow_safe_query=self.allow_safe_query,
                    max_length=self.max_url_length,
                )
                or urlsplit(link.url).path in ("", "/")
            ):
                continue
            if (
                self.use_site_diversity
                and (
                    site_key_of(link.url),
                    urlsplit(link.url).path,
                )
                in seen_mirror_paths
            ):
                continue
            base_score = relevance(vocabulary, f"{link.anchor_text} {url_words(link.url)}")
            score = base_score
            if (
                self.context_window > 0
                and parent_text
                and link.anchor_text.strip().lower() not in ("archived", "archive", "wayback")
            ):
                start = max(0, link.span.start - self.context_window)
                end = min(len(parent_text), link.span.end + self.context_window)
                ctx_score = relevance(
                    vocabulary,
                    f"{link.anchor_text} {url_words(link.url)} {parent_text[start:end]}",
                )
                score = max(base_score, round(ctx_score * 0.5, 4))
            if score >= MIN_DISCOVERY_RELEVANCE:
                choices.add((self.publisher_for(link.url) == parent_pub, -score, link.url))

        origins = {origin_of(url) for url in admitted}
        site_counts = Counter(self.publisher_for(url) for url in admitted)
        selected = set()
        additions: list[tuple[str, OriginRule]] = []
        for _, _, url in sorted(choices):
            if len(admitted) + len(additions) >= MAX_DOCUMENTS:
                break
            if url in selected:
                continue
            origin = origin_of(url)
            if origin not in origins and len(origins) >= MAX_ORIGINS:
                continue
            pub = self.publisher_for(url)
            if self.max_per_site is not None and site_counts[pub] >= self.max_per_site:
                continue
            if (
                self.max_seed_site_followups is not None
                and pub == seed_pub
                and site_counts[pub] >= 1 + self.max_seed_site_followups
            ):
                continue
            if self.use_site_diversity:
                mirror_key = (site_key_of(url), urlsplit(url).path)
                if mirror_key in seen_mirror_paths:
                    continue
            parts = urlsplit(url)
            rule = OriginRule(scheme="https", host=parts.netloc, path_prefixes=(parts.path or "/",))
            if rule.permits(url):
                origins.add(origin)
                site_counts[pub] += 1
                if self.use_site_diversity:
                    seen_mirror_paths.add((site_key_of(url), parts.path))
                selected.add(url)
                additions.append((url, rule))
        return additions
