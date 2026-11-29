"""Shared primitives for the investigation contracts.

Every contract model is immutable and rejects unknown fields, so a payload that validates here
means the same thing to the API, the worker, retrieval and evaluation code.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

CONTRACT_VERSION = "0.2.0-draft"
"""Bumped on any change to field names, enum values or documented semantics."""

MAX_URL_LENGTH = 2048


class ContractModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""A timezone-aware instant, normalised to UTC. Naive datetimes are rejected."""

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
"""Opaque identifier assigned by the component that owns the resource."""

Sha256Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
"""Byte identity only. A digest shows that content is unchanged, never that it is authentic."""

ShortText = Annotated[str, StringConstraints(min_length=1, max_length=500)]


def _check_http_url(value: str) -> str:
    if len(value) > MAX_URL_LENGTH:
        raise ValueError(f"URL longer than {MAX_URL_LENGTH} characters")
    if any(character.isspace() or ord(character) < 0x20 for character in value):
        raise ValueError("URL contains whitespace or control characters")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https"):
        raise ValueError("URL scheme must be http or https")
    if not parts.hostname:
        raise ValueError("URL must be absolute and name a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL must not carry credentials")
    try:
        _ = parts.port
    except ValueError as error:
        raise ValueError("URL port is invalid") from error
    return value


check_http_url = _check_http_url
HttpUrlStr = Annotated[str, AfterValidator(_check_http_url)]
"""An absolute http(s) URL kept exactly as received.

Syntactic validity only: it grants no permission to fetch. Permission comes from a source policy
and the network boundary of the connector.
"""


class MethodRef(ContractModel):
    """The method or model that produced a value, so results stay comparable across versions."""

    name: Identifier
    version: Identifier


class DeclaredDate(ContractModel):
    """A date asserted by the source itself. It is a claim, and may be missing, wrong or forged."""

    raw: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    parsed: UtcDatetime | None = Field(
        default=None, description="None when the raw value could not be parsed unambiguously."
    )
    source_field: ShortText = Field(
        description="Where it was read, e.g. 'meta:article:published_time' or 'feed:pubDate'."
    )


def sha256_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def text_digest(text: str) -> str:
    return sha256_digest(text.encode("utf-8"))


def derive_id(prefix: str, *parts: str) -> str:
    """Deterministic identifier: the same inputs give the same ID on every machine and run."""
    material = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(material).hexdigest()[:32]}"


def canonical_json(value: object) -> str:
    """One spelling per value: sorted keys, no spaces, no NaN. Lists keep their order."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_fingerprint(prefix: str, value: object) -> str:
    """Deterministic ID of a JSON-compatible value, through its canonical serialization."""
    return f"{prefix}_{hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()[:32]}"
