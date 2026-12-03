# Claim-driven public-web discovery hosted integration (`#169` serving lineage + `#174`)

Hosted search integration reconciled directly onto the serving gateway lineage (`#169`
`c1397ec2cf4dab4bfdb99cc85699a90268642b9e`, including `#165` single-origin citizen website,
public indexing, citizen identity, visibility controls, owner publication actions, contributions,
immutable V1/V2 history, `#169` reindex repair, and stage-165 callback/token-audience handling).

- **Collector optimization dependency (`#173` pinned at `8833b68c85842208a85a6ef464eac1dda4d54d43`):**
  preserves the publisher Crawl-delay floor, rechecks `Retry-After` before dispatch, and applies
  DNS cache TTL only to completed lookups. Closure stops admission immediately, drains every lookup
  and record task, and waits for shared and per-lookup sessions to close before reporting cancellation.
  Enable with `LIVE_COLLECTOR_OPTIMIZED=1` (default off). M3/M4/M5 remain excluded.
- **Included:** Tavily Basic (`PublicSearchSource`, policy `public-link-demo` version `2-search`),
  reserved front search slots, bilingual/legal query generation (preventing Unicode accent clipping
  and byline noise), Firestore distributed quota accounting (`HostedSearchQuota`, hard ceiling
  `<= 200` reserved calls), collector IAM isolation, retry/duplicate guards, and fail-closed
  hyperlink-only fallback.

## Provider selection, terms & isolation

- **First general-web provider: Tavily Basic (`--provider tavily`)**
  - `search_depth="basic"`, `include_raw_content=False`, `include_answer=False`. Researcher free
    tier provides 1,000 credits/month with no credit card (\$0.008/credit PAYG if ever upgraded;
    paid usage remains disabled).
  - Search titles/snippets are used transiently in memory for relevance ranking and discarded.
    Persisted investigation artifacts contain only full fetched publisher originals, their
    `ArtifactVersion` hashes/passages, and `DiscoveryEvent(method="search_index",
    parent_url=<provider endpoint>, detail="query: <bounded query>")`.
- **Alternative provider: Brave Search API (`--provider brave`)**
  - Independent index, \$5/month recurring credit (~1,000 reqs/mo, card required). Standard Brave
    Search API plans restrict storing/retaining raw search responses; Civiscope stores only fetched
    publisher originals and endpoint provenance.
- **Query privacy & credential isolation:**
  - Queries are built strictly from `extract_claims()` on the public seed (`<= 100` chars,
    `<= 8` tokens) with emails, bearer/API tokens, and UUIDs scrubbed before leaving the process.
    No citizen account data, private uploads, or internal URLs are sent.
  - API keys are wrapped in `SecretStr`, loaded via `TAVILY_API_KEY_FILE` (or `TAVILY_API_KEY`),
    pinned to the fixed provider host with zero redirects, and excluded from `repr`/`str`,
    publisher requests, `DiscoveryEvent`, logs, and serialized captures.

## Distributed quota, IAM separation & retry guards

- **Separated local vs. hosted quotas (`SearchQuota` protocol):**
  - `LocalProviderQuota` (`web_search.py`): process-local / optional JSON ledger for local
    benchmarks and tests only.
  - `HostedSearchQuota` (`apps/api/evaluation/public_web_cloud.py`): reuses `FirestoreStore`
    (`live/search-quota.json`, `currentDocument.updateTime` / `exists=false` atomic preconditions)
    with bounded optimistic-concurrency retries on `FileExistsError`. Guarantees atomic debiting,
    restart persistence, and concurrency safety across independent Cloud Run gateway replicas.
  - **Hard 200-call ceiling:** `_search_config_from_env()` in `public_web_live.py` enforces
    `1 <= LIVE_SEARCH_TOTAL_QUOTA <= 200` and `1 <= LIVE_SEARCH_DAILY_QUOTA <= LIVE_SEARCH_TOTAL_QUOTA`.
