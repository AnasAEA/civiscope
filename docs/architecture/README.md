# Architecture and release status

## Local development and demo

The browser uses the local Next.js app, which calls FastAPI on loopback. A separate worker leases
jobs from PostgreSQL 17, collects within the configured source policy, and stores artifacts and
investigation versions. Private receipts show collection progress and link to the stored evidence.
The local update demo uses invitation-bound submissions and reviewer corrections.

- [Checkpoint and API walkthrough](checkpoint.md) and [citizen update demo](../project/citizen-update-demo.md)
- [Collector policy](acquisition.md), [versioning and reassembly](investigation-reassembly.md),
  and [evidence request API](evidence-request-api.md)
- [Typed contracts](integration-contracts.md) and [investigation workflow](investigation-workflow.md)

## Hosted reader and restricted workspace

The hosted Next.js app has its own build in `apps/web/hosted`. The reader serves approved catalog
snapshots. Where the restricted workspace is enabled, the browser signs in through Firebase
Authentication. The Next.js same-origin handler forwards the participant credential and a separate
workload credential over private TLS. FastAPI verifies both and checks the principal's grants and
receipt ownership. PostgreSQL and the worker stay behind the API.

The default reader keeps the workspace disabled. The read-only profile uses its own database role.
The isolated synthetic write profile requires the exact HTTPS origin and the nonce-based CSP build.
Public evidence-request links to the workspace require an approved catalog and separate acceptance.
See the [workspace guide](../../apps/web/hosted/WORKSPACE.md), [identity runbook](../../deploy/google-cloud/hosted-auth/README.md)
and [hosted backend contract](hosted-backend-contract.md).

## Citizen platform candidate

The proposed public entry point is a Cloud Run HTTPS website. Firebase handles browser sign-in,
and the private API authorizes citizen and administrator operations. IAP is for operator access to
the VM. The candidate starts with registration and writes closed and keeps collection on its
packaged fixture corpus during acceptance.

Open registration, citizen investigation and account actions, and the administrator moderation
console are on the integration branches. The deployment and recovery draft still calls for
acceptance of the combined tree, live Firebase sign-in and email, private network and TLS checks,
and a hosted restore drill. See [the contract and coordination issue][coordination],
[the frontend candidate][dashboard] and [the deployment draft][citizen-deploy].

[coordination]: https://github.com/AnasAEA/civiscope/issues/98
[dashboard]: https://github.com/AnasAEA/civiscope/pull/100
[citizen-deploy]: https://github.com/AnasAEA/civiscope/pull/110

## Deployment and recovery

- [Reader runbook](../../deploy/google-cloud/README.md) covers local rehearsal, staging and
  publication, revision rollback and shutdown.
- [Paris integration staging](../../deploy/google-cloud/integration/README.md) covers private VM
  access, backup verification in an isolated PostgreSQL instance and shutdown.
- [Private reader candidate](../../deploy/google-cloud/integration/PRIVATE-CANDIDATE.md) records
  the pinned catalog and trust bundle, sign-in checks and reader rollback.
- [Citizen deployment draft][citizen-deploy] covers the new project's read-only start, activation
  gates, backups, snapshot recovery and write fencing. Use it with the acceptance record for the
  exact candidate.
- [Local demo recovery](../project/demo-runbook.md) covers restoring the demo and using the
  offline fallback.

## CI and browser checks

The [main workflow](../../.github/workflows/ci.yml) runs repository safety, three backend shards
with separate PostgreSQL services, and frontend tests, lint, type checks and builds for both apps.
The required backend check verifies that each selected test ran through setup, call and teardown.
The end-to-end smoke job runs in parallel. The hosted build has an isolation check.

The [citizen browser and synthetic CSP/origin steps][browser-gates] landed on the dashboard
branch. That branch also runs the admin browser regression. The sharded workflow roll-in is tracked
in [#114][platform-ci] and [#115][dashboard-ci]. These browser checks use stubbed sign-in and API
responses. The local live harness and hosted acceptance cover different dependencies. The citizen
and admin browser steps are pending integration into `main`.

[browser-gates]: https://github.com/AnasAEA/civiscope/pull/111
[platform-ci]: https://github.com/AnasAEA/civiscope/pull/114
[dashboard-ci]: https://github.com/AnasAEA/civiscope/pull/115

## Compatibility verification - November 6, 2026

The first development foundation passed nine backend tests, lint and type checks, a production
web build and a smoke test through PostgreSQL. The [earlier architecture record][foundation]
describes the scope of those checks.

[foundation]: https://github.com/AnasAEA/civiscope/blob/9ec0dc249411ca3c6f7e18b34f266c599397fcde/docs/architecture/README.md#compatibility-verification---november-6-2026
