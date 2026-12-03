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
- **Quotas (`ProviderQuota`):** enforces `max_per_investigation` (default `2` per provider) and
  global caps (`max_global_daily=50`, `max_global_total=200`, optional JSON ledger via
  `CIVISCOPE_SEARCH_QUOTA_FILE`), debited before sending.
- **Graceful fallback:** HTTP 401/402/429/5xx, timeouts, DNS/TLS errors, or exhausted quotas record
  a `BOUNDED_SCOPE` degradation note and fall back to hyperlink-only acquisition without failing the
  investigation.
- **Credential & PII isolation:** API keys are wrapped in `SecretStr`, sent only in headers to the
  exact fixed provider host, and never appear in publisher requests, `DiscoveryEvent`, logs, or
  serialized captures. Queries are built strictly from `extract_claims()` on the public seed
  artifact with emails, bearer/API tokens, and UUIDs scrubbed.

## Measured 3-arm live benchmark (matched 5-page / 22 s budget, 2–3 Dec 2026)

Command (from `apps/api`; pass `--provider tavily` once `TAVILY_API_KEY` or `TAVILY_API_KEY_FILE`
is configured):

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
2. **Run the exact 3-arm benchmark with `--provider tavily`** as soon as a free Researcher key is provided in `TAVILY_API_KEY_FILE` (projected cost: \$0.00 within 1,000 free monthly credits; \$0.016/investigation at 2 Basic queries beyond free tier).
3. **Gate hosted search behind an explicit opt-in flag** on `civiscope-live-collect` (`LIVE_SEARCH_PROVIDER=tavily`, `TAVILY_API_KEY_FILE` from isolated live-project Secret Manager, `ProviderQuota` hard cap <= 200 total calls for the hackathon window), keeping hyperlink-only as the automatic fallback.
