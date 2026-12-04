"""Job-scoped admission for the disposable public link demonstration."""

from dataclasses import dataclass
from urllib.parse import urlsplit

from civiscope_api.acquisition.external import external_url_policy, is_public_external_url
from civiscope_api.acquisition.question_focus import QueryFocus, navigation
from civiscope_api.acquisition.rank import MIN_DISCOVERY_RELEVANCE, relevance, url_words
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.urls import origin_of
from civiscope_api.contracts import OriginRule, OutgoingLink, SourcePolicy

MAX_ORIGINS = 5
MAX_DOCUMENTS = 20


@dataclass(frozen=True)
class PublicLinkSource:
    seed_url: str
    policy: SourcePolicy
    question_focus: QueryFocus | None = None

    @classmethod
    def for_seed(
        cls, seed_url: str, *, question_focus: QueryFocus | None = None
    ) -> "PublicLinkSource":
        if not is_public_external_url(seed_url):
            raise ValueError("the demo needs a canonical public HTTPS article URL")
        return cls(
            seed_url,
            external_url_policy(
                seed_url, policy_id="public-link-demo", version="2", max_requests_per_host=6
            ),
            question_focus=question_focus,
        )

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        return []

    def publisher_for(self, url: str) -> str:
        return origin_of(url)

    def admit_links(
        self,
        links: tuple[OutgoingLink, ...],
        parent_url: str,
        vocabulary: frozenset[str],
        admitted: set[str],
    ) -> list[tuple[str, OriginRule]]:
        parent_origin = origin_of(parent_url)
        choices = set()
        for link in links:
            if (
                link.url in admitted
                or link.span is None
                or not is_public_external_url(link.url)
                or urlsplit(link.url).path in ("", "/")
                or (self.question_focus is not None and navigation(link.url))
            ):
                continue
            hint = f"{link.anchor_text} {url_words(link.url)}"
            score = relevance(vocabulary, hint)
            scope = (
                self.question_focus.search_score(hint, url=link.url) if self.question_focus else 0
            )
            if self.question_focus is not None and scope < 0:
                continue
            if score >= MIN_DISCOVERY_RELEVANCE:
                choices.add((-scope, origin_of(link.url) == parent_origin, -score, link.url))

        origins = {origin_of(url) for url in admitted}
        selected = set()
        additions: list[tuple[str, OriginRule]] = []
        for _, _, _, url in sorted(choices):
            if len(admitted) + len(additions) >= MAX_DOCUMENTS:
                break
            if url in selected:
                continue
            origin = origin_of(url)
            if origin not in origins and len(origins) >= MAX_ORIGINS:
                continue
            parts = urlsplit(url)
            rule = OriginRule(scheme="https", host=parts.netloc, path_prefixes=(parts.path or "/",))
            if rule.permits(url):
                origins.add(origin)
                selected.add(url)
                additions.append((url, rule))
        return additions
