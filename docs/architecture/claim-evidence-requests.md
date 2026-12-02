# Claim evidence requests

The demo starts from a reported page, quotes a figure or date, and asks for the original record
behind it. A second citizen submits a URL against that question. The next dossier version shows
what arrived, links to the stored source and keeps the claim open for review. The previous
version still shows what was known at the time.

## What we reused

| Area | Already works | Demo decision |
| --- | --- | --- |
| Claims | The claim-ranker experiment found headline and lead sentences with exact spans. Its heavier E5/BGE path improved pooled recall@5 from 0.49 to 0.77 on 29 development families. It lost denials in three families, and the request lists stayed the same in the nine end-to-end runs. | Adapt the span extraction to bounded date and quantity candidates. The experiment's stance mode stays outside the demo. [#121](https://github.com/AnasAEA/civiscope/pull/121) |
| Retrieval | The accepted worker stores exact passages and uses BM25 by default. Optional E5 and verified modes exist. The stored page-level relationships are already part of a version. | Query the same BM25 implementation per claim over stored passages. Reuse the structural filter when metadata is present. The selection is lexical reading material, with no score in the response. [#99](https://github.com/AnasAEA/civiscope/pull/99), [#124](https://github.com/AnasAEA/civiscope/pull/124) |
| Shared wording | The accepted rules distinguish direct identical wording, indirect connections, hyperlinks and same-site observations. The content-only and near-copy branches are separate experiments. | Treat repeated claim wording as an observation. A page can also have a separate related passage. Keep the existing connection labels and leave the origin or independence decision to review. [#126](https://github.com/AnasAEA/civiscope/pull/126), [#122](https://github.com/AnasAEA/civiscope/pull/122), [#123](https://github.com/AnasAEA/civiscope/pull/123) |
| Requests and updates | Version-scoped requests, addressed contributions, receipts, and comparisons already exist. The general corroboration task is about the whole reported page. | Add a request per extracted claim. Reuse the existing contribution route and immutable associations. The new part is the path from an exact claim to a specific task and its subsequent evidence. [#69](https://github.com/AnasAEA/civiscope/pull/69), [#70](https://github.com/AnasAEA/civiscope/pull/70), [#73](https://github.com/AnasAEA/civiscope/pull/73) |
| Provenance | The ledger proposal describes publication-bound spans and explicit uncertainty around source dependence. Cross-domain acquisition has its own branch and admission rules. | Use the stored publication and artifact reader as the evidence boundary. The claim projection can read the same format-1 run from any admitted collection. [#45](https://github.com/AnasAEA/civiscope/pull/45), [#130](https://github.com/AnasAEA/civiscope/pull/130) |

## Logic and scope

`CLAIM_EVIDENCE_REQUESTS=true` on the demo API enables `civiscope-evidence-rules` version `4`.
The default serves version `2`. Both use `evidence-request-1`. The toggle is an API read and
request-targeting setting. Existing collection, worker retrieval, historical storage and public
request references use their existing contracts. A format-1 publication needs a stored seed with
`text` and `passages`. Its other stored artifacts are the retrieval pool. `passage_structure` is
optional and allows the same content filter used by retrieval.

For an already published `prq_` reference, `GET /public-requests/{ref}` uses the same setting as
the current evidence-request endpoint. The resolved gap and permitted actions therefore agree
with the request the citizen can address. Publishing a reference still requires the operator.

Version 4 scans up to 16 content passages of the seed, up to 1,000 characters per passage, with
body paragraphs first when structure is available. It takes up to three exact date or quantity
claims. A scope exception such as “not all” retains the preceding sentence so its subject is
visible. A measurement and its uncertainty can also share one span. A span can still contain
several assertions. Publication and modification labels stay outside the claim selection.

Retrieval queries the claim's content words and numbers against at most 20 stored pages, with
the same passage bounds. Several shared content words are required for longer claims, and
matching units improve the rank. A directive match also needs its stated condition when one is
recognized. The CSS-only fallback recovers prose on pages that otherwise have no eligible body.
It selects up to three related pages and shows one representative repeat when found. The
[public-document replay](../evaluation/claim-evidence-request-replay.md) records the cases used
for this revision and the limitations of lexical matching.

Request IDs use the investigation, normalized seed URL and claim text with case and whitespace
normalized. Updating the source version or moving the sentence preserves its request ID when its
wording stays the same. A wording change gets a new ID. A claim leaving the bounded extraction is
`withdrawn` with an `unknown` current gap. An addressed submission updates the candidate state.
Every claim gap stays `open / needs_review` in this slice. A person still has to read the record
and decide what it establishes.

## API contract for the hosted dashboard

Use the existing authenticated endpoints.

| Endpoint | Use |
| --- | --- |
| `GET /investigations/{id}/evidence-requests` | Latest applied request state, including candidates from a reassembly that kept the same machine version. |
| `GET /investigations/{id}/versions/{record_id}/evidence-requests` | Historical state from that publication. |
| `GET /investigations/{id}/versions/{record_id}/artifacts/{artifact_version_id}` | Get the cited text and source provenance. Take `record_id` from the request response. |
| `POST /investigations/{id}/contributions` | Use the current contribution body with `submitted_url`, `evidence_request_id` and `idempotency_key`. The contribution URL still needs to pass the collection's admission policy. |

The generated OpenAPI schema is served by the demo API when OpenAPI is available. The response
and its nested types can also be exported from the checkout without starting a server.

```sh
cd apps/api
uv run --locked python -c 'from civiscope_api.review.requests import EvidenceRequestsResponse; import json; print(json.dumps(EvidenceRequestsResponse.model_json_schema(mode="serialization"), indent=2))'
```

The only new request `kind` is `claim_primary_evidence`. It uses existing `request_id`, `title`,
`reason`, `action`, `references`, `gap` and `candidate` fields. `target` is `null`. The reference
roles added by this version are:

| Role | Meaning | Required fields |
| --- | --- | --- |
| `claim_passage` | The report's claim, once per request | `artifact_version_id`, `label`, `span`, `quote` |
| `related_passage` | A passage selected by lexical overlap | `artifact_version_id`, `label`, `span` |
| `repeated_claim` | A passage containing the same claim wording, after case and whitespace normalization | `artifact_version_id`, `label`, `span` |

All three can carry `declared_published_at` and `connections` in their existing formats. `quote`
appears only on `claim_passage`. A legacy HTML time that matches an explicitly labelled modified
date is omitted from these references. `span` uses zero-based Unicode code-point offsets and an
exclusive `end`. JavaScript highlighting should use `Array.from(text)` or the existing passage
builder so offsets still work after an emoji. The API checks that the quote matches those
positions in the stored artifact before returning it.

### Example response excerpts from the fictional river case

These excerpts show the claim request from actual output, with response fields and some
references omitted for space. The fictional case is already in `citizen-fixture`.

```json
{
  "contract": "evidence-request-1",
  "rules": {"name": "civiscope-evidence-rules", "version": "4"},
  "version_record_id": "7d1c5f0e-0001-4a41-8e41-000000000001",
  "applied_revision": 1,
  "requests": [
    {
      "request_id": "erq_7573e69a60ee45851f27b7ea2d870d95",
      "kind": "claim_primary_evidence",
      "title": "Find the source of this figure",
      "action": "Submit the original report, dataset or measurement record that gives the figure and its scope.",
      "references": [
        {"role": "claim_passage", "artifact_version_id": "av_689f096158ca617f41e40035ea324ba7", "label": "Reported page", "span": {"start": 194, "end": 369}, "quote": "Depuis 48 heures, l'usine chimique Chem-Industrie relâche illégalement des milliers de litres d'une boue visqueuse d'un bleu fluorescent directement dans le cours d'eau local."},
        {"role": "related_passage", "artifact_version_id": "av_443045c9b2ca3383241344d07851e359", "label": "chem-industrie.example", "span": {"start": 386, "end": 780}},
        {"role": "repeated_claim", "artifact_version_id": "av_2eed1d6b2efac4cf21b96975ecec2fdf", "label": "archives.eco-lanceur.example", "span": {"start": 55, "end": 389}}
      ],
      "gap": {"state": "open", "rule": "needs_review", "detail": "Someone needs to check whether a primary record addresses the claim."},
      "candidate": {"state": "none", "items": []}
    }
  ]
}
```

V2 keeps the request ID and the open gap after a citizen submits the English paraphrase.

```json
{
  "version_record_id": "7d1c5f0e-0002-4a41-8e41-000000000002",
  "applied_revision": 2,
  "requests": [
    {
      "request_id": "erq_7573e69a60ee45851f27b7ea2d870d95",
      "gap": {"state": "open", "rule": "needs_review", "detail": "Someone needs to check whether a primary record addresses the claim."},
      "candidate": {"state": "received", "items": [{"basis": "addressed", "collection": "stored", "artifact_version_id": "av_5e3f7fcba2e4df1ccee9e52fa6833b30", "label": "global-eco.example"}]}
    }
  ],
  "comparison": {
    "comparable": true,
    "transitions": [{"request_id": "erq_7573e69a60ee45851f27b7ea2d870d95", "kind": "claim_primary_evidence", "change": "candidate_received", "previous_gap": "open", "current_gap": "open"}]
  }
}
```

### Frontend integration

1. In `apps/web/lib/evidence-requests.ts`, add `claim_primary_evidence` to
   `EVIDENCE_REQUEST_LABELS` so comparisons parse. Preserve `role` and `quote` on the projected
   references. Keep the manifest ID checks and check the claim quote length in code points.
2. In `apps/web/hosted/app/dashboard/citizen-dossier-view.tsx`, give these requests priority
   within the existing evidence section. Render the claim quote as text, the task as the action,
   and group the links as related passages and repeated wording. Keep the stored source link,
   licensing and provenance when opening an artifact. Show connections as observations.
3. Use the existing `onContributeToRequest(investigationId, requestId)` callback for the open
   card's contribution action. After the worker applies the contribution, refresh the current
   request set using `applied_revision`. A stored candidate opens in the new version. A failed
   collection has `collection: "not_collected"` and no artifact link. Keep `Candidate received`
   and `Gap open` visible together. Historical cards use their own record ID and have no submit
   action. The disabled API and cases with no extracted claims keep the existing request view.

The saved WMO V1 and V2 payloads use the same schema with `offline_replay: true` at the bundle
level. In this replay, the Copernicus series is a related passage and an addressed candidate with
the same artifact ID. Show the candidate update once, with its source link. Keep the two WMO
sentences together in the quote so the qualifier remains attached to its subject. The rule
version identifies the projection. `contract`, request kinds, and reference roles keep the
same shape.

### Analyzer and comparison handoff

- J's offline analyzer takes the original format-1 `run_result`. On a tree containing these rules,
  call `derive_requests(Publication(version, run, ..., version_record_id=record_id),
  include_claims=True)` and assert that `rules.version` is `"4"`. Return `evidence_requests`,
  `machine_version`, `version_record_id` and `run_result.artifacts` from the same publication.
  The V1 and V2 replay bundles already contain assembled publications and go directly to the
  reader and comparison adapter.
- A's optional `claim_comparisons` sidecar uses `contract: "claim-comparison-1"`. Bind it by
  `version_record_id` and join each `comparisons[].claim.request_id` to the request ID. Each
  comparison carries `status`, `reason`, and evidence spans against that publication. Keep the
  sidecar's `method` with the result. A repeated quote remains a shared-wording observation.
- E can render the request when the sidecar is absent. With a matching sidecar, present the
  comparison's method and reason alongside its result. The request's gap and candidate state
  still come from `evidence_requests`. In the WMO replay the scoped claim comparison abstains
  in both versions, while the V2 request records the Copernicus candidate and stays open.

## Reproduce the flow

The hosted integration test creates an investigation on the disposable `citizen-fixture` profile
with `http://eco-lanceur.example/scandale_boue_bleue.html`. It submits
`http://global-eco.example/english_paraphrase.html` to the claim request as a second citizen and
checks the exact stored spans, version comparison and historical response. Use that sequence on
the local demo to review the presentation.

```sh
cd apps/api
uv run --locked --extra hosted pytest -q tests/gaps
uv run --locked --extra hosted pytest -q tests/citizen/test_claim_evidence_requests.py
```

The second command and the store tests use `CIVISCOPE_TEST_DATABASE_URL` with a disposable
PostgreSQL database, as in the repository's existing integration suite.
