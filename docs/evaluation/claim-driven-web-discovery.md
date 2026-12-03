# Claim-driven public-web discovery evaluation (#170 + #172)

Opt-in extension to Civiscope's public-web collector (`PublicSearchSource`, policy `public-link-demo`
version `2-search`) that generates bounded search queries from extracted seed claims, reserves
page-fetch capacity for search-discovered evidence, enforces per-investigation and global provider
quotas, and gracefully falls back to hyperlink-only acquisition on errors or exhausted credits.

## Provider selection & account setup

- **First general-web provider: Tavily Basic (`--provider tavily`)**
  - **Terms & quota:** Researcher free tier gives **1,000 credits/month with no credit card**
    (\$0.008/credit PAYG if ever upgraded). Tavily's terms permit retaining search-derived outputs,
    and Civiscope sets `include_raw_content=False` and `include_answer=False` so only candidate URLs
    and ranking titles/snippets are returned; evidence spans come exclusively from fetched publisher
    originals.
  - **Account setup required:** create a free Tavily Researcher account, generate one API key, and
    supply it locally via `TAVILY_API_KEY` (or a `0600` file pointed to by `TAVILY_API_KEY_FILE`).
    On Google Cloud, store the key in the isolated live project's Secret Manager and mount it as a
    read-only secret file (`TAVILY_API_KEY_FILE=/var/run/secrets/tavily-api-key`) **only** on the
    `civiscope-live-collect` Cloud Run Job (never on the analyzer, gateway, or production citizen
    VM/worker). Never commit keys or `.env` files.
- **Alternative general-web provider: Brave Search API (`--provider brave`)**
  - **Terms & quota:** independent web index, \$5/month recurring credit (~1,000 requests/month),
    card required, ~\$5/1k thereafter. **Storage restriction:** Brave's standard Search API plans
    restrict storing/retaining raw search API responses; Civiscope stores only fetched publisher
    originals and endpoint provenance. Configured via `BRAVE_SEARCH_API_KEY` or
    `BRAVE_SEARCH_API_KEY_FILE`.
- **Zero-cost keyless baseline (`--provider keyless-open`):** OpenAlex (CC0) + Wikipedia (CC BY-SA).

## Security, quotas & fallback guarantees

- **Reserved search capacity:** `PublicSearchSource.reserved_search_pages` (default `2`, capped at
  `max_page_fetches - 2`) reserves front fetch slots for top-priority `SEARCH_INDEX` candidates so
  hyperlinks cannot starve search hits. When search returns zero hits or fails, hyperlinks use all
  remaining slots.
- **Separated local vs. hosted distributed quotas (`SearchQuota` protocol):**
  - **Local benchmarks & tests (`LocalProviderQuota`):** process-local `Lock` + optional JSON ledger
    (`CIVISCOPE_SEARCH_QUOTA_FILE`). Explicitly scoped to local single-process runs only; not safe
    across independent Cloud Run executions.
  - **Hosted Cloud Run (`HostedSearchQuota` in `apps/api/evaluation/public_web_cloud.py`):** reuses
    the existing `FirestoreStore` REST API (`live/search-quota.json`) with `currentDocument.updateTime`
    / `exists=false` atomic preconditions and bounded optimistic-concurrency retries on `FileExistsError`.
    Guarantees atomic debiting, restart persistence, and concurrency safety across independent Cloud
    Run executions.
  - **Fail-closed search behavior:** any Firestore outage (`CloudError`, timeout), malformed quota
    state, or exhausted contention retries denies search (0 provider requests sent), records a
    `BOUNDED_SCOPE` degradation note, and degrades cleanly to hyperlink-only acquisition.
  - **Production gateway-to-collector wiring & IAM separation:** `civiscope-live-collect` carries
    no Firestore IAM; only the gateway holds Firestore read/write access. In
    `apps/api/evaluation/public_web_live.py`, `LiveJobs.start()` calls
    `HostedSearchQuota.reserve(allowance)` upfront (only when `LIVE_SEARCH_PROVIDER` is configured
    and `mode == "seed"`) and passes the exact granted `[provider, allowance]` in the Cloud Run Job
    execution args. On the collector side, `collect_task()` enforces `_effective_search_grant()`
    (disabling search on `mode == "single"`, `CLOUD_RUN_TASK_ATTEMPT > 0`, or
    `CLOUD_RUN_TASK_INDEX > 0`) and `acquire(..., search_allowance=...)` hard-caps the collector
    process to the exact gateway-reserved allowance via `max_queries`, `LocalProviderQuota`, and
    `AcquisitionBudget.max_discovery_requests`. A rejected or timed-out execution start never
    refunds or replays the Firestore debit.
