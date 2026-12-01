# Local public-web runner

The redesigned browser can start a live collection, cancel it, or replay a saved public run. The
runner uses the fenced collection container and the offline analysis container from #138. Its
result is the existing format-1 bundle, including the machine version, provenance, and evidence
requests. Jobs are held in memory and disappear when the runner stops.

## Start the demo

Run from the root of #138 in two terminals. Use the same `127.0.0.1` origin for the Next app and
`--reader-origin`.

```sh
cd apps/api
sh evaluation/public_web_demo.sh build
uv run --locked --offline python evaluation/public_web_runner.py \
  --replay wmo=/absolute/path/to/wmo-analysis.json
```

```sh
cd apps/web
corepack pnpm install --frozen-lockfile
corepack pnpm dev --port 3018
```

Open `http://127.0.0.1:3018/live-demo`. Choose **Replay offline** for the configured capture, or
enter the public [WMO temperature article](https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level)
and choose **Investigate live**. Select a quote in the resulting dossier to open its exact stored
highlight. The status shows the mode. **Cancel investigation** stops the active container and waits
for its disposable network to be removed before freeing the slot. The runner needs a local Unix
Docker socket, and the analyzer uses `--network none`. Neither container takes hosted credentials.

A replay path is configured by the operator at startup. It can contain a raw format-1 run or a
previous analysis bundle with a `run_result`. Replay runs the analyzer on those bytes and uses the
old collection's timestamps. It does not repeat acquisition or reviewer-selected quotes. For the
saved result from the live WMO trial, use `wmo-analysis.json` in the local hackathon rehearsal archive.

The browser check on redesign commit `1438588` reached the live WMO dossier in **13.02 s** and
the replay dossier in **2.97 s**, measured from submission to the displayed dossier. The check
followed a verified quote link and matched the highlighted text in both runs. Cancelling an
active collector took **0.374 s** including verification that its container and network were
gone. A second submission while it was active returned 429.

## Request and result contract for E

The loopback runner defaults to `http://127.0.0.1:8765`. Set `NEXT_PUBLIC_DEMO_RUNNER_ORIGIN` before
starting Next if using a different runner port. `--reader-origin` allows one exact browser origin.
The runner checks that origin and accepts loopback Host headers. The browser sends no credentials.

| Method and path | Request or result |
| --- | --- |
| `GET /v1/demo/replays` | `{"replays":["wmo"]}` lists the configured names. |
| `POST /v1/demo/jobs` | JSON `{"mode":"live","url":"https://…"}` or `{"mode":"replay","replay":"wmo"}`. Returns `202` and the job status. |
| `GET /v1/demo/jobs/{id}` | Returns job status. Poll about every 450 ms while running or cancelling. |
| `DELETE /v1/demo/jobs/{id}` | Returns `202` with the current status. Poll until `cancelled` or another terminal state. Repeat safely. |
| `GET /v1/demo/jobs/{id}/result` | Returns the analysis bundle if `has_result` is true. Otherwise returns `409` with the current state or failure code. |

Status contains `id`, `mode`, `state`, `phase`, `progress`, `elapsed_seconds`, `timings`,
`has_result`, and `error`. Stages are `queued`, `collecting`, `analyzing`, and `finished` with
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

The result carries `format: 1`, `run_result`, `machine_version`, `version_record_id`,
`evidence_requests`, `review_spans`, `source_overlap`, and `analysis_seconds`. Use the existing
`parseInvestigation`, `parseArtifact`, and `parseEvidenceRequests` functions. Pass the parsed
version and a map of artifact version ID to text to `InvestigationDossier`. Use the runner job ID
in demo-only reader paths, and the bundle's `version_record_id` for the evidence-request parser.
The route and component to copy into the redesigned tree are
`apps/web/app/live-demo/[[...parts]]/page.tsx` and `apps/web/components/live-public-web.tsx`.
The test command is `node tests/live-public-web-demo.mjs` in `apps/web`. Set `DEMO_LIVE_URL`
to test live instead of replay. Set `DEMO_READER_URL` to test another local Next port.

## Rules v3 check with D

The default analyzer emits rules v2. Running #135 at `aad5b97` against the saved WMO run with claims
enabled produced 29 requests, including three open claim requests. The seed anchors are `[0,86)`,
`[108,243)`, and `[394,579)`. Each anchor matches the captured text exactly. The second WMO copy
appears as `repeated_claim`, while outside sources appear as `related_passage`. The WMO title and
its detailed paragraph both prompt figure requests. The redesigned parser accepted all 29
requests, including the three claim entries. [D handoff](https://github.com/AnasAEA/civiscope/pull/135#issuecomment-7315033467)

To repeat the check, from `apps/api` on #138 set `CLAIM_API_SRC` to the `apps/api/src` directory
from a checkout of #135 at `aad5b97` and run:

```sh
PYTHONPATH="$CLAIM_API_SRC" .venv/bin/python evaluation/wmo_rules_v3_check.py /absolute/path/to/wmo-analysis.json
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
