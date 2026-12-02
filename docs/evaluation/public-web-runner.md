# Local public-web runner

The redesigned browser can start a live collection, cancel it, or replay a saved public run. The
runner uses the fenced collection container and the offline analysis container from #138. Its
result is the existing format-1 bundle, including the machine version, provenance, and evidence
requests. The analyzer also returns `claim_comparisons` for the same publication, including after
reassembly. Jobs are held in memory and disappear when the runner stops.

## Start the demo

Run from the root of #138 in two terminals. Use the same `127.0.0.1` origin for the Next app and
`--reader-origin`.

```sh
cd apps/api
sh evaluation/public_web_demo.sh build
uv run --locked --offline python evaluation/public_web_runner.py \
  --replay wmo=/absolute/path/to/wmo-analysis-v2.json
```

```sh
cd apps/web
corepack pnpm install --frozen-lockfile
corepack pnpm dev --port 3018
```

Open `http://127.0.0.1:3018/live-demo`. Choose **Replay offline** for the configured capture, or
enter the public [WMO temperature article](https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level)
and choose **Investigate live**. Select a quote in the resulting dossier to open its exact stored
highlight. The status shows the mode. **Demo claim controls** appears for the WMO temperature
article and NASA DART release. The analyzer compares the authored controls with passages it actually
stored for that run. It cites the WMO exception to universal coverage and the NASA measurement
and margin. The rules v4 claim cards use their own request IDs and keep their original gap state.

**Cancel investigation** stops the active container and verifies
that the exact job's resources are absent in Docker's container and network inventories before
freeing the slot. The runner needs a local Unix Docker socket, and the analyzer uses
`--network none`. Neither container takes hosted credentials.

A replay path is configured by the operator at startup. It can contain a raw format-1 run or a
previous analysis bundle with a `run_result`. Replay keeps the original request, run ID, timestamps,
counters and acquisition records. It verifies artifact provenance and captured hyperlink parents
before reanalysis. It does not repeat acquisition or reviewer-selected quotes. The runner
refuses a replay at startup unless it was collected by this collector (`public-link-demo`
version 2). The 14:22 `wmo-analysis.json` in the rehearsal archive is version 1: its scope note
names only the WMO seed, and its HTTP total leaves out the resolver. Collect WMO again with
`sh evaluation/public_web_demo.sh collect`, analyze it, and replay that `wmo-analysis-v2.json`.
Its four artifacts have the same version IDs and text as the version 1 capture, so the quoted
offsets stay the same. Run, investigation and request IDs are new.

The browser check on redesign commit `1438588` reached the live WMO dossier in **13.01 s** and
the replay dossier in **2.56 s**, measured from submission to the displayed dossier. The live
run counted 20 HTTP sends including 10 DNS-over-HTTPS sends. Both runs emitted v4 and opened
an exact quote highlight. Cancelling an active collector took
**0.37 s**, including verification that the container and network were gone. A second submission
while it was active returned 429. Captures report admitted and fetched URL counts per origin,
and include resolver HTTP in the total. The collector disables implicit retries and checks the deadline while waiting
for permits, during redirects and immediately before sending headers.

## Request and result contract for E

The loopback runner defaults to `http://127.0.0.1:8765`. Set `NEXT_PUBLIC_DEMO_RUNNER_ORIGIN` before
starting Next if using a different runner port. `--reader-origin` allows one exact browser origin.
The runner checks that origin and accepts loopback Host headers. The browser sends no credentials.

| Method and path | Request or result |
| --- | --- |
| `GET /v1/demo/replays` | `{"replays":["wmo"]}` lists the configured names. |
| `POST /v1/demo/jobs` | JSON `{"mode":"live","url":"https://…"}` or `{"mode":"replay","replay":"wmo"}`. Returns `202` and the job status. |
| `POST /v1/demo/jobs/{id}/contribute` | JSON `{"url":"https://…","evidence_request_id":"erq_…"}`. Collects the URL in the fenced container and reassembles V2 offline. Returns `202` and job status. |
| `GET /v1/demo/jobs/{id}` | Returns job status including `latest_version` and `versions`. Poll about every 450 ms while running or cancelling. |
| `DELETE /v1/demo/jobs/{id}` | Returns `202` with the current status. Poll until `cancelled` or another terminal state. Repeat safely. |
| `GET /v1/demo/jobs/{id}/result` | Returns the latest published analysis bundle if `has_result` is true. Otherwise returns `409` with the current state or failure code. |
| `GET /v1/demo/jobs/{id}/versions` | Lists all published versions (`version`, `version_record_id`, `machine_version_id`, `evidence_request_id`, `submitted_url`). |
| `GET /v1/demo/jobs/{id}/versions/{ref}` | Returns the immutable bundle for version number (`1`, `2`, …) or `version_record_id`. V1 stays intact even if a later contribution fails. |

