"""Groups of pages that are NOT independent of each other: copies, near-copies, same site.

Nothing here can show that two pages are independent. A page left alone in its group only has
no connection we could observe or detect; a translation, a rewrite of a shared press release or
two outlets with one owner all stay invisible. The groups only stop obvious copies from being
counted as separate confirmations.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    ObservedRelationship,
    RelationshipType,
)
from civiscope_api.contracts.runs import resolve_passage_structure
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

LinkBasis = Literal["shared_text", "near_duplicate", "same_site"]

SHINGLE_WORDS = 5
NEAR_DUPLICATE_JACCARD = 0.5
NEAR_DUPLICATE_CONTAINMENT = 0.8
MIN_SHINGLES = 40
_WORD = re.compile(r"\w+")


@dataclass(frozen=True, slots=True)
class CopyLink:
    first: str
    second: str
    basis: LinkBasis
    score: float | None = None


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def same_site(first_url: str, second_url: str) -> bool:
    """Same host, or one host is a subdomain of the other. The rule gaps/rules.py uses."""
    a, b = _host(first_url), _host(second_url)
    if not a or not b:
        return False
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def content_passages(
    artifact: ArtifactVersion, structure: Sequence[ArtifactPassageStructure] | None
) -> set[str]:
    """Passage IDs that are article content; all of them when there is no structure."""
    meta = resolve_passage_structure(artifact, structure) if structure else None
    if meta is None:
        return {p.passage_id for p in artifact.passages}
    return {
        p.passage_id
        for i, p in enumerate(artifact.passages)
        if keep_passage_conservative_dom(artifact.passage_text(p), meta[i])
    }


def content_shared_text(
    relationships: Iterable[ObservedRelationship],
    artifacts: Sequence[ArtifactVersion],
    structure: Sequence[ArtifactPassageStructure] | None,
) -> tuple[list[ObservedRelationship], list[ObservedRelationship]]:
    """Split observed shared-text relationships into (content, boilerplate).

    The observation stays true either way: the text is identical. But a shared cookie banner or
    footer says nothing about copying, so the date and independence rules should not use it.
    """
    by_id = {a.version_id: a for a in artifacts}
    kept = {a.version_id: content_passages(a, structure) for a in artifacts}

    def in_content(version_id: str, start: int) -> bool:
        artifact = by_id.get(version_id)
        if artifact is None:
            return True  # unknown version: keep, never hide an observation by accident
        for passage in artifact.passages:
            if passage.start <= start < passage.end:
                return passage.passage_id in kept[version_id]
        return True

    content, boilerplate = [], []
    for relationship in relationships:
        if relationship.relationship_type is not RelationshipType.SHARED_TEXT:
            continue
        if all(in_content(s.artifact_version_id, s.start) for s in relationship.supporting_spans):
            content.append(relationship)
        else:
            boilerplate.append(relationship)
    return content, boilerplate


def _shingles(text: str) -> set[int]:
    words = _WORD.findall(text.casefold())
    return {
        hash(tuple(words[i : i + SHINGLE_WORDS])) for i in range(len(words) - SHINGLE_WORDS + 1)
    }


def near_duplicate_links(
    artifacts: Sequence[ArtifactVersion],
    structure: Sequence[ArtifactPassageStructure] | None = None,
) -> list[CopyLink]:
    """Same-language near-copies of the article content (5-word shingles).

    Linked when the shingle Jaccard is at least 0.5, or when the smaller page is at least 80%
    contained in the larger one (a copy with a paragraph added). Pages under 40 shingles are
    skipped: a short page quoting one sentence of another must not look like a copy.
    """
    shingles = {}
    for artifact in artifacts:
        kept = content_passages(artifact, structure)
        text = "\n".join(
            artifact.passage_text(p) for p in artifact.passages if p.passage_id in kept
        )
        shingles[artifact.version_id] = _shingles(text)
    ids = sorted(shingles)
    links = []
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            sa, sb = shingles[a], shingles[b]
            if min(len(sa), len(sb)) < MIN_SHINGLES:
                continue
            inter = len(sa & sb)
            jaccard = inter / len(sa | sb)
            containment = inter / min(len(sa), len(sb))
            if jaccard >= NEAR_DUPLICATE_JACCARD or containment >= NEAR_DUPLICATE_CONTAINMENT:
                links.append(CopyLink(a, b, "near_duplicate", round(max(jaccard, containment), 4)))
    return links


def copy_groups(
    artifacts: Sequence[ArtifactVersion],
    links: Iterable[CopyLink],
) -> dict[str, int]:
    """Connected components over the links: version_id -> group number (0, 1, ... by order)."""
    neighbours: dict[str, set[str]] = defaultdict(set)
    for link in links:
        neighbours[link.first].add(link.second)
        neighbours[link.second].add(link.first)
    group: dict[str, int] = {}
    for artifact in artifacts:
        if artifact.version_id in group:
            continue
        number, queue = len(set(group.values())), [artifact.version_id]
        while queue:
            current = queue.pop()
            if current in group:
                continue
            group[current] = number
            queue.extend(sorted(neighbours[current] - group.keys()))
    return group


def dependence_links(
    artifacts: Sequence[ArtifactVersion],
    observed: Iterable[ObservedRelationship],
    structure: Sequence[ArtifactPassageStructure] | None = None,
    *,
    use_near_duplicates: bool = True,
    use_same_site: bool = True,
    content_only_shared_text: bool = True,
) -> list[CopyLink]:
    """Every observed or detected reason two stored pages are not independent."""
    observed = list(observed)
    shared = (
        content_shared_text(observed, artifacts, structure)[0]
        if content_only_shared_text
        else [r for r in observed if r.relationship_type is RelationshipType.SHARED_TEXT]
    )
    links = [CopyLink(r.source_version_id, r.target_version_id, "shared_text") for r in shared]
    if use_near_duplicates:
        links.extend(near_duplicate_links(artifacts, structure))
    if use_same_site:
        for i, a in enumerate(artifacts):
            for b in artifacts[i + 1 :]:
                if same_site(a.source_url, b.source_url):
                    links.append(CopyLink(a.version_id, b.version_id, "same_site"))
    return links
