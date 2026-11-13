# Live-source feasibility experiment: GOV.UK

**Run on November 13, 2026 by the acquisition workstream. One source, two seeds, four bounded runs.**
This is a feasibility measurement, not an evaluation of investigation quality, and it does not
enable any live source in the product. Adding one remains a team decision under the
[security and privacy rules](../project/security-and-privacy.md).

## Result in brief

- The collector works against a real public site through the public connector (real DNS and TLS):
  27 requests, 16 pages fetched and extracted, no failed or blocked fetch.
- For a **current** story, the fixed feed was enough: 4 related pages found from one seed.
- For a **nine-month-old** seed, feed and link discovery found **nothing**. The restricted planner,
  searching the approved index twice within the same budget, found 4 pages; on reading them, 2
  discuss the seed's subject and 2 are only from the same series.
- Hyperlink discovery contributed nothing here, because every link in the seed pages pointed
  outside the narrow path policy.

## Source and access

| Item | Value |
|---|---|
| Source | GOV.UK news stories and speeches (`https://www.gov.uk/government/news`, `/government/speeches`) |
| Discovery | Atom feed `/search/news-and-communications.atom` (20 most recent items); search API `/api/search.json` restricted to news and communications |
| Authentication | None required for the feed, the search API or the pages |
| robots.txt | Read on the day. For generic agents it disallows only `/*/print$` and `/search/all*`; no crawl delay. The collector reads and applies it on every run |
| Reuse | The terms page states that most content is Crown copyright published under the Open Government Licence. The licence text itself and per-page exceptions were not reviewed |
| Rate limits | **Not verified.** No documented limit was found or read. The run used at most one request per second and 40 per run |
| Privacy | Content is official communication naming ministers and officials. Private individuals can appear in some releases (for example enforcement notices); none was sought |
| Configuration | `apps/api/src/civiscope_api/acquisition/govuk.py`; script `apps/api/experiments/live_govuk.py` |

Other candidates were checked first and set aside: two French official sites answered scripted
requests with a JavaScript or bot challenge (not bypassed), one had no feed, Media Cloud requires an
account, Wikinews is read-only, and the European Commission press corner serves article text only
through an undocumented JSON endpoint. GDELT lists third-party publishers whose pages each carry
their own terms. A French-language source is still an open need.

## Method

Each seed was run twice with the identical default request: depth 2, at most 20 page fetches, 5
discovery requests, 120 seconds, 2 MB per response, one request per second.

- **Baseline:** fixed feed plus bounded links from fetched pages.
- **Planner:** the same, plus up to two searches of the approved index chosen by a rule-based
  planner from an identified gap (see below). Searches count against the same discovery budget.

"Lexically related" means at least half of the seed title's distinct terms occur in the document
text. It is a crude automatic check, so the planner's results were also read by one person.

## Measurements

| | Seed A baseline | Seed A planner | Seed B baseline | Seed B planner |
|---|---|---|---|---|
| Discovery requests (feed, index) | 1 | 2 | 1 | 3 |
| robots.txt requests | 1 | 1 | 1 | 1 |
| Candidate URLs seen | 35 | 40 | 25 | 47 |
| – enqueued | 4 | 4 | 0 | 4 |
| – skipped, outside policy | 16 | 20 | 5 | 8 |
| – skipped, low lexical relevance | 15 | 16 | 20 | 35 |
| Page fetches, successful | 5 | 5 | 1 | 5 |
| Page fetches, failed or blocked | 0 | 0 | 0 | 0 |
| Additional documents collected | 4 | 4 | 0 | 4 |
| Lexically related | 4 | 4 | 0 | 4 |
| Total HTTP requests | 7 | 8 | 3 | 9 |
| Bytes received | 77 kB | 79 kB | 89 kB | 394 kB |
| Elapsed | 6.3 s | 7.0 s | 2.0 s | 8.2 s |
| Run status | complete | complete | complete | complete |

Seed A is a news item published the same day about a service disruption affecting several public
bodies. Seed B is a speech published on February 4, 2026 about disinformation. All four runs stopped
because the frontier was exhausted, far below the page and time budgets.

Every collected document carried a machine-readable declared date (JSON-LD), an exact text digest
and its discovery parent. No explicit-hyperlink relationship was observed. One shared-text
relationship was observed between two speeches: it is the speaker attribution line, not copied
argument. That is a useful caution about what "identical passage" does and does not mean.

## Planner comparison

The question was whether choosing a follow-up action from an evidence gap finds useful material
that fixed discovery misses, at the same budget.

| | Seed A | Seed B |
|---|---|---|
| Gap identified | few related candidates (before the feed's items were fetched) | few related candidates, twice |
| Planner action | 1 index search, then stop (no gap) | 2 index searches |
| Extra requests | +1 | +2 discovery, +4 pages |
| Extra time | +0.8 s | +6.2 s |
| Additional documents | 0 | 4 |
| Of which on the seed's subject, by reading | – | 2 (2 more are from the same series; 1 of those is from 2015 and only loosely connected) |
| Failures | 0 | 0 |

Reading: when the feed already covers the story the planner costs one request and adds nothing;
when the seed is older than the feed window it is the only route that found anything. Two seeds are
far too few to generalise from, and the usefulness judgement is one person's.

**What the planner is.** It is deterministic and rule-based: it builds a query from seed terms it
has not used yet. It is not a language model. Its action space is `search_index(query)` or `stop`;
the executor builds the request against the one approved endpoint, so the planner cannot name a URL,
host, policy or budget, and anything outside that action space ends planning. Offline tests cover
this, including hostile planner output. A model-backed planner would plug into the same interface
but was **not built or run**: it would need a provider, a budget and a team decision. "Retrieve a
specific candidate" and "inspect an artifact" actions are designed but not implemented.

## Coverage gaps and limits

- **The feed is a 20-item recency window.** Anything older is invisible without an index.
- **The path policy excluded every in-page link** (organisation pages, guidance, topical event
  pages). Widening it would need a review of those sections.
- **Lexical filtering** skipped 15 to 35 candidates per run on vocabulary alone. It cannot see
  paraphrase or another language, and it passed a 2015 speech that shares names but not subject.
- **One publisher, one language, one voice.** Everything collected is the UK government's own
  account. This shows the mechanism works; it is not independent corroboration of anything.
- **Extraction** kept exact spans and dates, but page furniture such as the "Speech" label is
  included in the text.
- **No failure path was exercised live.** Timeouts, errors and blocks are covered by offline tests only.

## Rights and data handling

No page text, title or excerpt from the source is stored in this repository; text was held in memory
during the runs. This report contains only measurements and URL patterns. Attribution if anything is
reused: contains public sector information licensed under the Open Government Licence v3.0.

Total requests sent to the source for this work: 27 in the four measured runs, 9 in one repeat of
the Seed B planner run to read the results, and about 15 for the initial availability checks.

## Reproduce

```bash
cd apps/api
uv run python experiments/live_govuk.py <seed-url> [<seed-url> ...]
```

The feed changes hourly, so counts will differ. The script is not part of the test suite; CI stays offline.
