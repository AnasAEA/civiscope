# Evidence request browser acceptance

We ran Playwright in Chrome 158 with disposable PostgreSQL 17.11, FastAPI and the worker (`civiscope_api.worker --once`). The demo read the fictional blue sludge investigation through the live `evidence-request-1` endpoints.

| Case | Browser result |
| --- | --- |
| [V1 requests](07-evidence-v1.png) | `GET /investigations/{id}/evidence-requests` returned the open `conflicting_publication_date` and `insufficient_independent_corroboration` requests from V1's 6 stored pages. Following the archive link opened the stored evidence reader at the highlighted shared passage. |
| [Mobile](08-evidence-mobile.png) | The evidence request card fit inside the 390 px viewport without horizontal overflow. Tab moved from the last supporting source link to `Contribute a source`, and Enter opened the contextual contribution page. |
| [Request context](11-contextual-contribution.png) | When signed in as manager, `/demo/contribute?version={recordId}&request={erq_id}` loaded the request wording, provided an invitation form bound to that `evidence_request_id`, and prefilled the contributor note while echoing `evidence_request_id` on submission. Opening the same URL without manager access hid the request details and left the note empty. |
| [V2 candidate](09-evidence-v2.png) | After the manager issued an invitation bound to the corroboration request, the citizen submitted the English article without specifying a request ID and inherited the invitation's binding. Once the worker published V2, the corroboration card listed the stored English page under **Candidate evidence received** while keeping the gap open. |
| [Terminal receipt](10-contribution-failed.png) | Submitting the registered paywalled URL (`http://premium.eco-lanceur.example/source_cassee.html`) produced a private receipt with status `failed` (`seed_unavailable`) and no stored sources. On the investigation view, reassembly opened the `inaccessible_document` request and recorded the uncollected candidate attempt while keeping all historical versions intact. |
| [Truncated comparison](12-truncated-comparison.png) | An inaccessible document displaced a missing-source request at the 25-document limit. The API marked the displaced request `not_comparable`. Both the live view and V4 showed the limit and comparison notices, kept the listed requests visible, and made no claim about the displaced gap. |
| [Unavailable requests](13-unavailable-requests.png) | With V3's stored run missing, V3 reported its requests as unavailable. V4 still showed its request cards and reported that a complete comparison with V3 was unavailable. |

## Verified contract behaviors

- **Live vs historical endpoints**: The live investigation view (`/demo`) and contextual setup (`/demo/contribute`) read `GET /investigations/{id}/evidence-requests` (latest `applied_job_id`). Historical publication snapshots (`/demo/version/{recordId}`) read `GET /investigations/{id}/versions/{recordId}/evidence-requests` (frozen to `machine_versions.job_id`).
- **Immediate candidate visibility on unchanged reruns**: Re-submitting the already-stored English source for the open `conflicting_publication_date` request advanced `applied_revision` without changing `machine_version_id` or publishing V3. Clicking **Check for updates** refreshed the live `/demo` view immediately (`key` bound to `${record.id}:${appliedRevision}`) to show the new candidate on the date-conflict card, while the historical V2 snapshot at `/demo/version/{v2RecordId}` kept its original state with no candidate on the date-conflict request.
- The reviewer rejection published V3 with all seven sources carried forward. The failed collection published V4. The V1 and V2 evidence-request responses still matched their original JSON, and the V2 evidence section still matched its earlier rendering.
- Receipt credentials received `403` on history and both evidence-request endpoints. Using the first receipt credential on the failed receipt returned `404`. A manager session without that receipt's cookie saw the private access error. No operator code or principal credential appeared in browser storage, HTTP responses or service logs.
- To check the comparison edge cases, we added 25 out-of-policy links to the stored V3 and V4 runs in the disposable database, then tested a missing V3 run separately. The browser and API read those rows directly. We restored the original rows after the checks.

## Reproduction

Follow the [disposable database setup](../../../project/citizen-update-demo.md) and run from `apps/web`:

```sh
corepack pnpm lint
corepack pnpm typecheck
corepack pnpm test
corepack pnpm build
corepack pnpm test:citizen-demo
```
