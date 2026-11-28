# Restricted citizen platform deployment runbook

The restricted candidate runs the integrated citizen app in its own Firebase and Google Cloud project in Paris. A Cloud Run HTTPS origin with the IAM invoker check enabled serves the app to named testers. The private API, worker and PostgreSQL run on a VM that starts without a workstation. The worker processes the packaged citizen fixture corpus. This runbook ends with the candidate restricted and registration closed. Public traffic needs its own decision. [Architecture and scope][contract]

## Release inputs

Remote refs checked on 28 November 2026. The tested checkpoint below is the baseline for review. Build both deployment images from the accepted combined tree.

| Input | Current pin and gate |
| --- | --- |
| [#97][proposal] and [#98][coordination] | Contract pin `cd7d16bb81d1174b76cdc1ad4a7fed5d8909e3dd` and the P3 integration record. The backend includes amendment 16's withdrawal and replay rules. |
| [Integrated backend #101, #105, #104 and #103][backend] | `f772358698788ea0650146c651ecc23855cf23a8` on `feat/citizen-platform`. Alembic has one head, `0011_citizen_platform`, after `0010_public_request_refs`. Abdel Kader confirmed the portal contributes no migration. |
| [Integrated frontend #100][frontend] | `99b98858612bef94dde0d23dae0cbd22eb57a77c`, tree `5f8edb5bc6c65914250c26dff47abb7e458e23eb`, contains the pinned backend ancestor. The paths `apps/api`, `deploy` and `.github` match `f772358`. CI run `46082301939` completed 4/4. [CI][frontend-ci] |
| [Browser acceptance][browser] | Reported Playwright Chromium against `next start hosted`, the real API, disposable PostgreSQL 17 and the official Firebase Auth Emulator. It exercised account flows, correction/withdrawal, stale targets, dispute discovery, admin and replay. This evidence belongs to local application validation. |
| Independent system review | In progress. F's follow-up `86aa79da17ef6fbfb9a240a8882dcbac1b8252f5` supersedes the #100 head for review. Its CI run `46124054090` was in progress at the check. Record the accepted frontend head, the final integration SHA and tree, and H's verdict before approving deployment. E's independent infrastructure review covers this runbook, its configuration and local evidence. [Frontend follow-up][frontend-followup] |

[Abdel Kader][abdel] is designated as the second infrastructure operator. Anas owns cloud authorization and both operators confirm their Google principals and recovery availability privately. Abdel owns the disposable final-candidate migration, downgrade guard, grants and database verification. The handoff is to agree who runs the first IAP and restore drill, and who takes over when the lead is unavailable. The IAM bindings and activities that incur spend still need approval. [Operator decision and database handoff][operator-decision]

#109 fixes a JSONB key-order assumption in reassembly. It is separate from these pins. This candidate generates artifact IDs of fixed length and processes only the packaged fixture corpus. Include a create, contribution and reassembly with multiple artifact versions in preflight, and repeat it hosted. Record the #109 disposition in the independent review. A change to the ID format or source fixtures requires repeating that check against the new release tree. [Manifest fix][manifest-fix]

## Approval checklist

The deployment record starts with every box open. Record approver, UTC timestamp, exact inputs and evidence for each gate. Keep the project ID, source SHA, image digests, generation numbers and credential **version IDs** in the record. Keep secret values and user tokens in their approved stores.

- [ ] **A. Provision, spend and configure.** Approve the unused `civiscope-citizen-*` project ID, org/folder, EUR billing account and linking it, Firebase Blaze, Paris `europe-west9-a` and the resource sizes below. Approve the €25 gross event-period alert budget, recipients, the exact `STOP_UTC` and the duration of live testing. Record a separate decision for the optional €5 Cloud Run enforcement cap or €80 monthly budget for continued use. Budget alerts are informational. Approve the time-bounded build job, registry and build staging bucket under this spend gate.
- [ ] **B. Grant scoped access and configure providers.** Confirm both infrastructure operators and recovery lead, approved bootstrap/build/deploy and runtime identities, exact IAM grants, designated testers and their `run.invoker` bindings. Approve the canonical `run.app` origin, Google OAuth branding/support owner and testing audience, password policy, allowed domains, Firebase sender and templates, terms/privacy versions, and the configured Auth browser key restrictions. Approve the named test mailboxes and who may operate Firebase user-admin controls for the controlled revocation test. Confirm which testers get application moderation/admin permissions and list each permission. The operator role and application admin grants are independent.
- [ ] **C. Deploy restricted and run infrastructure smoke.** Record accepted independent system review, combined tree, green CI, candidate configuration and generated-bundle checksums, exact `linux/amd64` web/API/PostgreSQL digests, COS image and Alembic head. Approve the login/role map (the worker uses a distinct login in the existing `civiscope_runtime` group), secrets and pinned versions, one-time DB initialization, initial read-only API and named-invoker Cloud Run deploy. Approve 30-day live backups, seven-day snapshots, the bucket soft-delete window, and the scratch recovery target and budget.
- [ ] **D. Run hosted acceptance.** After C smoke passes, approve temporary registration and fixture writes on the restricted origin, controlled Firebase identities and test email, worker restart/VM reboot, and isolated restore exercise. Record responsible operator and cut-off time. At the end, close registration, switch web writes off, return the API to tested read-only, stop the worker and retain the acceptance backup under the approved policy.
- [ ] **E. Separate decisions.** Public access, broader enrollment, real collection, continued spend past the approved stop date, and a recovery cutover that can lose accepted writes each require their own approval. The restricted candidate may complete without any of these.

## Validation stages

| Stage | Evidence |
| --- | --- |
| Local preflight | Verify pins, candidate build profiles, offline migrations, runtime grants, fixture worker and restoration using disposable local PostgreSQL. Shell-check generated VM files. Use local/CI results for app behavior and emulator coverage. |
| Restricted infrastructure smoke, after A–C | Verify named invoker access, canonical TLS origin and CSP, actual VM-to-Google connectivity, Cloud Run-to-VM private TLS, real service identity and fail-closed paths, no public VM/DB route, read-only app configuration, backup/snapshot configuration and alerts. Keep registration, workspace writes and the worker off. |
| Hosted acceptance, after D | Use the dedicated Firebase project, real password and Google sessions, delivered email, token refresh and revocation, actual test citizens/moderator, and real VM worker, backup and recovery drills. Record results before claiming the candidate is accepted. |

### Local preflight evidence, 28 November

- Built the archived `99b9885` API and synthetic standalone web images for `linux/amd64` locally. The web image passed the exact-host check, nonce and no-store checks, account route headers, unauthenticated workspace rejection, the write-off check and demo-route exclusion.
- With disposable PostgreSQL 17.11, the migration login completed empty → `0011` and `0010` → `0011`. Downgrade and re-upgrade succeeded on the empty migration test database. The operator login initialized the hosted/open markers and issuer. Confirm the populated-open downgrade refusal from the migration suite on any changed release.
- With local identity substitution and the real API on a shared PostgreSQL socket, two local test citizens created and joined one investigation. Replays returned the same receipts and the other citizen's receipt stayed private. The network-disabled worker used the separate `citizen_worker` login, processed two contribution jobs and reassembled a version referencing six distinct artifacts. The packaged citizen corpus had five seeds.
- Restored the populated PG17 archive as the migration owner into an isolated database, reapplied the grants as peer admin, and compared `0011`, environment markers, two receipts, six artifacts and one published investigation. The read-only API started against the restore and denied admin reads and writes.

These checks used local containers and local-only credentials. They leave COS boot, IAM, private Google paths, real Firebase/email, live worker sizing and Cloud Storage recovery to the approved candidate stages. The release record needs the registry digests from the authorized build.

Run `bash deploy/google-cloud/citizen/local-preflight.sh <full-source-sha>` to rebuild and repeat the local checks. The [preflight evidence](../evaluation/results/citizen-deployment-preflight.md) records tested digests, the restoration results, and the revalidation steps for F's accepted final checkpoint.

### Handoff for review

- Abdel verifies the final integrated migration with disposable PostgreSQL 17 and attaches the results to #98. Check the same `0011` schema from fresh and `0010` upgrade, the guarded downgrade, the grant and ownership transfer path, then the full backend suite with `CIVISCOPE_REQUIRE_FULL_SUITE=1` and `--extra hosted`.
- E checks the declared resource inventory, stop and containment controls, key and role boundaries, reproducible local evidence and whether the hosted checks prove their stated gates. Review can start at the recorded baseline. Validate the eventual source/digest delta before a final sign-off on the candidate.
- After F's final checkpoint is accepted, verify the exact #100 head and CI and compare the integration tree after merge. Re-run the local script for the accepted combined source, record its image IDs and note any changes to the Docker build inputs. Cloud digest approval follows the separately authorized build and the independent reviews. [Integration decisions][operator-decision]

## Configure the project

Run from Cloud Shell after A and B. Use the approved values and record the returned project number. Before any build or VM operation, confirm billing is linked to the correct project and the project-scoped budget is armed. Keep `PROJECT` explicit in each cloud command. Use a dedicated subnet pair with room for Cloud Run revision overlap. Check the proposed ranges if this project will ever attach to a shared network.

```bash
# Use the accepted full source SHA from the approval record.
: "${RELEASE_SHA:?accepted full source SHA}"
VM_BUNDLE="$(mktemp -d)/citizen-vm"
bash deploy/google-cloud/citizen/prepare-vm.sh "$PROJECT" "$VM_BUNDLE" "$RELEASE_SHA"
```

```bash
set -euo pipefail
: "${PROJECT:?approved project ID}" "${BILLING_ACCOUNT:?approved billing account}" \
  "${STOP_UTC:?approved UTC stop time}"
[[ "$PROJECT" =~ ^civiscope-citizen-[a-z0-9]+(-[a-z0-9]+)*$ ]]
[[ "${#PROJECT}" -le 30 ]]
[[ -z "${PARENT_FLAG:-}" || "$PARENT_FLAG" =~ ^--(folder|organization)=[0-9]+$ ]]
REGION=europe-west9
ZONE=europe-west9-a
WEB=civiscope-citizen-web
VM=civiscope-citizen-api
NETWORK=civiscope-citizen
WEB_SUBNET=citizen-web
VM_SUBNET=citizen-vm
WEB_CIDR=10.82.12.0/26
VM_IP=10.82.13.2
API_HOST=api.citizen.internal
AUDIENCE="https://$API_HOST"
REGISTRY="$REGION-docker.pkg.dev/$PROJECT/citizen"
BACKUPS="$PROJECT-backups"
DISK=citizen-data
HOST_SA="citizen-vm@$PROJECT.iam.gserviceaccount.com"
LOOKUP_SA="citizen-lookup@$PROJECT.iam.gserviceaccount.com"
WEB_SA="citizen-web@$PROJECT.iam.gserviceaccount.com"
BUILD_SA="citizen-build@$PROJECT.iam.gserviceaccount.com"

gcloud projects create "$PROJECT" ${PARENT_FLAG:+"$PARENT_FLAG"} --name='Civiscope Citizen' \
  --labels=app=civiscope,environment=citizen
gcloud billing projects link "$PROJECT" --billing-account="$BILLING_ACCOUNT"
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
WEB_ORIGIN="https://$WEB-$PROJECT_NUMBER.$REGION.run.app"
AUTH_DOMAIN="$PROJECT.firebaseapp.com"

gcloud services enable --project="$PROJECT" compute.googleapis.com run.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com dns.googleapis.com \
  storage.googleapis.com secretmanager.googleapis.com firebase.googleapis.com \
  identitytoolkit.googleapis.com securetoken.googleapis.com iamcredentials.googleapis.com \
  iap.googleapis.com oslogin.googleapis.com logging.googleapis.com monitoring.googleapis.com

gcloud billing projects describe "$PROJECT" --format='yaml(billingEnabled,billingAccountName)'
```

In Billing → Budgets & alerts create a €25 gross custom-period budget covering provisioning through the approved stop date, with 50%, 75% and 100% alerts. Attach the two verified email notification channels. If continued operation is authorized, add the €80 monthly gross budget and a 100% forecast alert. Set a €5 Cloud Run monthly spend cap if available on this account and approved, with a plan for service interruption if it trips. Check billing reports daily before credits. At €18.75 event spend pause optional runs and review remaining hours. At €25 freeze admissions and have the on-call operator decide whether to keep serving or enter the shutdown procedure under the approved envelope. Review account-level free tier use and regional EUR SKUs before linking billing. Budget alerts can arrive after charges have accrued. [Budgets][budgets] · [Cloud Run billing][run-billing]

## Identity, network and storage

Approve this access map under B. Use the instance, repository, bucket, secret or service as the binding scope when supported.

| Identity | Access |
| --- | --- |
| Bootstrap operator | Time-limited project creation, billing association, service enablement and project IAM administration in the approved org/folder and billing account. Remove bootstrap access after setup. Keep the durable recovery access below. |
| Anas and Abdel Kader | `roles/iap.tunnelResourceAccessor` on this VM with destination port 22, `roles/compute.osAdminLogin` on the VM, and the project/instance read permissions needed by `gcloud compute ssh`. Review the VM `actAs` requirement for OS Login and scope it to `citizen-vm`. Recovery lead gets narrowly scoped backup generation read and disk restore/attach rights. An OS admin can use root and therefore can access the runtime credentials on the VM. |
| Deploy/build submitter | Time-limited Cloud Build submit/read, upload to the source staging bucket and `roles/iam.serviceAccountUser` on `citizen-build`. For deployment use the scoped Cloud Run and VM provisioning roles with `actAs` on only `citizen-web` and `citizen-vm` respectively. Record the human or release identity performing each action. |
| `citizen-build` | `roles/artifactregistry.writer` on citizen registry, `roles/storage.objectViewer` on the build inputs bucket and `roles/logging.logWriter` in the project for a `CLOUD_LOGGING_ONLY` build. It needs neither backup nor receipt secrets. |
| `citizen-vm` | `roles/artifactregistry.reader` on citizen registry, `roles/storage.objectCreator` and `roles/storage.objectViewer` on the backup bucket, `roles/secretmanager.secretAccessor` on the runtime secrets listed below, and `iam.serviceAccounts.getAccessToken` on `citizen-lookup`. Retain deletion and lifecycle administration with the approved human role. |
| `citizen-lookup` | Custom `CitizenLookup` on this project, containing `firebaseauth.users.get` only. The API receives its ten-minute Identity Toolkit access token from the VM-side timer. |
| `citizen-web` | `roles/secretmanager.secretAccessor` on the private CA trust PEM only. Its Google-signed workload ID token authenticates to the API by exact audience and numeric service account ID. Cloud Run pulls images via its platform service agent. |
| Named acceptance testers | `roles/run.invoker` on the candidate service, time-bounded or removed when testing ends. Google IAM controls entry to Cloud Run. Firebase identities and application grants control what happens inside. |
| Firebase configuration and revocation operator | Named human with scoped provider configuration access and a separate, time-bounded user-management authorization for the controlled Firebase revocation/disable test. Record the throwaway test UID privately. Run the test from a trusted session. The app runtime retains lookup-only permission. |

Confirm both operators can tunnel via IAP and verify the grants against both human and workload identities. Restrict service account key creation through organization policy if available. [IAP TCP forwarding][iap] · [User-managed Cloud Build account][build-account]

### Secrets and configuration

Pin versions in the deployment record. Use protected stdin/files for generation and import. Disable shell tracing. Keep secret values out of Git, CLOUDSDK debug logs, build arguments, instance metadata and screenshots.

| Name or path | Boundary and lifecycle |
| --- | --- |
| `citizen-receipt-signing-key` | One generated random value of at least 32 bytes in Secret Manager, fixed numeric version. Root on the VM loads it into mode-0600 API and worker env files. Both processes validate write-mode configuration. Retain the version through rollback and recovery so existing receipts and idempotency stay consistent. |
| `citizen-db-api`, `citizen-db-worker`, `citizen-db-read` | Distinct random SCRAM passwords in separate Secret Manager entries. VM identity can read these versions. Root materializes only the login needed by each service in the protected env directory. Keep a separate read-only and write profile. |
| `citizen-db-migrate`, `citizen-db-operator` | Distinct credentials accessible to approved operators only, with separate one-shot env files. Keep out of runtime mounts. The local PostgreSQL peer admin is reached through VM OS Admin Login. |
| `citizen-api-ca` | Public trust PEM stored by version and mounted only into the web service. Keep the CA private key and leaf key on the restricted VM disk with controlled recovery. Mount only the current leaf bundle into the API. Rotate leaf and CA with the overlap procedure below. Data disk snapshots include the protected operations directory and its secrets. Scope snapshot use as credential access. |
| `/run/civiscope-credentials/firebase.json` | Atomic short-lived lookup token projection, read-only mount to API only. Rotates every two minutes and expires after ten. Google credentials stay out of the database and worker. |
| Firebase web config and OAuth | The Firebase browser key, project ID, auth domain and approved origin are client-visible settings. Restrict the key and maintain the OAuth provider secret in Google/Firebase configuration. Pass the terms version to the web and API as configuration. [Firebase browser keys][firebase-keys] |

Build the saved profiles on the VM with mode `0600` under the mode-0700 operations directory. Only root handles runtime env files. Fetch the pinned Secret Manager version using the approved host access path over Private Google Access, validate the value without echoing it, and substitute a URL-encoded password into each SQL login's socket DSN. When a password rotates, update that login and its env file together while its service is stopped. Resume only after private readiness passes.

Create a custom `CitizenLookup` role from `deploy/google-cloud/hosted-auth/identity-reader-role.yaml`, with only `firebaseauth.users.get`. Bind it to `citizen-lookup` in the citizen project. Create a custom `CitizenMintLookup` role containing only `iam.serviceAccounts.getAccessToken` and bind the VM account to it **on the lookup account**. This allows the host to mint the ten-minute Identity Toolkit token. Store no workload key. Record the numeric `uniqueId` of the web account. [Validated identity pattern][identity-runbook]

```bash
for account in citizen-vm citizen-web citizen-lookup citizen-build; do
  gcloud iam service-accounts create "$account" --project="$PROJECT"
done
gcloud iam roles create CitizenLookup --project="$PROJECT" \
  --file=deploy/google-cloud/hosted-auth/identity-reader-role.yaml
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$LOOKUP_SA" \
  --role="projects/$PROJECT/roles/CitizenLookup"
gcloud iam roles create CitizenMintLookup --project="$PROJECT" \
  --title='Mint the citizen lookup token' --permissions=iam.serviceAccounts.getAccessToken --stage=GA
gcloud iam service-accounts add-iam-policy-binding "$LOOKUP_SA" --project="$PROJECT" \
  --member="serviceAccount:$HOST_SA" --role="projects/$PROJECT/roles/CitizenMintLookup"
WORKLOAD_SUBJECT=$(gcloud iam service-accounts describe "$WEB_SA" --project="$PROJECT" \
  --format='value(uniqueId)')

gcloud compute networks create "$NETWORK" --project="$PROJECT" --subnet-mode=custom
gcloud compute networks subnets create "$WEB_SUBNET" --project="$PROJECT" --region="$REGION" \
  --network="$NETWORK" --range="$WEB_CIDR"
gcloud compute networks subnets create "$VM_SUBNET" --project="$PROJECT" --region="$REGION" \
  --network="$NETWORK" --range=10.82.13.0/28 --enable-private-ip-google-access
gcloud compute firewall-rules create citizen-iap --project="$PROJECT" --network="$NETWORK" \
  --allow=tcp:22 --source-ranges=35.235.240.0/20 --target-tags=citizen-vm
gcloud compute firewall-rules create citizen-google-https --project="$PROJECT" --network="$NETWORK" \
  --direction=EGRESS --priority=900 --allow=tcp:443 --destination-ranges=199.36.153.8/30 \
  --target-tags=citizen-vm
gcloud compute firewall-rules create citizen-vm-egress-deny --project="$PROJECT" --network="$NETWORK" \
  --direction=EGRESS --priority=1000 --deny=all --destination-ranges=0.0.0.0/0 --target-tags=citizen-vm
gcloud dns managed-zones create citizen-private --project="$PROJECT" --dns-name=citizen.internal. \
  --description='Citizen private API' --visibility=private --networks="$NETWORK"
gcloud dns record-sets create "$API_HOST." --project="$PROJECT" --zone=citizen-private \
  --type=A --ttl=60 --rrdatas="$VM_IP"

gcloud artifacts repositories create citizen --project="$PROJECT" --location="$REGION" \
  --repository-format=docker --immutable-tags
gcloud artifacts repositories add-iam-policy-binding citizen --project="$PROJECT" --location="$REGION" \
  --member="serviceAccount:$HOST_SA" --role=roles/artifactregistry.reader
gcloud artifacts repositories add-iam-policy-binding citizen --project="$PROJECT" --location="$REGION" \
  --member="serviceAccount:$BUILD_SA" --role=roles/artifactregistry.writer
gcloud storage buckets create "gs://$BACKUPS" --project="$PROJECT" --location="$REGION" \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$BACKUPS" --project="$PROJECT" --versioning \
  --lifecycle-file="$VM_BUNDLE/citizen-backup-lifecycle.json"
for role in roles/storage.objectCreator roles/storage.objectViewer; do
  gcloud storage buckets add-iam-policy-binding "gs://$BACKUPS" --project="$PROJECT" \
    --member="serviceAccount:$HOST_SA" --role="$role"
done
```

The local helper emits the lifecycle file. Current backups expire after 30 days and noncurrent generations are eligible for deletion after one day. Record the bucket's soft-delete policy and its extra recovery days and storage cost. Keep the build staging bucket separate. Track registry size and retain the serving and prior known-good images and migration manifests.

Route `europe-west9-docker.pkg.dev`, `storage.googleapis.com` and `secretmanager.googleapis.com` through the Private Google Access VIP on the VM. Route `identitytoolkit.googleapis.com` and `www.googleapis.com` through the same VIP in the API namespace. The token refresh script already pins `iamcredentials.googleapis.com`. Use the verified hosts override or an equivalent private DNS configuration. The VM has no public IP or NAT. The API bridge denies metadata and restricts forwarded IPv4 egress to the required Google HTTPS path. Disable IPv6 on that bridge. The worker and database use `--network none` and a shared Unix socket. Permit private API ingress after the listener and boundary checks in the deployment section. [Private Google Access][private-google] · [Direct VPC egress][direct-vpc]

## Configure Firebase

1. In Firebase console, add Firebase to the new Google Cloud project and register one web app. Copy the public browser config. Keep base Firebase Authentication on Blaze. Prepare Email/Password and Google with the approved branding, support email and testing audience. Enable them for D and keep other providers disabled. Turn on one-account-per-email and email enumeration protection, and set the approved password policy. Keep the final web host and Firebase auth domain in Authorized Domains. Remove localhost and unused default hosts after verifying the two flows. Workspace and API registration switches control Civiscope enrollment. Only Firebase provider configuration controls Firebase signup. [Firebase plans][firebase-plans] · [Google sign-in][google-auth]
2. Restrict the web API key to HTTPS referrers on the canonical web origin and the Firebase auth helper origin if the popup trace requires it. Limit APIs to Identity Toolkit and Secure Token. Check it from both browser flows. Keep `authDomain` on `$PROJECT.firebaseapp.com` for this deployment. The app uses the Google popup, no browser provider linking. Configure OAuth redirects for that auth domain in the approved OAuth client and verify consent with an account outside the operators' organization.
3. Set the verification and reset templates' custom action URL to `$WEB_ORIGIN/account/action`. Firebase passes `mode` and `oobCode` to this route. It supports `verifyEmail` and `resetPassword`, removes the query in the browser, and rebuilds the signed-in session after verification. Use the Firebase sender for restricted testing if approved. Before inviting people we don't know, approve the managed sender and the keyed email policy, close/re-register cooldown and moderation readiness from #97. [Email action handler][email-handler] · [Custom sender][sender]
4. Before generating test links, apply a Cloud Logging sink exclusion to `_Default` for citizen-web request logs whose `httpRequest.requestUrl` contains `/account/action` with a query. Check any organization-level sinks and browser/edge telemetry for the same field. Keep application request logging disabled on that path. Use Cloud Run request metrics and metadata-free application outcomes. Verify the action page removes `oobCode`, uses `no-referrer` and carries no third-party scripts. Password reset responses are neutral for existing and absent accounts.
5. Test both sign-up paths from the venue's shared egress or an approved representative network. Base account creation limit is 100/hour/IP. The application also defaults to 60 registrations/hour globally. Plan staggered sign-ups and lead with Google sign-in. Request a temporary Firebase quota increase only after the volume and approval are recorded. [Firebase limits][firebase-limits]

```bash
gcloud logging sinks update _Default --project="$PROJECT" \
  --add-exclusion='name=citizen-action-queries,filter=resource.type="cloud_run_revision" AND resource.labels.service_name="civiscope-citizen-web" AND log_id("run.googleapis.com/requests") AND httpRequest.requestUrl=~"/account/action[?]"'
```

## Build and deploy the restricted candidate

### Build once and record digests

Use the approved `citizen-build` identity on the hosted runner with `options.logging: CLOUD_LOGGING_ONLY` and a short-retention private source staging bucket. Archive only the tracked `apps/api`, `apps/web`, Dockerfile and grants inputs of `RELEASE_SHA`. Extract using `umask 022` inside a private work directory so the container's non-root users can read the copied files. Save the `git rev-parse "$RELEASE_SHA^{tree}"` output, bundle checksums and the build log. Build `linux/amd64` from locked dependencies. The API Dockerfile pins Python already. Pin both Node `FROM` lines in the archived web Dockerfile to the reviewed `node:22-bookworm-slim@sha256:…` reference, and record the resulting Dockerfile checksum. Mirror the approved PostgreSQL `17.11-alpine` `linux/amd64` image to `$REGISTRY/postgres`. Record its upstream and copied digests. Use the API image for the worker and migrator.

```bash
# These are the Docker steps in the authorized build job.
docker build --platform=linux/amd64 --build-arg HOSTED_READER_BUILD_PROFILE=synthetic \
  -f deploy/google-cloud/reader.Dockerfile -t "$REGISTRY/web:$RELEASE_SHA" .
docker build --platform=linux/amd64 \
  -f deploy/google-cloud/integration/private-api.Dockerfile -t "$REGISTRY/api:$RELEASE_SHA" apps/api
docker push "$REGISTRY/web:$RELEASE_SHA"
docker push "$REGISTRY/api:$RELEASE_SHA"
gcloud artifacts docker images describe "$REGISTRY/web:$RELEASE_SHA" --project="$PROJECT" \
  --format='value(image_summary.fully_qualified_digest)'
gcloud artifacts docker images describe "$REGISTRY/api:$RELEASE_SHA" --project="$PROJECT" \
  --format='value(image_summary.fully_qualified_digest)'
```

The approval under C names `WEB_IMAGE`, `API_IMAGE` and `POSTGRES_IMAGE` by digest from this registry. Copy `hosted-runtime-grants.sql` from the same recorded SHA, together with its checksum. Smoke-test the built image for the nonce and exact Host policy, and the built API image for corpus loading, migrations and the worker entry point. Leave the citizen catalog unconfigured in the restricted candidate. [Reader build and catalog pins][catalog]

### Bring up the VM and migrate

Use the files from `prepare-vm.sh`. They retain the guarded disk mount, socket-only PostgreSQL, backup upload precondition, re-download checksum, isolated restore and daily `03:00 UTC` timer. The bucket and `citizen/` prefix are pinned to the new project. Markers include the object generation, PG version and Alembic revision. The verifier starts with a 512 MiB data tmpfs and a 768 MiB RAM limit. Measure its peak usage, and switch to a dedicated verification disk before a RAM-backed restore no longer fits. The boot script reinstalls the enabled services from the data disk because COS recreates `/etc` on reboot. Test the boot sequence with disposable release data. [Paris VM and backup][paris] · [COS filesystem][cos]

```bash
gcloud compute disks create "$DISK" --project="$PROJECT" --zone="$ZONE" \
  --size=20GB --type=pd-balanced
gcloud compute instances create "$VM" --project="$PROJECT" --zone="$ZONE" \
  --machine-type=e2-standard-2 --image-project=cos-cloud --image="$APPROVED_COS_IMAGE" \
  --boot-disk-size=10GB --boot-disk-type=pd-balanced --no-address \
  --subnet="$VM_SUBNET" --private-network-ip="$VM_IP" --tags=citizen-vm \
  --service-account="$HOST_SA" --scopes=cloud-platform \
  --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring \
  --deletion-protection --maintenance-policy=MIGRATE \
  --disk="name=$DISK,device-name=civiscope-data,mode=rw,boot=no,auto-delete=no" \
  --termination-time="$STOP_UTC" --instance-termination-action=STOP \
  --metadata="enable-oslogin=TRUE,civiscope-postgres-image=$POSTGRES_IMAGE,civiscope-backup-bucket=$BACKUPS" \
  --metadata-from-file="startup-script=$VM_BUNDLE/postgres-startup-citizen.sh,civiscope-backup-script=$VM_BUNDLE/backup-citizen.sh"
gcloud compute resource-policies create snapshot-schedule citizen-six-hourly \
  --project="$PROJECT" --region="$REGION" --hourly-schedule=6 --start-time=00:00 \
  --max-retention-days=7 --on-source-disk-delete=keep-auto-snapshots --storage-location="$REGION"
gcloud compute disks add-resource-policies "$DISK" --project="$PROJECT" --zone="$ZONE" \
  --resource-policies=citizen-six-hourly
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m
```

On the VM, use the bootstrap's root-owned `/mnt/disks/civiscope/operations` and `/var/lib/civiscope/docker` paths. Pull by digest using the host identity. Use `docker exec --user postgres civiscope-postgres psql -v ON_ERROR_STOP=1` for controlled role/cluster bootstrap. `citizen_migrate` owns the schema. Use the local peer cluster admin for applying the reviewed grant file, since it creates NOLOGIN roles and transfers definer ownership. `citizen_api` and `citizen_worker` are distinct logins in the existing `civiscope_runtime` group for this candidate. Review that confirmed scope under C. The worker gets no Google credential or listener. `citizen_read` and `citizen_operator` have their own grants. `civiscope_registrar` stays NOLOGIN. Revoke database CONNECT and TEMP from PUBLIC and add database-and-role-scoped SCRAM entries in `pg_hba.conf`. Keep owner credentials outside the service env files.

In the local `psql` session on the fresh VM, create the socket logins and set their passwords using `\password <role>`. Use generated values stored in the approved credential store.

```sql
CREATE ROLE citizen_migrate LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_operator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_read LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE civiscope OWNER TO citizen_migrate;
REVOKE CONNECT, TEMPORARY ON DATABASE civiscope FROM PUBLIC;
GRANT CONNECT ON DATABASE civiscope
  TO citizen_migrate, citizen_operator, citizen_api, citizen_read, citizen_worker;
```

Keep the `local civiscope <login> scram-sha-256` entries above `local all <login> reject` for those logins, then reload with `SELECT pg_reload_conf()`. Keep the `local all postgres peer` entry for cluster administration by the PostgreSQL OS user. Use `psql -X -v ON_ERROR_STOP=1` when loading the SQL.

Make `migrate.env` and `operator.env` root-readable only. Their `DATABASE_URL` uses `?host=/var/run/postgresql` and their own login. The operator env also sets `HOSTED_API_ENABLED=true`, `HOSTED_PARTICIPATION=open` and `HOSTED_IDENTITY_PROJECT_ID=$PROJECT`. Make the full SQL grants file available from the release bundle. Run once for a fresh database. On updates, verify the pre-migration backup, stop writes and the worker, and apply the migration and grants without running the one-time markers again.

```bash
root=/mnt/disks/civiscope/operations
socket=/run/civiscope-postgres
sudo env DOCKER_CONFIG=/var/lib/civiscope/docker docker pull "$API_IMAGE"
api_cli() {
  local env_file=$1
  shift
  sudo docker run --rm --network none --env-file "$root/$env_file" \
    --mount "type=bind,src=$socket,dst=/var/run/postgresql,readonly" "$API_IMAGE" "$@"
}
api_cli migrate.env -m alembic heads
api_cli migrate.env -m alembic upgrade head
api_cli migrate.env -m alembic current
sudo docker exec -i --user postgres civiscope-postgres psql -d civiscope -v ON_ERROR_STOP=1 \
  < hosted-runtime-grants.sql
sudo docker exec -i --user postgres civiscope-postgres psql -d civiscope -v ON_ERROR_STOP=1 <<'SQL'
GRANT civiscope_operator TO citizen_operator;
GRANT civiscope_runtime TO citizen_api, citizen_worker;
GRANT civiscope_read_only TO citizen_read;
SQL
api_cli operator.env -m civiscope_api.hosted.operator mark-hosted
api_cli operator.env -m civiscope_api.hosted.operator mark-open
api_cli operator.env -m civiscope_api.hosted.operator add-issuer --project "$PROJECT" --label citizen
```

Verify exactly one `alembic_version=0011_citizen_platform`, `database_environment=hosted`, `platform_mode=open` and the one active issuer `https://securetoken.google.com/$PROJECT`. Verify privileges as each actual login, including no role escalation, no ownership in services, revoked PUBLIC and read-only definer execution, required runtime functions and operator-only admin grants. Confirm the fresh cluster starts from the citizen data disk with no imported rehearsal database. Back up the initialized database before creating test records.

During D, bind approved admins using `api_cli operator.env -m civiscope_api.hosted.operator bind --subject "$VERIFIED_UID" --verified` after private proof of a recent sign-in in this project and before their self-registration. Take the principal UUID printed by the command and grant each approved permission with `grant-admin --principal "$PRINCIPAL" --permission "$PERMISSION"`. Available grants are `admin:accounts`, `admin:moderation`, `admin:investigations`, `admin:audit` and `admin:config`. Application admin grants do not confer Cloud IAM rights.

### Start the private API and worker

Copy the three generated identity scripts through IAP to a private operator inbox on the VM. With `sudo install`, place them root-owned and mode `0700` in `/mnt/disks/civiscope/operations/identity`. Run `sudo bash "$root/identity/install-identity.sh" "$LOOKUP_SA" "$VM_IP"`, then `sudo systemctl start civiscope-identity-refresh.service` and confirm the projection exists. This issues the citizen CA and leaf and enables the two-minute atomic refresh. Back up trust and signing material according to the approved key recovery policy and record expiry. Before the leaf expires, run `issue-private-tls.sh` with the identity directory, VM IP and `rotate`, validate the new SAN and restart the API. For CA rotation deploy overlapping web trust before changing the leaf chain. Pass the public CA PEM to Node with `NODE_EXTRA_CA_CERTS`. Only the API container reads the leaf key.

Create mode-0600 `api-read.env`, `api-write.env` and `worker.env` with distinct `DATABASE_URL` logins. Set `CHECKPOINT_ENVIRONMENT=hosted`, `HOSTED_API_ENABLED=true`, `HOSTED_PARTICIPATION=open`, `HOSTED_IDENTITY_PROJECT_ID=$PROJECT`, `HOSTED_WORKLOAD_AUDIENCE=$AUDIENCE` and `HOSTED_WORKLOAD_SUBJECT=$WORKLOAD_SUBJECT`. Set `HOSTED_TERMS_VERSION` to the same version sent to the web, matching the API's `^[A-Za-z0-9._-]{1,40}$` format. Keep `CHECKPOINT_ENABLED=false`, `DEVELOPMENT_IDENTITY_ENABLED=false` and `LIVE_PILOT_ENABLED=false`. Write the worker and write-mode API files with a fixed `RECEIPT_SIGNING_KEY` from Secret Manager. Keep the same receipt key across restarts and restores.

```dotenv
HOSTED_ACCESS_MODE=read_write
HOSTED_RELEASE_STAGE=rehearsal
HOSTED_SOURCE_PROFILES=["citizen-fixture"]
HOSTED_FIXTURE_COLLECTION=true
HOSTED_REGISTRATION_ENABLED=false
HOSTED_MAX_PENDING_JOBS=8
HOSTED_MAX_PENDING_JOBS_PER_INVESTIGATION=2
HOSTED_ACTIVE_REPORTS_PER_PRINCIPAL=1
HOSTED_REGISTRATIONS_PER_HOUR=60
HOSTED_OPEN_INVESTIGATIONS_PER_HOUR=20
HOSTED_OPEN_COMMENTS_PER_HOUR=300
HOSTED_MAX_SESSION_AGE_SECONDS=2592000
RETRIEVAL_MODE=bm25
RETRIEVAL_PASSAGE_FILTER=none
```

`HOSTED_RELEASE_STAGE=rehearsal` is the integrated code's required flag for local fixture collection. Participation stays `open` with its own environment markers, Firebase issuer, database and routes. Begin C with `api-read.env` using `HOSTED_ACCESS_MODE=read_only`, `HOSTED_SOURCE_PROFILES=[]`, `HOSTED_FIXTURE_COLLECTION=false`, `HOSTED_REGISTRATION_ENABLED=false` and the `citizen_read` login. Both `closed` and `read_only` refuse collection. The read-only profile also refuses admin routes and mutations. Use it for the initial revision and rollback.

The generated systemd units apply these settings. `citizen-api-network.sh` sets the fixed bridge and denies metadata plus non-Google egress before each API start. The worker uses its own network namespace and SQL login. Each unit checks PostgreSQL before start and restarts a failed process with a start-rate limit.

| Service | Launch configuration |
| --- | --- |
| API | `$API_IMAGE` with Uvicorn, publish `$VM_IP:8443:8443` only, 768 MiB and 1 CPU. Mount the socket and the identity token directory read-only. Mount the resolved leaf directory at `/tls/current` read-only. Limit Uvicorn concurrency to 24 and verify timeouts under slow auth. |
| Worker | `$API_IMAGE -m civiscope_api.worker` without `--once`, `--network none`, no port, 2 GiB and 1.5 CPU, read-only socket mount and private writable tmpfs. One process claims one job at a time. The packaged corpus server binds inside the worker to loopback. Mount neither TLS keys nor the identity projection. |
| PostgreSQL | `$POSTGRES_IMAGE` on the mounted data disk, `--network none`, private Unix socket, 24 connections, 1 GiB cap initially. |

From the private operator inbox on the VM, confirm `API_IMAGE` is the exact recorded digest already present on this host. Install the units and network guard.

```bash
sudo install -m 0700 citizen-api-network.sh "$root/citizen-api-network.sh"
sudo install -m 0644 civiscope-citizen-{api,worker}.service "$root/"
sudo install -m 0644 civiscope-citizen-{api,worker}.service /etc/systemd/system/
printf 'API_IMAGE=%s\n' "$API_IMAGE" | sudo sh -c 'umask 077; cat > "$1"' sh "$root/images.env"
sudo install -m 0600 "$root/api-read.env" "$root/api.env"
sudo systemctl daemon-reload
sudo systemctl start civiscope-citizen-api
sudo systemctl is-active civiscope-citizen-api
sudo curl --fail --silent --show-error --max-time 5 --cacert "$root/identity/ca/cert.pem" \
  --resolve "$API_HOST:8443:$VM_IP" "https://$API_HOST:8443/ready"
sudo touch "$root/api.active"
sudo docker stats --no-stream
```

Verify `worker.active` is absent and the worker is inactive. Run one controlled worker restart and one VM reboot after D opens fixture writes. Record queue lease recovery and boot ordering from journals. Keep the queue, versions and receipts in PostgreSQL throughout. For a sustained stop, remove the relevant `.active` file before stopping its service so a boot honors the hold. Restore the file only after restarting and checking that service.

```bash
gcloud compute firewall-rules create citizen-private-api --project="$PROJECT" --network="$NETWORK" \
  --allow=tcp:8443 --source-ranges="$WEB_CIDR" --target-tags=citizen-vm
```

Restrict other deployment identities from attaching to the web subnet. Verify actual Cloud Run source and destination from its candidate requests. The API also requires a Google-signed workload token for `$AUDIENCE` with subject `$WORKLOAD_SUBJECT`, independently of the Firebase ID token.

### Start the HTTPS web service

Set `citizen-web.yaml` as follows, with the approved actual values substituted. Start with `false` for the write switch. Pass the CA PEM by verified secret version mounted at `/var/run/citizen-ca/ca.pem`. Use a canonical hostname for acceptance because the strict Host policy rejects tag and alternate URLs on this configuration.

```yaml
HOSTED_CITIZEN_ENABLED: "true"
HOSTED_WORKSPACE_ENABLED: "false"
HOSTED_WORKSPACE_WRITES_ENABLED: "false"
HOSTED_PUBLIC_REQUESTS_ENABLED: "false"
HOSTED_WEB_ORIGIN: "<WEB_ORIGIN>"
HOSTED_SYNTHETIC_ORIGIN: "<WEB_ORIGIN>"
HOSTED_READ_ONLY_ORIGIN: "<existing distinct public reader origin>"
HOSTED_PRIVATE_API_ORIGIN: "https://api.citizen.internal:8443"
HOSTED_WORKLOAD_AUDIENCE: "https://api.citizen.internal"
HOSTED_FIREBASE_WEB_API_KEY: "<restricted browser key>"
HOSTED_FIREBASE_AUTH_DOMAIN: "<AUTH_DOMAIN>"
HOSTED_FIREBASE_PROJECT_ID: "<PROJECT>"
HOSTED_CITIZEN_TERMS_VERSION: "<TERMS_VERSION>"
HOSTED_SYNTHETIC_AUTH_ORIGINS: '<exact JSON connect/script/frame policy>'
NODE_EXTRA_CA_CERTS: "/var/run/citizen-ca/ca.pem"
```

Start `HOSTED_SYNTHETIC_AUTH_ORIGINS` with `frame` equal to `https://$AUTH_DOMAIN`, `script` containing `https://apis.google.com`, and `connect` containing `https://identitytoolkit.googleapis.com`, `https://securetoken.googleapis.com` and `https://$AUTH_DOMAIN`. Confirm the exact required origins with a sanitized browser trace. Verify `HOSTED_NONCE_BUILD` is pinned by the synthetic build profile and leave emulator and local identity settings unset.

```bash
gcloud run deploy "$WEB" --project="$PROJECT" --region="$REGION" --image="$WEB_IMAGE" \
  --service-account="$WEB_SA" --ingress=all --invoker-iam-check --no-allow-unauthenticated \
  --network="$NETWORK" --subnet="$WEB_SUBNET" --network-tags=citizen-web \
  --vpc-egress=private-ranges-only --port=8080 --cpu=1 --memory=512Mi --cpu-throttling \
  --min=0 --max=2 --concurrency=8 --timeout=15s --env-vars-file=citizen-web.yaml \
  --set-secrets="/var/run/citizen-ca/ca.pem=citizen-api-ca:$CA_VERSION"
gcloud run services describe "$WEB" --project="$PROJECT" --region="$REGION" \
  --format='yaml(status.url,status.traffic)'
```

Confirm the canonical deterministic URL works and grant `roles/run.invoker` on this service to the named testers only. For live browser acceptance use the canonical URL and inject the tester's short-lived Google identity token as `X-Serverless-Authorization` only on requests to that exact origin, including direct link navigation. Keep `Authorization` for the app's Firebase token. Use a dedicated browser context with no unredacted traces, and take care when a redirect would cross origins. Capture the initial read-only revision for rollback. [Cloud Run URLs][run-urls] · [Developer authentication][run-auth] · [Service authentication][run-service-auth]

The inherited web `/readyz` checks for a catalog file. Use the app's `/healthz` for its internal web liveness and verify citizen readiness through the canonical app and the private API `/ready`. A citizen deployment with no configured public catalog can legitimately return `503` from web `/readyz`.

## Restricted infrastructure smoke

Run under C with API read-only, registration off, web writes off and the worker inactive. Record the exact Cloud Run revision, VM image, API image, role map, issuer entry, grants checksum and backup generation.

| Probe | Expected result |
| --- | --- |
| Cloud Run IAM | Anonymous and an unlisted Google principal receive an edge `401` or `403`. Both designated operators can sign in with Google IAM and reach `/healthz` and `/login` on the canonical hostname. The candidate service policy has no public invoker. |
| Web configuration | `/healthz` is `200`. Canonical `/login` and `/account/action` return `200`, unique CSP nonces, `no-referrer` and `no-store`. Alternate host application routes fail closed. `/api/workspace/me` with no Firebase bearer is `401`. `POST /api/workspace/me/registration` with workspace writes off is `404`. `/readyz` may be `503` until there is a catalog. |
| Private service | Through IAP, verify private `/ready` with the CA and exact SAN, `200` and `read_only`. Direct API `GET /me` with no workload credential is `403`. From Cloud Run use an approved negative canary with a dummy bearer that passes the proxy's syntax gate and fails API verification. The expected `401` confirms the proxy reached the API with its workload credential. A generic `503` fails the smoke. Confirm VM IP/routes, no public listener or TCP PostgreSQL, and the API container's metadata deny. |
| VM dependencies | Registry pull by digests, active socket DB, private DNS/TLS, host lookup-token mint and refresh, protected secret and timer permissions. Verify the API can reach its certificate and lookup endpoints only through the approved Google route. Both IAP operators can reach the VM. |
| Backups and operations | Run the on-demand backup against initialized `0011`, verify the dump and marker by generation and check the next snapshot schedule. Test both operators receive a notification. Ensure registration and worker job processing are still closed and the tested initial web revision serves the canonical host. |

For these HTTP checks, keep the operator's Google ID token out of command arguments and report status codes only.

```bash
curl --silent --output /dev/null --write-out '%{http_code}\n' "$WEB_ORIGIN/healthz"
{
  printf 'header = "X-Serverless-Authorization: Bearer %s"\n' "$(gcloud auth print-identity-token)"
} | curl --config - --silent --show-error --output /dev/null --write-out '%{http_code}\n' \
  "$WEB_ORIGIN/healthz"
```

## Hosted acceptance and go/no-go

After D approval, keep IAM invoker restriction in place and enable the two approved Firebase providers. Set `HOSTED_REGISTRATION_ENABLED=true` in the protected API write profile for the test window. Confirm terms on both sides. Start the worker with its separate env file and the pinned API digest. Route the canonical origin to the write-enabled web revision only after `/ready` shows `read_write` and the worker is active. Record both the initial and write-enabled revisions. Reject a P0 configuration with a live source profile, Firebase emulator vars or an anonymous invoker.

```bash
# On the VM under D, after preparing the protected profile.
sudo install -m 0600 "$root/api-write.env" "$root/api.env"
sudo systemctl restart civiscope-citizen-api
sudo curl --fail --silent --show-error --cacert "$root/identity/ca/cert.pem" \
  --resolve "$API_HOST:8443:$VM_IP" "https://$API_HOST:8443/ready"
sudo systemctl start civiscope-citizen-worker
sudo systemctl is-active civiscope-citizen-worker
sudo touch "$root/worker.active"

# From the approved release session.
gcloud run services update "$WEB" --project="$PROJECT" --region="$REGION" \
  --invoker-iam-check --update-env-vars=HOSTED_WORKSPACE_WRITES_ENABLED=true
CANDIDATE_REVISION=$(gcloud run services describe "$WEB" --project="$PROJECT" --region="$REGION" \
  --format='value(status.latestReadyRevisionName)')
gcloud run services update-traffic "$WEB" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$CANDIDATE_REVISION=100"
```

| Check | Evidence required |
| --- | --- |
| Network and identities | Preserve C's boundaries with writes on. Wrong Origin must be `403`. Wrong Firebase project, unverified/disabled account and unsigned emulator bearer fail closed. Confirm failed lookup/credential refresh yields bounded failure and service recovers. Restore the timer promptly after the authorized test. |
| Firebase sign-in and privacy | Verify password registration, Google popup registration, signed-in `/dashboard`, sign-out and reload persistence. Test linked-provider rules and account closure with a recent sign-in. Operator-bound admin `GET /me` with null locale works. Verify CSP and no-store, and that no token, UID, notes or action code is retained in unintended responses or logs. |
| Real email delivery | Receive verification and password reset mail in approved representative inboxes with the intended sender and English/French configuration. Record mailbox class, send/delivery UTC, inbox/spam, clicked canonical hostname, and result. Complete verify and reset in separate browser tabs, confirm code removal, test expired/reused link handling, and test neutral recovery responses for a missing and existing account. Check the sink exclusion with a harmless marker and verify actual Cloud Logging/export sinks retain no links or codes. |
| Civiscope session cut, RC-1 | Keep a pre-cut session in browser A. In browser B, call `POST /me/sessions/revoke` for that same citizen, then repeat using the authorized admin cut on a test citizen. Force A to refresh with `getIdToken(true)` after the cut. For both password and Google, require newer `iat`, unchanged pre-cut `auth_time`, and `401 Valid sign-in required` on `GET /me` and an authenticated write using that refreshed token. Fresh sign-in after the cut's whole-second boundary must succeed. Record timestamps/statuses only. If refreshed pre-cut credentials can still act, stop and return to read-only. |
| Firebase provider-side revocation | Separately, with a fresh disposable Firebase session, have the authorized Firebase operator revoke the test user's refresh tokens. After the provider cutoff propagates, verify old refresh credentials fail, the API rejects a pre-cut ID token even while it is unexpired, and a fresh sign-in succeeds. Check a disabled user is rejected and test that a password reset invalidates the previous refresh session. This exercises the live provider lookup and cutoff, while RC-1 exercises Civiscope's DB cutoff. [Firebase session controls][firebase-sessions] |
| Citizen workflow | Two citizens and an unrelated third account. Create a case and replay the same idempotency key. Confirm one job, private owner receipt, exact evidence spans and version history after worker processing. Contribute as another citizen, correct a machine suggestion with non-authoritative and disputed labels, check self-review denial and observed-relationship protection, follow/comment/retract and read own activity. Anonymous community reads and wrong-owner receipts fail. Confirm quotas under concurrent writes, including `429` and `Retry-After`. |
| Moderation | Non-admin denied on every admin route. Exercise suspend/lift, hide/restore, lock/unlock, owner or eligible citizen action discovery, stale/foreign target denial and dispute decisions. Visible withdrawal dispute is `422 Withdrawal corrections cannot be disputed`, its flag succeeds, and resolved request replay returns the immutable creation status while GET shows the resolution. Verify operator-only grants, protected admin accounts, recent-auth limits and read-only rollback. |
| Worker and capacity | Queue a create plus contribution and verify reassembly with multiple artifact versions. Restart during a claim and prove lease recovery and one effective publication. Reboot the VM and verify both enabled services, the socket, metadata block and timers return unaided. Measure CPU, queue age, latency, peak RSS, disk and OOMs during fixture processing and backup. Require zero OOM and at least 1 GiB host RAM headroom. Target backlog drained in two minutes at the approved load. Record actual times rather than sizing from the emulator. |
| Recovery | Restore a verified backup with actual citizen case data from the candidate into an isolated replacement. Verify issuer, handles, roles, receipt replay, job states, versions and evidence. Measure elapsed recovery and age of the newest recovered data. Test a worker restart and a frontend revision rollback with fixture writes paused. |
| Operational readiness | Both operators connect over IAP and can pause access, receive alerts and recover the backup. Check venue sign-up capacity, the approved spend envelope and expiry/stop date. Record SHA, digests, Cloud Run revision, DB revision, backup generation and independent reviewer verdict. |

Before ending the window, pause new activity and registration, disable workspace writes by returning traffic to the recorded C revision, then drain or contain jobs as appropriate. Take a verified backup and return the API to `api-read.env` with `worker.active` removed. Remove the temporary provider-revocation authorization and expired tester access according to B. Confirm anonymous edge denial and record the hosted verdict. A failed RC-1, ineffective privacy control, failed recovery, unsafe grant, unknown migration head or missing approval is a no-go. Retain the read-only candidate while the operator and reviewer resolve the finding.

## Backup, recovery and rollback

- **Back up.** Run `sudo systemctl start civiscope-backup.service` before schema changes on a used database, before enabling hosted writes and at the end of testing. Require a matching dump and `.verified.json`, checksum, GCS generation and successful full archive restore. `pg_dump -Fc --no-owner --no-acl` archives data/schema, so keep the versioned grants, role creation inputs and key versions with the release manifest. Use the snapshots as a crash-consistent alternative and verify PostgreSQL replay. Keep daily dumps 30 days and snapshots seven days. The proposed targets are six hours of data loss with a healthy snapshot, 24 hours from the daily dump and two hours measured recovery time. Check actual backup/snapshot ages, including schedule delays, before recording that a target passed.
- **Contain.** Keep IAM invoker access required. Use admin pauses for registration and affected actions, then route web traffic to the recorded C revision. If confidentiality or integrity is in doubt, stop the API listener (remove `api.active` before stopping for a sustained hold). On planned data-safe maintenance, use the tested read-only profile. Drain and stop the worker when healthy. Stop immediately and preserve leases and disk if processing corrupts state.
- **Roll back code.** The first-candidate rollback is the restricted C revision paired with `api-read.env` and a stopped worker. For future releases revert API and worker digests together only after confirming compatibility with the current schema, artifact data and receipt key. Start the API, verify readiness and restart the worker only after data checks and approval. Keep admission closed through verification.
- **Recover data.** Quarantine the source disk/DB and preserve current evidence with a forensic snapshot or dump. Restore the pinned snapshot to a new disk, or create an isolated PG17 instance and download the exact verified GCS object generation. Check SHA-256, recreate the login roles and DB/socket access, then run `pg_restore --exit-on-error --no-owner --no-acl --role=citizen_migrate -d civiscope` as the local peer cluster admin into an empty DB owned by `citizen_migrate`. Apply the matching versioned grants as peer admin so the four definer functions transfer to `civiscope_registrar` and the migration owner retains ownership of other deployed objects. Restore the original receipt key and issuer configuration. Restored markers come from the dump or snapshot. Check case data and auth as in acceptance, record which writes after the recovery point need reconciliation, and obtain incident approval before switching the API/worker socket to the replacement. Keep writes closed through the switch. A database restore can rewind suspension, retirement and session cuts, so reconcile authority state and cut affected sessions before reopening.
- **Stop for the event.** Close admission ahead of `STOP_UTC`, drain, verify the last backup, then stop worker, API and PostgreSQL cleanly. Set Cloud Run min instances to zero and restore the invoker check. The VM termination time is a backstop. Verify VM stopped, app restricted, and snapshot/disk/registry retention still within the approved budget. Continued operation needs the recorded continuation decision.

```bash
# From the release session, restore the recorded C revision with the invoker check on.
gcloud run services update "$WEB" --project="$PROJECT" --region="$REGION" --invoker-iam-check --min=0
gcloud run services update-traffic "$WEB" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$PREFLIGHT_WEB_REVISION=100"
```

```bash
# From the VM after jobs settle, or immediately if the worker is suspect.
sudo rm -f "$root/worker.active"
sudo systemctl stop civiscope-citizen-worker
sudo install -m 0600 "$root/api-read.env" "$root/api.env"
sudo systemctl restart civiscope-citizen-api
sudo curl --fail --silent --show-error --cacert "$root/identity/ca/cert.pem" \
  --resolve "$API_HOST:8443:$VM_IP" "https://$API_HOST:8443/ready"
sudo systemctl start civiscope-backup.service
```

```bash
# On the VM after the approved test window closes and work has drained.
sudo rm -f "$root/api.active" "$root/worker.active"
sudo systemctl stop civiscope-citizen-api civiscope-citizen-worker civiscope-backup.timer
sudo systemctl start civiscope-backup.service
# Verify the final generation and marker before stopping PostgreSQL.
sudo systemctl stop civiscope-identity-refresh.timer
sudo docker stop --time 90 civiscope-postgres

# From the release session after the VM operator confirms final backup and graceful shutdown.
gcloud compute instances stop "$VM" --project="$PROJECT" --zone="$ZONE"
```

For snapshot recovery, create a new disk with `gcloud compute disks create "$RECOVERY_DISK" --project="$PROJECT" --zone="$ZONE" --source-snapshot="$VERIFIED_SNAPSHOT" --type=pd-balanced`. Attach it only to the isolated recovery VM under device name `civiscope-data`. For archive recovery, download with `gcloud storage cp "gs://$BACKUPS/citizen/$BACKUP_NAME.dump#$BACKUP_GENERATION" "$LOCAL_DUMP" --project="$PROJECT"` as the recovery operator. Use private scratch storage with mode `0600` and remove the copy after verification under the retention policy.

Monitor edge 5xx and p95 latency, API lookup/credential refresh failures, host memory/disk and oldest pending job. Alert both operators for OOM, under 1 GiB RAM headroom, data disk above 75%, pending jobs older than two minutes during writes, verification older than 26 hours, a missing snapshot run, and TLS expiry within seven days. Use named-invoker uptime checks, or a bounded VM-side check for private API, worker and DB signals. Use metadata-free logs and metrics.

## Capacity and planning cost

| Resource | Restricted candidate inventory |
| --- | --- |
| Project and identity | One dedicated Firebase/GCP project and web Auth app, four workload service accounts and two scoped custom roles. Named operators and testers use individual Google principals. |
| Network | One custom VPC, two dedicated subnets, private DNS record, IAP SSH ingress, Cloud Run-to-API listener ingress and a private Google HTTPS egress rule. |
| Web | One Cloud Run service, `europe-west9`, 1 vCPU, 512 MiB, min 0, max 2, concurrency 8 and 15 s timeout. Keep the invoker check enabled. |
| Compute and database | One Shielded COS `e2-standard-2` in `europe-west9-a`, 10 GiB boot and 20 GiB data disk. One private API, one BM25 worker, socket-only PostgreSQL 17, plus time-limited scratch capacity for the recovery drill. |
| Storage and operations | One local-to-project Docker repository, private build staging bucket, versioned backup bucket, disk snapshot schedule, named Secret Manager entries, logging exclusions, monitoring and budget alerts. |

Estimate as of 28 November 2026. Paris on-demand Linux, 30 GiB balanced PD, one worker, request-billed web with min 0, up to 100,000 requests and 10 GiB edge transfer, 10 GiB stored backups, 20 GiB incremental snapshots and 5 GiB registry. Estimate one hosted build and one time-limited recovery drill. These USD allowances assume no credits and exclude tax. Confirm the billing-account EUR SKUs and recovery scratch estimate under A. [Google Cloud calculator][calculator]

| Item | Monthly USD | Basis |
| --- | ---: | --- |
| VM | ~57 | Paris `e2-standard-2`, about $0.078/hour, 2 vCPU and 8 GiB. The 4 GiB size would save about $28/month and needs a separate measured load decision. |
| Persistent disks | ~3.50 | 30 GiB at about $0.116/GiB-month. |
| Backups, snapshots, registry | ~2–5 | Depends on compression, unique changed blocks, soft-delete and retained digests. |
| Cloud Run, transfer, logs, secrets and builds | ~0–10 | Low-volume allowance. Check shared free-tier headroom, idle min instances, logging volume and build minutes. |
| Firebase Auth | ~0 | Base Firebase Auth, password and Google only, subject to published quotas. No Identity Platform upgrade in this estimate. |
| Total | **~$63–76/month** | **~$7–12 for 72 hours**, or **~$15–22 for seven days**, plus continuing storage after stop. The VM alone is about $5.62 for 72 hours or $13.10 for seven days at $0.078/hour. |

The single zonal VM can interrupt API, worker and database together. The 8 GiB shape leaves room for the 768 MiB API, 2 GiB worker, 1 GiB DB and 768 MiB backup verifier alongside the host. Cloud Run max 2 × concurrency 8 bounds web concurrency below the 24-connection database cap and API concurrency limit. Use one worker and the fixed queue limits. Check cold-start and Direct VPC behavior at min 0 before considering reserved capacity. The estimate uses Private Google Access and Direct VPC egress without a NAT, public VM address or external load balancer. Storage continues to bill after the VM stops. [Compute prices][compute-prices] · [Cloud Run prices][run-prices] · [Storage prices][storage-prices] · [Registry prices][registry-prices] · [Firebase prices][firebase-prices]

[contract]: https://github.com/AnasAEA/civiscope/blob/cd7d16bb81d1174b76cdc1ad4a7fed5d8909e3dd/docs/architecture/citizen-platform.md
[proposal]: https://github.com/AnasAEA/civiscope/pull/97
[coordination]: https://github.com/AnasAEA/civiscope/issues/98
[abdel]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7230172270
[operator-decision]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7236255515
[backend]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7229875871
[frontend]: https://github.com/AnasAEA/civiscope/commit/99b98858612bef94dde0d23dae0cbd22eb57a77c
[frontend-ci]: https://github.com/AnasAEA/civiscope/actions/runs/46082301939
[frontend-followup]: https://github.com/AnasAEA/civiscope/pull/100#issuecomment-7236272095
[browser]: https://github.com/AnasAEA/civiscope/pull/100#issuecomment-7230472865
[manifest-fix]: https://github.com/AnasAEA/civiscope/pull/109
[paris]: https://github.com/AnasAEA/civiscope/blob/32ecd2d7bae0369a2e52636016028ed5c373277d/deploy/google-cloud/integration/README.md
[cos]: https://docs.cloud.google.com/container-optimized-os/docs/concepts/disks-and-filesystem
[identity-runbook]: https://github.com/AnasAEA/civiscope/blob/32ecd2d7bae0369a2e52636016028ed5c373277d/deploy/google-cloud/hosted-auth/README.md
[catalog]: https://github.com/AnasAEA/civiscope/blob/32ecd2d7bae0369a2e52636016028ed5c373277d/deploy/google-cloud/integration/CATALOG-INTEGRITY.md
[budgets]: https://docs.cloud.google.com/billing/docs/how-to/budgets
[run-billing]: https://docs.cloud.google.com/run/docs/configuring/billing-settings
[private-google]: https://docs.cloud.google.com/vpc/docs/configure-private-google-access
[direct-vpc]: https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc
[iap]: https://docs.cloud.google.com/iap/docs/using-tcp-forwarding
[build-account]: https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts
[firebase-plans]: https://firebase.google.com/docs/projects/billing/firebase-pricing-plans
[firebase-keys]: https://firebase.google.com/docs/projects/api-keys
[firebase-sessions]: https://firebase.google.com/docs/auth/admin/manage-sessions
[google-auth]: https://firebase.google.com/docs/auth/web/google-signin
[email-handler]: https://firebase.google.com/docs/auth/custom-email-handler
[sender]: https://firebase.google.com/docs/auth/email-custom-domain
[firebase-limits]: https://firebase.google.com/docs/auth/limits
[run-urls]: https://docs.cloud.google.com/run/docs/triggering/https-request
[run-auth]: https://docs.cloud.google.com/run/docs/authenticating/developers
[run-service-auth]: https://docs.cloud.google.com/run/docs/authenticating/service-to-service
[calculator]: https://cloud.google.com/products/calculator
[compute-prices]: https://cloud.google.com/products/compute/pricing/general-purpose
[run-prices]: https://cloud.google.com/run/pricing
[storage-prices]: https://cloud.google.com/storage/pricing
[registry-prices]: https://cloud.google.com/artifact-registry/pricing
[firebase-prices]: https://firebase.google.com/pricing
