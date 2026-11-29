"""Recognise interstitials: responses that stand in for the requested document.

An access check (a "checking your browser" page, a captcha, a script that sets a cookie and
reloads) and a sign-in wall can both arrive as HTTP 200 text/html. Stored as documents they turn
into passages, retrieval hits and shared-text relationships between unrelated URLs.

The test is structural and says nothing about wording or vendors: the page links almost nowhere,
shows almost no text and asks the client to act (run a script, submit a form, reload). Real
publisher pages, including articles about these checks, carry their site's navigation and their
own metadata. Nothing here is executed, solved or sent back: the collector has no cookie jar and
no JavaScript, so an interstitial is reported, never passed.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from lxml import etree, html

MAX_LINKS = 2
"""Interstitials observed link to nothing or to one vendor page. Publisher pages link to their
own site dozens of times (105 to 153 links on the French ministry pages we captured)."""
MAX_VISIBLE_CHARS = 1000
"""Observed interstitials show 0 to about 300 characters once hidden blocks are left out."""
MAX_INSPECTED_BYTES = 262_144
"""A larger response is not treated as an interstitial."""

_HIDDEN_STYLE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)
_INVISIBLE_TAGS = frozenset({"script", "style", "noscript", "template", "head", "title"})


class InterstitialKind(StrEnum):
    ACCESS_CHECK = "access_check"
    """Asks the client to run a script, solve a check or wait and reload."""
    SIGN_IN = "sign_in"
    """Asks for a password."""


@dataclass(frozen=True)
class Interstitial:
    kind: InterstitialKind
    reason: str
    """Operator-readable signals. Never page content."""
    visible_chars: int
    """Zero when everything is in a script: on HTTP 200 that could also be a script-only page."""


def classify_interstitial(body: bytes, content_type: str | None = None) -> Interstitial | None:
    """Return what the page is standing in for the document as, or None for an ordinary page."""
    if not body or len(body) > MAX_INSPECTED_BYTES:
        return None
    try:
        document = html.document_fromstring(
            body, parser=html.HTMLParser(remove_comments=True, remove_pis=True)
        )
    except (etree.LxmlError, ValueError, UnicodeError):
        return None
    if _has_publisher_metadata(document):
        return None
    links = _link_count(document)
    if links > MAX_LINKS:
        return None
    visible = _visible_chars(document)
    if visible > MAX_VISIBLE_CHARS:
        return None
    signals = f"{links} link(s), {visible} visible characters"
    forms = list(document.iter("form"))
    password = ".//input[translate(@type, 'PASSWORD', 'password')='password']"
    if any(form.xpath(password) for form in forms):
        return Interstitial(InterstitialKind.SIGN_IN, f"{signals} and a password form", visible)
    actions = []
    if any(_runs_something(script) for script in document.iter("script")):
        actions.append("a script")
    if forms:
        actions.append("a form")
    equivs = {(meta.get("http-equiv") or "").strip().lower() for meta in document.iter("meta")}
    if "refresh" in equivs:
        actions.append("a refresh")
    if not actions:
        return None
    reason = f"{signals}, {' and '.join(actions)}"
    return Interstitial(InterstitialKind.ACCESS_CHECK, reason, visible)


def _has_publisher_metadata(document: html.HtmlElement) -> bool:
    # A publisher's own template declares itself; an interstitial served in its place does not.
    return bool(
        document.xpath(
            "//link[contains(concat(' ', normalize-space(@rel), ' '), ' canonical ')]"
            " | //meta[starts-with(@property, 'og:')]"
            " | //script[translate(@type, 'LDJSON', 'ldjson')='application/ld+json']"
        )
    )


def _link_count(document: html.HtmlElement) -> int:
    count = 0
    for anchor in document.iter("a"):
        href = (anchor.get("href") or "").strip().lower()
        if href and not href.startswith(("#", "javascript:")):
            count += 1
    return count


def _visible_chars(document: html.HtmlElement) -> int:
    """Characters a reader would see, leaving out scripts, noscript and hidden blocks."""
    root = document.find("body")
    if root is None:
        root = document
    total = 0
    stack = [root]
    while stack:
        node = stack.pop()
        if node is not root and node.tail:
            total += len("".join(node.tail.split()))
        if not isinstance(node.tag, str) or _hidden(node):
            continue
        if node.text:
            total += len("".join(node.text.split()))
        stack.extend(node)
    return total


def _hidden(node: html.HtmlElement) -> bool:
    return (
        node.tag in _INVISIBLE_TAGS
        or node.get("hidden") is not None
        or bool(_HIDDEN_STYLE.search(node.get("style") or ""))
    )


def _runs_something(script: html.HtmlElement) -> bool:
    kind = (script.get("type") or "").strip().lower()
    if kind and kind not in ("text/javascript", "application/javascript", "module"):
        return False  # data blocks such as JSON are not code
    return bool(script.get("src") or (script.text or "").strip())
