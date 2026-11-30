# Cross-domain evidence discovery

## Feasibility

The collector already accepts several exact origins under one `SourcePolicy`, with one clock,
frontier and budget. The hosted profiles on `bf45a36` use one origin each. `external-public-web`
builds its policy from the submitted host, while `govuk-news` uses `PlannedSource` with one feed
and one keyword index. The drought approval reviewed in #68 covers the legacy case, and #127
restored its attribution. It does not approve a general GOV.UK or cross-domain profile.

The smallest change is a separate `CrossDomainSource` for `collect()`. A trusted caller supplies a
versioned policy, exact publisher paths and fixed indexes. The seed and evidence must match those
paths. An index can return URLs from several publishers, and an investigation can query two indexes.
A search result cannot add a publisher or turn an index endpoint into a document. This adapter has
no entry in the hosted profile registry. The runnable entry point is the loopback replay below.

Earlier experiments explain the boundaries. The multilingual #39/#44 review found that the 0.20
lexical gate can discard translated pages before E5 sees them, and that the benefit of bounded
exploration shrank on title-only hints. The collector keeps that threshold here. #31 and the
conservative structural retrieval evaluation separate lexical and multilingual ranking. #121 showed
better ranking could still miss denials and that turning similar passages into supports produced
false supports. #122/#123 document shared chrome and edited copies that defeat today's exact-text
comparison. This change uses existing BM25 and observed relationships. Translated and paraphrased
material, boilerplate and lightly edited copies still need their own evaluation. [Acquisition recall
review](../evaluation/discovery-recall-review-ilias.md) · [Structural retrieval evaluation](../evaluation/conservative-structural-retrieval-2026-11-26.md) · [Claim ranking #121](https://github.com/AnasAEA/civiscope/pull/121) · [Copy experiments #122](https://github.com/AnasAEA/civiscope/pull/122) and [#123](https://github.com/AnasAEA/civiscope/pull/123)

## Search APIs and publisher connectors

Availability and list prices checked 30 November 2026. Latency below describes published service
information and request shape. No comparable live round-trip sample was collected.

| Option | Availability, coverage and cost | Latency and integration | Rights |
| --- | --- | --- | --- |
| GOV.UK Search | Keyless, no published per-query fee. GOV.UK publishing estate. The existing index scopes to news and communications. | One JSON GET. Existing mapper and prior controlled pilot. No latency commitment found. | OGL v3.0 covers eligible GOV.UK pages with attribution and exceptions. [Search API](https://docs.publishing.service.gov.uk/repos/search-api/using-the-search-api.html) · [Reuse](https://www.gov.uk/help/reuse-govuk-content) |
| U.S. Federal Register | Keyless, no published per-query fee. U.S. federal rules, notices and presidential documents. | One JSON GET. Uses `html_url` and `publication_date` with the same mapper. The documentation loaded, but the research browser could not read the sample JSON endpoint. Live robots, reachability and latency remain to be checked. | NARA permits reuse of Federal Register documents. The web rendition is informational. Verify legal citations against the official GovInfo edition. [API](https://www.federalregister.gov/developers/documentation/api/v1) · [NARA](https://www.archives.gov/federal-register/the-federal-register/about.html) |
| Crossref | Keyless public/polite access, paid higher limits. Scholarly deposits across publishers, uneven links to full text. | Public queries are limited to 1/s and one concurrent request. The polite pool allows 3/s and three concurrent requests. Nested JSON, DOI and direct publisher-link mapping would be additional work. | Most metadata is reusable. Abstracts and publisher articles can have separate rights. [REST API](https://www.production.crossref.org/documentation/retrieve-metadata/rest-api) · [Limits](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication) |
| Brave Web Search | API key, broad web and news index. $5 per 1,000 Search requests, with $5 monthly credit advertised. | Authenticated GET, nested results and market controls. Brave advertises 50 requests/s on Search. Civiscope would need host-scoped credentials and measurements from its own region. | Storage rights require specific terms. Third-party page rights are separate. [Pricing and storage](https://brave.com/search/api/) · [API](https://api-dashboard.search.brave.com/app/documentation/web-search) |
| Tavily Search | API key, web/news search with domain filters. 1,000 free monthly credits advertised. Basic uses one credit, $0.008 pay-as-you-go per credit. | Authenticated POST, explicit scope and raw-content controls, `response_time` in responses. Additional transport and credential work. | The publisher controls third-party content rights. Review query retention and result storage separately. [API](https://docs.tavily.com/documentation/api-reference/endpoint/search) · [Pricing](https://docs.tavily.com/documentation/api-credits) · [Rights](https://help.tavily.com/articles/4716869118-attribution-third-party-content-rights) |

Google Custom Search JSON is closed to new customers and Microsoft retired Bing Search APIs in
August 2025. [Google](https://developers.google.com/custom-search/v1/overview) · [Microsoft](https://download.microsoft.com/download/bc2fea4b-41fb-4fe6-84fb-de5de3e15cd7/LMNewsletter_062025.pdf)

The first pilot can use keyless, fixed GET indexes. The GOV.UK and Federal Register definitions
cover different publishing estates and fit this transport. Their coverage has limited overlap and
they would miss most of the climate evidence in the replay. A follow-up broad-web trial could
compare Brave with a scoped institutional profile on the same approved public topics. At list
price, two Brave queries cost $0.010 and two Tavily basic queries cost $0.016, before credits,
hosting and page fetches. Those prices are estimates. The replay spent $0 on provider calls.

## Collection and provenance

- The first query uses up to five unique title and lead terms plus an optional year. The collector
  fetches first-round candidates before deciding whether to search again. If at least two page
  attempts remain, it reserves one for a possible follow-up. Stopping after one round requires an
  extracted, topically relevant passage from another publisher. The passage must differ from the
  seed's text, and exact copies and shared canonical targets with the seed do not count. A dated seed
  also requires an earlier date declared by the evidence publisher. Otherwise, room in the page,
  discovery and time budgets allows a follow-up that keeps topic terms, adds terms from the first
  400 characters, and drops the year. This test guides collection. Factual relevance and shared
  origin still require review.
- The source sets a limit of zero to two rounds, with at most two fixed indexes and 12 results
  per index response. The request
  still caps discovery calls, pages, duration, response bytes, concurrency and retries. When both
  indexes return the same normalized URL, the stronger topical match supplies the candidate and
  its search provenance. A stronger second-round hit can also replace a pending candidate before
  the collector reranks. Ties keep the first result. Attempted or permanently refused URLs stay
  closed. A weak search hit leaves the URL eligible for discovery through a hyperlink. At each
  depth a publisher gets one slot per pass. Aliases in the same publisher group share those slots.
- Public origins must use normalized public HTTPS and the default port. The collector uses the
  existing public DNS resolver, socket address checks, TLS verification, robots and host pacing.
  Index and robots redirects stop at the first response. Page redirects must stay inside approved
  document paths on the same origin, pass robots again and stay within the source's redirect
  limit. A missing robots file (404/410) is handled as absent. Unreadable robots files, access
  checks and disallows stop that origin's fetch.
- Format 1 already carries requested and final URLs, policy/version, collection time, connector,
  search-parent URL, content and text digests, date declarations and exact character spans. The
  versioned publisher map resolves organization names from final URLs. Keep that map with the
  approved policy version so stored runs stay attributable. Cross-domain search titles and
  snippets are used in memory for filtering. The trace keeps the candidate URL, search-parent URL
  and any timestamp labelled as coming from the index. The artifact and acquisition publication
  date come from publisher declarations. Query URLs must be covered by the retention and access
  decision.
- `source_overlap()` reports identical extracted text, exact shared passages, declared canonical
  targets and common outbound document links as leads for a reviewer. A link may be incidental.
  The canonical signal requires the in-memory metadata sidecar or format 2. The other signals can
  be reconstructed from format 1. Unlinked paraphrases and shared datasets without a common link
  may escape these checks. The existing request for independently sourced evidence stays open
  for human review. BM25 produces `topical_similarity`, and the collector uses `shared_text` and
  `explicit_hyperlink` for observable evidence.
- Acquisition approval controls fetching. Retention and access rules cover stored text and the
  private reader. Public export separately applies `VersionApproval` and `SourceApproval`, enforces
  `link_only` or `excerpts_allowed`, and verifies quote offsets. [External evidence architecture](external-evidence-architecture.md)

## Replay results

We looked up the public sources during research and replayed short, manually selected excerpts
through two local JSON indexes and fixture origins. URLs of the original publications accompany the
fixture URLs in the JSON output. The fixture indexes are curated, so these runs measure the
collector and the evidence it passes through. Live index recall, crawl success and latency remain
unmeasured. The replay includes two injected failures. A separate research-browser attempt to open
Uniper's old unit-closure notice returned 403 even though the notice was indexed.

| Claim | Evidence acquired in the replay | Independence and misleading matches |
| --- | --- | --- |
| Every 2024 global temperature dataset crossed 1.5°C above pre-industrial levels. | Copernicus ERA5 was 1.60°C, WMO's synthesis was 1.55 ± 0.13°C, and NASA's GISTEMP estimate was 1.47°C. NASA's point estimate gives a counterexample to “every”. | WMO pools six series, including ERA5 and GISTEMP. The three publishing organizations do not supply three independent measurements. [Copernicus](https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level) · [WMO](https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level) · [NASA](https://science.nasa.gov/earth/earth-observatory/2024-was-the-warmest-year-on-record-153806/) |
| The 2024 Antarctic ozone hole was seventh smallest across the whole satellite record. | The NASA edition of the joint release gives seventh since recovery began in 1992. The NOAA edition gives 20th across the longer record. The replay anchors both ranks and NOAA's explicit 1979 start of satellite tracking. | The editions share exact wording in a separate passage and report the same measurements. Australia's Bureau of Meteorology uses NASA satellite measurements and a different starting year. NOAA's 2023 release also ranked as topical despite the wrong year and statistic. [NASA release](https://www.nasa.gov/earth/climate-change/ozone-layer/nasa-noaa-rank-2024-ozone-hole-as-7th-smallest-since-recovery-began/) · [NOAA release](https://www.noaa.gov/news-release/2024-antarctic-ozone-hole-ranks-7th-smallest-since-recovery-began) · [BoM](https://www.bom.gov.au/climate/current/annual/aus/2024/) · [NOAA 2023](https://www.noaa.gov/news-release/2023-ozone-hole-ranks-12th-largest-on-record) |
| Britain's last coal-fired station closed in 2025. | Uniper gives 30 September 2024. A ministerial statement in Parliament separately records the September 2024 closure. Removing the seed's year exposed both in the replay. | The operator is a firsthand source. Whether the minister relied on that same operator record is unknown. Uniper's plan for one unit in 2022 also ranked as topical. The simulated council robots refusal and second-index 503 were visible in the run. [Operator](https://www.uniper.energy/united-kingdom/power-plants-united-kingdom/ratcliffe-soar) · [Parliament](https://questions-statements.parliament.uk/written-statements/detail/2024-11-14/hlws215) · [Unit notice](https://www.uniper.energy/news/uniper-accelerates-coal-phase-out-in-the-uk-one-unit-of-the-coal-fired-power-plant-in-ratcliffe-on-soar-will-be-shut-down-early) |

One local run used 2, 2 and 4 index requests respectively and 12, 14 and 15 total HTTP requests.
Acquisition took about 16 ms, 20 ms and 1.02 s on loopback. The failed index caused a 1 s
backoff in the coal replay. BM25 took tens of milliseconds cold, then 1–2 ms for the other two cases in
the same process. The JSON prints timings, useful spans, negative matches, publisher identities,
provenance, and failure details. All stored outputs used format 1.

```sh
cd apps/api
uv sync --locked --extra hosted
uv run --locked --offline python evaluation/cross_domain_replay.py > /tmp/cross-domain-replay.json
uv run --locked --offline pytest -q tests/acquisition tests/contracts/test_run_format.py
```

## Before hosted activation

1. Record acquisition approval for a specific profile version. Review eligible seed paths,
   publisher and alias mappings, search endpoints, rate limits, and the query transformation. Review
   what citizen data reaches each index and what query URLs and documents the service retains.
2. Extend the approval summary from #129 when registering a cross-domain profile. Keep the existing
   profile fields for seed admission, request and contribution budgets, depth, and participation.
   For a `CrossDomainSource` only, add
   `summary["cross_domain"] = source.approval_scope(profile.budget)` before hashing the sorted JSON.
   The scope includes the ordered index endpoint and response mappings, publishers and origin
   rules, policy, planner version and round limit, and redirect scopes. It records the same fetch
   limits used at runtime, including document redirect count, timeouts, response size, concurrency
   and elapsed time. The collector refuses an override that would change those effective limits.
   Bump the planner version when its discovery or coverage behavior changes.
   Existing single-index profiles keep their current fingerprint. The worker's current egress
   is designed for GOV.UK. Each additional origin needs verified egress, DNS, TLS, robots and
   redirect handling. Gate D still applies.
   [G1 activation draft](https://github.com/AnasAEA/civiscope/pull/129)
3. Run an approved pilot on public, uncurated examples. Compare candidate recall, useful spans,
   duplicate and common-source misses, per-origin failures, p50/p95 timings and spend. Add cross-
   language claims before drawing a conclusion about multilingual recall.
4. Record private retention and access rights and approve public publication separately. Keep the
   format-1 HTML path and BM25 for the pilot. A later format switch has its own compatibility gate.
