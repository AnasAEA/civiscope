# Live drought demo

## Rehearse locally

Run from the prototype worktree. Use local Docker, Node 22 or later with Corepack, uv, and a local
Chrome installation. Each run creates a fresh `postgres:17.11-alpine` container with a random
loopback port. It creates a pilot schema with the owner connection and runs the API and worker
with a separate runtime login. Next and FastAPI also bind temporary loopback ports.

```bash
cd apps/web
corepack pnpm install --frozen-lockfile
corepack pnpm build
cd ../api
uv sync --locked

# Controlled collection from GOV.UK. Close the demo browser to finish cleanup.
uv run --locked python experiments/drought_demo.py --live --show --output /tmp/civiscope-drought

# Rehearse the unavailable-source screen without internet acquisition.
uv run --locked python experiments/drought_demo.py --offline --output /tmp/civiscope-unavailable
```

Use a new output directory each time. Omit `--show` for an automated recording. The operator
checks the source paths, terms and text before choosing `--live`. Only the fixed seed, three
reviewed document paths and the origin's robots file are eligible. HTML is extracted as text.
[Source index][index] · [Robots policy][robots] · [GOV.UK terms][govuk-terms]

The runner stops local services, drops the pilot schema with its owner connection, verifies
the schema is absent and stops its disposable container. If interrupted before cleanup, identify
the newly created container using `docker ps` and stop that specific container. The disposable
container uses `--rm`. For an operator-provisioned pilot schema, follow the owner cleanup steps
in the [checkpoint lifecycle][checkpoint].

## What the judges see

1. Open the private receipt. The dossier shows the Environment Agency's report index as the
   submitted page and displays the actual collection status. Read the number of pages and
   publisher context together.
2. Open **Collected pages**. Each card names a stored page with its source address, discovery path
   and collection time. Explain that the reports cover dated periods. The chronology uses
   publisher-declared metadata, with missing or imprecise dates called out separately.
3. Open **Observed connections** and click the anchor text on the index's link to a weekly
   report. The reader highlights exactly what the snapshot contains. A link establishes where the
   index points. Identical text may be shared boilerplate. **Machine suggestions** rank shared
   vocabulary. These three views answer different questions about the same publisher.
4. Expand **Collection limits and URLs**. The scope excludes other Environment Agency material,
   other publishers and attachments. On an unavailable seed the receipt shows **Blocked** and
   says nothing was collected. A page-budget stop preserves the collected evidence and shows
   **Partially collected**.
5. The receipt's version ID names its run result. The worker also published the assembled V1
   in PostgreSQL. A public snapshot would list V1 and any later approved versions with dates,
   evidence changes and attributed corrections. This run contains one publication and no
   citizen contributions or human corrections. The local fixture workflow has the separate
   V1 → V2 → V3 correction example. [Citizen workflow][citizen]

A concrete next evidence request would be a citable, reusable dataset for the same period and
region, with its collection method and origin. It would help assess an Agency observation if
the measurement is genuinely separate. If a second publisher relies on the same records, link
that dependency. In #65's **Evidence needed** view, the request would cite the exact stored
spans and limits from V1. A later candidate submission should stay a candidate until #41's
resolver can show which gap it closes. The live demo presents this as a possible next step.
[Evidence requests][pr65] · [Contract][issue41]

## Recordings

The browser runner writes these files to the output directory:

| File | Check |
| --- | --- |
| `01-dossier.png` | Collection status, source scope and counts on desktop |
| `02-connection.png` | An observed link and its evidence anchor |
| `03-stored-evidence.png` | Exact highlighted text in the stored copy with its source URL |
| `04-mobile.png` | Same receipt at a 390 px viewport |
| `05-sources.png` | Three linked weekly reports and their source details |
| `01-unavailable.png` | Simulated DNS failure with an empty dossier |
| `run.json` | UTC collection times, budgets, statuses, paths, digests, stored row counts, publication and span checks |

Use these files locally for the rehearsal. Any public snapshot needs excerpt-by-excerpt review
and approval. See the [deployment decision][audit].

## Measured runs

**Live, November 23 at 09:15:21–09:15:25 UTC.** Policy `govuk-drought-demo@2026-11-23-r2`.
The run retrieved the index and the weekly reports for [30 October to 5 November][week1],
[6 to 13 November][week2] and [13 to 19 November][week3]. All four returned HTTP 200. The
collector made five HTTP requests including one to robots.txt and received 102,647 bytes in
4.044 seconds. That used 4/4 page attempts, 0/0 feed/index requests and 0 retries. The budget
allows 18 seconds, two concurrent requests, 1 MB per response and one retry per URL. The policy
allows up to ten requests per host at one-second intervals.

Three linked documents were enqueued and 24 other links skipped by policy. The eligible
frontier was exhausted. PostgreSQL stored four artifact versions and four run-provenance rows.
The contribution job and reassembly each finished in one attempt. V1 was published at
09:15:25.848675 UTC with ID `mv_0416b45b3e00830bbaec32aba6be3267`. The receipt and V1 show
three explicit hyperlinks, three exact shared-text connections and three BM25 topical
suggestions. All 15 spans in each view matched the stored text. The browser highlighted the link
anchor for the 13–19 November report. The runtime login had no update permission on publications.

**Partial, 08:06 UTC.** The first run used the report series path and a four-page cap. It got
four HTTP 200 pages and stopped with `page_budget_exhausted`, leaving 18 known linked pages
skipped by the budget. It preserved four artifacts and rendered seven observed connections and
three suggestions. Two of the retrieved reports were older than the November window, so the
rehearsal policy moved to the fixed path list above.

**Unavailable-source rehearsal, 09:10 UTC.** The injected DNS failure prevented the collector
from reading robots.txt. The receipt was blocked with zero page fetch attempts, zero bytes,
zero artifacts and zero publications. The HTTP counter records the attempted robots fetch
even though it failed before a connection. The browser showed an empty dossier. Both modes
verified that the schema was absent after cleanup and the temporary container was stopped.

The local regression selection passed 341 tests, with the two known abuse gaps expected to
fail. It covered acquisition, the pilot, checkpoint intake, citizen updates, worker analysis
and the #67 abuse checks against disposable PostgreSQL. Web unit tests passed all 15 cases.
Lint, types, repository safety and the production build passed. A rehearsal attempt logged a
worker finish refusal during reassembly. The runner now drives pending jobs through the normal
claim loop with a bounded wait. Rehearse again on the event laptop and keep the reviewed
recording available if the source or local worker is slow.

[checkpoint]: ../architecture/checkpoint.md
[pr65]: https://github.com/AnasAEA/civiscope/pull/65
[issue41]: https://github.com/AnasAEA/civiscope/issues/41
[citizen]: ../project/citizen-update-demo.md
[audit]: ../research/2026-11-23-live-product-readiness.md
[index]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports
[week1]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports/dry-weather-and-drought-in-england-30-october-to-5-november-2026
[week2]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports/dry-weather-and-drought-in-england-6-to-13-november-2026
[week3]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports/dry-weather-and-drought-in-england-13-to-19-november-2026
[robots]: https://www.gov.uk/robots.txt
[govuk-terms]: https://www.gov.uk/help/terms-conditions
