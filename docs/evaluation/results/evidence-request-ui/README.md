# Evidence request browser acceptance

We ran Playwright in Chrome 158 with disposable PostgreSQL 17.11, the FastAPI server and the real worker. The demo used the fictional blue sludge training family. In the fixture run, an isolated copy of the web app supplied the request examples while the live API supplied the publications, stored sources and receipts.

| Case | Browser result |
| --- | --- |
| [V1 requests](07-evidence-v1.png) | The fixture showed the date conflict and missing lab report as open. The archive link opened the stored evidence reader. The inaccessible article had no stored source and its gap was unevaluated. The example for the company statement showed a resolved gap with a stored source. |
| [Mobile](08-evidence-mobile.png) | The evidence card fit at 390 px. Tab moved from the archive link to the contribution action, and Enter opened the form. |
| [Request context](11-contextual-contribution.png) | The manager could see the request and an editable note. The contextual form asked for a source URL. A separate invitee session could submit a permitted source with its invitation. Opening the contextual URL without manager access left the note empty. |
| [V2 candidate](09-evidence-v2.png) | V1 remained current during processing. The worker added the English-language page in V2. The fixture showed it as a candidate for corroboration with the gap still open. The date and lab report requests stayed open. V1 kept its original request state in history. |
| [Terminal receipt](10-contribution-failed.png) | The worker finished the collection attempt for the registered login-wall URL. The receipt showed `failed` with reason `seed_unavailable` and no stored source. The date and lab report requests stayed open. |

Both runs exercised the original V1 → V2 → V3 journey, including the scoped reviewer correction, the publication comparison, retained source evidence and the separate report receipt. They checked the pending timeout, permission and validation errors, loopback setup and privileged credentials. The private receipt credential was denied when used to read the investigation history. The production build showed “Evidence requests are unavailable” for existing versions.

To reproduce, use the [disposable database setup](../../../project/citizen-update-demo.md) and run each command from `apps/web` with a freshly bootstrapped database and its private environment.

```sh
corepack pnpm build
corepack pnpm test:citizen-demo
corepack pnpm test:citizen-demo --evidence-fixtures
```

The last command builds a temporary web app with fixture data. The request changes in that run test the UI and its use of stored publications. The deterministic request output from #41 still needs a separate end-to-end run.

## API dependencies

- The current investigation and historical publication use `GET /investigations/{id}` and `GET /investigations/{id}/versions/{record_id}` under the existing investigation read grant. Sources use the corresponding publication’s artifact reader. The #41 contract needs to identify the publication and explain how to handle any missing artifact, span or limitation reference.
- Ilias’s `evidence-request-1` contract needs to specify stable IDs, request kinds, safe wording and version-specific evidence references. It also needs to distinguish a candidate response from the state of the underlying gap. A later version needs explicit evidence for closure. A legacy version, incomplete comparison or unevaluable gap needs its own state. Follow the [contract discussion on #41](https://github.com/AnasAEA/civiscope/issues/41#issuecomment-7077946410).
- `POST /investigations/{id}/contributions` already accepts a permitted URL and an optional note under an invitation. The request context can prepare the note for a manager. An invitee can receive the request wording privately alongside the invitation.
- `GET /receipts/{receipt_id}` and its artifact reader authorize the submission’s collection run. `update_pending` on the investigation means accepted inputs are unapplied. The investigation API has no terminal reassembly status. The UI keeps the last publication in view and stops automatic checks after 45 seconds.

## Integration plan

1. Agree the payload and a V1/V2 example with Ilias. Map the versioned response to the view using the existing scoped reads. Check the supporting references against their publications and show unavailable or unevaluated states for missing data. Keep legacy publications readable.
2. Run the browser journey without fixtures. Use the worker to publish a candidate response and check the same request ID in V1 and V2. Exercise an unrelated contribution, incomplete evidence and a confirmed closure from the agreed rule. Recheck the reviewer correction and the private receipt boundary.
3. Keep the receipt on existing collection feedback until Anas approves a publication field. The smallest proposed change is an optional outcome on the existing authenticated receipt, with `pending`, `included`, `processed_without_inclusion` and `unavailable`. Report `included` only when committed publication evidence records this exact contribution as a source supplier. Report `processed_without_inclusion` only when the backend can establish that this contribution was processed and no source was included. Keep other contributions, publication IDs and investigation history outside the receipt response.
