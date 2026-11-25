# Private hosted integration candidate

The candidate is a tagged revision of `civiscope-integration`, built with `build-pinned-reader.sh` so its catalog and private CA are part of the image. It inherits the service's settings, including the disabled invoker IAM check. The public reader and its publication bucket are managed separately. The integrated API uses the existing Paris VM and its own PostgreSQL database, `civiscope_candidate`. No worker, source profile, collection or participant mutation is enabled.

## Independent read-only verification

Use an authorized account that can view the staging resources. The HTTP checks need no credential. Viewing private bucket objects or logs needs the existing scoped viewer grants. These checks make no cloud configuration changes.

```bash
gcloud auth list --filter=status:ACTIVE --format='value(account)'
PROJECT=civiscope-adopt-2026-anas
REGION=europe-west9
ZONE=europe-west9-a
VM=civiscope-integration-db
SERVICE=civiscope-integration
BASE=civiscope-integration-00002-pd9
ORIGIN=https://private-candidate---civiscope-integration-gafnepduea-od.a.run.app

gcloud run services get-iam-policy "$SERVICE" --project="$PROJECT" --region="$REGION"
gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" \
  --format='yaml(status.traffic)'
REVISION=$(jq -r '.reader.revision' deploy/google-cloud/integration/candidate.json)
gcloud run revisions describe "$REVISION" --project="$PROJECT" --region="$REGION" \
  --format='value(status.imageDigest)'
gcloud run services describe civiscope-reader --project="$PROJECT" --region="$REGION" \
  --format='yaml(status.traffic)'
gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" \
  --format='yaml(status,networkInterfaces.networkIP,networkInterfaces.accessConfigs,tags.items)'
gcloud compute firewall-rules describe civiscope-stage-private-api --project="$PROJECT" \
  --format='yaml(allowed,direction,sourceRanges,targetTags)'
gcloud iam service-accounts describe "civiscope-stage-reader@$PROJECT.iam.gserviceaccount.com" \
  --project="$PROJECT" --format='value(uniqueId)'
gcloud storage objects describe "gs://$PROJECT-integration-catalog/catalog.json" \
  --project="$PROJECT" --format='value(generation)'

curl -sS -o /dev/null -w 'Readiness %{http_code}\n' "$ORIGIN/readyz"
curl -sS -o /dev/null -w 'Invalid Firebase %{http_code}\n' \
  -H 'Authorization: Bearer abc.def.ghi' "$ORIGIN/api/workspace/me"
curl -sS -o /dev/null -w 'Report submission %{http_code}\n' -X POST "$ORIGIN/api/workspace/reports"
```

Expect readiness `200`, invalid participant `401` and browser-facing write refusal `404`. The invalid participant check goes through the private hop: a TLS or workload failure shows as `503`, not `401`. The VM address is `10.81.13.2` with no public access config. The VPC rule allows only TCP 8443 from `10.81.12.0/26` to the staging VM. The backend audience is `https://civiscope-integration-api.internal`. The dedicated reader's numeric subject is `104363043506802466795`. The service has `run.googleapis.com/invoker-iam-disabled: true`. Check every serving revision against its own entry in `candidate.json`: image digest, no volumes or volume mounts, no `NODE_EXTRA_CA_CERTS`, `CIVISCOPE_PUBLICATION_FILE`, `CIVISCOPE_FICTIONAL_SHOWCASE_FILE`, `NODE_OPTIONS` or `NODE_TLS_REJECT_UNAUTHORIZED`, and `HOSTED_WORKSPACE_WRITES_ENABLED=false`. A volume mounted over `/opt/civiscope` or `/usr/local/share/civiscope` can pass the entrypoint's hash check, so this spec check matters. The untagged public reader must still serve `civiscope-reader-home-8765b466`.

For desktop and mobile checks, read the exact approved catalog generation and run from `apps/web`. The suite checks the SHA-256, original source links, highlighted quote, attribution, coverage, version history and read-only workspace copy.

```bash
APPROVED_CATALOG="$PWD/approved-drought-catalog.json"
gcloud storage cp "gs://$PROJECT-integration-catalog/catalog.json#1795526693864887" \
  "$APPROVED_CATALOG" --project="$PROJECT"
```

