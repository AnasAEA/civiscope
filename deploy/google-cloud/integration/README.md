# Civiscope Paris integration staging

This deploys a private PostgreSQL VM and a separate Cloud Run reader in the dedicated Civiscope project. The reader serves the approved drought catalog from its digest-pinned image (see [CATALOG-INTEGRITY.md](CATALOG-INTEGRITY.md)). See the [private candidate installation and review runbook](PRIVATE-CANDIDATE.md) for the read-only workspace.

## Resources and access

| Resource | Configuration |
| --- | --- |
| Project and region | `civiscope-adopt-2026-anas`, `europe-west9` |
| VM | `civiscope-integration-db` in `europe-west9-a`, `e2-medium`, Shielded COS, 10 GiB boot and 20 GiB data. Stop action at 23:00 CET on December 4. |
| VPC | `civiscope-integration`, dedicated VM and Direct VPC subnets, private Google access. Only IAP can reach SSH. VM public internet egress is denied. HTTPS to the Private Google Access range is allowed for registry and backups. No NAT is needed for this baseline. |
| PostgreSQL | Version 17.11 by digest, 1 GiB memory, 1.25 CPU, 24 connections and bounded logs. Host has no PostgreSQL port, and the container has no network. Database listens on its container-local Unix socket. |
| Registry | `civiscope-integration` in Paris. VM identity has repository-scoped read access. |
| Staging web | `civiscope-integration`, zero minimum and one maximum instance, concurrency 8, 1 vCPU, 512 MiB and 15-second timeout. Since 25 November the invoker IAM check is off on purpose: anyone can open the pages, and the application enforces sign-in, enrollment and the write switch. |
| Storage | `-integration-catalog` and `-integration-backups`, regional, uniform IAM and public access prevention. Reader can only read the staging catalog. VM can write and verify backups in the backup bucket. It has no publication access. |

The VM host uses metadata for short-lived credentials. Bootstrap generates the PostgreSQL password on the restricted data disk. The private API uses a dedicated SQL login and its own read-only Firebase credential projection. Its TLS listener uses a firewall rule scoped to the staging Cloud Run subnet.

## Run checks

Run the following against the dedicated project. Keep the IAM credential for the reader and the operator's IAP credential scoped to this project.

```bash
export CLOUDSDK_CORE_ACCOUNT='YOUR_AUTHORIZED_ACCOUNT'
PROJECT=civiscope-adopt-2026-anas
REGION=europe-west9
ZONE=europe-west9-a
VM=civiscope-integration-db

gcloud run services describe civiscope-integration --project="$PROJECT" --region="$REGION"
gcloud run services get-iam-policy civiscope-integration --project="$PROJECT" --region="$REGION"
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command='sudo systemctl list-timers civiscope-backup.timer --all'
gcloud storage ls -l "gs://$PROJECT-integration-backups/staging/*" --project="$PROJECT"

cd apps/web
node ../../deploy/google-cloud/integration/verify-reader.mjs "$APPROVED_CATALOG" "$SCREENSHOTS"
```

Cloud Run performs internal liveness checks at `/healthz`. Its public edge reserves that path. Readiness is at `/readyz`. The browser command tests both desktop and mobile with the reviewed catalog.

The backup timer runs daily at 03:00 UTC and after boot. It takes a PostgreSQL archive, uploads it with a generation precondition, downloads and checksums the uploaded bytes, and restores them into a new temporary PostgreSQL container with networking disabled. The archived probe row must match to create a `.verified.json` marker. Check both the marker and the journal. The staging backup prefix expires after seven days. The runtime role can neither overwrite nor delete backups.

```bash
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command='sudo systemctl start civiscope-backup.service && sudo journalctl -u civiscope-backup.service -n 10 --no-pager'
```

The synthetic rehearsal image includes only the approved training family, the application and the migrations. The runner launches the real API and worker on the VM with an explicitly synthetic disposable PostgreSQL database. Uvicorn listens only inside the rehearsal container. The Docker network is internal and publishes no port. A passing rehearsal checks report idempotency, worker publishing, private receipt denial and evidence spans. This exercise uses the existing test-mode intake and proves the infrastructure path. The hosted identity and invited-contribution workflow have their own tests below.

