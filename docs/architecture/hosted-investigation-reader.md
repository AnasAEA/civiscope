# Hosted investigation reader

## Decision

Ship the Next.js investigation reader on Cloud Run in Paris. It serves a curated investigation directory, source dossiers, highlighted exact quotations, and a history of released versions. The event deployment uses the managed HTTPS URL and the GOV.UK drought dossier after an operator approves the excerpts. Acquisition, review, corrections, and publication approval stay in a private operator environment.

The reader mounts a private, versioned Cloud Storage bucket read-only. One small catalog defines every route the reader can resolve. Replacing the catalog makes approved publications available without rebuilding the application. The reader has no PostgreSQL connection or collector. Firebase Hosting would add a second deployment path for the dynamic routes. The managed Cloud Run URL meets the HTTPS requirement directly.

## Current system

| Work | Reuse and release implications |
| --- | --- |
| Main `3b86cf41234b6edc3612d3707ca7768c16637016` | The Next.js app already has evidence, provenance and version components. FastAPI intake creates jobs for PostgreSQL-backed workers. Published version records and the associated reassembly results carry the stored evidence and correction state. The hosted exporter reuses those immutable records. |
| [Drought pilot #68][pr68] | `059a392227d509be09788f2efed5ba217b238603`. Adds a disposable operator rehearsal over the GOV.UK pilot. The existing collector and planner bound host, address, redirect, robots, byte, page, concurrency, time, discovery and retry limits. This branch runs the pinned rehearsal separately. A second publisher needs its own reviewed policy, licence check and independent provenance assessment. |
| [Evidence engine #69][pr69] | `1aa8dc5385eed5e4727e71c5e4ebda59d70233b7`. Produces deterministic version-scoped requests and comparisons. It adds no public HTTP route. |
| [Evidence API #70][pr70] | `7044c50e027e554007fd090ab0c48378de1ff821`. Draft, stacked on #69. The version-scoped GET uses development identity and loopback. The hosted reader takes only an approved, version-matched response through offline export. Import remains gated on review and an operator-authorized path compatible with live records. |
| [Evidence UI #65][pr65] | `0e1f8afb540cdf9bdc9d0dc1c086103e2b5cd2a8`. Its development examples illustrate the evidence-request experience. The hosted reader has an unavailable state until an actual request set is approved. |
| Citizen portal contract | Abdel's proposed contract at `088760434f15ea0c005ae6ecab517d69cff9a196` covers a local, synthetic portal. Keep its routes and contribution UX with Abdel. Review public field names, approval semantics and correction visibility with him before combining either experience. The reader uses its own `/cases` routes and has no portal migration. |
| [Anti-abuse work #67][pr67] | Invitations, idempotency, one scoped report receipt and bounded capability use are useful locally. Development identity and demo sessions are loopback-only. Anonymous intake still lacks a hosted quota. A single correction can suppress an observed connection under the documented reviewer gap. Both need explicit resolution before hosted writes. |

## Publication boundary

The operator selects exact immutable record UUIDs, stored evidence URLs, relationship IDs and optional correction or request IDs. The export runs in a read-only transaction, matches each version to its reassembly result, verifies source and digest provenance, and checks every published quote against the corresponding stored text range. It accepts the reviewed GOV.UK profiles. Public source metadata and quotations remain subject to licence and privacy review, including third-party material. A source correction can contain an optional public note written and explicitly selected by the operator.

Cloud Run sees only the strict allowlisted catalog. The image has no private API routes. Unknown case, version and evidence identifiers return 404 with a valid catalog. Invalid or unavailable catalog data fails closed and marks readiness unavailable. Public version history compares released snapshots. A gap between published sequence numbers may reflect versions that were withheld. The reader calls out the release sequence where relevant.

For routine publication, keep existing public version data identical in the next validated catalog. Publish a new version for evidence changes and later human corrections. An operator can unlist a version or case, and a prior generation can be restored. Users or external archives may retain material they previously received. Restrict access immediately if a privacy error is discovered, then review object versions and retention.

Evidence requests show a verified public reference and eligible stored candidates separately. Resolving a retrieval gap requires the approved stored resolving page. An unavailable request set is displayed as unavailable. A generic evidence example can explain the value of an independently measured, attributable dataset without representing a request or contribution as real.

## Cost through December 4

The billing console showed €262.29 of €269.43 in trial credit, expiring February 5, 2027, at the November 23 account check. One existing project shares the billing account. The developer benefits page still showed enrollment available, and the credit ledger had only the Welcome credit. Google AI Pro offers USD 10 monthly after activation on the subscription account and application to an eligible billing account. Leave it out of the event budget. Project quotas and organization policies require a check once Civiscope has a dedicated project. [Developer benefits][benefits] · [Free trial][trial]

| Scenario, 12 days | Gross estimate |
| --- | ---: |
| IAM-only rehearsal or light event use, zero minimum instances, a few builds and up to 5 GiB of public responses | €0–5 |
| Approval allowance for IAM-only staging | €15 |
| Stress scenario with both 1-vCPU, 512-MiB instances active continuously, 20 GiB of outbound traffic, modest build, storage, request and logging usage | €80–100 |
| Optional private VM for scheduled PostgreSQL and worker operation, with disk, basic NAT and backups | €20–35 additional, pending sizing and approved egress |

These are planning estimates before eligible credits. At 12 days, two active reader instances use 2,073,600 vCPU-seconds and 1,036,800 GiB-seconds, roughly USD 52.36 at the published Tier 1 request-based rates before the shared free tier or ancillary usage. Cloud Build, Artifact Registry, Storage operations and versions, egress, logging and optional Secret Manager access can add charges. The stress scenario is a model. Internet traffic, request charges, retries, and response egress can exceed it. Budgets alert after usage posts. Set a project-scoped alert and name someone who can remove public access during the event. [Cloud Run][run] · [Cloud Storage][storage] · [Cloud Build][build] · [Artifact Registry][registry] · [Compute Engine][compute] · [Cloud NAT][nat] · [Billing budgets][budgets]

## Future participation

Firebase Authentication can verify a participant in a separate beta service. Bind each verified provider subject to an authorized contributor record on the server. Require per-request invitations, per-user and per-investigation admission limits, replay protection, moderation, conservative worker budgets and reviewed egress. Keep feedback scoped to the participant and prevent a submission from changing the public catalog without review. Exercise cross-user access, revoked membership, quota races, unsafe URLs, partial jobs and deletion or retention before launch. Preserve the existing operator-only loopback demo boundary throughout.

A private Compute Engine VM is useful if an approved operator needs unattended jobs. Use an encrypted persistent disk, no public IP, no ingress to FastAPI or PostgreSQL, and restricted operator access through IAP. NAT can provide connectivity, and a reviewed egress proxy or equivalent control must constrain collector traffic to approved destinations. The collector keeps its own DNS/address, robots, source-policy and resource limits. The event reader can operate while the collection environment is off.

## Release checks

- Review the hosted and pilot changes, including the public projection boundary with Abdel and future request integration with Agent C.
- Approve infrastructure spend to create one Civiscope project. Confirm IAM-only access, regional quota, budget alerts, and bucket privacy in that project.
- Approve the exact catalog generation and all public excerpts, attribution, titles and publication notes. The rehearsal uses a single Environment Agency source family.
- In private staging, test the actual HTTPS application by browser. Confirm source anchors, version navigation, update without redeployment, persistent state, readiness and private route denial.
- Record the project, deployed revision, publication generation, operator and rollback contact. Obtain separate approval before adding public invoker access. See the [operator runbook][runbook].
- Keep citizen contributions gated until the separate identity, abuse, egress and moderation checks pass.

[pr65]: https://github.com/AnasAEA/civiscope/pull/65
[pr67]: https://github.com/AnasAEA/civiscope/pull/67
[pr68]: https://github.com/AnasAEA/civiscope/pull/68
[pr69]: https://github.com/AnasAEA/civiscope/pull/69
[pr70]: https://github.com/AnasAEA/civiscope/pull/70
[benefits]: https://developers.google.com/profile/help/benefits
[trial]: https://docs.cloud.google.com/free/docs/free-cloud-features
[run]: https://cloud.google.com/run/pricing
[storage]: https://cloud.google.com/storage/pricing
[build]: https://cloud.google.com/build/pricing
[registry]: https://cloud.google.com/artifact-registry/pricing
[compute]: https://cloud.google.com/products/compute/pricing
[nat]: https://cloud.google.com/nat/pricing
[budgets]: https://docs.cloud.google.com/billing/docs/how-to/budgets
[runbook]: ../../deploy/google-cloud/README.md
