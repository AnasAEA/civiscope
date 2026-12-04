# Question-conditioned web discovery and source selection (R1)

Research baseline: `b422b90813f2ea9037a3dc826d0916989735547a`
Validated against G2 pin: `4ac0b1f026ead9e11e9bac664ce8ab672a0e6f97` (`origin/fix/question-research-leads`)
Branch / worktree: `research/discovery-r1`

## Diagnosis of baseline discovery

Inspecting `question_focus.py`, `web_search.py`, `public_links.py`, `collector.py`, `public_web_live.py`, and the six real search-derived captures from K2 (`s-ariane-fr`, `s-fifa-gk-fr`, `s-louvre-en`, `s-ons-food-fr`, `s-spain-en`, `s-unemployment-en`) exposed seven failure modes:

1. **Narrow cue vocabulary and silent fallback to seed-only queries.** `CUES` had 25 entries centered on CAF Awards and US CPI, and several detected cues (`temperature`, `amount`, `time`, `place`, `forecast`, `youth`) were missing from `_QUERY_CUES`. On unemployment, food inflation, climate temperature, or emissions questions, `query_cues` came back empty and `question_queries()` fell back to monolingual `generate_claim_queries()`.
2. **Missing geography anchors.** `question_queries()` only injected `"US"` for `united_states` and ignored every other region. On `s-spain-en` and `s-ons-food-fr`, queries went out as `"october CPI 2025 annual"` and `"CPI 2025"`, returning Turkey (`ekonomi.isbank.com.tr`), Egypt (`cbe.org.eg`), and Bulgaria (`nsi.bg`).
3. **French language detection flipped by English loanwords.** `QueryFocus.from_question()` flipped to `"en"` whenever `"the"` appeared in the question (for example `"The Best FIFA Football Awards"`), and missed feminine French role nouns (`gardienne`, `entraîneure`, `joueuse`).
4. **Title truncation dropped named entities.** `_clean_tokens(title)[:4]` kept leading counters and filler (`"9 mois après cambriolage"`) and truncated `"Musée"` and `"Louvre"` out of the Louvre queries.
5. **Seed-vocabulary precision penalized informative and cross-language sources.** `relevance(vocabulary, hint)` divides by `len(hint_terms)` using non-accent-folded 3+ letter words without digits or 2-letter acronyms (`US`, `UK`, `EU`). Rich 300-char snippets and cross-language primary sources (`louvre.fr`, `europarl.europa.eu`, `climate.copernicus.eu`) scored below `MIN_DISCOVERY_RELEVANCE` (`0.2`) and were dropped in both `admit_search_candidates()` and `collector.consider()`, while verbatim syndicated reprints (`avionews.it`, `marketforecast.com`) outranked `esa.int` and `cnes.fr`.
6. **Per-publisher slot assignment ran after seed-overlap sorting.** `collector.order_level()` pre-sorted candidates by `-p.score` before assigning per-origin `slot` indices. A wrong-year or wrong-facet URL on the same host (such as `caf-awards-2023` or `reuters 2024`) took `slot = 0` ahead of the matching 2025/2026 primary document. Putting `-scope` ahead of `slot` also let a robots-blocked host (`fifa.com`, `bls.gov`) consume multiple attempts before alternatives were tried.
7. **Incomplete navigation filtering.** `navigation(url)` only matched root-level segments (`^/(?:[^/]{2}/)?(?:tags?|...)`). Nested tag/category/rubrique paths (`/articles/tag/ile-de-france`, `/economie/rubrique/emploi`, `/actualites/categorie/...`) and social hosts (`facebook.com`, `x.com`, `reddit.com`) were still admitted and fetched.

## Changes implemented (strictly gated on `question_focus is not None`)

All changes preserve the privacy boundary (only closed-vocabulary codes cross into `QueryFocus.argument()` and provider queries; zero raw citizen question words leave the process), SSRF/network boundaries, robots policy, policy version (`public-link-demo` `2-search`), and hard budgets (`max_page_fetches=5`, `max_discovery_requests=2`, `max_elapsed_seconds=22`, `DEFAULT_RESERVED_SEARCH_PAGES=2`).

