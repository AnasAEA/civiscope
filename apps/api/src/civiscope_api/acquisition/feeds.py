"""RSS 2.0, RSS 1.0 and Atom parsing. Entities and external references are never resolved."""

from dataclasses import dataclass

from lxml import etree, html

from civiscope_api.acquisition.extract import parse_declared_date
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import DeclaredDate

MAX_ENTRIES = 200


class FeedError(Exception):
    pass


@dataclass(frozen=True)
class FeedEntry:
    url: str
    title: str
    summary: str
    declared_published_at: DeclaredDate | None


def _local(element: etree._Element) -> str:
    return etree.QName(element).localname.lower() if isinstance(element.tag, str) else ""


def _plain(markup: str | None) -> str:
    """Feed titles and summaries often carry HTML; keep their text only."""
    if not markup or not markup.strip():
        return ""
    try:
        text = html.fromstring(f"<div>{markup}</div>").text_content()
    except (etree.LxmlError, ValueError):
        text = markup
    return " ".join(text.split())[:500]


def parse_feed(body: bytes, *, base_url: str) -> list[FeedEntry]:
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=True
    )
    try:
        root = etree.fromstring(body, parser=parser)
    except (etree.LxmlError, ValueError) as error:
        raise FeedError(f"feed could not be parsed: {type(error).__name__}") from error
    if root is None or _local(root) not in ("rss", "feed", "rdf"):
        raise FeedError("document is not an RSS or Atom feed")

    entries: list[FeedEntry] = []
    for item in root.iter():
        if _local(item) not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        link: str | None = None
        for child in item:
            name = _local(child)
            if name == "link":
                href = child.get("href")
                if href is None:
                    link = link or (child.text or "").strip()
                elif child.get("rel", "alternate") == "alternate":
                    link = href.strip()
            elif name and name not in fields:
                fields[name] = "".join(child.itertext())
        url = normalize_url(link or "", base=base_url)
        if url is None:
            continue
        declared = None
        for name in ("pubdate", "published", "date", "updated"):
            if fields.get(name) and (declared := parse_declared_date(fields[name], f"feed:{name}")):
                break
        entries.append(
            FeedEntry(
                url=url,
                title=_plain(fields.get("title")),
                summary=_plain(fields.get("description") or fields.get("summary")),
                declared_published_at=declared,
            )
        )
        if len(entries) >= MAX_ENTRIES:
            break
    return entries
