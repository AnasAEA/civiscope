# Integration proposal: bounded fallback for unavailable seed articles

Branch / worktree: `research/unavailable-seed-fallback` (separate from PR #195 / `research/discovery-r1`)

## Problem

Production investigations fail completely when the submitted seed article cannot be collected:

- **Investigation `9c11cc48d8554107b0fe5a4118eecee7` (NYT):** failed with HTTP 403 and a bot-access challenge (`FetchStatus.ACCESS_CHECK`).
- **Two prior CNN investigations:** failed because the page exceeded the 1 MB response limit (`FetchStatus.RESPONSE_TOO_LARGE`).

In `collector.py`, `_execute()` returns `RunStatus.FAILED` / `StopReason.SEED_UNAVAILABLE` (or `RunStatus.BLOCKED` / `StopReason.SEED_NOT_PERMITTED` for robots disallow) as soon as the seed fails, even when accessible primary or independent reporting on the same public event is available.

## Proposal

Add a strictly opt-in fallback (`allow_unavailable_seed_fallback: bool = False` on `PublicSearchSource`, default off) that discovers independent alternative reporting without bypassing publisher restrictions or pretending the original article was collected.

### 1. Eligibility and non-bypass guardrails

- **Eligible seed failures:** `ACCESS_CHECK`, `HTTP_ERROR`, `RESPONSE_TOO_LARGE`, `BLOCKED_BY_ROBOTS`, `LOGIN_REQUIRED`, `TIMEOUT`, `NETWORK_ERROR`, or `ExtractionStatus.EMPTY`. Policy blocks (`BLOCKED_BY_POLICY` / SSRF / private IPs / non-HTTPS) never trigger fallback.
- **No restriction bypass (`is_permitted_fallback_url`):**
  - Excludes the unavailable seed's origin and sibling subdomains sharing the same registrable domain (e.g. `nytimes.com`, `www.nytimes.com`, `mobile.nytimes.com`).
  - Rejects known paywall-bypass, web-archive, and cache hosts (`archive.is`, `archive.ph`, `archive.today`, `archive.md`, `archive.org`, `web.archive.org`, `12ft.io`, `removepaywall.com`, `webcache.googleusercontent.com`, `translate.google.com`, `ampproject.org`, `smry.ai`, `freedium.cfd`).
  - Rejects social/deprioritized hosts (`tier == 4`) so tweets or Facebook posts are never substituted for an unavailable article.

### 2. Privacy-preserving query generation (`unavailable_seed.py`)

Because the seed was never fetched, queries are derived strictly from:
1. **Scrubbed public URL path slug** (`extract_public_url_slug`):
   - Rejects paths containing private/capability segments (`/private/`, `/invite/`, `/token/`, `/session/`, `/auth/`, `/account/`, `/reset/`, `/user/`, etc.) or sensitive patterns (emails, UUIDs, API keys).
   - Strips hex/alphanumeric opaque tokens and file extensions (stepping back one segment for CNN-style `/index.html` suffixes).
   - Extracts optional `/YYYY/MM/` date path and requires at least 2 clean alphabetic topic tokens. Opaque URLs (e.g. `/2025/11/14/99887766.html`, `/news/3429151`, `/p/a8f92c1d9e04`) **fail closed** with 0 search queries spent.
2. **Closed-vocabulary `QueryFocus` codes** (`CUES` + `REGIONS`). Raw citizen question text never leaves the process.

### 3. Relevance gate, quotas, and budgets

- Runs within the existing hard budgets (`max_page_fetches=5`, `max_discovery_requests=2`, `max_elapsed_seconds=22`, `MAX_ORIGINS=5`) and existing `SearchQuota` (`HostedSearchQuota` / `LocalProviderQuota`). Exhausted quota fails closed with 0 provider calls.
- Admits only accessible, non-navigation, non-conflicting candidates matching the executed fallback queries (`q_match >= 0.35`) or at least 2 scrubbed slug tokens (`slug_overlap >= 2`), ordered with first-pass origin diversity (`slot` round-robin) so a second blocked publisher falls through cleanly.
- Fetches fallback pages at `depth=1` only (no depth-2 crawl). If 0 alternative artifacts are stored (irrelevant results, all publishers blocked, opaque URL, sensitive path, or exhausted quota), the run returns the original `FAILED / SEED_UNAVAILABLE` (or `BLOCKED / SEED_NOT_PERMITTED`) status.

### 4. Preserving provenance and preventing false comparisons

- **Original failure preserved:** `run.acquisitions[0]` stays `DiscoveryMethod.SEED` with `requested_url == seed_url`, `artifact_version_id == None`, and its exact `FetchStatus` and `FailureDetail`.
- **Alternative reporting explicitly distinguished:**
  - Collected documents stay `DiscoveryMethod.SEARCH_INDEX` (never promoted to `DiscoveryMethod.SEED`).
  - Run status is always `RunStatus.PARTIAL` (never `RunStatus.COMPLETE`).
  - `coverage_limitations` includes an explicit notice stating that the seed could not be collected, was not bypassed, and collected documents are independent alternative reporting rather than the unavailable original.
- **No comparisons against an unavailable article:**
  - `validate_capture()` accepts the capture as-is (`public-link-demo` `2-search`).
  - `publish_initial_version()` finds `_anchor_version_id(run) is None` and runs `unanchored_analysis()`, recording `ANCHOR_MISSING_LIMITATION`.
  - `_claim_requests()` returns `[]` (0 `claim_primary_evidence` requests), `seed_artifact(run)` returns `None`, and `compare_requests()` produces `()` (0 claim comparisons).
  - Question-focused passage retrieval (`retrieve_question_passages`) can still inspect the collected alternative reporting.

## Verification

All checks run offline with zero production quota:

- `apps/api/tests/acquisition/test_unavailable_seed_fallback.py`:
  - NYT HTTP 403 `ACCESS_CHECK` end-to-end through `collect()` -> `validate_capture()` -> `publish_initial_version()` -> `compare_requests()` (verifying `PARTIAL`, preserved `ACCESS_CHECK` seed record, `ANCHOR_MISSING_LIMITATION`, 0 claim requests, 0 comparisons, privacy, and archive/sibling/social rejection).
  - CNN `RESPONSE_TOO_LARGE` (> 1 MB, `/index.html` URL path) recovery via alternative reporting.
  - Default-off behavior (`allow_unavailable_seed_fallback=False`) unchanged.
  - 8 opaque and sensitive URL-path cases failing closed with 0 queries.
  - Blocked alternative publisher fallthrough, irrelevant result rejection, and exhausted quota fail-closed.
- `uv run --frozen pytest tests/acquisition/test_unavailable_seed_fallback.py tests/acquisition/test_discovery_r1.py tests/acquisition/test_web_search.py tests/acquisition/test_public_links.py tests/test_question_findings.py -q`: **91 passed**.
- `uv run --frozen ruff check`: **0 errors**.

## Next steps before any rollout

1. Keep this proposal separate from PR #195 until #195 is reviewed and evaluated by G2, K2, and V1.
2. Confirm UI/reader presentation with frontend/P so `RunStatus.PARTIAL` + unavailable `acquisitions[0]` renders an explicit "Original article unavailable; showing independent alternative reporting" banner.
3. Wire an explicit gateway/collector opt-in flag only after owner approval; no deployment performed.