When `question_focus is None` (links-only and claim-only paths), behavior is unchanged from `4ac0b1f` (verified by `test_disabled_question_focus_preserves_baseline_links_only` and identical `hyperlink_only` benchmark traces).

- **`question_focus.py`**:
  - Expanded closed-vocabulary `CUES` with general civic/economic/science/legal facets (`unemployment`, `gdp`, `food`, `energy`, `hicp`, `cpih`, `emissions`, `ruling`, `election`, `health`) and feminine French role nouns (`gardienne`, `entraîneure`, `joueuse`).
  - Added closed-vocabulary `REGIONS` (`region:<code>`, 23 countries/blocs), ccTLD region recognition (`_CCTLD_REGIONS`), and `regions_conflict()` so EU/Euro Area comparisons inside member-state releases (e.g. `ine.es`) are not falsely flagged as conflicting countries.
  - Added explicit wire-format versioning: `V1_CUES` emits version `1` (`1,<lang>,<codes>`) when only legacy cues are present or when `argument(max_version=1)` is requested; new R1 cues and `region:<code>` emit version `2` (`2,<lang>,<codes>`). `from_argument()` accepts both v1 (validating against `V1_CUES`) and v2 (validating against `ALLOWED_CODES`) and fails closed on any mismatch.
  - Fixed FR/EN language detection to compare French vs English cue counts rather than letting `"the"` override French questions.
  - Upgraded `navigation(url)` to filter nested tag/author/rubrique/category/topic/archive/utility paths while keeping article URLs under `/topics/.../article/...`.
- **`web_search.py`**:
  - Mapped all actionable cues and closed regions into bilingual `_QUERY_CUES` and `_REGION_QUERY_TERMS`.
  - Added `_title_entity_anchors()` to prioritize acronyms, alphanumeric IDs (`Ariane-6`, `CSO-3`), and capitalized proper nouns (`Louvre`, `Musée`, `EU`) ahead of leading filler.
  - Added `candidate_info_score()` combining focus facet/region/year disambiguation (including URL-path year checks against misleading snippet footers like `"Copyright 2025"` on `/2024/` URLs), accent-folded query-term recall (`_query_match_score`, including years and 2-letter codes), primary-source tier (`_PRIMARY_HOSTS` expanded for official statistical, judicial, cultural, and sports bodies), external-over-seed preference, and an anti-syndication penalty for non-primary verbatim seed-title copies.
  - Strictly gated all new admission/scoring/filtering on `focus is not None`; dropped social hosts (`tier == 4`) whenever real publisher candidates exist; enforced first-pass origin diversity (`slot` round-robin).
- **`public_links.py` & `collector.py`**:
  - Kept `PublicLinkSource.admit_links()` unchanged when `question_focus is None`; skipped negative-scope links when `question_focus` is set.
  - Stopped `collector.consider()` from re-rejecting search-admitted cross-language candidates when `question_focus` is set.
  - Pre-sorted `order_level()` by `-info_score` before assigning per-publisher `slot` (when `focused_search` is active), ordered by `(slot, 0, -info_score, priority, same_publisher)`, and kept `cap = min(reserved_search_pages, max_page_fetches - 2)` unchanged.

## Reproducible offline evaluation and fixture provenance

Command (zero live search quota, zero network calls):

```sh
cd apps/api
uv run --frozen python evaluation/discovery_r1_benchmark.py
```

**Fixture provenance:** All 10 cases in `apps/api/evaluation/discovery_r1_benchmark.py` are synthetic HTML/search-catalog fixtures modeled after public news/statistical article shapes and the failure modes observed in K2's 6 real search captures (no live proprietary search responses are stored; no held-out V1 evaluation corpus was accessed or tuned against). Budget matches production (`max_page_fetches=5`, `max_discovery_requests=2`, `max_depth=2`, `max_elapsed_seconds=22`).