- **Graceful fallback:** HTTP 401/402/429/5xx, timeouts, DNS/TLS errors, or exhausted/unavailable
  quotas record a `BOUNDED_SCOPE` degradation note and fall back to hyperlink-only acquisition
  without failing the investigation.
- **Provider terms, query privacy, credential isolation & provenance retention:**
  - **Provider terms:** Tavily Basic (`search_depth="basic"`, `include_raw_content=False`,
    `include_answer=False`) is the primary general-web candidate (free Researcher tier: 1,000
    credits/month, no credit card, \$0.008/credit PAYG if ever upgraded). Brave Search API remains
    a fallback adapter, noting that standard Brave Search API plans restrict retaining/storing raw
    search responses.
  - **Query privacy:** queries are constructed exclusively from `extract_claims()` on the public
    seed article (<= 100 chars, <= 8 tokens) with emails, bearer/API tokens, and UUIDs scrubbed
    before leaving the process. No citizen account data, private uploads, or internal URLs are sent.
  - **Credential isolation:** API keys are wrapped in `SecretStr`, loaded from env or a `0600`
    file (`TAVILY_API_KEY_FILE`), sent only in headers to the exact fixed provider host with zero
    redirects, and excluded from `repr`/`str`, publisher fetches, `DiscoveryEvent`, logs, and
    serialized captures.
  - **Exact provenance retention:** search-result snippets and titles are used transiently in memory
    for relevance ranking and discarded. Persisted investigation artifacts contain only full fetched
    publisher originals, their `ArtifactVersion` hashes/passages, and `DiscoveryEvent` records
    (`method="search_index"`, `parent_url=<provider endpoint>`, `detail="query: <bounded query>"`).

## Measured 3-arm live benchmark (matched 5-page / 22 s budget, 2–3 Dec 2026)

### Authenticated Tavily Basic (`--provider tavily`, `TAVILY_API_KEY_FILE`)

Command (from `apps/api`):

```sh
TAVILY_API_KEY_FILE=~/.config/civiscope/tavily.key PYTHONPATH=evaluation \
  uv run --locked --offline python evaluation/claim_discovery_benchmark.py --provider tavily
```

