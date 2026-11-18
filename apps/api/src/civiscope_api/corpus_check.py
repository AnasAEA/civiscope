"""Check the synthetic corpus manifests against their files. Reports problems, repairs nothing.

    python -m civiscope_api.corpus_check                      # every data/synthetic/dataset_*.json
    python -m civiscope_api.corpus_check boue_bleue_toxique   # one family

Links and dates are read with the collector's own extractor and feed parser, so a mismatch here
is what the collector would actually see. Errors make the command exit 1. Warnings are reported
but do not fail it: they degrade results (an undated page) without making the family unusable.
Gold labels are only checked for consistency here; nothing in this module feeds them to the
collector or to retrieval.
"""

import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from lxml import etree

from civiscope_api.acquisition.extract import ExtractionError, extract_html
from civiscope_api.acquisition.feeds import FeedError, parse_feed
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.checkpoint_corpus import (
    DATA_DIR,
    MAX_DEPTH,
    FixtureFamily,
    _contained_file,
    _is_reserved_fixture_host,
    _resolve_file,
    load_corpus,
)
from civiscope_api.contracts import RelationshipType

REQUIRED_FIELDS = (
    "item_id",
    "fictional_source_url",
    "fixture_path",
    "declared_publication_date",
    "scenario_availability_time",
    "intended_evidence_role",
    "expected_explicit_links",
    "reuse_permission",
)
SPLITS = ("train", "development", "held-out", "test")
LABELS = frozenset({kind.value for kind in RelationshipType} | {"temporal_conflict"})


@dataclass(frozen=True)
class Problem:
    family: str
    document: str
    field: str
    message: str
    severity: str = "error"

    def __str__(self) -> str:
        return f"{self.severity:7} {self.family} | {self.document} | {self.field} | {self.message}"


