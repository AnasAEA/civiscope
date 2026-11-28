# API integration guide (checkpoint receipts)

This page records the API at the local fixture checkpoint. See
[architecture and release status](README.md) for the current entry points. It covers three
endpoints: submit a report, read its private receipt, and read the text of one collected page so a
quoted span can be shown in context. Everything below was checked against a live run on
16 November 2026 (API, worker in `bm25` mode, Compose Postgres); the example at the end is that
run's real output, trimmed.

The API is development-only. It answers only when `CHECKPOINT_ENABLED=true` and
`CHECKPOINT_ENVIRONMENT` is `development` or `test`, and only for registered fixture seeds.

## 1. Submit a report

`POST /reports` with a JSON body:

```json
{
  "collection_id": "checkpoint-fixture",
  "submitted_url": "http://eco-lanceur.example/scandale_boue_bleue.html",
  "contributor": {"session_ref": "synthetic-demo-session", "note": "Synthetic observation."},
  "idempotency_key": "demo-report-0001"
}
```

| Field | Rule |
|---|---|
| `collection_id` | Must be `checkpoint-fixture` |
| `submitted_url` | Must be a registered seed. Today: `http://checkpoint.example/news/water-notice` (Town A) and `http://eco-lanceur.example/scandale_boue_bleue.html` (training family) |
| `contributor.session_ref` | An identifier you choose for the browser session. It is stored, never returned |
| `contributor.note` | Optional, at most 2000 characters. Stored, never returned |
| `idempotency_key` | 8 to 128 characters from `A-Z a-z 0-9 _ -`. Generate one per report and reuse it on retries |
| `excerpt`, `claimed_observed_at` | Part of the contract, but the checkpoint needs a seed URL; an excerpt alone gives 422 |

The answer is `202 Accepted`:

```json
{"receipt_id": "3d088655-1f4d-432d-9e91-fde718a14ed2", "private_token": "<64 hex characters>"}
```

with `Location: /receipts/{receipt_id}` and `Cache-Control: no-store`. Posting the same body with the
same key again returns the same receipt and token, so a retry after a network error is safe. The
same key with a different body is a 409.

## 2. Auth

The `private_token` is the only credential for this receipt. There are no accounts yet.

- Send it as `Authorization: Bearer <private_token>`. Never in a query string, never in logs.
- Call the API from the Next.js server (as the status page already does with `API_BASE_URL`), so
  the token does not travel to third-party scripts in the browser.
- A missing token gives 401. A wrong token, an unknown receipt, or (for evidence) a page from
  another run all give the same 404, so the API never confirms that a receipt exists.

This token is strictly read-only. It cannot add contributions, manage invitations, correct a
relationship or endorse a machine version. It also grants no access to another receipt or a growing
investigation/history. Keep its own-run evidence boundary when persistence is added.

