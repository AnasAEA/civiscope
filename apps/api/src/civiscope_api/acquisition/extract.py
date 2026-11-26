"""Turn fetched HTML into inspectable plain text, passages, links and declared metadata.

The page is parsed as data. Nothing in it is executed, fetched or obeyed. Text offsets are recorded
while the text is built, so every link anchor and passage maps to an exact span.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from lxml import etree, html

from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import DeclaredDate, ExtractedPassageMeta, MethodRef

EXTRACTION_METHOD = MethodRef(name="civiscope-html-text", version="1")
MAX_TEXT_CHARS = 400_000
MAX_LINKS = 500
MAX_OPEN_ANCHORS = 8

_DROP_TAGS = (
    "script style noscript template iframe object embed svg canvas form button select textarea "
    "input nav aside"
)
_DROP = frozenset(_DROP_TAGS.split())
_DROP_AT_PAGE_LEVEL = frozenset({"header", "footer"})
_BLOCK_TAGS = (
    "address article blockquote body br dd details div dl dt figcaption figure footer h1 h2 h3 h4 "
    "h5 h6 header hr li main ol p pre section summary table tbody td th thead tr ul"
)
_BLOCK = frozenset(_BLOCK_TAGS.split())
_CHROME_CONTAINERS = frozenset({"footer", "nav", "aside"})
_CSS_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")
_CONSERVATIVE_CHROME_TOKENS = frozenset(
    {
        "navbar",
        "sidebar",
        "timestamp",
        "dateline",
        "metadata",
        "metainfo",
        "metastamp",
        "legal",
        "paywall",
        "breadcrumb",
        "breadcrumbs",
        "cookie",
        "banner",
    }
)
_CONSERVATIVE_CHROME_PAIRS = (
    ("synthetic", "notice"),
    ("footer", "links"),
    ("footer", "legal"),
    ("links", "box"),
    ("link", "cluster"),
    ("link", "network"),
    ("link", "section"),
    ("meta", "info"),
    ("meta", "data"),
    ("meta", "stamp"),
    ("date", "line"),
    ("date", "tag"),
)
_FEED_TYPES = ("application/rss+xml", "application/atom+xml")
_DATE_META = (
    ("property", "article:published_time"),
    ("property", "og:article:published_time"),
    ("itemprop", "datePublished"),
    ("name", "dcterms.created"),
    ("name", "dcterms.date"),
    ("name", "dc.date"),
    ("name", "publication_date"),
    ("name", "date"),
    ("name", "pubdate"),
)


class ExtractionError(Exception):
    pass


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    anchor_text: str
    start: int | None
    end: int | None


@dataclass(frozen=True)
class ExtractedDocument:
    title: str | None
    language: str | None
    text: str
    passages: tuple[tuple[int, int], ...]
    links: tuple[ExtractedLink, ...]
    feed_urls: tuple[str, ...]
    declared_published_at: DeclaredDate | None
    passage_meta: tuple[ExtractedPassageMeta, ...] = ()


def parse_declared_date(raw: str, source_field: str) -> DeclaredDate | None:
    """Keep the source's own date string; parse it only when it names an unambiguous instant."""
    raw = raw.strip()
    if not raw:
        return None
    parsed: datetime | None = None
    try:
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None or "T" not in raw and ":" not in raw:
            parsed = None  # a date without a time zone or time is not an instant
        else:
            parsed = parsed.astimezone(UTC)  # may overflow at the edges of the calendar
    except (TypeError, ValueError, OverflowError):
        parsed = None
    return DeclaredDate(raw=raw[:200], parsed=parsed, source_field=source_field)