- **Gateway-only Firestore IAM & collector allowance enforcement:**
  - `civiscope-live-collect` keeps **zero** Firestore IAM. Only `civiscope-live-gateway` reads and
    writes Firestore.
  - In `LiveJobs.start()`, only after slot/rate/duplicate admission succeeds—and only for
    `mode == "seed"` when `LIVE_SEARCH_PROVIDER` is set—the gateway calls
    `HostedSearchQuota.reserve(LIVE_SEARCH_ALLOWANCE)` and passes `[provider, allowance]` in the
    Cloud Run Job execution args. Missing, exhausted, or unreachable quota fails closed to
    hyperlink-only (`6`-arg dispatch). Rejected (`RunRejected`) or timed-out starts never refund
    or replay the Firestore debit.
  - In `collect_task()`, `_effective_search_grant()` disables search (`None, 0`) on
    `mode == "single"`, `allowance <= 0`, `CLOUD_RUN_TASK_ATTEMPT > 0` (Cloud Run retries), or
    `CLOUD_RUN_TASK_INDEX > 0` (duplicate/fan-out tasks). `acquire(..., search_allowance=...)`
    hard-caps the collector process to the exact reserved allowance via `max_queries`,
    `LocalProviderQuota(allowance, allowance, allowance)`, and
    `AcquisitionBudget.max_discovery_requests`.

## Authenticated 3-arm comparison on the narrow `#173` + `#170` candidate (3 Dec 2026)

Command (from `apps/api`, matched 5-page / 22 s budget, `0.25 s` robots pacing + hardened
`Crawl-delay`, no M3/M4/M5):

```sh
TAVILY_API_KEY_FILE=~/.config/civiscope/tavily.key PYTHONPATH=evaluation \
  uv run --locked --offline python evaluation/claim_discovery_benchmark.py --provider tavily
```

| Seed | Arm | Collect (s) | HTTP (DoH) | Actual provider reqs | Search hits traced | Acquired docs | New external search URLs | Relevant claim passages | External evidence hosts | Comparisons (S/C/A) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Met Office 2024 | Baseline links | 5.217 | 8 (4) | 0 | 0 | 2 | 0 | 3 | none | 0 / 0 / 3 |
| Met Office 2024 | Narrow optimized links (`#173`) | 2.879 | 8 (4) | 0 | 0 | 2 | 0 | 3 | none | 0 / 0 / 3 |
| Met Office 2024 | Narrow optimized search (`tavily`) | 9.082 | 24 (12) | 2 | 10 | 2 | 0 | 3 | none | 0 / 0 / 3 |
| NASA DART | Baseline links | 5.239 | 5 (2) | 0 | 0 | 1 | 0 | 0 | none | 0 / 0 / 3 |
| NASA DART | Narrow optimized links (`#173`) | 2.792 | 5 (2) | 0 | 0 | 1 | 0 | 0 | none | 0 / 0 / 3 |
| NASA DART | Narrow optimized search (`tavily`) | 6.743 | 24 (12) | 2 | 12 | 3 | 2 (`www.jhuapl.edu`, `sciencedaily.com`) | 6 (+6) | `sciencedaily.com`, `www.jhuapl.edu` (see syndication check below) | 0 / 0 / 3 |
| WMO 2024 | Baseline links | 18.532 | 20 (10) | 0 | 0 | 5 | 0 | 9 | `climate.copernicus.eu`, `www.metoffice.gov.uk` | 0 / 0 / 3 |
| WMO 2024 | Narrow optimized links (`#173`) | 16.201 | 20 (10) | 0 | 0 | 5 | 0 | 9 | `climate.copernicus.eu`, `www.metoffice.gov.uk` | 0 / 0 / 3 |
| WMO 2024 | Narrow optimized search (`tavily`) | 15.381 | 24 (12) | 2 | 10 | 4 | 0 | 9 | `climate.copernicus.eu`, `www.metoffice.gov.uk` | 0 / 0 / 3 |

### Provider requests vs. provider-reported credit usage

- **Actual provider requests sent in this run:** `6` Tavily Basic requests (`2` per seed × `3`
  seeds; theoretical PAYG equivalent `\$0.048` total / `\$0.016` per investigation at
  `\$0.008`/credit if ever billed beyond free tier).