def _instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _feed_guids(body: bytes) -> dict[str, str]:
    """guid -> link for RSS items. The project feed parser does not keep guids."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(body, parser=parser)
    except etree.LxmlError:
        return {}
    pairs = {}
    for item in root.iter("item"):
        guid, link = item.findtext("guid"), item.findtext("link")
        if guid and link:
            pairs[guid.strip()] = link.strip()
    return pairs


def check_family(manifest_path: Path, data_dir: Path = DATA_DIR) -> list[Problem]:
    family = manifest_path.stem.removeprefix("dataset_")
    directory = data_dir / family
    problems: list[Problem] = []

    def report(document: str, field: str, message: str, severity: str = "error") -> None:
        problems.append(Problem(family, document, field, message, severity))

    text = manifest_path.read_text(encoding="utf-8") if manifest_path.is_file() else None
    if text is None:
        report("-", "manifest", f"{manifest_path.name} does not exist")
        return problems
    if not text.strip():
        report("-", "manifest", f"{manifest_path.name} is empty ({len(text.encode())} bytes)")
        return problems
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as error:
        report("-", "manifest", f"invalid JSON at line {error.lineno} column {error.colno}")
        return problems
    if not isinstance(raw, dict):
        report("-", "manifest", "top level must be a JSON object")
        return problems

    if raw.get("family_id") != family:
        report("-", "family_id", f"{raw.get('family_id')!r} does not match the file name")
    if raw.get("split") not in SPLITS:
        report("-", "split", f"{raw.get('split')!r} is not one of {', '.join(SPLITS)}")
    if raw.get("synthetic") is not True:
        report("-", "synthetic", "must be true")
    if not directory.is_dir():
        report("-", "directory", f"{directory.name}/ does not exist next to the manifest")
        return problems
    documents = raw.get("documents")
    if not isinstance(documents, list) or not documents:
        report("-", "documents", "must be a non-empty list")
        return problems

    by_id: dict[str, dict] = {}
    by_url: dict[str, dict] = {}
    for index, document in enumerate(documents):
        name = str(document.get("item_id") or f"documents[{index}]")
        missing = [field for field in REQUIRED_FIELDS if field not in document]
        for field in missing:
            report(name, field, "missing")
        if name in by_id:
            report(name, "item_id", "listed more than once")
        by_id[name] = document
        url = document.get("fictional_source_url")
        if isinstance(url, str):
            if url in by_url:
                report(name, "fictional_source_url", f"{url} is also used by another document")
            by_url[url] = document
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not _is_reserved_fixture_host(
                parts.hostname
            ):
                report(name, "fictional_source_url", f"{url} must be http(s) on .example/.test")
        for field in ("declared_publication_date", "scenario_availability_time"):
            if field in document and _instant(document[field]) is None:
                report(name, field, f"{document[field]!r} is not an ISO 8601 instant with offset")
        links = document.get("expected_explicit_links", [])
        if not isinstance(links, list) or not all(isinstance(link, str) for link in links):
            report(name, "expected_explicit_links", "must be a list of URLs")

    seeds = [d for d in documents if d.get("intended_evidence_role") == "seed"]
    if len(seeds) != 1:
        report("-", "intended_evidence_role", f"expected exactly one seed, found {len(seeds)}")

    # Each page as the collector would read it.
    advertised_feeds: dict[str, set[str]] = {}
    for name, document in by_id.items():
        url, raw_path = document.get("fictional_source_url"), document.get("fixture_path")
        if not isinstance(url, str) or not isinstance(raw_path, str):
            continue
        try:
            body = _contained_file(directory, _resolve_file(directory, raw_path)).read_bytes()
        except ValueError as error:
            report(name, "fixture_path", str(error))
            continue
        if b'name="synthetic" content="true"' not in body:
            report(name, "fixture_path", 'page has no <meta name="synthetic" content="true">')
        try:
            page = extract_html(body, base_url=url, content_type="text/html")
        except ExtractionError as error:
            report(name, "fixture_path", f"collector could not extract the page: {error}")
            continue
        advertised_feeds[url] = set(page.feed_urls)
        actual = {link.url for link in page.links}
        expected = {
            normalize_url(link) or link for link in document.get("expected_explicit_links", [])
        }
        for link in sorted(expected - actual):
            report(
                name, "expected_explicit_links", f"{link} is expected but the page does not link it"
            )
        for link in sorted(actual - expected):
            report(name, "expected_explicit_links", f"the page links {link}, which is not expected")
        declared = _instant(document.get("declared_publication_date"))
        if page.declared_published_at is None:
            report(
                name,
                "declared_publication_date",
                "the page has no machine-readable date (meta article:published_time or similar); "
                "the collector only gets one if it finds the page through a feed item first",
                "warning",
            )
        elif declared and page.declared_published_at.parsed != declared:
            report(
                name,
                "declared_publication_date",
                f"manifest says {declared.isoformat()} but the page declares "
                f"{page.declared_published_at.raw!r}",
            )

    # The feed the collector will use: the one the seed advertises, served from feed.xml.
    feed_file = directory / "feed.xml"
    feed_items: set[str] = set()
    if seeds and isinstance(seeds[0].get("fictional_source_url"), str):
        seed_parts = urlsplit(seeds[0]["fictional_source_url"])
        served_feed = f"{seed_parts.scheme}://{seed_parts.netloc}/feed.xml"
        if feed_file.is_file():
            # The collector only follows feeds the seed page advertises (and the policy's).
            seed_feeds = advertised_feeds.get(seeds[0]["fictional_source_url"], set())
            if served_feed not in seed_feeds:
                report(
                    str(seeds[0].get("item_id")),
                    "feed",
                    f"the seed does not advertise {served_feed}, where feed.xml is served "
                    f"(it advertises {sorted(seed_feeds) or 'nothing'})",
                )
            elsewhere = {
                feed
                for page_url, feeds in advertised_feeds.items()
                for feed in feeds
                if feed != served_feed and page_url != seeds[0]["fictional_source_url"]
            }
            if elsewhere:
                report(
                    "-",
                    "feed",
                    f"{len(elsewhere)} other page(s) advertise a feed that is not in the corpus "
                    f"(e.g. {sorted(elsewhere)[0]}); harmless today, the collector ignores them",
                    "warning",
                )
            body = feed_file.read_bytes()
            try:
                entries = parse_feed(body, base_url=served_feed)
            except FeedError as error:
                report("feed.xml", "-", str(error))
                entries = []
            for entry in entries:
                feed_items.add(entry.url)
                target = by_url.get(entry.url)
                if target is None:
                    report("feed.xml", "link", f"item {entry.url} is not a manifest document")
                    continue
                declared = _instant(target.get("declared_publication_date"))
                parsed = entry.declared_published_at.parsed if entry.declared_published_at else None
                if declared and parsed and parsed != declared:
                    report(
                        str(target.get("item_id")),
                        "declared_publication_date",
                        f"manifest says {declared.isoformat()} but the feed item says "
                        f"{entry.declared_published_at.raw!r}",
                    )
            for guid, link in _feed_guids(body).items():
                if guid in by_id and by_id[guid].get("fictional_source_url") != link:
                    report(
                        "feed.xml",
                        "guid",
                        f"item {guid} links {link}, but the manifest URL for {guid} is "
                        f"{by_id[guid].get('fictional_source_url')}",
                    )
        else:
            report("-", "feed", "no feed.xml: only hyperlinks can be discovered", "warning")

    # The intended discovery graph: seed, its links and the feed, up to the checkpoint depth.
    if seeds:
        reachable = {seeds[0].get("fictional_source_url")}
        frontier = set(reachable)
        for depth in range(1, MAX_DEPTH + 1):
            found = set(feed_items) if depth == 1 else set()
            for url in frontier:
                found |= set(by_url.get(url, {}).get("expected_explicit_links", []))
            frontier = {url for url in found if url in by_url} - reachable
            reachable |= frontier
        for name, document in by_id.items():
            if document.get("fictional_source_url") not in reachable:
                report(name, "-", "not reachable from the seed by links or the feed", "warning")

    relations = raw.get("ground_truth_relations")
    if relations is None:
        report("-", "ground_truth_relations", "no gold relations for this family", "warning")
    for index, relation in enumerate(relations or []):
        where = f"ground_truth_relations[{index}]"
        for field in ("source_item", "target_item"):
            if relation.get(field) not in by_id:
                report(where, field, f"{relation.get(field)!r} is not an item_id of this family")
        if relation.get("label") not in LABELS:
            report(where, "label", f"{relation.get('label')!r} is not a known label")

    if not [p for p in problems if p.severity == "error"]:
        try:
            load_corpus(FixtureFamily(directory, manifest_path))
        except (ValueError, OSError) as error:
            report("-", "manifest", f"the checkpoint adapter refuses it: {error}")
    return problems


def main(argv: list[str]) -> int:
    names = argv or sorted(p.stem.removeprefix("dataset_") for p in DATA_DIR.glob("dataset_*.json"))
    errors = 0
    for name in names:
        problems = check_family(DATA_DIR / f"dataset_{name}.json")
        errors += sum(1 for p in problems if p.severity == "error")
        status = "ok" if not problems else f"{len(problems)} problem(s)"
        print(f"{name}: {status}")
        for problem in problems:
            print(f"  {problem}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
