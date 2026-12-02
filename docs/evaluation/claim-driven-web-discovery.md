# Claim-driven public-web discovery prototype

Opt-in extension to Civiscope's public-web collector (`PublicSearchSource`, policy `public-link-demo`
version `2-search`) that generates bounded search queries from extracted seed claims, prioritizes
primary and independent sources without a fixed publisher allowlist, and keeps search provenance
separate from acquired evidence.

## Web search API evaluation

| Provider | Free tier / quota | Paid list price | Latency | Coverage & licensing | Fit for hackathon + GCP |
| --- | --- | --- | --- | --- | --- |
| **Brave Search API** | \$5/mo credit (~1,000 reqs), card required | ~\$5 / 1k reqs | ~200–500 ms | Independent web index; plan-specific storage terms | **Recommended for general web** (low latency, independent index, clean JSON GET) |
| **Tavily Search API** | 1,000 credits/mo, **no card** | \$0.008/credit (\$8 / 1k Basic) | 1.5–2.4 s median (prior pilot) | Broad web index; result retention permitted; `include_raw_content=False` | **Recommended zero-card fallback** for hackathon testing |
| **Exa AI** | \$10/mo + \$10 bonus, no card | \$4–\$7 / 1k reqs | ~300–800 ms | Neural/semantic web index | Viable secondary option |
| **Serper.dev** | 2,500 one-time, no card | \$1 / 1k prepaid (6-mo expiry) | ~200–500 ms | Google SERP wrapper | Avoid for production (Google ToS/scraping risk) |
| **Google Custom Search JSON API** | Closed to new customers | Shutting down 1 Jan 2027 | N/A | Discontinued | Disqualified |
| **SearXNG (self-hosted)** | Free (AGPL-3.0) | VM/Cloud Run cost | Varies | Metasearch over upstream engines | Conflicts with €1.27 GCP headroom + upstream blocks |
| **OpenAlex + Wikipedia (`keyless-open`)** | Free, keyless (100k/day OpenAlex) | €0.00 | 0.5–1.0 s | CC0 scholarly metadata + CC BY-SA encyclopedia | **Zero-cost live baseline**; narrow non-academic news coverage |

## Acquisition contract & isolation

- **Opt-in only:** default `public_web_demo.py collect <url>` keeps hyperlink-only `PublicLinkSource` (`public-link-demo` v2). Search activates only with `--search-provider <profile>`.
- **Query generation (`generate_claim_queries`):** reads only the acquired public seed artifact and its `extract_claims()` output (quantities, units, years, entities, title anchors; max 2 queries, <= 100 chars, <= 8 tokens). Never receives citizen IDs, private notes, or credentials.
- **SSRF, robots, and credential isolation:** search calls go through `_Run.search_fetch()` -> `Fetcher` -> `public_boundary()` (DoH + private/metadata IP refusal, TLS verification, zero redirects, `max_discovery_requests` budget). Provider API keys are sent only in headers to the exact fixed provider host and never appear in publisher requests, `DiscoveryEvent`, or errors.
- **Provenance separation:** search hits appear in `discovery_trace` (`DiscoveryMethod.SEARCH_INDEX`, `parent_url` = fixed endpoint without query secrets). Only URLs that pass `is_public_external_url`, dynamic origin admission, `robots.txt`, and full HTTP fetch + HTML extraction become `ArtifactVersion`s.
- **Offline analyzer:** unchanged (`--network none` + socket guard + Cloud Run deny-all VPC egress).

## Measured live benchmark (`keyless-open`, 2 December 2026)

Command (from `apps/api`):

```sh
PYTHONPATH=evaluation uv run --locked --offline python evaluation/claim_discovery_benchmark.py --provider keyless-open
```

| Seed | Arm | Collect (s) | HTTP (DoH) | Search reqs / hits | Artifacts (origins) | External origins |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Met Office 2024 | Hyperlink-only | 5.198 | 8 (4) | 0 / 0 | 2 (1) | none |
| Met Office 2024 | Search (`keyless-open`) | 13.219 | 26 (12) | 4 / 17 | 2 (1) | none (OA/wiki hits refused or budget-capped) |
| NASA DART | Hyperlink-only | 5.027 | 5 (2) | 0 / 0 | 1 (1) | none |
| NASA DART | Search (`keyless-open`) | 9.188 | 27 (14) | 4 / 15 | 2 (2) | `pmc.ncbi.nlm.nih.gov` (unlinked, off-year OA hit) |
| WMO 2024 | Hyperlink-only | 9.477 | 20 (10) | 0 / 0 | 4 (3) | `climate.copernicus.eu`, `www.metoffice.gov.uk` |
| WMO 2024 | Search (`keyless-open`) | 10.562 | 28 (14) | 4 / 13 | 4 (3) | `climate.copernicus.eu`, `www.metoffice.gov.uk` |

**Takeaway:** The end-to-end claim-search plumbing, provenance, and dynamic admission work without regressing link-rich seeds (WMO) and at €0.00 cost. Achieving genuine recall gains on general news and agency claims requires supplying a `BRAVE_SEARCH_API_KEY` or `TAVILY_API_KEY` secret to the isolated collector job.