| Seed | Arm | Collect (s) | HTTP (DoH) | Search reqs / hits | Acquired docs | New indep. search URLs | Relevant claim passages | Indep. corroboration sites | Comparisons (S/C/A) | Est. PAYG |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| Met Office 2024 | Baseline links | 5.203 | 8 (4) | 0 / 0 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.00 |
| Met Office 2024 | Optimized links (#172) | 2.811 | 12 (6) | 0 / 0 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.00 |
| Met Office 2024 | Optimized search (`tavily`) | 6.556 | 24 (12) | 2 / 10 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.016 |
| NASA DART | Baseline links | 5.047 | 5 (2) | 0 / 0 | 1 | 0 | 0 | none | 0 / 0 / 3 | \$0.00 |
| NASA DART | Optimized links (#172) | 2.727 | 5 (2) | 0 / 0 | 1 | 0 | 0 | none | 0 / 0 / 3 | \$0.00 |
| NASA DART | Optimized search (`tavily`) | 6.718 | 24 (12) | 2 / 12 | 3 | 2 (`jhuapl.edu`, `sciencedaily.com`) | **6** (+6) | **`jhuapl.edu`, `sciencedaily.com`** | 0 / 0 / 3 | \$0.016 |
| WMO 2024 | Baseline links | 9.432 | 20 (10) | 0 / 0 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.00 |
| WMO 2024 | Optimized links (#172) | 3.481 | 20 (10) | 0 / 0 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.00 |
| WMO 2024 | Optimized search (`tavily`) | 7.083 | 24 (12) | 2 / 10 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.016 |

- **Evidence gain on zero-hyperlink seed (NASA DART):** Tavily Basic discovered 12 candidates and
  acquired 2 new independent originals (`www.jhuapl.edu/news/news-releases/221011-dart-mission-impact-changed-asteroids-motion-in-space`
  and `sciencedaily.com/releases/2022/10/221011234329.htm`), increasing relevant claim passages from
  `0 -> 6` and independent corroboration sites from `0 -> 2` (`jhuapl.edu`, `sciencedaily.com`) in
  `6.718 s`.
- **Credit reconciliation:** `6` Basic search requests executed (`2` per seed × `3` seeds; expected
  `6` credits out of `1,000` free Researcher monthly credits, `\$0.00` actual spend, theoretical
  PAYG equivalent `\$0.048` total / `\$0.016` per investigation). Tavily's `/usage` endpoint
  reported `current_plan="Researcher"`, `plan_limit=1000`, `paygo_usage=0`, and `plan_usage=0` both
  before and 3 minutes after the run (showing delayed provider metering rollup — which is why
  Civiscope enforces its own authoritative Firestore `HostedSearchQuota` before dispatch).

### Keyless baseline (`--provider keyless-open`)

```sh
PYTHONPATH=evaluation uv run --locked --offline python evaluation/claim_discovery_benchmark.py --provider keyless-open
```

| Seed | Arm | Collect (s) | HTTP (DoH) | Search reqs / hits | Acquired docs | New indep. search URLs | Relevant claim passages | Indep. corroboration sites | Comparisons (S/C/A) | Est. PAYG |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| Met Office 2024 | Baseline links | 5.100 | 8 (4) | 0 / 0 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.00 |
| Met Office 2024 | Optimized links (#172) | 2.944 | 12 (6) | 0 / 0 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.00 |
| Met Office 2024 | Optimized search (`keyless-open`) | 7.327 | 26 (12) | 4 / 18 | 2 | 0 | 3 | none | 0 / 0 / 3 | \$0.00 |
| NASA DART | Baseline links | 5.232 | 5 (2) | 0 / 0 | 1 | 0 | 0 | none | 0 / 0 / 3 | \$0.00 |
| NASA DART | Optimized links (#172) | 2.887 | 5 (2) | 0 / 0 | 1 | 0 | 0 | none | 0 / 0 / 3 | \$0.00 |
| NASA DART | Optimized search (`keyless-open`) | 6.562 | 27 (14) | 4 / 15 | 2 | 1 (`pmc.ncbi.nlm.nih.gov`, off-year OA hit) | 0 | none | 0 / 0 / 3 | \$0.00 |
| WMO 2024 | Baseline links | 8.376 | 20 (10) | 0 / 0 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.00 |
| WMO 2024 | Optimized links (#172) | 4.609 | 20 (10) | 0 / 0 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.00 |
| WMO 2024 | Optimized search (`keyless-open`) | 5.765 | 28 (14) | 4 / 13 | 4 | 0 | 9 | `copernicus.eu`, `metoffice.gov.uk` | 0 / 0 / 3 | \$0.00 |

## Hosted integration recommendation

1. **Land G's `#172` optimizations first** (42–45% latency reduction with identical or better evidence yield at €0.00 cost).
2. **Authenticated Tavily Basic validation completed:** added 2 independent sources and 6 relevant
   claim passages on the zero-hyperlink NASA DART seed (`jhuapl.edu`, `sciencedaily.com`) in 6.7 s
   at `\$0.00` actual spend within the 1,000 free Researcher monthly credits (`\$0.016`/investigation
   theoretical PAYG equivalent at 2 Basic queries).
3. **Gate hosted search behind an explicit opt-in flag** (`LIVE_SEARCH_PROVIDER=tavily`,
   `TAVILY_API_KEY_FILE` from isolated live-project Secret Manager mounted only on
   `civiscope-live-collect`) with gateway-side `HostedSearchQuota.reserve()` backed by Firestore
   (`live/search-quota.json`, hard cap <= 200 total calls for the hackathon window, fail-closed on
   quota errors), keeping hyperlink-only as the automatic fallback.