Status contains `id`, `mode`, `state`, `phase`, `progress`, `elapsed_seconds`, `timings`,
`has_result`, `slot_held`, and `error`. Stages are `queued`, `collecting`, `analyzing`, and `finished` with
0, 25, 75, and 100 as stage markers. Replay skips `collecting`. The percentages indicate stages,
so the UI cannot mistake them for an estimate of pages remaining. Terminal states are `complete`,
`partial`, `failed`, and `cancelled`. A publisher refusal can produce `failed` with
`error: "seed_unavailable"` and `has_result: true` for the diagnostic run. A partially collected
investigation can still have a machine version.

Errors use `{"detail":"code"}`. A second submission while the single slot is occupied gets
`429 capacity`. `--slots 2` permits two jobs. The runner retains eight finished jobs. Collection
and analysis commands have watchdogs of 32 s and 12 s including container startup. Collection's
existing inner wall budget is 22 s. Watchdog and process failures report `collecting_timeout`,
`analyzing_timeout`, `collecting_failed`, or `analyzing_failed`. Unsupported URLs and request shapes
return 422. Unknown jobs and replay names return 404. Submitting HTML, arbitrary file paths, or
search-provider settings is outside this contract.

When Docker times out, returns an inventory error, or still lists the job's resources, the runner
returns `failed` with `error: "cleanup_unverified"` and `slot_held: true`. The same DELETE endpoint
retries cleanup for that job. Keep polling while it reports `cancelling`. Capacity returns only
after a successful inventory confirms absence. The cleanup targets exact job resource names.

The result carries `format: 1`, `run_result`, `machine_version`, `version_record_id`,
`evidence_requests`, `claim_comparisons`, `review_spans`, `source_overlap`, and `analysis_seconds`.
`claim_comparisons` is A's `claim-comparison-1` object for the claim requests in
`evidence_requests`, read against the published artifacts only, or `null` when there is no machine
version. See [claim evidence comparison](claim-evidence-comparison.md). Use the existing
`parseInvestigation`, `parseArtifact`, and `parseEvidenceRequests` functions. Pass the parsed
version and a map of artifact version ID to text to `InvestigationDossier`. Use the runner job ID
in demo-only reader paths, and the bundle's `version_record_id` for the evidence-request parser.
The route and component to copy into the redesigned tree are
`apps/web/app/live-demo/[[...parts]]/page.tsx` and `apps/web/components/live-public-web.tsx`.
The test command is `node tests/live-public-web-demo.mjs` in `apps/web`. Set `DEMO_LIVE_URL`
to test live instead of replay. Set `DEMO_READER_URL` to test another local Next port.

## Rules v4 with D

The demo image is built from the checkout's own source, which carries D's rules and
passage-scoring modules from #135 (claim rules v4 since `18cafe6`). Before #135 was in the same
tree, the build copied those four modules from `18cafe6` instead. The analyzer calls the rules
with claims enabled and the runner checks v4 on the returned bundle. Replaying WMO gave 29 requests
including three open claim requests anchored at `[2677,2866)`, `[900,991)`, and `[394,579)`.
The original run ID matches the machine version and every artifact. The redesigned reader rendered
the v4 results. [D handoff](https://github.com/AnasAEA/civiscope/pull/135#issuecomment-7323302249)

To reanalyze a version 2 capture without the browser, run from `apps/api`:

```sh
jq '.run_result' /absolute/path/to/wmo-analysis-v2.json | sh evaluation/public_web_demo.sh analyze
```

## Link-poor articles

The Met Office's 2024 temperature article led to a 2025 outlook from the same publisher, so the
5.195 s link-only run added no usable measurement for the 2024 claim. Its other lead stopped at a
robots refusal. In 5.619 s the #130 adapter made one keyless GOV.UK query using its existing query
planner. The query `record breaking watershed year global 2024` returned ten candidates. Five
dropped out of the `/government/news` scope and five had low relevance. The highest eligible
score was 0.0357. The seed was the only acquired article, with no added usable evidence. The index
comparison deliberately uses a GOV.UK news policy, so the two arms have different eligible origins.
A separate attempt on the Uniper Ratcliffe article stopped at its robots access check before either
arm reached the article or sent a query. The browser uses link discovery. This comparison cost zero
paid credits. [Met Office article](https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/weather-and-climate-news/2025/2024-record-breaking-watershed-year-for-global-climate) · [GOV.UK public search API](https://docs.publishing.service.gov.uk/repos/search-api/using-the-search-api.html)

```sh
seed='https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/weather-and-climate-news/2025/2024-record-breaking-watershed-year-for-global-climate'
sh evaluation/public_web_demo.sh collect "$seed" > /tmp/links.json
sh evaluation/public_web_demo.sh collect "$seed" --index-profile govuk > /tmp/index.json
```
