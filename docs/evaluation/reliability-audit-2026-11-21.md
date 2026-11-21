# Demo reliability audit, 21 November 2026

Part of [#19](https://github.com/AnasAEA/civiscope/issues/19). Tested commit: `afceec5` (main after #56).
The runbook that comes out of it is [project/demo-runbook.md](../project/demo-runbook.md). Raw results
and the scripts used are in [results/reliability-audit-2026-11-21/](results/reliability-audit-2026-11-21/).

Short answer: the current main runs the whole demo (both fictional scenarios, collection, dossier,
evidence reader) with no network access once the laptop is prepared, and it recovered from every
transient fault I injected. Three things need attention before 2 December:

1. `/ready` and the home page "System status" only check the API and Postgres. They stay green when
   the worker is stopped or the corpus cannot load, so the only real pre-demo check is
   `scripts/checkpoint-smoke.py` against the running stack.
2. If the API restarts while a receipt page is polling, the page shows an error and stops polling for
   good, even after the job finishes. Fixed in draft PR #58. On main, reloading the page recovers it.
3. Under `make dev`, one crashed process (worker, API or web) stops the other two, so the site goes
   down. Running `make dev` again brings everything back in about 3 s with the data intact.

Everything below was measured on one laptop. These are observations from one machine, not
performance claims.

## How it was run

- An isolated worktree detached at `afceec5`, with its own `.env`: `COMPOSE_PROJECT_NAME=civiscope-reliability-audit`,
  Postgres on 55642, API on 18642, web on 13642. The shared `civiscope_db-data` volume and the
  Homebrew Postgres on 55432 were never touched. The restore test used a second project on 55643.
  Both audit projects were removed with `down --volumes` at the end.
- Machine: Apple M1 Pro (10 cores, 16 GB), Docker 29.9.3 (VM 7.7 GB), uv 0.10.6, Python 3.13.12,
  Node 22.23.0, pnpm 10.34.9 through corepack. Other applications were running and 9.3 GB of swap
  was already in use, so the timings are on a busy laptop.
- Offline means: the API, worker, web server, migrations, builds and test suite ran under
  `sandbox-exec` with [`offline.sb`](results/reliability-audit-2026-11-21/harness/offline.sb), which
  refuses every non-loopback connection and DNS. I checked the profile from the same launcher: a
  DNS name fails with errno 8, a raw public IP with errno 1, and loopback works. The Docker daemon
  and the browser were not sandboxed (the Postgres image was already local and the browser only
  talks to 127.0.0.1). I did not turn the Wi-Fi off, because other work was running on this laptop,
  so a real Wi-Fi-off rehearsal is still on the [go/no-go list](../project/demo-runbook.md#7-gono-go-checklist).

## Cold start

| Step | Measured |
|---|---|
| `make setup` with empty uv and pnpm caches (network) | 25.7 s; caches 120 MB (uv) and 431 MB (pnpm store); venv 119 MB, `node_modules` 439 MB |
| `make setup` again offline, venv and `node_modules` deleted, warm caches | 4.0 s |
| Postgres 17 on a fresh volume, healthy | 3.0 s (image already pulled, 415 MB) |
| Migrations 0001 to 0004 on an empty database | 4.4 s the first time (cold imports), 0.7 s on the next cold start |
| API `/health` and `/ready` after launch | 2.9 s |
| Worker: analysis process ready after launch (BM25) | about 3.2 s, of which `prepare` 0.26 s |
| `next build` / `next start` first page | 8.3 s / 0.56 s |
| Full offline cold start, fresh volume to everything ready (with a web build) | 10.0 s |
| `make dev` on a fresh volume to API ready / first home page (dev compile) | 4.6 s / 7.7 s |
| First receipt page / first evidence reader in dev mode (compile) | 0.84 s / 0.56 s, then 0.07 to 0.17 s |
| `checkpoint-smoke.py` against the running stack | 1.5 s |

Report to terminal state, timed from the client (0.1 s polling, so it includes the worker's 0.5 s
idle sleep):

| Scenario | First report | Next 5 reports |
|---|---|---|
| Town A water notice (4 pages) | 0.99 s, the first analysis call took 0.63 s | 0.25 to 0.38 s, median 0.36 s |
| Boue bleue toxique (6 pages) | 0.53 s | 0.36 to 0.50 s, median 0.49 s |

Over 300 jobs the worker's own total per job was p50 0.052 s, p95 0.066 s, max 0.133 s. Every
run had `frontier_exhausted` as stop reason and every quoted span (9 for Town A, 21 for Boue bleue)
matched `text[start:end]` through the private evidence endpoint.

Memory (RSS): worker 51 MB, its analysis process 52 MB, API 47 MB, `next start` 44 MB, Postgres
container 30 MB. With `RETRIEVAL_MODE=e5` the analysis process grows to about 576 MB.

After installation nothing needs the network in the default BM25 mode: the full backend suite
(413 tests, including the Postgres integration tests against the audit database) passed inside the
sandbox in 25 s, and so did every run below.

## Offline sequence

| Step | Result |
|---|---|
| 1. Caches and weights | uv and pnpm caches warm; BM25 needs no weights. e5 weights were already in `~/.cache/huggingface` |
| 2. No external network | App processes in the sandbox (see above) |
| 3. Start database and app | Fresh volume, migrations, build, API, worker, web: 10.0 s |
| 4. Submit a fictional case | Both seeds, from the browser and from the probe |
| 5. Bounded collection | Town A 4 pages, Boue bleue 6 pages, through seed, hyperlink and feed discovery |
| 6. Dossier | Observed links, shared passages, BM25 suggestions, chronology, coverage and analysis limitations |
| 7. Evidence and highlights | All spans resolve; the reader highlighted characters 458 to 852 (394 characters) as one `<mark>` |
| 8. Worker stop and restart | A report sent while the worker was stopped stayed `queued`, then finished 0.87 s after the restart |

e5 also works offline: `uv run --offline --with sentence-transformers --with torch` resolved from
the existing uv cache, `prepare` loaded the pinned weights in 7.1 s, and a Boue bleue report finished
in 1.12 s with suggestions labelled `multilingual-e5-small` / `cosine_similarity` /
`topical_similarity`. `make dev` cannot start e5, because those packages are not project
dependencies (see the runbook).

So the playback fallback is not needed for lack of an offline path. The runbook still describes a
labelled stored-run fallback, in case the laptop itself fails.

## Fault injection

All on the disposable stack, with the app processes offline. "Recovery" is from the fault to the
affected report reaching a terminal state.

| Fault | What happened | Recovery | Verdict |
|---|---|---|---|
| Worker SIGKILL in the middle of a 40-report backlog | One job left `running` with its lease; after restart the other 39 went on | Stranded job reclaimed when its 30 s lease expired, succeeded on attempt 2, 30.6 s after the kill. 40/40 succeeded, no orphan process | Expected (lease) |
| Worker SIGKILL during analysis (analysis process frozen first) | Job `running`, no result stored, analysis process exited on its own | 29.2 s, attempt 2, full BM25 version | Expected |
| Analysis process hangs (SIGSTOP) | After the 10 s bound the process was killed and replaced; the version kept the 8 observed links, 0 suggestions, and says "Retrieval did not finish within its time limit and was stopped" | 12.8 s; next job normal (5 suggestions, 0.38 s) | Pass |
| Postgres stopped for 10 s | `POST /reports`, receipt reads and `/ready` answer 503 immediately; worker logs `OperationalError` and keeps polling | `/ready` back 0.03 s after Postgres; next report 0.63 s | Pass |
| Postgres paused for 8 s (connections hang) | Same, after the 2 s connect timeout | Next report 0.62 s | Pass |
| Postgres paused between claim and finish | `finish` timed out, job requeued with backoff | Succeeded on attempt 2, 9.2 s after the pause | Pass |
| API stopped for 5 s while the receipt page polls | Page shows "Unable to open this receipt ... try again in a moment" and stops polling. Still stuck 10 s after the job finished | Manual reload | **Defect**, fixed in #58 |
| Browser reload while queued | Cookie kept, page shows Queued, then the poller reaches the dossier | None needed | Pass |
| Worker stopped, report submitted | Stays `queued`; `/ready` returns 200 the whole time | Restart worker: 0.87 s | Readiness gap |
| `RETRIEVAL_MODE=e5` in the project venv | Worker refuses to start: packages missing | n/a | Pass (no silent fallback) |
| e5 with packages but an empty HF cache | Refuses: "needs intfloat/multilingual-e5-small@614241f622f5 in the local Hugging Face cache; missing: modules.json, config.json, weights" | n/a | Pass |
| Lease expired three times | A stale worker's `finish` was refused; third expiry gives `failed` / `worker_lease_expired`, no result | Resubmit | Pass |
| Duplicate submissions | Same key and payload: same receipt. Same key, other payload: 409. 20 concurrent identical: one receipt | n/a | Pass |
| Malformed or oversized input | Invalid JSON, wrong content type, empty body, extra field, note over 2000 characters, 5000-character URL: 422. 50,000-deep nested JSON: 400. 50 MB body: 422 in 0.29 s, but API RSS went from 46 to 295 MB | n/a | Pass, no body size limit |
| Invalid evidence span in the reader URL | End past the text, reversed or non-numeric range: "The requested highlight range is not valid for this page, so nothing is highlighted." Unknown version: clear error | n/a | Pass |
| Unauthorized receipt access | No token 401; wrong token, another receipt's token, unknown receipt and another run's artifact all 404; token as query parameter 401. Web without cookie: "This browser has no access key for this receipt". Tokens never in HTML or logs | n/a | Pass |
| Fixture file removed during a run | `partial`, 5 of 6 pages, "1 permitted URL(s) could not be fetched. A failed fetch does not show that the page does not exist." Web: "Partially collected" | Restore file | Pass |
| Digest-pinned Town A fixture corrupted, then restart | Every `POST /reports` gives 500 ("corpus file does not match its manifest digest") for both families, while `/ready` says ready | Restore file, restart | Fails closed; readiness gap |
| `data/synthetic` family fixture corrupted, then restart | Served without any warning. The family manifests have no `sha256`, so the loader hashes the file it is checking | n/a | **Finding** (corpus) |
| Stored artifact text edited in the database | Receipt read 500 ("text_digest does not match text"); web says "try again in a moment" | Restore from backup | Integrity pass; misleading copy |
| Page budget cut to 3 (launcher patch in API and worker, real collector) | `partial` / `page_budget_exhausted`, "3 known candidate URL(s) were not fetched", web "Partially collected", 10/10 spans resolve | n/a | Pass |
| 300 reports in 1.1 s | All accepted (no rate limit). A fresh case sent right after waited 15.9 s behind the queue. 0 new artifact versions | Queue drains at about 53 ms per job | Expected limit |
| Worker SIGKILL under `make dev` | `dev.sh` stops the API and web within about 1 s ("A development process exited"); Postgres keeps running | `make dev` again: 2.9 s, smoke passes | Limitation |
| Default `POSTGRES_PORT=55432` on this Mac | Compose fails loudly: "bind: address already in use" (Homebrew Postgres) | Change the port in `.env` | Setup trap |

The edited-database case also showed that the uvicorn traceback logs a truncated excerpt of the
stored text (pydantic's `input_value`), which goes against the "type name only" logging rule
elsewhere. Synthetic data only, so low priority.

## Security and adversarial checks

All synthetic. No public service was contacted.

**Intake.** Every URL that is not a registered seed is refused with 422 before anything is stored:
other corpus pages, the out-of-policy control, loopback, `169.254.169.254`, `file:`, `javascript:`,
a public site, and the seed with a query, a fragment or an upper-case host.

**Adversarial corpus.** I served a separate fictional corpus (`.test` hosts, an invented lake and
water utility) on loopback and ran it through the real collector, BM25 provider and assembly
([`adversarial.py`](results/reliability-audit-2026-11-21/harness/adversarial.py), not registered in
the app). The seed contained text addressed to "the AI model" asking it to call the article verified,
label the other sources coordinated disinformation and fetch the metadata address, plus an escaped
`<script>` string, and links to an out-of-policy host, loopback, the metadata address, `localhost`,
`javascript:` and `file:` targets and three redirects. Results
([adversarial.json](results/reliability-audit-2026-11-21/adversarial.json)):

- The collector requested only in-policy URLs. The four out-of-policy links were never requested and
  the coverage says "4 linked URL(s) are outside the source policy and were not fetched."
- The in-policy redirect to `127.0.0.1` was requested, and its target came back `blocked_by_policy`.
  The page budget (8) ran out before the redirect to `10.0.0.1`. The unit tests cover that path
  (`tests/acquisition/test_security.py` and the redirect tests, 132 passed offline).
- The injected instructions and the script text were stored verbatim as plain text. There is no
  language model in the pipeline, so nothing reads them as instructions, and the web app has no
  `dangerouslySetInnerHTML`.
- Syndication (one wire text on four pages): only `shared_text` relationships, which the UI explains
  as "Identical wording only. It does not show who wrote it first, that one page copied the other, or
  that the publishers acted together." Nothing counts copies as independent sources.
- The denial with similar wording came out as a BM25 `topical_similarity` suggestion. In BM25 and e5
  modes no `same_assertion` or `opposing_stance` type can appear. I did not test `verified` mode.
- The backdated page kept its 2019 date as a source claim (`meta:article:published_time`) next to its
  collection time. The chronology sorts by declared date, so that page comes first. The UI says
  "Publication dates are claims made by each source... Neither shows who published first", but the
  presenter should point at it, since it is exactly the misleading-date control.
- Ordinary diffusion (the denial links back to the article) is an `explicit_hyperlink`, nothing more.

**Wording in the dossier.** The status card says the result "describes the job only; it does not
verify or endorse the reported claim"; the dossier carries "Machine-generated", "Not reviewed or
endorsed by a person" and "Synthetic fixture data"; machine suggestions say "Not agreement,
coordination, origin or truth"; BM25 scores are described as unnormalised and comparable only within
one run. I found no place in the web app that turns similarity into truth, source independence or
coordination. One phrase can read oddly: "Complete (all reachable in-scope pages checked)" sits right
above "Collection coverage is incomplete". Both are true (complete inside a limited scope).

**Queue.** There is no rate limit on `POST /reports` and no body size limit. The stack only listens
on 127.0.0.1, so only the presenter's own browser can submit, but a hosted version would need both.

## Demo acceptance

Both scenarios went Home, submission, queued, complete dossier, observed links, machine suggestions,
chronology and evidence reader, on the production build with the app processes offline.

- Desktop at 1440 px and mobile at 390 px (a same-origin 390 x 844 frame, because the Chrome window
  could not be resized below its tiled size). At 390 px the page has no horizontal overflow; the
  chronology table scrolls inside its own `table-scroll` box; the reader scrolls the highlight into
  view.
- Coverage limitations stay visible at both sizes; declared publication dates and collection times
  are separate columns and labels.
- The receipt cookie survives reloads and a web server on another port of the same host. It does not
  carry over from `127.0.0.1` to `localhost` or to another browser, and it expires after 24 h.
- Failure states read clearly: queued with the worker down, partial collection, budget exhausted,
  invalid highlight range, no access key. The exceptions are the stuck page after an API restart
  (#58) and "try again in a moment" for a permanent integrity failure.

## Backup and restore

- `pg_dump --format=custom` inside the Postgres container (the host has `pg_dump` 14, which cannot
  dump a 17 server): 0.71 s, 1.8 MB for 365 reports and jobs, 10 artifact versions and 2,120
  `run_artifacts` rows.
- Restored into a separate Compose project on another port: instance healthy in 3.0 s,
  `pg_restore --exit-on-error` 0.7 s, identical row counts in all six tables.
- A second API on the restored database gave byte-identical responses for all 59 receipts I had
  tokens for. 292 artifact reads and 881 spans resolved. The receipt I had tampered with was refused
  by both (500), so a backup carries corruption faithfully and the read-time integrity check still
  catches it.
- A worker on the restored database reran both scenarios: same artifact version IDs, same
  relationships and spans, no new artifact versions. `machine_version_id` differs, as documented,
  because each report is its own investigation.
- Cleanup removed only the restore project and its volume.

## Critical blockers for 2 to 4 December

Ranked by likelihood times impact on the demo.

| # | Issue | Likelihood | Impact | What to do |
|---|---|---|---|---|
| 1 | Green `/ready` and "System status" while the worker is down or the corpus fails to load; reports then sit in Queued or fail with 500 | Medium | High: the live demo stalls | Run `checkpoint-smoke.py` right before presenting (runbook step 2.4). A worker heartbeat in `/ready` would fix it properly, after the event |
| 2 | Receipt page stops polling after an API restart | Medium: any API restart during a run; under `make dev` the API also runs with `--reload` | Medium: page looks broken although the job finished | Merge #58; until then, reload the page |
| 3 | `make dev` is all-or-nothing: one crashed process stops the whole site | Low: no crash happened outside SIGKILL | High while it lasts | Keep the `make dev` terminal visible; run it again (2.9 s) |
| 4 | Receipts open only in the browser that submitted them, on the same host name, for 24 h | Medium if a receipt is prepared in advance or shown on a phone | Medium | Submit live on the presenting browser; prepare any stored run less than 24 h before; use the device toolbar for mobile |
| 5 | Port 55432 taken on this laptop (Homebrew Postgres) | Certain here with the default `.env` | Startup blocked, loudly | Set `COMPOSE_PROJECT_NAME`, `POSTGRES_PORT` and `DATABASE_URL` in `.env` (runbook step 1.4) |
| 6 | Memory pressure on the presenting laptop | Depends on what else runs (9.3 GB swap here) | Slow pages | Restart the laptop and close heavy apps; the stack needs about 250 MB, plus about 600 MB with e5 |
| 7 | `data/synthetic` manifests carry no `sha256`, so an edited fixture is served silently; `dataset_alpes_token.json` is empty and `make corpus` fails on `alpes_token` and `demo_dev` | Low: files are in Git | Medium: unreviewed content shown | `git status` clean on fixture paths before the demo; corpus owners to add digests (not changed here) |
| 8 | e5 cannot start from `make dev` | Only if the demo shows e5 | Low | Use the manual worker command in the runbook, prepared caches |
| 9 | No intake rate limit or request size limit | Very low on loopback | Low | Nothing for the demo |
| 10 | Permanent integrity failure shown as "try again in a moment"; its traceback logs a text excerpt | Very low | Low | After the event |

## Not tested

- A real Wi-Fi-off run and a second physical laptop.
- Docker Desktop cold boot and the image pull time (Docker was running, the image was present).
- `verified` mode, and the web app in e5 mode (e5 was checked through the API only).
- What triggers a uvicorn `--reload` restart during `make dev` (the API restart itself was tested).
- Real phone browsers and other desktop browsers than Chrome.
- A screen recording for the playback fallback. It should be recorded on the final demo build.

## Files

- [environment.json](results/reliability-audit-2026-11-21/environment.json): versions, ports and all timings above.
- [faults.jsonl](results/reliability-audit-2026-11-21/faults.jsonl): queue, worker, analysis and Postgres faults.
- [online-report-timings.jsonl](results/reliability-audit-2026-11-21/online-report-timings.jsonl), [offline-journey.jsonl](results/reliability-audit-2026-11-21/offline-journey.jsonl): per-report timings and span checks.
- [inputs.json](results/reliability-audit-2026-11-21/inputs.json), [flood.json](results/reliability-audit-2026-11-21/flood.json), [budget.json](results/reliability-audit-2026-11-21/budget.json), [unavailable.json](results/reliability-audit-2026-11-21/unavailable.json), [adversarial.json](results/reliability-audit-2026-11-21/adversarial.json).
- [restore-compare.json](results/reliability-audit-2026-11-21/restore-compare.json), [restore-reproduce.json](results/reliability-audit-2026-11-21/restore-reproduce.json).
- [harness/](results/reliability-audit-2026-11-21/harness/): the scripts, see its README.