class _TextBuilder:
    """Accumulates whitespace-normalised text, one paragraph per block element."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.length = 0
        self.passages: list[tuple[int, int]] = []
        self._paragraph_start: int | None = None
        self._space_pending = False
        self.open_anchors: list[list[int | None]] = []
        self.active_link: list[int | None] | None = None

    def _append(self, piece: str) -> None:
        self.parts.append(piece)
        self.length += len(piece)

    def add(self, text: str) -> None:
        if self.length >= MAX_TEXT_CHARS:
            return
        words = text.split()
        if text[:1].isspace():
            self._space_pending = True
        for word in words:
            if self._paragraph_start is None:
                if self.length:
                    self._append("\n")
                self._paragraph_start = self.length
            elif self._space_pending:
                self._append(" ")
            for anchor in self.open_anchors:
                if anchor[0] is None:
                    anchor[0] = self.length
            if self.active_link is not None and self.active_link[0] is None:
                self.active_link[0] = self.length
            self._append(word)
            for anchor in self.open_anchors:
                anchor[1] = self.length
            if self.active_link is not None:
                self.active_link[1] = self.length
            self._space_pending = True
        self._space_pending = bool(words or self._space_pending) and text[-1:].isspace()

    def end_paragraph(self) -> None:
        if self._paragraph_start is not None:
            self.passages.append((self._paragraph_start, self.length))
            self._paragraph_start = None
        self._space_pending = False

    def text(self) -> str:
        return "".join(self.parts)


def extract_html(
    body: bytes, *, base_url: str, content_type: str | None = None
) -> ExtractedDocument:
    """Extract the main text of an HTML document. Raises ExtractionError if it cannot be parsed."""
    charset = None
    for parameter in (content_type or "").split(";")[1:]:
        name, _, value = parameter.strip().partition("=")
        if name.lower() == "charset" and value:
            charset = value.strip("\"' ")
    try:
        try:
            parser = html.HTMLParser(encoding=charset, remove_comments=True, remove_pis=True)
        except LookupError:
            parser = html.HTMLParser(remove_comments=True, remove_pis=True)
        document = html.document_fromstring(body, parser=parser)
    except (etree.LxmlError, ValueError, UnicodeError) as error:
        raise ExtractionError(f"HTML could not be parsed: {type(error).__name__}") from error

    base = base_url
    for element in document.iter("base"):
        base = normalize_url(element.get("href", ""), base=base_url) or base_url
        break

    root, page_level = _content_root(document)
    builder = _TextBuilder()
    marked: list[tuple[str, list[int | None]]] = []
    passage_signals: list[tuple[str, bool, bool, bool]] = []
    link_ranges: list[tuple[int, int]] = []
    _walk(root, builder, marked, base, page_level, passage_signals, link_ranges)
    text = builder.text()
    densities = _passage_link_densities(builder.passages, link_ranges)
    passage_meta = tuple(
        ExtractedPassageMeta(
            block_tag=block_tag,
            in_header=in_header,
            in_chrome_container=in_chrome_container,
            css_chrome_match=css_chrome_match,
            link_density=density,
        )
        for (block_tag, in_header, in_chrome_container, css_chrome_match), density in zip(
            passage_signals, densities, strict=True
        )
    )
    links = []
    for target, (start, end) in marked:
        anchored = start is not None and end is not None
        links.append(
            ExtractedLink(
                url=target,
                anchor_text=text[start:end][:300] if anchored else "",
                start=start if anchored else None,
                end=end if anchored else None,
            )
        )

    return ExtractedDocument(
        title=_title(document, root),
        language=(document.get("lang") or "").strip()[:35] or None,
        text=text,
        passages=tuple(builder.passages),
        links=tuple(links),
        feed_urls=_feed_urls(document, base),
        declared_published_at=_declared_date(document, root),
        passage_meta=passage_meta,
    )


def _content_root(document: html.HtmlElement) -> tuple[html.HtmlElement, bool]:
    """Pick the element holding the main content: a lone <article>, else <main>, else <body>."""
    articles = list(document.iter("article"))
    if len(articles) == 1:
        return articles[0], False
    for candidate in document.iter("main"):
        return candidate, False
    for candidate in document.xpath("//*[@role='main']"):
        return candidate, False
    body = document.find("body")
    return (body if body is not None else document), True


def _element_css_chrome_match(node: html.HtmlElement) -> bool:
    tokens: set[str] = set()
    for attr in ("class", "id", "role"):
        raw = node.get(attr)
        if raw:
            for tok in _CSS_TOKEN_SPLIT.split(raw.lower()):
                if tok:
                    if tok in _CONSERVATIVE_CHROME_TOKENS:
                        return True
                    tokens.add(tok)
    return any(a in tokens and b in tokens for a, b in _CONSERVATIVE_CHROME_PAIRS)


def _passage_link_densities(
    passages: Sequence[tuple[int, int]],
    link_ranges: Sequence[tuple[int, int]],
) -> list[float]:
    densities: list[float] = []
    idx = 0
    count = len(link_ranges)
    for p_start, p_end in passages:
        while idx < count and link_ranges[idx][1] <= p_start:
            idx += 1
        linked = 0
        scan = idx
        while scan < count and link_ranges[scan][0] < p_end:
            l_start, l_end = link_ranges[scan]
            overlap = min(p_end, l_end) - max(p_start, l_start)
            if overlap > 0:
                linked += overlap
            if l_end <= p_end:
                scan += 1
            else:
                break
        p_len = max(1, p_end - p_start)
        densities.append(round(min(1.0, linked / p_len), 4))
    return densities


def _walk(
    element: html.HtmlElement,
    builder: _TextBuilder,
    links: list[tuple[str, list[int | None]]],
    base: str,
    page_level: bool,
    passage_signals: list[tuple[str, bool, bool, bool]],
    link_ranges: list[tuple[int, int]],
) -> None:
    """Depth-first traversal without recursion, so deeply nested markup cannot exhaust the stack."""
    stack: list[tuple[html.HtmlElement, bool]] = [(element, False)]
    # Incremental per-node structural state:
    # (block_tag, has_block, in_header, in_chrome_container, css_chrome_match)
    state_stack: list[tuple[str, bool, bool, bool, bool]] = []
    anchors: dict[int, tuple[list[int | None], str]] = {}
    link_nodes: set[int] = set()
    link_depth = 0
    current_signals: tuple[str, bool, bool, bool] | None = None

    def flush_paragraph() -> None:
        nonlocal current_signals
        prev = len(builder.passages)
        builder.end_paragraph()
        if len(builder.passages) > prev and current_signals is not None:
            passage_signals.append(current_signals)
        current_signals = None

    def add_text(piece: str) -> None:
        nonlocal current_signals
        was_none = builder._paragraph_start is None
        builder.add(piece)
        if was_none and builder._paragraph_start is not None:
            if state_stack:
                block_tag, _, in_header, in_chrome_container, css_chrome_match = state_stack[-1]
                current_signals = (block_tag, in_header, in_chrome_container, css_chrome_match)
            else:
                fallback = element.tag.lower()[:32] if isinstance(element.tag, str) else "body"
                current_signals = (fallback or "body", False, False, False)

    while stack:
        node, leaving = stack.pop()
        tag = node.tag if isinstance(node.tag, str) else ""
        if leaving:
            if id(node) in anchors:
                marks, target = anchors.pop(id(node))
                # By identity: two anchors can hold equal marks.
                builder.open_anchors[:] = [m for m in builder.open_anchors if m is not marks]
                links.append((target, marks))
            if id(node) in link_nodes:
                link_nodes.remove(id(node))
                link_depth -= 1
                if link_depth == 0:
                    active = builder.active_link
                    builder.active_link = None
                    if active is not None and active[0] is not None and active[1] is not None:
                        link_ranges.append((active[0], active[1]))
            if tag in _BLOCK:
                flush_paragraph()
            state_stack.pop()
            if node.tail and node is not element:
                add_text(node.tail)
            continue
        if not tag or tag in _DROP or (page_level and tag in _DROP_AT_PAGE_LEVEL):
            if node.tail and node is not element:
                add_text(node.tail)
            continue
        if tag in _BLOCK:
            flush_paragraph()
        if tag == "a":
            href = node.get("href", "")
            if href.strip():
                link_nodes.add(id(node))
                if link_depth == 0:
                    builder.active_link = [None, None]
                link_depth += 1
            target = normalize_url(href, base=base)
            room = len(links) + len(anchors) < MAX_LINKS
            if target is not None and room and len(builder.open_anchors) < MAX_OPEN_ANCHORS:
                marks: list[int | None] = [None, None]
                builder.open_anchors.append(marks)
                anchors[id(node)] = (marks, target)
        if state_stack:
            prev_block, prev_has_block, prev_header, prev_chrome, prev_css = state_stack[-1]
        else:
            prev_block, prev_has_block, prev_header, prev_chrome, prev_css = (
                "body",
                False,
                False,
                False,
                False,
            )
        if tag in _BLOCK:
            # Evaluate structural chrome flags on block/container elements only so inline children
            # (such as a leading <span class="dateline">) do not taint their enclosing paragraph.
            next_state = (
                tag.lower()[:32] or "body",
                True,
                prev_header or tag == "header",
                prev_chrome or tag in _CHROME_CONTAINERS,
                prev_css or _element_css_chrome_match(node),
            )
        else:
            next_state = (
                prev_block if prev_has_block else (tag.lower()[:32] or "body"),
                prev_has_block,
                prev_header,
                prev_chrome,
                prev_css,
            )
        state_stack.append(next_state)
        stack.append((node, True))
        if node.text:
            add_text(node.text)
        stack.extend((child, False) for child in reversed(node))
    flush_paragraph()


def _clean(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    return cleaned[:500] or None


def _meta(document: html.HtmlElement, attribute: str, name: str) -> str | None:
    for element in document.iter("meta"):
        if (element.get(attribute) or "").strip().lower() == name.lower():
            value = (element.get("content") or "").strip()
            if value:
                return value
    return None


def _title(document: html.HtmlElement, root: html.HtmlElement) -> str | None:
    for heading in root.iter("h1"):
        if title := _clean(heading.text_content()):
            return title
    if title := _clean(_meta(document, "property", "og:title")):
        return title
    for element in document.iter("title"):
        return _clean(element.text_content())
    return None


def _feed_urls(document: html.HtmlElement, base: str) -> tuple[str, ...]:
    found: list[str] = []
    for element in document.iter("link"):
        relation = (element.get("rel") or "").lower().split()
        if "alternate" in relation and (element.get("type") or "").strip().lower() in _FEED_TYPES:
            url = normalize_url(element.get("href", ""), base=base)
            if url and url not in found:
                found.append(url)
    return tuple(found[:10])


def _declared_date(document: html.HtmlElement, root: html.HtmlElement) -> DeclaredDate | None:
    for attribute, name in _DATE_META:
        value = _meta(document, attribute, name)
        if value and (declared := parse_declared_date(value, f"meta:{name}")):
            return declared
    for script in document.iter("script"):
        if (script.get("type") or "").strip().lower() != "application/ld+json":
            continue
        try:
            data = json.loads(script.text or "")
        except (ValueError, RecursionError):
            continue
        value = _find_key(data, "datePublished")
        if value and (declared := parse_declared_date(value, "json-ld:datePublished")):
            return declared
    for element in root.iter("time"):
        value = element.get("datetime")
        if value and (declared := parse_declared_date(value, "html:time[datetime]")):
            return declared
    return None


def _find_key(data: object, key: str, depth: int = 0) -> str | None:
    if depth > 6:
        return None
    if isinstance(data, dict):
        value = data.get(key)
        if isinstance(value, str):
            return value
        children: list[object] = list(data.values())
    elif isinstance(data, list):
        children = data[:50]
    else:
        return None
    for child in children:
        if found := _find_key(child, key, depth + 1):
            return found
    return None