```bash
corepack pnpm install --frozen-lockfile
node ../../deploy/google-cloud/integration/verify-private-candidate.mjs "$APPROVED_CATALOG" "$SCREENSHOTS"
```

Operators can run `verify-private-api.py` from the dedicated Cloud Run subnet using the existing reader identity and pinned root certificate. Set `CIVISCOPE_PROBE_IDENTITY=reader` and `CIVISCOPE_PROBE_CA` to the base64-encoded public CA. Run it from the VM **host** with identity `vm` to check wrong-subject denial. The script verifies the certificate using the correct CA and checks the expected failure with the default trust store. It also tests the direct API's read-only refusal, separately from the web refusal. This probe is separate from the read-only reviewer workflow above.

## Install on the isolated staging VM

Run as the staging operator. Verify the dedicated project and region before applying anything. Use the image digests and Git refs in `candidate.json`. On a VM already serving the previous private API with a different root, build a reader that pins both roots before switching the VM to the new certificate. Wrap every VM SSH or SCP command with `--tunnel-through-iap --ssh-key-expire-after=30m`.

1. Build the API from only the pinned backend commit's `apps/api` directory using `private-api.Dockerfile` on `linux/amd64`. Push to the existing Paris integration registry and use its digest. Export `deploy/hosted-api/hosted-runtime-grants.sql` from that same backend commit.
2. Copy `install-identity.sh`, `issue-private-tls.sh` and `../hosted-auth/project-lookup-token.sh` to the VM. Install them root-owned and mode `0700` under `/mnt/disks/civiscope/operations/identity`. Install `install-read-api.sh` as `operations/install-read-api.sh` with mode `0700` and the backend grants as `operations/hosted-runtime-grants.sql` with mode `0600`.
3. Set the instance metadata attributes `civiscope-api-account=civiscope-stage-api@$PROJECT.iam.gserviceaccount.com` and `civiscope-api-address=10.81.13.2`. Set the startup script and backup script from `postgres-startup.sh` and `backup.sh`, preserving existing image and backup bucket entries. Run the startup script once as root to provision the PostgreSQL socket, backup timer and credential timer. The old network-disabled PostgreSQL container can be stopped and retained when introducing the host Unix socket. The data disk stays mounted at the same location.
4. Copy only `operations/identity/ca/cert.pem` off the VM and check with `openssl verify -verify_ip 10.81.13.2` on the VM that the current leaf chains to it. Read the approved catalog by its exact generation. Build the pinned reader with `build-pinned-reader.sh` from the reader image digest, the catalog, the root and their approved SHA-256 values, and push it. Deploy that digest with `--no-traffic --tag=<tag> --clear-volumes --clear-volume-mounts`, and remove `NODE_EXTRA_CA_CERTS`, `CIVISCOPE_PUBLICATION_FILE` and `CIVISCOPE_FICTIONAL_SHOWCASE_FILE` from the revision. Pin only the root that signs the current leaf, not an old bundle. Keep `HOSTED_WORKSPACE_WRITES_ENABLED=false` and use the fixed audience and private TLS URL from the manifest. Preserve the service egress settings.
5. Run the installer and verify readiness. It creates the candidate database if needed, runs backend migrations over the Unix socket, installs the backend's read-only grants, marks the database hosted through the operator role, and starts the unprivileged TLS service. Host networking stays isolated from the API container. The API has no filesystem path to the CA signing key, no identity emulator, no VM service account credential and no filesystem access to backups. Its only Firebase credential is the host's read-only projection.

```bash
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command="sudo /bin/bash /mnt/disks/civiscope/operations/install-read-api.sh '$API_IMAGE' '$PROJECT' 104363043506802466795"
```

The lookup timer runs every two minutes and mints ten-minute Identity Toolkit access tokens. The file is replaced atomically on success. A failed mint leaves the prior projection in place until it expires, after which the verifier fails closed. The projection is recreated on boot. `verify-credential-recovery.sh` exercises a failed mint and valid recovery, refusal of an expired projection in an isolated container, real API restart and metadata isolation. This operator check briefly pauses the refresh timer and restarts the staging API.

