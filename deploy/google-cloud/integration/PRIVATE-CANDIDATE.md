# Private hosted integration candidate

The candidate is a tagged revision of `civiscope-integration`. It inherits the service's IAM policy. The untagged private reader keeps its existing traffic. The public reader and its publication bucket are managed separately. The integrated API uses the existing Paris VM and its own PostgreSQL database, `civiscope_candidate`. No worker, source profile, collection or participant mutation is enabled.

## Independent read-only verification

Use an authorized account with access to invoke the staging service and view the staging resources. Viewing private bucket objects or logs needs the existing scoped viewer grants. These checks make no cloud configuration changes.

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

curl -sS -o /dev/null -w 'Anonymous readiness %{http_code}\n' "$ORIGIN/readyz"
IAM_TOKEN=$(gcloud auth print-identity-token --project="$PROJECT")
curl -fsS -H "X-Serverless-Authorization: Bearer $IAM_TOKEN" "$ORIGIN/readyz"
curl -sS -o /dev/null -w 'Invalid Firebase %{http_code}\n' \
  -H "X-Serverless-Authorization: Bearer $IAM_TOKEN" \
  -H 'Authorization: Bearer abc.def.ghi' "$ORIGIN/api/workspace/me"
curl -sS -o /dev/null -w 'Report submission %{http_code}\n' -X POST \
  -H "X-Serverless-Authorization: Bearer $IAM_TOKEN" "$ORIGIN/api/workspace/reports"
unset IAM_TOKEN
```

Expect anonymous `403`, signed readiness `200`, invalid participant `401` and browser-facing write refusal `404`. The VM address is `10.81.13.2` with no public access config. The VPC rule allows only TCP 8443 from `10.81.12.0/26` to the staging VM. The backend audience is `https://civiscope-integration-api.internal`. The dedicated reader's numeric subject is `104363043506802466795`. The service's invoker policy must exclude `allUsers` and `allAuthenticatedUsers`. The default private revision receives 100% and the tagged candidate 0%. The untagged public reader must still serve `civiscope-reader-home-8765b466`.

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

Run as the staging operator. Verify the dedicated project and region before applying anything. Use the image digests and Git refs in `candidate.json`. On a VM already serving the previous private API, stage the reader with both trust anchors before switching the VM to the new certificate. Wrap every VM SSH or SCP command with `--tunnel-through-iap --ssh-key-expire-after=30m`.

1. Build the API from only the pinned backend commit's `apps/api` directory using `private-api.Dockerfile` on `linux/amd64`. Push to the existing Paris integration registry and use its digest. Export `deploy/hosted-api/hosted-runtime-grants.sql` from that same backend commit.
2. Copy `install-identity.sh`, `issue-private-tls.sh` and `../hosted-auth/project-lookup-token.sh` to the VM. Install them root-owned and mode `0700` under `/mnt/disks/civiscope/operations/identity`. Install `install-read-api.sh` as `operations/install-read-api.sh` with mode `0700` and the backend grants as `operations/hosted-runtime-grants.sql` with mode `0600`.
3. Set the instance metadata attributes `civiscope-api-account=civiscope-stage-api@$PROJECT.iam.gserviceaccount.com` and `civiscope-api-address=10.81.13.2`. Set the startup script and backup script from `postgres-startup.sh` and `backup.sh`, preserving existing image and backup bucket entries. Run the startup script once as root to provision the PostgreSQL socket, backup timer and credential timer. The old network-disabled PostgreSQL container can be stopped and retained when introducing the host Unix socket. The data disk stays mounted at the same location.
4. Copy only `operations/identity/ca/cert.pem` off the VM. Publish the root certificate (or the transition trust bundle) under a SHA-256-derived name in the existing private staging catalog bucket with `gcloud storage cp --if-generation-match=0`. Reuse the reader image by digest. Deploy with `--no-traffic --tag=private-candidate` and point `NODE_EXTRA_CA_CERTS` to the CA object projected as `/catalog/<file>`. Keep `HOSTED_WORKSPACE_WRITES_ENABLED=false` and use the fixed audience and private TLS URL from the manifest. Preserve the IAM policy and service egress settings.
5. Run the installer and verify readiness. It creates the candidate database if needed, runs backend migrations over the Unix socket, installs the backend's read-only grants, marks the database hosted through the operator role, and starts the unprivileged TLS service. Host networking stays isolated from the API container. The API has no filesystem path to the CA signing key, no identity emulator, no VM service account credential and no filesystem access to backups. Its only Firebase credential is the host's read-only projection.

```bash
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m --command="sudo /bin/bash /mnt/disks/civiscope/operations/install-read-api.sh '$API_IMAGE' '$PROJECT' 104363043506802466795"
```

The lookup timer runs every two minutes and mints ten-minute Identity Toolkit access tokens. The file is replaced atomically on success. A failed mint leaves the prior projection in place until it expires, after which the verifier fails closed. The projection is recreated on boot. `verify-credential-recovery.sh` exercises a failed mint and valid recovery, refusal of an expired projection in an isolated container, real API restart and metadata isolation. This operator check briefly pauses the refresh timer and restarts the staging API.

The private CA is root-owned outside the container mount. Issue a replacement leaf with `sudo bash /mnt/disks/civiscope/operations/identity/issue-private-tls.sh /mnt/disks/civiscope/operations/identity 10.81.13.2 rotate`. Restart the API and verify `/ready` and the tagged workspace. The leaf lasts 14 days. Check its expiry at least 48 hours in advance. The staging root certificate lasts 35 days. Rotate a root through a new hash-named bundle containing both public anchors, a tagged Cloud Run revision and a leaf issued by the new authority. Remove the predecessor from a later tagged revision only after verifying rollback. Never add the CA key to the catalog or API container.

## Google sign-in

Anas has no dedicated Google test account available. The Firebase Google provider, exact staging authorized origin and first successful browser login remain an operator gate. In the dedicated Firebase project, add the candidate hostname under **Authentication → Settings → Authorized domains** and enable the Google provider using the project support account. Keep client signup disabled. Pre-provision only the approved test user with its Google provider binding, and bind its Firebase UID to a Civiscope participant using `civiscope_api.hosted.operator bind --subject <firebase-uid> --label staging-review --verified` with the operator role over IAP. Keep invitation, report and correction grants absent. From `apps/web` as an authorized staging invoker, run the next command and select **Continue with Google** using the enrolled account.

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

To preview locally, set `CIVISCOPE_SHOWCASE_FILE` and `CIVISCOPE_SHOWCASE_SHA256` from the generated manifest and open `/showcase` in the hosted build. The separate contract requires the approved fixture's artifact IDs, source URLs, text digests, policy, publisher label and consecutive versions. The reader presents fixture identifiers as plain text and omits external links. The experience keeps a prominent fictional label on every version and stays outside the GOV.UK directory and evidence routes. The live contract requires the existing GOV.UK URL policy and its matching publisher and provenance. Neither loader accepts the other's contract. The staging and public services leave showcase loading disabled.