| Strategy | Hit rate | Mean recall | MRR (1st rel rank) | Mean ext origins | Open primary capture | Blocked primary recovery | Useful / fetch | Noise rate | Rel / query | Mean latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hyperlink-only (baseline `4ac0b1f`) | 0% | 0.000 | 0.000 | 0.00 | 0% | 0% | 0.000 | 100.0% | 0.00 | 4.7 ms |
| Claim-search (baseline `4ac0b1f`) | 90% | 0.550 | 0.750 | 2.40 | 50% | 100% | 0.389 | 61.1% | 0.78 | 10.2 ms |
| Question-search (baseline `b422b90`) | 90% | 0.633 | 0.833 | 2.50 | 50% | 100% | 0.457 | 54.3% | 0.80 | 5.1 ms |
| **Question-search (R1)** | **100%** | **1.000** | **1.000** | **2.80** | **100%** | **100%** | **0.771** | **22.9%** | **1.35** | **23.1 ms** |

### Slot trade-off ablation (`reserved_search_pages` = 2 vs 3 vs 4)

We tested `reserved_search_pages` in `{2, 3, 4}` across the 10-case suite plus an 11th case (`seed_linked_primary_en_en`) where the seed links directly to an unindexed official primary source (`ons.gov.uk`):

- Across all 10 cases, `reserved_search_pages = 2`, `3`, and `4` produced identical metrics (`recall=1.000`, `MRR=1.000`, `open_primary=100%`, `useful/fetch=0.771`, `noise=22.9%`) because `candidate_info_score()` already ranks relevant search hits ahead of irrelevant seed links.
- Raising `reserved_search_pages` above `2` adds no recall on our benchmark while risking starvation of relevant seed hyperlinks when fewer than `MAX_ORIGINS` search origins are admitted. We therefore kept `DEFAULT_RESERVED_SEARCH_PAGES = 2` and `cap = min(reserved_search_pages, max_page_fetches - 2)` unchanged.
- Note on `seed_linked_primary_en_en`: when 4 search origins are admitted first (`search_first=True`), `MAX_ORIGINS = 5` (1 seed + 4 search origins) fills before `consider_links()` runs regardless of `reserved_search_pages`. Keeping `reserved_search_pages = 2` avoids compounding that trade-off when fewer than 4 search origins exist.

### Query verification on the 6 real K2 captures (offline, zero quota)

| Capture | R1 `QueryFocus.argument()` | R1 generated queries |
| --- | --- | --- |
| `s-ariane-fr` | `1,fr,launch,time` | `Ariane-6 CSO-3 France Europe 2025 décollage` / `Ariane-6 CSO-3 France Europe 2025 launch` |
| `s-fifa-gk-fr` | `1,fr,goalkeeper,winner,women` | `FIFA Awards 2025 lauréats gardien féminin` / `FIFA Awards 2025 winners goalkeeper women` |
| `s-louvre-en` | `1,en,reopen,time` | `Musée Louvre Apollon mois 2026 réouverture` / `Musée Louvre Apollon mois 2026 reopening` |
| `s-ons-food-fr` | `2,fr,amount,cpi,food,region:united_kingdom` | `Royaume-Uni IPC 2025 alimentation` / `UK CPI 2025 food` |
| `s-spain-en` | `2,en,amount,annual,cpi,region:spain` | `october Spain CPI 2025 annual` / `octobre Espagne IPC 2025 annuel` |
| `s-unemployment-en` | `2,en,region:france,unemployment` | `France 2025 chômage` / `France 2025 unemployment` |

## Separate experiment: unavailable-seed fallback (case `9c11cc48d8554107b0fe5a4118eecee7`)

Production investigation `9c11cc48d8554107b0fe5a4118eecee7` failed because its NYT seed could not be collected. We prototyped an independent fallback in `apps/api/evaluation/unavailable_seed_fallback_exp.py` (not wired into the collector and not a prerequisite for this patch):

- **No robots/paywall bypass:** excludes the blocked seed origin (`origin_of(seed_url)`) and rejects known paywall-bypass/archive mirrors (`archive.is`, `archive.ph`, `web.archive.org`, `12ft.io`, `removepaywall.com`).
- **Privacy-preserving:** builds up to 2 bounded queries strictly from the scrubbed public URL path slug (plus URL date path if present) and closed-vocabulary `QueryFocus` codes. Fails closed on opaque URLs (`< 2` alphabetic slug tokens).
- **Clear provenance distinction:** keeps the original seed `AcquisitionResult` as `BLOCKED_BY_ROBOTS` / `ACCESS_CHECK` / `HTTP_ERROR`, never promotes fallback pages to `DiscoveryMethod.SEED`, keeps `RunStatus.PARTIAL`, and attaches an explicit `CoverageLimitation` distinguishing alternative reporting from the unavailable original.