The private CA is root-owned outside the container mount. Issue a replacement leaf with `sudo bash /mnt/disks/civiscope/operations/identity/issue-private-tls.sh /mnt/disks/civiscope/operations/identity 10.81.13.2 rotate`. Restart the API and verify `/ready` and the tagged workspace. The leaf lasts 14 days. Check its expiry at least 48 hours in advance. The staging root certificate lasts 35 days. Rotate a root through a pinned reader whose CA bundle holds both roots, a tagged Cloud Run revision and a leaf issued by the new authority. Then build a reader that pins only the new root and remove the predecessor after verifying rollback. Never add the CA key to the catalog or API container.

## Google sign-in

The Google provider is configured, client signup stays disabled, and Anas's authorized test account is enrolled without grants (25 November). For another hostname, add it under **Authentication → Settings → Authorized domains** and enable the Google provider using the project support account. Keep client signup disabled. Pre-provision only the approved test user with its Google provider binding, and bind its Firebase UID to a Civiscope participant using `civiscope_api.hosted.operator bind --subject <firebase-uid> --label staging-review --verified` with the operator role over IAP. Keep invitation, report and correction grants absent. From `apps/web` as an authorized staging invoker, run the next command and select **Continue with Google** using the enrolled account.

```bash
node ../../deploy/google-cloud/integration/verify-private-candidate.mjs --sign-in
```

Validate the enrolled workspace, then missing enrollment, a disabled participant and provider-side session revocation. The prior disposable Firebase password-user rehearsal checked provider revocation and disablement. It did not produce a verified Google sign-in. Record result classes and HTTP statuses with no credentials or identities in evidence. [Firebase Google sign-in](https://firebase.google.com/docs/auth/web/google-signin)

## Rollback

Remove the candidate tag while preserving the private default revision. Over IAP, remove the candidate boot marker and stop `civiscope-candidate-api.service`. Stop `civiscope-identity-refresh.timer` and remove its projected credential if the API is deactivated. Retain the database and verified backups. This rolls back the candidate without restoring pages or changing any public Cloud Run traffic. A backend rollback uses the previous pinned image and its matching isolated database and TLS configuration. Do not downgrade Alembic against either database.

```bash
gcloud run services update-traffic "$SERVICE" --project="$PROJECT" --region="$REGION" \
  --remove-tags=private-candidate --to-revisions="$BASE=100"
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command='sudo bash -c "if test -f /mnt/disks/civiscope/operations/candidate/active; then unlink /mnt/disks/civiscope/operations/candidate/active; fi; systemctl stop civiscope-candidate-api.service civiscope-identity-refresh.timer"'
```

The backup timer stores the baseline and, when activated, the candidate archive under the existing staging prefix. The backup script downloads and verifies the stored bytes, restores into disposable network-disabled PostgreSQL and checks the candidate database marker. A restore probe on the empty candidate verifies the schema and marker. Restoring a populated case remains an acceptance gate.

## Fictional showcase

Run `uv run --locked --extra hosted python experiments/fictional_showcase.py --output "$SHOWCASE_OUTPUT"` from `apps/api` with `CIVISCOPE_SHOWCASE_DATABASE_URL` set to a fresh loopback PostgreSQL database. The script refuses a non-loopback or populated database. It uses the registered training fixture, actual worker, request-bound invitation, stored candidate and reviewer correction, and verifies past snapshots and exact excerpts before exporting.

To preview locally, set `CIVISCOPE_FICTIONAL_SHOWCASE_FILE` to the generated file in the hosted build. The fictional cases are listed in the directory with a "Fictional demonstration" label, and the loader refuses a slug that collides with a live case. The separate contract requires the approved fixture's artifact IDs, source URLs, text digests, policy, publisher label and consecutive versions. The reader presents fixture identifiers as plain text and omits external links. To serve it from the pinned reader, pass the file and its approved SHA-256 as the two optional arguments of `build-pinned-reader.sh`. The entrypoint serves it only when the image's pins list it, and refuses a configured path. The live contract requires the existing GOV.UK URL policy and its matching publisher and provenance. Neither loader accepts the other's contract. The public service leaves showcase loading disabled. Staging includes it only from a pinned image with an approved file.
