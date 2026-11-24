# Evidence request browser acceptance

We ran Playwright in Chrome with disposable PostgreSQL 17.11, the FastAPI server and the real worker (`civiscope_api.worker --once`). The demo used the fictional blue sludge training family and the live `evidence-request-1` API endpoints without injected evidence-request fixtures.

| Case | Browser result |
| --- | --- |
| [V1 requests](07-evidence-v1.png) | `GET /investigations/{id}/evidence-requests` returned the open `conflicting_publication_date` and `insufficient_independent_corroboration` requests from V1's 6 stored pages. Following the archive link opened the stored evidence reader at the highlighted shared passage. |
| [Mobile](08-evidence-mobile.png) | The evidence request card fit inside the 390 px viewport without horizontal overflow. Tab moved from the last supporting source link to `Contribute a source`, and Enter opened the contextual contribution page. |
| [Request context](11-contextual-contribution.png) | When signed in as manager, `/demo/contribute?version={recordId}&request={erq_id}` loaded the request wording, provided an invitation form bound to that `evidence_request_id`, and prefilled the contributor note while echoing `evidence_request_id` on submission. Opening the same URL without manager access hid the request details and left the note empty. |
| [V2 candidate](09-evidence-v2.png) | After the manager issued an invitation bound to the corroboration request, the citizen submitted the English article without specifying a request ID and inherited the invitation's binding. Once the worker published V2, the corroboration card listed the stored English page under **Candidate evidence received** while keeping the gap open. |
| [Terminal receipt](10-contribution-failed.png) | Submitting the registered paywalled URL (`http://premium.eco-lanceur.example/source_cassee.html`) produced a private receipt with status `failed` (`seed_unavailable`) and no stored sources. On the investigation view, reassembly opened the `inaccessible_document` request and recorded the uncollected candidate attempt while keeping all historical versions intact. |

## Verified contract behaviors

- **Live vs historical endpoints**: The live investigation view (`/demo`) and contextual setup (`/demo/contribute`) read `GET /investigations/{id}/evidence-requests` (latest `applied_job_id`). Historical publication snapshots (`/demo/version/{recordId}`) read `GET /investigations/{id}/versions/{recordId}/evidence-requests` (frozen to `machine_versions.job_id`).
- **Immediate candidate visibility on unchanged reruns**: Re-submitting the already-stored English source for the open `conflicting_publication_date` request advanced `applied_revision` without changing `machine_version_id` or publishing V3. Clicking **Check for updates** refreshed the live `/demo` view immediately (`key` bound to `${record.id}:${appliedRevision}`) to show the new candidate on the date-conflict card, while the historical V2 snapshot at `/demo/version/{v2RecordId}` kept its original state with no candidate on the date-conflict request.
- **Reviewer correction and historical stability**: Recording a reviewer rejection on V2 published V3 with all 7 sources carried forward, and the later failed collection published V4 with the `inaccessible_document` request. Re-opening the V1 and V2 publication pages from history returned their original request sets unchanged.
- **Private receipt isolation and credential checks**: Receipt bearer tokens were rejected (`403`) on `/versions` and `/evidence-requests`, invitation tokens were rejected (`403`) on investigation reads, and no operator code or principal credential appeared in browser storage, HTTP responses or service logs.

## Reproduction

Follow the [disposable database setup](../../../project/citizen-update-demo.md) and run from `apps/web`:

```sh
corepack pnpm lint
corepack pnpm typecheck
corepack pnpm test
corepack pnpm build
corepack pnpm test:citizen-demo
```