```bash
REGISTRY="$REGION-docker.pkg.dev/$PROJECT/civiscope-integration"
# Already published amd64 copy of postgres:17.11-alpine (5 Nov build). The rest of the repo pins the
# 21 Oct multi-arch digest in scripts/check-postgres-pin.sh; moving this registry copy needs a republish.
POSTGRES="$REGISTRY/postgres@sha256:4717f90960a225c2d1c5dac50508c401230f693ff626e06e84e6db0a68ded508"
REHEARSAL="$REGISTRY/synthetic@sha256:8698ff55c843a86edd6a1ab38bb8556bf835514bf5cd5ade7eaf2b7da6b837ee"
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command="sudo /bin/bash -s -- '$POSTGRES' '$REHEARSAL'" \
  < deploy/google-cloud/integration/run-synthetic-rehearsal.sh
```

The rehearsal image is based on `5b43f33`. Build it from that commit's `apps/api` source, migrations, lock and project config, plus `data/synthetic/boue_bleue_toxique`, its manifest and the smoke script. The Dockerfile runs the locked dependency install and an unprivileged command. Keep the rehearsal image distinct from the hosted API image when building the latter.

## First hosted acceptance

1. Record exact reviewed commits and image digests from #75, #76 and the hosted frontend. Agree on a single Firebase verifier with provider and stored binding revocation. Use `Authorization` for the participant ID token and a separate Google-signed workload credential for the private hop. Verify a dedicated audience and the exact staging reader service identity.
2. Provision separate migrator, API, worker and approval roles on the persistent database. Keep synthetic and real profiles in separate stores. Bind the API to the private VM listener with trusted TLS. Allow that port only from the dedicated staging reader network path. Keep source egress off until the exact source policy and persistent retention are approved. Use a fixed approved institutional source and constrain the outbound route to its policy.
3. Enroll three authorized test identities as reporter, invitee and independent reviewer. Configure the staging host in the Firebase project, prohibit unbound accounts, and enforce sign-in, enrollment and the write switch at the application boundary. Use actor and collection limits of two reports per actor per day, one active report per actor and eight pending jobs globally as event starting values. Retain invitation caps and enforce a bound on reassembly.
4. From one browser on the staging URL, sign in and submit the approved real source. Verify one private receipt, same-key replay, processing and exact stored evidence. Prove the second identity cannot read that receipt or invoke an ungranted action.
5. Issue a source request invitation, test wrong-recipient denial, then submit a candidate as the enrolled invitee. Verify retry idempotency, processing state, evidence-request status and immutable version history. Verify an authorized reviewer can correct a machine suggestion and that an observed relationship cannot be suppressed.
6. Confirm admission overflow and provider/workload authentication failures, then restart the worker during processing and verify lease recovery. Restore from a staging bucket backup and check the actual case version and stored evidence. A probe-row-only restore is insufficient for this gate.
7. Check that approved export bytes exclude private data and that the receipt and versions still work on desktop and mobile. Hand all evidence to the independent reviewer before promoting anything to the public site.

## Cost controls and shutdown

The trial remains on free billing. The existing €5 monthly Cloud Run cap applies across the two services and resets monthly. The original €5, €10 and €15 project alerts stay in place. New gross project alerts at €25, €30 and €35 track November 24 through December 4 before credits. Check Billing Reports with only this project selected each day. Treat the alert totals as delayed. At €30 gross, pause optional staging work and check fixed costs before continuing. [Billing reports](https://docs.cloud.google.com/billing/docs/how-to/reports) · [Cloud Run spend cap](https://docs.cloud.google.com/run/docs/configuring/billing-settings)

Before 23:00 CET on December 4, close staged admissions, let in-progress jobs settle, then run and verify the final backup. Keep the accepted public reader serving its existing release. Stop PostgreSQL gracefully and stop the VM. Compute Engine also has an absolute stop deadline at 22:00 UTC that day.

```bash
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command='sudo systemctl stop civiscope-backup.timer; sudo systemctl start civiscope-backup.service && sudo docker stop --time 90 civiscope-postgres'
gcloud compute instances stop "$VM" --project="$PROJECT" --zone="$ZONE"
gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" \
  --format='value(status,scheduling.terminationTime,scheduling.instanceTerminationAction)'
```

Remove the staging reader's reviewer access and the staging-only service when it is no longer needed. Review backup and publication retention with the operator before deleting private data, boot or data disks, images or staging buckets. A stopped VM still incurs disk storage. If the later deployment added NAT, remove its configuration and addresses. Confirm zero active staging compute and check the delayed project cost statement. The production reader, its immutable catalog generation and their IAM settings are independently managed.