## Additional unseen-domain acquisition evaluation (`discovery_unseen_eval.py`)

Command (zero live search quota, zero network calls):

```sh
cd apps/api
uv run --frozen python evaluation/discovery_unseen_eval.py --label "PR195"
```

**Fixture provenance:** `apps/api/evaluation/discovery_unseen_eval.py` contains 10 synthetic bilingual (FR/EN) cases completely outside CAF, inflation/CPI, climate/temperature, Ariane, and Louvre: 7 cue-covered civic domains (EMA RSV vaccine, 2025 German election, EU DMA antitrust ruling, UK GDP with robots-blocked `ons.gov.uk`, France electricity tariffs, UK food prices, ICJ advisory opinion) and 3 deliberately uncovered stress-test domains (ECB June 2025 deposit rate, Lyon-Turin rail tunnel schedule, France public university tuition). No live proprietary search responses are stored; V1's held-out corpus was not accessed.

The first two rows below are the **original held-out evaluation** of `4ac0b1f` vs `08744ae` before any follow-up changes. The third row is labeled **development evaluation** because it was run after applying the narrow follow-up patch for the two structural limitations discovered on `lyon_turin_rail_fr_en`:
1. Separating URL publication dates (`/YYYY/MM/` and compact `YYYYMMDD`) from slug event years so a future event year (e.g. `20250610-...-opening-2033`) does not falsely conflict with a `2025` publication target.
2. Prepending a compact language-invariant entity + year query (`_title_entity_anchors(title, limit=3) + [year]`) when no specialized question cue matches, avoiding arbitrary topic-specific rules.

| Run | Evaluation type | Overall hit | Overall recall | Covered recall (n=7) | Uncovered recall (n=3) | MRR | Open primary | Blocked recovery | Useful / fetch | Noise rate | Rel / query |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline `4ac0b1f` | Original held-out | 70% | 0.567 | 0.429 | 0.889 | 0.700 | 67% | 0% | 0.708 | 29.2% | 0.94 |
| PR #195 `08744ae` | Original held-out | 100% | 0.900 | 0.952 | 0.778 | 1.000 | 89% | 100% | 1.000 | 0.0% | 1.30 |
| PR #195 + follow-up patch | **Development evaluation** | 100% | 0.933 | 0.952 | 0.889 | 1.000 | 89% | 100% | 0.964 | 3.6% | 1.35 |

Trade-off observed in development evaluation: `lyon_turin_rail_fr_en` improved from `1/3` to `2/3` (`noise=0`) and uncovered recall returned to `0.889`; on `ecb_interest_rate_en_fr`, the shorter entity query admitted 1 additional `federalreserve.gov` June 2025 result (`noise: 0 -> 1`, while keeping all `3/3` ECB/Banque de France/Reuters sources at ranks 1–3). Original 10-case `discovery_r1_benchmark.py` results remained identical (`hit=100%`, `recall=1.000`, `MRR=1.000`, `useful/fetch=0.771`, `noise=22.9%`, `hyperlink_only` unchanged).

## Integration requirements and rollout compatibility (B3 correction)

- **Strict rollout order (B3 correction):** The currently deployed production collector rejects **both** v1 and v2 focus arguments. **The collector image MUST be upgraded before gateway activation; rollback MUST go in the opposite order (gateway first, then collector). Do not rely on `max_version=1` for production compatibility.**
- **Wire-format versioning:** `QueryFocus.from_argument()` accepts both `1,<lang>,<V1_CUES>` and `2,<lang>,<ALLOWED_CODES>` and fails closed on unknown versions or codes.
- **Unavailable-seed fallback (#200):** Kept separate and disabled (`allow_unavailable_seed_fallback=False`) in PR #200 (`research/unavailable-seed-fallback`). Editorial-looking URL paths are useful privacy heuristics, not proof that a path contains only public information.
- **Independent evaluation:** Ready for V1 and K2 reproduction using `discovery_unseen_eval.py` and independent held-out evaluation. No deployment or production search activation performed.
