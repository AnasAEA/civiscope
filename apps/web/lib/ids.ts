// Syntactic format invariants shared across server boundaries and route parameters.

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Receipt bearer tokens from FastAPI are 64-character lowercase hex HMAC digests.
export const TOKEN_RE = /^[0-9a-f]{64}$/;

// Matches Identifier in apps/api/src/civiscope_api/contracts/common.py (1..128 chars).
export const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;

// Matches RequestId in apps/api/src/civiscope_api/gaps/contracts.py.
export const REQUEST_ID_RE = /^erq_[0-9a-f]{32}$/;