The proposed [M2 authorization/API contract](m2-authorization-contract.md) defines separate
investigation-scoped invitations and server-verified human permissions. Those APIs are not
implemented. In particular, do not attach an investigation to `POST /reports` using a receipt token,
or mint an invitation with every receipt. Client `session_ref` is never identity or authority.
Normal HTTP intake remains anonymously attributed in the proposed flow. The
[development demo bootstrap](m2-authorization-contract.md#development-identity-bootstrap-for-20-november)
creates its initial synthetic report with trusted attribution in one local transaction; it adds no
identity fields or role selector to this form. Corrections and endorsements remain M2 targets in #18.

Successful report/receipt/artifact responses already have `Cache-Control: no-store`. Error paths
do not consistently set it or redact validation input today; the proposed contract requires both
before exposing the new flow.

## 3. Read the receipt

`GET /receipts/{receipt_id}` with the bearer token. Poll every 0.5 to 1 s until the status is
terminal. On the training family the whole job took 61 to 181 ms in six live runs, so the first
or second poll usually has the answer.

| `status` | Meaning | Terminal |
|---|---|---|
| `queued` | Waiting for the worker, or waiting before a retry | no |
| `running` | Leased by the worker | no |
| `succeeded` | Collection ran to the end of its scope | yes |
| `partial` | Something was collected but a budget ran out or some fetches failed | yes |
| `blocked` | The seed was refused by policy; `failure_reason` says why | yes |
| `failed` | Execution failed after retries; `failure_reason` is a code such as `collector_execution_error` or `worker_lease_expired` | yes |

A job can go from `running` back to `queued` when it is retried, so treat both as "not ready".
None of these statuses says anything about whether the report is true.

The body has five fields:

| Field | Content |
|---|---|
| `receipt_id`, `status`, `failure_reason` | As above |
| `machine_version` | The older summary (pages with discovery method, depth, fetch time, digest; titles; stop reason; coverage limitations as strings). Kept for the current status page |
| `investigation` | The full `MachineInvestigationVersion`, or `null` while running or when nothing was collected. Build new screens on this one |

### `investigation`

| Field | Meaning |
|---|---|
| `machine_version_id` | Identity of everything this version claims (pages, findings, spans, scores, limitations, chronology). Same evidence and findings give the same ID |
| `investigation_id` | The report this version belongs to. Each report is its own investigation for now |
| `run_id`, `created_at` | The run that produced it |
| `run_status`, `stop_reason` | How collection ended (`complete` / `frontier_exhausted` in the example) |
| `artifacts[]` | One entry per collected page version: `artifact_id`, `version_id`, `source_url`, `text_digest`. No text here; see section 4 |
| `relationships[]` | Findings between page versions, see below |
| `chronology[]` | One entry per version: `title`, `declared_published_at` (the source's own claim, or `null`) and `collected_at` (when we fetched it). Never merge the two times |
| `methods[]` | Every method used, `{name, version}` |
| `coverage_limitations[]` | `{code, detail}`: what the collection did not see (`bounded_scope`, `relevance_filter`, `missing_dates`, `out_of_policy_links`, `budget_exhausted`, ...) |
| `analysis_limitations[]` | Plain sentences about what the findings can and cannot mean |
| `suppressed_by_correction`, `changes` | Empty / `null` today; reserved for corrections and version diffs |

### Relationships

Every relationship has `source_version_id`, `target_version_id`, `relationship_type`,
`supporting_spans`, `method`, `limitations` and `basis`. Split them on `basis`:

| `basis` | What it is | Types | Score |
|---|---|---|---|
| `observed` | Something the collector saw directly | `explicit_hyperlink` (the source page links to the target; directed), `shared_text` (character-for-character identical passages; says nothing about who copied whom) | none |
| `machine_inferred` | A suggestion from the retrieval method | `topical_similarity` with BM25 (also `same_assertion`, `opposing_stance` in the opt-in `verified` mode) | `score` with `score_semantics` |

Display rules we agreed for the checkpoint:

- Show observed and inferred findings separately. Label inferred ones as suggestions from their
  method (for example "suggested by BM25"), never as "supports", "contradicts" or "confirms".
- With BM25 the source is always the submitted page. `score` is an unnormalised lexical match
  strength (`lexical_bm25`): comparable only inside one receipt, not a probability, not a
  percentage. If you show it at all, show the rank inside the run.
- Always show `analysis_limitations` and `coverage_limitations` next to the findings, not behind a
  click.

### Spans

`supporting_spans[]` items are `{artifact_version_id, start, end, quote}`. `[start, end)` is a
half-open range in that version's `text`, and `quote` is exactly the text found there. Offsets count
Unicode code points (Python string indices), not UTF-16 units, so in TypeScript slice code points:

```ts
const quoteAt = (text: string, start: number, end: number) =>
  Array.from(text).slice(start, end).join("");
```

`text.slice(start, end)` gives the same result only while the text has no character outside the
Basic Multilingual Plane (emoji, some symbols). French accents are fine either way.

## 4. Read the text behind a span

`GET /receipts/{receipt_id}/artifacts/{version_id}` with the same bearer token returns the
`ArtifactVersion` collected by this receipt's run: `title`, `language`, `text`, `passages[]`
(`{passage_id, start, end}`), `source_url`, `declared_published_at`, digests, the extraction
method, and `provenance` (this run's `run_id`, `requested_url`, `collected_at`, `connector`,
`source_policy`, `discovery_method`). It is served with `Cache-Control: no-store`.

Only versions listed in this receipt's `investigation.artifacts` are served, and the copy comes from
this run's own record. `text` is untrusted page content: render it as text, never as HTML.

## 5. Errors

| Endpoint | Status | When |
|---|---|---|
| any checkpoint endpoint | 404 `Checkpoint disabled` | `CHECKPOINT_ENABLED` is not true |
| any checkpoint endpoint | 503 | Wrong environment, no signing key, or `Database unavailable` |
| `POST /reports` | 422 | Body fails validation (Pydantic error list), or `detail: "Checkpoint requires collection checkpoint-fixture and a corpus seed URL"` |
| `POST /reports` | 409 | Same `idempotency_key`, different body |
| `GET /receipts/...` | 401 | No bearer token (`WWW-Authenticate: Bearer`) |
| `GET /receipts/...` | 404 | Wrong token, unknown receipt, or a version that is not in this run |
| `GET /receipts/...` | 422 | `receipt_id` is not a UUID, or `version_id` is longer than 128 characters |

Error bodies are `{"detail": ...}`. They never contain request data, page text or exception
messages.

## 6. Real example

The live run of 16 November 2026 on the training family (`boue_bleue_toxique`): 6 pages (seed,
3 by hyperlink, 2 by feed), 8 observed and 5 BM25 relationships, job done in 0.17 s with 29.8 s of
lease left. Trimmed to one finding of each kind; the rest is marked with `"..."` strings.

```json
{
  "receipt_id": "3d088655-1f4d-432d-9e91-fde718a14ed2",
  "status": "succeeded",
  "failure_reason": null,
  "investigation": {
    "generated_by": "machine",
    "machine_version_id": "mv_c1c4cd0588f62463e366fa869835d76d",
    "investigation_id": "53aaf1a2-6b27-4d8c-bcae-da41ae65e3df",
    "run_id": "b0f70b82-c457-4436-b0f7-a4beca8676d9",
    "created_at": "2026-11-16T09:57:52.023051Z",
    "run_status": "complete",
    "stop_reason": "frontier_exhausted",
    "artifacts": [
      {
        "artifact_id": "art_ff5258d2440cf24c78c44a939bde1c75",
        "version_id": "av_689f096158ca617f41e40035ea324ba7",
        "source_url": "http://eco-lanceur.example/scandale_boue_bleue.html",
        "text_digest": "sha256:7e37086a7f03adea8241e7871bebe013f67678c7abe78188aeb85b8db9988cf2"
      },
      "... 5 more"
    ],
    "relationships": [
      {
        "source_version_id": "av_689f096158ca617f41e40035ea324ba7",
        "target_version_id": "av_0be464ae527f54315943cd8cb4e8efd6",
        "relationship_type": "explicit_hyperlink",
        "supporting_spans": [
          {
            "start": 896,
            "end": 943,
            "artifact_version_id": "av_689f096158ca617f41e40035ea324ba7",
            "quote": "Théorie : La présence de composants radioactifs"
          }
        ],
        "method": {"name": "civiscope-link-extractor", "version": "1"},
        "limitations": [],
        "basis": "observed"
      },
      {
        "source_version_id": "av_689f096158ca617f41e40035ea324ba7",
        "target_version_id": "av_4f1b5ee4b5403255f3ca26cc6091f2c9",
        "relationship_type": "topical_similarity",
        "supporting_spans": [
          {
            "start": 80,
            "end": 144,
            "artifact_version_id": "av_689f096158ca617f41e40035ea324ba7",
            "quote": "Publié le 2 décembre 2026 à 08h00 par la cellule d'investigation"
          },
          {
            "start": 80,
            "end": 144,
            "artifact_version_id": "av_4f1b5ee4b5403255f3ca26cc6091f2c9",
            "quote": "Publié le 2 décembre 2024 à 08h00 par la cellule d'investigation"
          }
        ],
        "method": {"name": "bm25s-lucene", "version": "1.0-k1.2-b0.75-c1200-o200-tall"},
        "limitations": [
          "Lexical overlap (bm25s Lucene BM25) only; does not distinguish negation, paraphrase, or date/place changes."
        ],
        "basis": "machine_inferred",
        "score": 11.369654,
        "score_semantics": "lexical_bm25"
      },
      "... 6 observed and 4 inferred more"
    ],
    "chronology": [
      {
        "version_id": "av_4f1b5ee4b5403255f3ca26cc6091f2c9",
        "source_url": "http://archives.eco-lanceur.example/date_contradictoire.html",
        "title": "Urgence : L'usine Chem-Industrie déverse une boue bleue toxique dans la rivière",
        "declared_published_at": {
          "raw": "Mon, 02 Dec 2024 08:00:00 +0000",
          "parsed": "2024-12-02T08:00:00Z",
          "source_field": "feed:pubdate"
        },
        "collected_at": "2026-11-16T09:57:51.920688Z"
      },
      {
        "version_id": "av_a75d41bd4be05000c7014748960c7490",
        "source_url": "http://green-watch.example/english_different_spill.html",
        "title": "The Devastating Impact of Alumina Red Sludge Spills",
        "declared_published_at": null,
        "collected_at": "2026-11-16T09:57:51.927161Z"
      },
      "... 4 more"
    ],
    "methods": [
      {"name": "bm25s-lucene", "version": "1.0-k1.2-b0.75-c1200-o200-tall"},
      {"name": "civiscope-exact-passage", "version": "1"},
      {"name": "civiscope-html-text", "version": "1"},
      {"name": "civiscope-link-extractor", "version": "1"}
    ],
    "coverage_limitations": [
      {"code": "bounded_scope", "detail": "Collection was limited to policy corpus-boue_bleue_toxique (2026-11-16): ..."},
      {"code": "relevance_filter", "detail": "2 feed or index item(s) shared too little vocabulary with the seed and were not fetched. The filter is lexical and can miss paraphrases and other languages."},
      {"code": "missing_dates", "detail": "4 document(s) declare no publication date and 0 declare one that is not an exact instant."}
    ],
    "analysis_limitations": [
      "Suggested relationships come from an automatic method. They indicate material worth reading together, not agreement, coordination, origin or truth.",
      "Lexical overlap (bm25s Lucene BM25) only; does not distinguish negation, paraphrase, or date/place changes.",
      "BM25 scores are unnormalised lexical match strengths against the submitted page. They are comparable only within one run, are not probabilities, and say nothing about agreement."
    ],
    "suppressed_by_correction": [],
    "changes": null
  }
}
```

The BM25 finding above is a good example of why the labels matter: its highest-scoring pair is two
bylines that differ only in the year (2026 against 2024). BM25 sees near-identical words and calls
it topical similarity; it cannot see that the dates conflict, and its limitation says so. The
chronology does show the conflict, because the second page's feed declares 2024.

Reading the second span's page:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/receipts/3d088655-1f4d-432d-9e91-fde718a14ed2/artifacts/av_4f1b5ee4b5403255f3ca26cc6091f2c9
```

```json
{
  "artifact_id": "art_ecb1db25f6f3dbde11badf791fb8448f",
  "version_id": "av_4f1b5ee4b5403255f3ca26cc6091f2c9",
  "source_url": "http://archives.eco-lanceur.example/date_contradictoire.html",
  "provenance": {
    "run_id": "b0f70b82-c457-4436-b0f7-a4beca8676d9",
    "requested_url": "http://archives.eco-lanceur.example/date_contradictoire.html",
    "collected_at": "2026-11-16T09:57:51.920688Z",
    "connector": "fixture",
    "source_policy": {"policy_id": "corpus-boue_bleue_toxique", "version": "2026-11-16"},
    "discovery_method": "feed"
  },
  "title": "Urgence : L'usine Chem-Industrie déverse une boue bleue toxique dans la rivière",
  "language": "fr",
  "text": "Urgence : L'usine Chem-Industrie déverse une boue bleue toxique dans la rivière\nPublié le 2 décembre 2024 à 08h00 par la cellule d'investigation\nUne c...",
  "passages": [
    {"start": 0, "end": 79, "passage_id": "p0000"},
    {"start": 80, "end": 144, "passage_id": "p0001"},
    "... 2 more"
  ],
  "extraction": {"name": "civiscope-html-text", "version": "1"},
  "content_digest": "sha256:84841cdc80bc2b05854d55da93c24fd212100a97068aff10fa41b7c220359a6b",
  "text_digest": "sha256:3eb2b2c52087e1546861d8fedb24a204968f32d316ce2d6dac46f630a378f4aa",
  "declared_published_at": {
    "raw": "Mon, 02 Dec 2024 08:00:00 +0000",
    "parsed": "2024-12-02T08:00:00Z",
    "source_field": "feed:pubdate"
  }
}
```

Characters 80 to 144 of `text` are exactly the second span's quote. The full text is 874
characters in 4 passages.

## Not available yet

No accounts or sessions, no list of a contributor's reports, no way to add evidence to an existing
investigation, no version history or diff, no corrections and no endorsement. `changes` stays
`null` and every report is a separate investigation. The persistence those need is in
[update-loop.md](update-loop.md), with exact proposed endpoints, permissions and acceptance cases in
[m2-authorization-contract.md](m2-authorization-contract.md). #35/#36 can use the three endpoints
above now; keep invitation, current/history and reviewer actions pending until implemented.

The first [reviewer correction slice](reviewer-corrections.md) adds guarded correction routes, but
they default to disabled and require #38's schema and transaction hooks. It does not make the
existing checkpoint's correction/bootstrap/endorsement flow usable yet.