- **Provider-reported credit usage (`GET https://api.tavily.com/usage`):** reported
  `current_plan="Researcher"`, `plan_limit=1000`, `paygo_usage=0`, `paygo_limit=null`, and
  `key.usage=0` / `account.plan_usage=0` both before and after this run.
- **Reconciliation caveat:** zero reported usage from `/usage` does **not** establish that the 6
  calls were reconciled or exempt from credit accounting; it reflects delayed or unreconciled
  provider metering. Civiscope therefore relies exclusively on its own Firestore
  `HostedSearchQuota` counter to enforce the 200-call ceiling.

### Syndication & independence verification (NASA DART)

Distinct publisher domains do **not** establish independent corroboration. Direct text comparison
of the three fetched DART documents shows:

- **`sciencedaily.com/releases/2022/10/221011234329.htm`:** explicitly states
  `Story Source: Materials provided by NASA. Note: Content may be edited for style and length.`,
  with **62.6% 8-gram containment in NASA's seed release (`805/1286`, 7 verbatim sentences)** and
  **51.2% 8-gram containment in JHU APL's release (`658/1286`, 4 verbatim sentences)**.
- **`www.jhuapl.edu/news/news-releases/221011-dart-mission-impact-changed-asteroids-motion-in-space`:**
  co-issuing mission partner's mirror of the same NASA/JHU APL press release, with **78.5% 8-gram
  containment in NASA's seed release (`696/887`, 11/29 verbatim sentences)** and identical title.
- **Assessment:** on NASA DART, Tavily Basic improved external URL discovery (`1 -> 3` documents,
  `0 -> 6` related passages) where hyperlinks found nothing, but those two external hosts represent
  a co-issuer press release and a syndicated reprint (**0 editorially independent corroborations**).

### CAN 2025 bilingual/legal source-discovery regression (`https://fr.hibapress.com/news-287110.html`)

- **Query-generation fix (`web_search.py`):** fixed Unicode accent clipping in `_TOKEN`, filtered
  byline/timestamp noise claims, and prioritized attested institutional acronyms + legal/record
  cues + provision/case identifiers (without hardcoding organization names or using citizen
  title/question). On the CAN 2025 V1 seed, generated queries improved from
  `('FOOTBALL COUPE AFRIQUE 24 2026 16 هيئة التحرير', 'FOOTBALL COUPE AFRIQUE 2025 1 0 2026 cons')`
  to:
  1. `FRMF CAN TAS articles Règlements 82 84 2026`
  2. `CAN TAS FSF TRIBUNAL ARBITRAL APPEL 2026 conséquent`
- **Bounded live Tavily Basic regression (`2` queries, `13.19 s`, `24` HTTP requests):**
  - Acquired 3 external legal/decision/explainer documents (zero unrelated match reports) where
    hyperlinks alone had 0 external documents:
    - `https://www.vie-publique.sn/documents/14594/sentence-tas-2026-a-12295-litige-fsf-caf-frmf-finale-can-2025`
      (*Sentence TAS 2026/A/12295 – Tribunal Arbitral du Sport du 24 novembre 2026*)
    - `https://jurisportiva.com/news/finale-de-la-can-2026-le-revirement-inattendu-du-jury-dappel-de-la-caf`
    - `https://www.bbc.com/afrique/articles/cx2g2l3l0p2o`
  - Produced `9` related claim passages and `0 supports / 0 contradicts / 3 abstains` (no
    ungrounded independent verification claimed).
- **Updated `/usage` reconciliation:** before this 2-query CAN run, `GET https://api.tavily.com/usage`
  reported `key.usage=12`, `account.plan_usage=12 / 1000`, `account.paygo_usage=0` (confirming the
  12 prior Basic calls were billed at 1 credit/call with delayed rollup); immediately after this
  2-query run `/usage` still reported `12` (`14` cumulative actual requests sent, `paygo_usage=0`).

## Search activation and rollback (for B2 after authorization)

