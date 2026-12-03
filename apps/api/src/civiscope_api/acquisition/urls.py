"""URL normalisation used for deduplication and policy checks."""

import posixpath
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from civiscope_api.contracts.common import MAX_URL_LENGTH

_HOST = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?")
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_NAMES = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})


def normalize_url(url: str, *, base: str | None = None) -> str | None:
    """Return a canonical absolute http(s) URL, or None if it cannot be one.

    Lower-cases scheme and host, removes the fragment, default port, dot segments and common
    tracking parameters. It never follows or trusts anything: it is string work only.
    """
    try:
        joined = urljoin(base, url.strip()) if base else url.strip()
        parts = urlsplit(joined)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname.lower().rstrip(".")
    if ":" in host:
        host = f"[{host}]"
    elif not _HOST.fullmatch(host):
        return None  # non-ASCII or unusual host names are refused rather than guessed at
    default_port = 443 if parts.scheme == "https" else 80
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    path = parts.path or "/"
    normal = posixpath.normpath(path)
    if path.endswith("/") and normal != "/":
        normal += "/"
    if normal.startswith("//"):
        normal = "/" + normal.lstrip("/")
    query = urlencode(
        [
            (name, value)
            for name, value in parse_qsl(parts.query, keep_blank_values=True)
            if name.lower() not in _TRACKING_NAMES
            and not name.lower().startswith(_TRACKING_PREFIXES)
        ]
    )
    result = urlunsplit((parts.scheme, netloc, normal, query, ""))
    if len(result) > MAX_URL_LENGTH or any(c.isspace() or ord(c) < 0x20 for c in result):
        return None
    return result


_MULTI_PART_SUFFIXES = frozenset(
    {
        "co.uk",
        "gov.uk",
        "org.uk",
        "ac.uk",
        "gouv.fr",
        "asso.fr",
        "com.au",
        "gov.au",
        "org.au",
        "gc.ca",
        "co.jp",
        "or.jp",
        "go.jp",
        "europa.eu",
    }
)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def site_key_of(url: str) -> str:
    """Return a coarse registrable publisher site key for diversity and mirror checks."""
    host = host_of(url).rstrip(".")
    if not host or ":" in host:
        return host
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    tail = ".".join(labels[-2:])
    if tail in _MULTI_PART_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return tail