Do not deploy or enable paid usage without explicit authorization. Existing `deploy/google-cloud/live/cloud.sh`
gross billing gates (`€35` live-project alert, `€62.50` combined alert / `€75` gross ceiling,
December 5 18:00 UTC cutoff) and stage-165 `LIVE_GATEWAY_ORIGIN` callback/token-audience alignment
remain unchanged.

Before enabling search, pin a gateway, collector and analyzer combination that accepts Format-1
`public-link-demo` policy `2-search`. A provider failure after dispatch can still produce that policy.
Verify publication with a successful search capture and a post-dispatch fallback, then replay each V1
after a hyperlink-only V2 contribution. Check stage-165 callbacks, public indexing, private isolation,
and exact citations and request bindings in the redesigned citizen frontend. The accepted #162
checkpoint and the serving analyzer from `e62c999` require the analyzer compatibility change for
these captures.

Prepare the same compatible analyzer image digest in both profiles. Validate the deterministic
profile (`CLAIM_COMPARISON_PROFILE=deterministic`) against the same search and mixed-history cases
before activation. Record the verified image digest and the private analyzer revision for rollback.
The legacy-only `e62c999` rollback digest in earlier release metadata applies to legacy captures.

1. **Create and scope the Tavily API secret in the dedicated live project only (`live-collector` only):**
   ```bash
   gcloud --project "$LIVE_PROJECT" secrets create live-tavily-api-key \
     --replication-policy=automatic --data-file=- < ~/.config/civiscope/tavily.key
   gcloud --project "$LIVE_PROJECT" secrets add-iam-policy-binding live-tavily-api-key \
     --role=roles/secretmanager.secretAccessor \
     --member="serviceAccount:live-collector@${LIVE_PROJECT}.iam.gserviceaccount.com"
   ```
   Do **not** grant `live-gateway`, `live-analyzer`, `live-web`, or Gate D access to
   `live-tavily-api-key`, and do **not** grant `live-collector` any Firestore IAM.
2. **Mount the secret read-only on `civiscope-live-collect` only (preserving stage-165 callback origin):**
   - `--set-secrets=/var/run/secrets/tavily-api-key=live-tavily-api-key:1`
   - Set `LIVE_GATEWAY_ORIGIN=$gateway_url` and `TAVILY_API_KEY_FILE=/var/run/secrets/tavily-api-key`.
     Missing, empty or unreadable Tavily credentials use ordinary hyperlink-only acquisition. Any
     gateway reservation already attempted stays subject to the existing quota accounting.
   - If staging behind a tagged gateway revision, point `LIVE_GATEWAY_ORIGIN` to the exact tagged
     gateway URL (`https://TAG---GATEWAY_HOST`) so the collector's identity token audience and
     callback hit the same serving revision (per `#169`).
   - Preserve `--tasks=1 --parallelism=1 --max-retries=0 --task-timeout=120s --clear-network`.
3. **Enable opt-in gateway reservation on `civiscope-live-gateway` with hard ceiling `<= 200`:**
   - Add to `--set-env-vars`:
     `LIVE_SEARCH_PROVIDER=tavily,LIVE_SEARCH_ALLOWANCE=2,LIVE_SEARCH_DAILY_QUOTA=50,LIVE_SEARCH_TOTAL_QUOTA=200`
   - Maximum possible search reservations across the entire hackathon window: **200 calls**
     (`100` seed investigations × `2` Basic queries, well within the 1,000-credit free Researcher
     tier; paid usage disabled; automatic fallback to hyperlink-only once exhausted or if Firestore
     is unavailable).
4. **Enable optimized collection independently:** set `LIVE_COLLECTOR_OPTIMIZED=1` on
   `civiscope-live-collect` after collector acceptance. `LIVE_SEARCH_PROVIDER` and
   `LIVE_COLLECTOR_OPTIMIZED` both default off.
5. **Rollback search:** unset `LIVE_SEARCH_PROVIDER` on `civiscope-live-gateway` to stop new search
   grants. Published `2-search` captures and in-flight grants still need the compatible analyzer.
   If the semantic profile must roll back, route to the validated compatible deterministic revision.
   Replay a published search V1 and a mixed V1/V2 history there. Keep original captures, quota
   reservations, publication IDs, and versioned citations.
