# Citizen platform deployment runbook

The citizen platform runs in its own Firebase and Google Cloud project in Paris. Cloud Run serves the website over public HTTPS. Firebase authenticates browser users, and the application authorizes citizen and administrative operations. The API uses a private listener, and the worker and PostgreSQL run on the same private VM. The worker processes the packaged citizen fixture corpus. The first deployment starts with registration and writes closed. For the hackathon, sign-in is Google only from D1: email/password onboarding and account email are deferred until after the event. [Architecture and scope](citizen-platform.md)

## Release inputs

The citizen service is integrated on `feat/citizen-platform` and not deployed. Nothing is provisioned. This runbook is part of the release tree, so it can't name its own commit. The deployment record names the release SHA and tree at gate C.

### Current release inputs

| Input | Source and gate |
| --- | --- |
| Contract and coordination | The three citizen platform pages in this tree ([design](citizen-platform.md), [API](citizen-platform-api.md), [implementation](citizen-platform-implementation.md)) and [#98][coordination]. The backend includes amendment 16's withdrawal and replay rules. |
| Backend | [#101, #105, #104 and #103][backend], integrated at `f772358698788ea0650146c651ecc23855cf23a8`. Alembic has one head, `0011_citizen_platform`, after `0010_public_request_refs`. Abdel Kader confirmed the portal contributes no migration. |
| Frontend | #100, squash-merged at `1ff1c45`, the tree `dd8d2ccf46582cb81b81cdd2b3b379c70471f0b7` of `358a3c6`. I accepted that head ([review][frontend-acceptance]) with CI run `46152042771` green. |
| Manifest fix | [#109][manifest-fix], accepted by G together with the two tests that go through `finish()`. |
| This runbook | #110, integrated at `19b290a`. |
| Release SHA | The candidate head that goes to main. Before any cloud build: green CI on that SHA, Abdel's database verification, H's acceptance of the complete integration, and `local-preflight.sh` again on that exact SHA. |

### Historical preflight baseline, 28 November

The local preflight below and E's acceptance of this runbook (#110, 7237415345) ran on this source, before the final #100 and #109 were integrated. These pins record what was tested. They are not release inputs, and nothing is built from them.

| Input | Pin at the time |
| --- | --- |
| Combined application source | [`99b98858612bef94dde0d23dae0cbd22eb57a77c`][frontend], tree `5f8edb5bc6c65914250c26dff47abb7e458e23eb`, with the backend `f772358` as ancestor. The paths `apps/api`, `deploy` and `.github` matched `f772358`. CI run `46082301939` completed 4/4. [CI][frontend-ci] |
| Browser acceptance | Reported Playwright Chromium against `next start hosted`, the real API, disposable PostgreSQL 17 and the official Firebase Auth Emulator. It exercised account flows, correction/withdrawal, stale targets, dispute discovery, admin and replay. Local application validation, not a CI gate. [Report][browser] |
| Independent system review then | H rejected `99b9885` for remaining production UI and navigation gaps. F's follow-up `86aa79da17ef6fbfb9a240a8882dcbac1b8252f5` passed CI `46124054090` and C's contract check. [System verdict][system-review] · [Follow-up contract review][frontend-followup]. The final frontend acceptance is I's at `358a3c6`, above. |

Since `99b9885` the release inputs changed: the API source by #109 only (`checkpoint_store.py`), the web app in 10 non-test files (#100's remediation after H's review), and `reader.Dockerfile`, which now copies the IBM Plex OFL notice into the runtime image at `/srv/licenses/IBM-Plex-OFL.txt`.

[Abdel Kader][abdel] is designated as the second infrastructure operator. Anas owns cloud authorization and both operators confirm their Google principals and recovery availability privately. Abdel owns the disposable final-candidate migration, downgrade guard, grants and database verification. The handoff is to agree who runs the first IAP and restore drill, and who takes over when the lead is unavailable. The IAM bindings and activities that incur spend still need approval. [Operator decision and database handoff][operator-decision]

#109 makes the reassembly manifest check independent of JSONB key order, and it is in the release candidate. The historical preflight ran without it, and its six-artifact reassembly passed because every artifact version ID has the same length. The preflight's create, two contributions and reassembly run again on the release SHA and once more hosted in D. A change to the ID format or source fixtures needs that check again. [Manifest fix][manifest-fix]

## Approval checklist

The deployment record starts with every box open. Record approver, UTC timestamp, exact inputs and evidence for each gate. Keep the project ID, source SHA, image digests, generation numbers and credential **version IDs** in the record. Keep secret values and user tokens in their approved stores.

- [ ] **A. Provision, spend and configure.** Approve the unused `civiscope-citizen-*` project ID, org/folder, EUR billing account and linking it, Firebase Blaze, Paris `europe-west9-a` and the resource sizes below. Approve the €25 gross event-period alert budget, recipients, the exact `STOP_UTC` and the duration of live testing. Record a separate decision for the optional €5 Cloud Run enforcement cap or €80 monthly budget for continued use. Budget alerts are informational. Approve the time-bounded build job, registry and build staging bucket under this spend gate.
- [ ] **B. Grant scoped access and configure providers.** Confirm both infrastructure operators and recovery lead, approved bootstrap/build/deploy and runtime identities, exact IAM grants. Approve the canonical `run.app` origin, Google OAuth branding/support owner and testing audience, password policy, allowed domains, Firebase sender and templates, terms/privacy versions, and the configured Auth browser key restrictions. Approve the named Firebase operator, the default-deny user creation setting, test account seeding and the controlled revocation test. If the setting is unavailable on base Auth, separately approve the Identity Platform upgrade and its pricing before C. Confirm which testers get application moderation/admin permissions and list each permission. The operator role and application admin grants are independent.
- [ ] **C. Deploy the public site and run read-only smoke checks.** Record accepted independent system review, combined tree, green CI, candidate configuration and generated-bundle checksums, exact `linux/amd64` web/API/PostgreSQL digests, COS image and Alembic head. Approve the login/role map including C's review of the worker grants, and the pinned secret versions, one-time DB initialization, initial read-only API and public Cloud Run HTTPS deployment. Approve 30-day live backups, seven-day snapshots, the bucket soft-delete window, and the scratch recovery target and budget.
- [ ] **D. Run hosted acceptance, Google only, in three stages.** After C smoke passes, approve [D1, D2 and D3](#hosted-acceptance-and-gono-go): D1 moves the API to the new image with Google-only sessions, turns password sign-in off and opens Google self-provisioning with writes still off, D2 opens Civiscope registration and workspace writes, D3 starts the fixture worker and runs the isolated restore exercise. Each stage's go/no-go must pass before the next one. Approve the Google test identities and the OAuth audience (Testing, or In production with the `openid`, `email` and `profile` scopes only), the worker restart/VM reboot and the restore exercise. Record the responsible operator, the fallback and the cutoff. Once D1 to D3 pass, the site stays interactive (Google registration, writes and the fixture worker) until `STOP_UTC`, 5 December 2026 18:00 UTC (19:00 CET). Returning to C's read-only configuration is for a failed gate or an incident, and the [cutoff](#backup-recovery-and-rollback) closes everything at `STOP_UTC`.
- [ ] **E. Separate decisions.** Broader enrollment, real collection, continued spend past the approved stop date and recovery cutover with possible loss of accepted writes each require approval.

## Validation stages

| Stage | Evidence |
| --- | --- |
| Local preflight | Verify pins, candidate build profiles, offline migrations, runtime grants, fixture worker and restoration using disposable local PostgreSQL. Shell-check generated VM files. Use local/CI results for app behavior and emulator coverage. |
| Read-only infrastructure smoke, after A–C | Verify anonymous HTTPS access, canonical Host and CSP, actual VM-to-Google connectivity, Cloud Run-to-VM private TLS, real service identity and fail-closed paths, no public VM/DB route, read-only app configuration, backup/snapshot configuration and alerts. Prove direct Firebase signup denial and both existing-user sign-in methods. Keep registration, workspace writes and the worker off. |
| Hosted acceptance, D1 to D3 | Use the dedicated Firebase project, real Google sessions, token refresh and revocation, actual test citizens/moderator, and real VM worker, backup and recovery drills. Password sign-in is off from D1, so the existing password account only checks that its provider and tokens are refused. No account email is sent. Record results before claiming the candidate is accepted. |

### Historical local preflight evidence, 28 November (`99b9885`)

- Built the archived `99b9885` API and synthetic standalone web images for `linux/amd64` locally. The web image passed the exact-host check, nonce and no-store checks, account route headers, unauthenticated workspace rejection, the write-off check and demo-route exclusion.
- With disposable PostgreSQL 17.11, the migration login completed empty → `0011` and `0010` → `0011`. Downgrade and re-upgrade succeeded on the empty migration test database. The operator login initialized the hosted/open markers and issuer. Confirm the populated-open downgrade refusal from the migration suite on any changed release.
- With local identity substitution and the real API on a shared PostgreSQL socket, two local test citizens created and joined one investigation. Replays returned the same receipts and the other citizen's receipt stayed private. The network-disabled worker used the separate `citizen_worker` login, processed two contribution jobs and reassembled a version referencing six distinct artifacts. The packaged citizen corpus had five seeds.
- Restored the populated PG17 archive as the migration owner into a separate cluster, reapplied the grants and role memberships as peer admin, and compared `0011`, environment markers, two receipts, six artifacts and one published investigation. The read-only API started against the restore and denied admin reads and writes. Private TLS verified the correct SAN and CA and refused the wrong hostname and an untrusted CA.

These checks used local containers and local-only credentials. None of them ran on the release candidate. They leave COS boot, IAM, private Google paths, real Firebase/email, live worker sizing and Cloud Storage recovery to the approved candidate stages. The release record needs the registry digests from the authorized build.

Run `bash deploy/google-cloud/citizen/local-preflight.sh <full-source-sha>` to rebuild and repeat the local checks. The [preflight evidence](../evaluation/results/citizen-deployment-preflight.md) records the tested digests and restoration results of that run, and the steps to repeat it on the release SHA.

### Handoff for review

- Abdel verifies the final integrated migration with disposable PostgreSQL 17 and attaches the results to #98. Check the same `0011` schema from fresh and `0010` upgrade, the guarded downgrade, the grant and ownership transfer path, then the full backend suite with `CIVISCOPE_REQUIRE_FULL_SUITE=1` and `--extra hosted`.
- E checks the declared resource inventory, stop and containment controls, key and role boundaries, reproducible local evidence and whether the hosted checks prove their stated gates. Review can start at the recorded baseline. Validate the eventual source/digest delta before a final sign-off on the candidate.
- #100 is integrated at `1ff1c45`, the tree of the accepted `358a3c6`. Re-run the local script on the release SHA, record its image IDs and the build input changes since `99b9885` listed above. Cloud digest approval follows the separately authorized build and the independent reviews. [Integration decisions][operator-decision]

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
| Deploy/build submitter | Time-limited Cloud Build submit/read, upload to the source staging bucket and `roles/iam.serviceAccountUser` on `citizen-build`. The approved Cloud Run deployer needs `run.services.create`, `run.services.update` and `run.services.setIamPolicy` to configure the public service. Scope `actAs` to `citizen-web` for the web deployer and `citizen-vm` for VM provisioning. Record the human or release identity performing each action. |
| `citizen-build` | `roles/artifactregistry.writer` on citizen registry, `roles/storage.objectViewer` on the build inputs bucket and `roles/logging.logWriter` in the project for a `CLOUD_LOGGING_ONLY` build. It needs neither backup nor receipt secrets. |
| `citizen-vm` | `roles/artifactregistry.reader` on citizen registry, `roles/storage.objectCreator` and `roles/storage.objectViewer` on the backup bucket, and `iam.serviceAccounts.getAccessToken` on `citizen-lookup`. Retain deletion and lifecycle administration with the approved human role. |
| `citizen-lookup` | Custom `CitizenLookup` on this project, containing `firebaseauth.users.get` only. The API receives its ten-minute Identity Toolkit access token from the VM-side timer. |
| `citizen-web` | `roles/secretmanager.secretAccessor` on the private CA trust PEM only. Its Google-signed workload ID token authenticates to the API by exact audience and numeric service account ID. Cloud Run pulls images via its platform service agent. |
| Firebase configuration and revocation operator | Named human with `firebaseauth.configs.get` and `firebaseauth.configs.update` on this project for provider and user creation settings. Use separate, time-bounded user-management authorization for seeding approved test accounts and controlled revocation/disable. Record test UIDs privately. The app runtime retains lookup-only permission. [Identity Platform access control][auth-iam] |

Confirm both operators can tunnel via IAP and verify the grants against both human and workload identities. Restrict service account key creation through organization policy if available. [IAP TCP forwarding][iap] · [User-managed Cloud Build account][build-account]

### Secrets and configuration

Pin versions in the deployment record. Use protected stdin/files for generation and import. Disable shell tracing. Keep secret values out of Git, CLOUDSDK debug logs, build arguments, instance metadata and screenshots.

| Name or path | Boundary and lifecycle |
| --- | --- |
| `citizen-receipt-signing-key` | One generated random value of at least 32 bytes in Secret Manager, fixed numeric version. An approved operator installs it in the mode-0600 `api-write.env` on the boot disk, and nowhere else. Only the API signs and checks receipts; the worker never reads the key, and from the live-source release (#129) on it refuses to start with one. Images up to Gate D (`1438588`) still ask for it in `worker.env` at startup without using it (see [Receipt key per release](#receipt-key-per-release)). Retain the version through rollback and recovery so existing receipts and idempotency stay consistent. |
| `citizen-db-api`, `citizen-db-worker`, `citizen-db-read` | Distinct random SCRAM passwords in separate Secret Manager entries. An approved operator retrieves these pinned versions and installs only the login needed by each service. Keep a separate read-only and write profile. |
| `citizen-db-migrate`, `citizen-db-operator` | Distinct credentials accessible to approved operators only, with separate one-shot env files. Keep one-shot credentials under `/run/civiscope-operator` and remove them after use. The local PostgreSQL peer admin is reached through VM OS Admin Login. |
| `citizen-api-ca` | Public trust PEM stored by version and mounted only into the web service. Keep the CA and leaf private keys on the VM boot disk. Mount the current leaf bundle into the API. On loss of the boot disk, reissue the CA and update web trust with writes closed. |
| `/run/civiscope-credentials/firebase.json` | Atomic short-lived lookup token projection, read-only mount to API only. Rotates every two minutes and expires after ten. Google credentials stay out of the database and worker. |
| Firebase web config and OAuth | The Firebase browser key, project ID, auth domain and approved origin are client-visible settings. Restrict the key and maintain the OAuth provider secret in Google/Firebase configuration. Pass the terms version to the web and API as configuration. [Firebase browser keys][firebase-keys] |

Keep runtime profiles under root-owned mode-0700 `/var/lib/civiscope/operations` on the boot disk. Keep one-shot operator and migration files under mode-0700 `/run/civiscope-operator`. Snapshot only the data disk. PostgreSQL data and SCRAM verifiers remain sensitive. Plaintext profiles, the private TLS keys and operator credentials stay off the data disk.

Under B, an approved operator generates six independent secrets and records each numeric version. Give Secret Accessor on these secrets only to the approved operators. The VM uses its service identity for registry, backups and the scoped lookup token.

```bash
for secret in citizen-receipt-signing-key citizen-db-api citizen-db-worker citizen-db-read \
  citizen-db-migrate citizen-db-operator; do
  openssl rand -hex 32 | tr -d '\n' |
    gcloud secrets create "$secret" --project="$PROJECT" --replication-policy=user-managed \
      --locations="$REGION" --data-file=-
done

# Repeat per approved name/version in an operator's mode-0700 scratch directory.
umask 077
gcloud secrets versions access "$SECRET_VERSION" --project="$PROJECT" --secret="$SECRET_NAME" \
  --out-file="$PROTECTED_FILE"
```

Install each pinned password using `\password` for the matching SQL login. The generated strings are hexadecimal, so each can be put in its own PostgreSQL socket DSN without URL escapes. Transfer protected files to a mode-0700 IAP inbox, install runtime profiles as root-owned mode 0600 and clear the inbox and scratch copies. Keep the receipt key version across restore and rollback. On rotation, update the SQL login and its profile together while the corresponding service is stopped.

### Receipt key per release

| Release | `api-write.env` | `api-read.env` | `worker.env` |
| --- | --- | --- | --- |
| Up to Gate D (`1438588`) | `RECEIPT_SIGNING_KEY` | none | `RECEIPT_SIGNING_KEY`: its startup check asks for it, nothing it runs reads it |
| From #129 (live-source release) | `RECEIPT_SIGNING_KEY` | none | none: the worker refuses to start with one |

A receipt token is an HMAC of the receipt ID under this key, made at intake and again for idempotent replays; only its digest is stored. So the API keeps the same value and Secret Manager version through every upgrade, rollback and restore, and `api-write.env` doesn't change between these releases. When the worker moves to an image from #129 on, stop it, remove the `RECEIPT_SIGNING_KEY` line from `worker.env`, then start it. Taking the worker back to an earlier image needs the line back first. `tests/test_hosted_config.py` and `tests/citizen/test_live_worker_gate.py` check this table for the API and worker roles.

After issuing the private CA, export only its public `cert.pem` to the operator session. Record its SHA-256 fingerprint (`openssl x509 -in cert.pem -noout -fingerprint -sha256`) and the returned `CA_VERSION`.

```bash
gcloud secrets create citizen-api-ca --project="$PROJECT" --replication-policy=user-managed \
  --locations="$REGION" --data-file="$PUBLIC_CA_PEM"
gcloud secrets add-iam-policy-binding citizen-api-ca --project="$PROJECT" \
  --member="serviceAccount:$WEB_SA" --role=roles/secretmanager.secretAccessor
```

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

Route `europe-west9-docker.pkg.dev` and `storage.googleapis.com` through the Private Google Access VIP on the VM. Route `identitytoolkit.googleapis.com` and `www.googleapis.com` through the same VIP in the API namespace. The token refresh script already pins `iamcredentials.googleapis.com`. Use the verified hosts override or an equivalent private DNS configuration. The VM has no public IP or NAT. The API bridge denies metadata and restricts forwarded IPv4 egress to the required Google HTTPS path. Disable IPv6 on that bridge. The worker and database use `--network none` and a shared Unix socket. Permit private API ingress after the listener and boundary checks in the deployment section. [Private Google Access][private-google] · [Direct VPC egress][direct-vpc]

## Configure Firebase

1. In Firebase console, add Firebase to the new Google Cloud project and register one web app. Copy the public browser config. Start with base Firebase Authentication on Blaze. Close client account creation as described below before enabling Email/Password and Google. Keep these two providers available for existing users through C. D1 turns Email/Password off and leaves Google as the only provider until the cutoff. Keep other providers disabled. Turn on one-account-per-email and email enumeration protection, and set the approved password policy. Keep the final web host and Firebase auth domain in Authorized Domains. Remove localhost and unused default hosts after verifying the two flows. [Firebase plans][firebase-plans] · [Google sign-in][google-auth]
2. Restrict the web API key to HTTPS referrers on the canonical web origin and the Firebase auth helper origin if the popup trace requires it. Limit APIs to Identity Toolkit and Secure Token. Check it from both browser flows. Keep `authDomain` on `$PROJECT.firebaseapp.com` for this deployment. The app uses the Google popup, no browser provider linking. Configure OAuth redirects for that auth domain in the approved OAuth client and verify consent with an account outside the operators' organization.
3. Set the verification and reset templates' custom action URL to `$WEB_ORIGIN/account/action`. Firebase passes `mode` and `oobCode` to this route. It supports `verifyEmail` and `resetPassword`, removes the query in the browser, and rebuilds the signed-in session after verification. Use the Firebase sender for restricted testing if approved. Before inviting people we don't know, approve the managed sender and the keyed email policy, close/re-register cooldown and moderation readiness from #97. With Email/Password off from D1, Firebase sends no account mail and the web drops action codes without using them. Keep the templates for when password sign-in comes back. [Email action handler][email-handler] · [Custom sender][sender]
4. Before generating test links, apply a Cloud Logging sink exclusion to `_Default` for citizen-web request logs whose `httpRequest.requestUrl` contains `/account/action` with a query. Check any organization-level sinks and browser/edge telemetry for the same field. Keep application request logging disabled on that path. Use Cloud Run request metrics and metadata-free application outcomes. Verify the action page removes `oobCode`, uses `no-referrer` and carries no third-party scripts. Password reset responses are neutral for existing and absent accounts.
5. Test Google sign-up from the venue's shared egress or an approved representative network. Base account creation limit is 100/hour/IP. The application also defaults to 60 registrations/hour globally. Plan staggered sign-ups. Request a temporary Firebase quota increase only after the volume and approval are recorded. [Firebase limits][firebase-limits]

### Close Firebase account creation

In **Firebase Authentication → Settings → User actions**, turn off **Enable create (sign-up)**. Leave the account deletion setting and both approved sign-in providers as configured. The project-level setting is `client.permissions.disabledUserSignup=true`. The Firebase and Identity Platform references document a server-side denial of new end-user accounts, including first-time federated sign-in. Existing accounts can still authenticate. Use the Identity Platform **Settings → User actions** page after a separately approved upgrade if the control is unavailable on base Auth. C remains blocked until the setting and both hosted denial probes pass. [Firebase user actions][firebase-users] · [Identity Platform user actions][idp-users] · [Project config][auth-config]

Read back the setting after each change from the approved operator session. A successful GET with `true` is required for C, containment and the cutoff. From D1 step 4 until then, check for `false` with `.client.permissions.disabledUserSignup != true` (an omitted bool after a successful GET represents the default `false`), and `.signIn.email.enabled != true` for the password provider. Confirm the project in the console before each change. [Get project configuration][get-auth-config]

```bash
(
  set -euo pipefail
  token=$(gcloud auth print-access-token)
  printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl --config - --fail --silent --show-error --max-time 15 \
      "https://identitytoolkit.googleapis.com/admin/v2/projects/$PROJECT/config" |
    jq -e '.client.permissions.disabledUserSignup == true'
)
```

The Firebase browser key and Authorized Domains support the browser flow. Account creation is reachable directly whenever the Firebase setting is open, independently of `HOSTED_REGISTRATION_ENABLED` and the web write switch. With Email/Password off that means a first Google sign-in by anyone in the OAuth audience creates a Firebase user, but not a Civiscope account until D2 opens the API's registration. Keep account verification, the approved low `HOSTED_REGISTRATIONS_PER_HOUR`, application rate limits and moderation. Watch Auth signups, and on unexpected volume pause registration in the admin controls and close Firebase signup as in [containment](#backup-recovery-and-rollback). [Firebase browser keys][firebase-keys] · [Firebase limits][firebase-limits]

### Verify closed signup in Stage C, containment and the cutoff

1. Verify the flag and both provider toggles. For C, an approved Firebase user operator seeds one verified password account and one Google-linked account. For the latter, use an Admin SDK import with `providerData` for `google.com` and the verified Google subject of the approved test user. Use distinct accounts for positive sign-in and first-time signup tests. [Import federated users][firebase-import]
2. Submit a direct password signup to Identity Toolkit with the canonical browser key and referrer. `SIGNUP_PROBE_JSON` is a protected file with a fresh approved test email, a policy-compliant password and `returnSecureToken: true`. Run with shell tracing off. Require HTTP `400` and `ADMIN_ONLY_OPERATION`. Verify the user did not appear in Firebase Auth. A key/referrer rejection, duplicate email or password-policy error fails the probe. [Password signup REST API][auth-rest] · [Firebase SDK error mapping][firebase-auth-errors]

   ```bash
   (
     set -euo pipefail
     umask 077
     response=$(mktemp)
     trap 'unlink "$response"' EXIT
     status=$(curl --silent --show-error --max-time 15 --output "$response" --write-out '%{http_code}' \
       --referer "$WEB_ORIGIN/" -H 'Content-Type: application/json' \
       --data-binary "@$SIGNUP_PROBE_JSON" \
       "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=$FIREBASE_WEB_API_KEY")
     test "$status" = 400
     jq -e '.error.message | split(":")[0] == "ADMIN_ONLY_OPERATION"' "$response"
   )
   ```

3. In a fresh browser session, select **Continue with Google** on `$WEB_ORIGIN/login`. Use an approved Google test identity that has never existed in this Firebase project. Confirm Google consent completes and the Firebase `accounts:signInWithIdp` exchange rejects account creation (`ADMIN_ONLY_OPERATION`, surfaced by the SDK as `auth/admin-restricted-operation`). Confirm the Auth user list still has no entry. The check must reach Firebase even while Civiscope writes are off. An audience failure, popup cancellation or a Civiscope write denial fails the probe. [Federated sign-in REST API][auth-idp]
4. Sign out and sign back in with each existing test account. Under C, require password and Google success with the same respective Firebase UIDs. After D1, require Google success and a refused password sign-in, and keep the password account. Record flag, timestamp and pass/fail for each check. Keep credentials, tokens and identities out of shared evidence. An unexpected account creation blocks C or fails the containment check. Keep application writes closed and reconcile the unintended test account under the approved Firebase operator access.

After D1 the password provider is off, so the direct password signup in step 2 is refused before the signup setting is looked at. Require HTTP `400` with `ADMIN_ONLY_OPERATION` or `OPERATION_NOT_ALLOWED`, record which one, and check no user appeared. The first-time Google check in step 3 is the one that proves the signup setting is closed again.

### Verify Google-only admission in D1

Run after D1 step 4, with `disabledUserSignup=false` and `signIn.email.enabled=false`. Keep application writes off.

1. Send the step 2 probe above to `accounts:signUp`, and a password sign-in for the existing password test account to `accounts:signInWithPassword`. Require HTTP `400` and `OPERATION_NOT_ALLOWED` from both. Check no user appeared and the password account still exists.
2. The password account's refresh tokens were revoked in D1 step 2. Its old refresh token is refused by Secure Token, and an ID token issued before the revocation gets `401 Valid sign-in required` from `GET /api/workspace/me` (the API's own sign-in provider rule from step 1 gives the same answer). Record statuses and timestamps only.
3. An approved Google test user signs in through `/login`. The page has no email or password field, and the first sign-in creates the Firebase user. `GET /api/workspace/me` answers `403 Registration required`, the dashboard shows registration closed with no form, and `POST /api/workspace/me/registration` stays `404`.

```bash
gcloud logging sinks update _Default --project="$PROJECT" \
  --add-exclusion='name=citizen-action-queries,filter=resource.type="cloud_run_revision" AND resource.labels.service_name="civiscope-citizen-web" AND log_id("run.googleapis.com/requests") AND httpRequest.requestUrl=~"/account/action[?]"'
```

## Build and deploy the candidate

### Build once and record digests

Build the same source bundle as the local preflight using `prepare-build.sh`. It archives only tracked inputs from the full release SHA, records the tree and pins both Node base stages, the API Dockerfile's Python base and the amd64 PostgreSQL manifest. Record the generated Dockerfile and bundle checksums. Use the approved `citizen-build` identity on the hosted runner and keep the source staging bucket private.

```bash
# Local source staging.
BUILD_ROOT="$(mktemp -d)/source"
bash deploy/google-cloud/citizen/prepare-build.sh "$RELEASE_SHA" "$BUILD_ROOT"

# After build and registry approval, in the authorized build environment.
cd "$BUILD_ROOT"
source ./source.env
docker build --platform=linux/amd64 --build-arg HOSTED_READER_BUILD_PROFILE=synthetic \
  -f citizen-web.Dockerfile -t "$REGISTRY/web:$CIVISCOPE_SOURCE_SHA" .
docker build --platform=linux/amd64 \
  -f deploy/google-cloud/integration/private-api.Dockerfile -t "$REGISTRY/api:$CIVISCOPE_SOURCE_SHA" apps/api
docker pull --platform=linux/amd64 "$CIVISCOPE_POSTGRES_IMAGE"
docker tag "$CIVISCOPE_POSTGRES_IMAGE" "$REGISTRY/postgres:17.11-alpine-amd64"
docker push "$REGISTRY/web:$CIVISCOPE_SOURCE_SHA"
docker push "$REGISTRY/api:$CIVISCOPE_SOURCE_SHA"
docker push "$REGISTRY/postgres:17.11-alpine-amd64"
for ref in "web:$CIVISCOPE_SOURCE_SHA" "api:$CIVISCOPE_SOURCE_SHA" "postgres:17.11-alpine-amd64"; do
  gcloud artifacts docker images describe "$REGISTRY/$ref" --project="$PROJECT" \
    --format='value(image_summary.fully_qualified_digest)'
done
```

The approval under C names `WEB_IMAGE`, `API_IMAGE` and `POSTGRES_IMAGE` by digest from this registry. Copy `hosted-runtime-grants.sql` from the same recorded SHA, together with its checksum. Smoke-test the built image for the nonce and exact Host policy, and the built API image for corpus loading, migrations and the worker entry point. Leave the citizen catalog unconfigured for the initial deployment. [Reader build and catalog pins][catalog]

### Bring up the VM and migrate

Use the files from `prepare-vm.sh`. They retain the guarded disk mount, socket-only PostgreSQL, backup upload precondition, re-download checksum, isolated restore and daily `03:00 UTC` timer. The bucket and `citizen/` prefix are pinned to the new project. Markers include the object generation, PG version and Alembic revision. The verifier uses a private temporary directory on the existing data disk, with a 768 MiB RAM cap and a free-space check before the dump. Measure peak disk usage during acceptance. COS recreates `/etc` on reboot. The boot script reads service definitions from the stateful boot disk. Restore mode holds the API, worker and timers. Test the boot sequence with disposable release data. [Paris VM and backup][paris] · [COS filesystem][cos]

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
  --metadata="enable-oslogin=TRUE,civiscope-postgres-image=$POSTGRES_IMAGE,civiscope-backup-bucket=$BACKUPS,civiscope-boot-mode=serve" \
  --metadata-from-file="startup-script=$VM_BUNDLE/postgres-startup-citizen.sh,civiscope-backup-script=$VM_BUNDLE/backup-citizen.sh,civiscope-pg-hba=$VM_BUNDLE/citizen-pg_hba.conf"
gcloud compute resource-policies create snapshot-schedule citizen-six-hourly \
  --project="$PROJECT" --region="$REGION" --hourly-schedule=6 --start-time=00:00 \
  --max-retention-days=7 --on-source-disk-delete=keep-auto-snapshots --storage-location="$REGION"
gcloud compute disks add-resource-policies "$DISK" --project="$PROJECT" --zone="$ZONE" \
  --resource-policies=citizen-six-hourly
gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap \
  --ssh-key-expire-after=30m
```

On the VM, use the bootstrap's root-owned `/var/lib/civiscope/operations` and `/var/lib/civiscope/docker` paths. Pull by digest using the host identity. Use `docker exec --user postgres civiscope-postgres psql -v ON_ERROR_STOP=1` for controlled role/cluster bootstrap. `citizen_migrate` owns the schema. Use the local peer cluster admin for applying the reviewed grant file, since it creates NOLOGIN roles and transfers definer ownership. `citizen_api` uses the existing `civiscope_runtime` group. `citizen_worker` uses the narrower queue and publication grants in `deploy/google-cloud/citizen/worker-grants.sql`. C reviews that diff against claim, retry and reassembly paths before approval. The worker has no Google credential or listener. `citizen_read` and `citizen_operator` have their own grants. `civiscope_registrar` stays NOLOGIN. Revoke database CONNECT and TEMP from PUBLIC and add database-and-role-scoped SCRAM entries in `pg_hba.conf`. Keep owner credentials outside the service env files.

In the local `psql` session on the fresh VM, create the socket logins and set their passwords using `\password <role>`. Use generated values stored in the approved credential store.

```sql
CREATE ROLE citizen_migrate LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_operator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_read LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE citizen_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE civiscope OWNER TO citizen_migrate;
REVOKE CONNECT, TEMPORARY ON DATABASE civiscope, postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE civiscope
  TO citizen_migrate, citizen_operator, citizen_api, citizen_read, citizen_worker;
GRANT pg_use_reserved_connections TO citizen_operator;
```

The generated HBA is active from startup. It places the postgres peer entry first, then citizen-database SCRAM for the five named roles, then a blanket reject. Test peer access, SCRAM on the citizen database and rejection on the default database. Of 24 connections, two are reserved for the operator and three for the peer superuser. Runtime logins use the other 19 slots. [PostgreSQL connection reserves][postgres-connections] Use `psql -X -v ON_ERROR_STOP=1` when loading the SQL.

Make `migrate.env` and `operator.env` root-readable only. Their `DATABASE_URL` uses `?host=/var/run/postgresql` and their own login. The operator env also sets `HOSTED_API_ENABLED=true`, `HOSTED_PARTICIPATION=open` and `HOSTED_IDENTITY_PROJECT_ID=$PROJECT`. Make the full SQL grants file available from the release bundle. Run once for a fresh database. On updates, verify the pre-migration backup, stop writes and the worker, and apply the migration and grants without running the one-time markers again.

```bash
root=/var/lib/civiscope/operations
socket=/run/civiscope-postgres
sudo env DOCKER_CONFIG=/var/lib/civiscope/docker docker pull "$API_IMAGE"
api_cli() {
  local env_file=$1
  shift
  sudo docker run --rm --network none --env-file "/run/civiscope-operator/$env_file" \
    --mount "type=bind,src=$socket,dst=/var/run/postgresql,readonly" "$API_IMAGE" "$@"
}
api_cli migrate.env -m alembic heads
api_cli migrate.env -m alembic upgrade head
api_cli migrate.env -m alembic current
sudo docker exec -i --user postgres civiscope-postgres psql -d civiscope -v ON_ERROR_STOP=1 \
  < hosted-runtime-grants.sql
sudo docker exec -i --user postgres civiscope-postgres psql -d civiscope -v ON_ERROR_STOP=1 <<'SQL'
GRANT civiscope_operator TO citizen_operator;
GRANT civiscope_runtime TO citizen_api;
GRANT civiscope_read_only TO citizen_read;
SQL
sudo docker exec -i --user postgres civiscope-postgres psql -X -v ON_ERROR_STOP=1 -d civiscope \
  < worker-grants.sql
api_cli operator.env -m civiscope_api.hosted.operator mark-hosted
api_cli operator.env -m civiscope_api.hosted.operator mark-open
api_cli operator.env -m civiscope_api.hosted.operator add-issuer --project "$PROJECT" --label citizen
```

Verify exactly one `alembic_version=0011_citizen_platform`, `database_environment=hosted`, `platform_mode=open` and the one active issuer `https://securetoken.google.com/$PROJECT`. Verify privileges as each actual login, including no role escalation, no ownership in services, revoked PUBLIC and read-only definer execution, required runtime functions and operator-only admin grants. Confirm the fresh cluster starts from the citizen data disk with no imported rehearsal database. Back up the initialized database before creating test records. After the first verified backup, create `$root/backup.active` and enable the timer so future serving boots resume it.

During D, bind approved admins using `api_cli operator.env -m civiscope_api.hosted.operator bind --subject "$VERIFIED_UID" --verified` after private proof of a recent sign-in in this project and before their self-registration. Take the principal UUID printed by the command and grant each approved permission with `grant-admin --principal "$PRINCIPAL" --permission "$PERMISSION"`. Available grants are `admin:accounts`, `admin:moderation`, `admin:investigations`, `admin:audit` and `admin:config`. Application admin grants do not confer Cloud IAM rights.

### Start the private API and worker

Copy the three generated identity scripts through IAP to a private operator inbox on the VM. With `sudo install`, place them root-owned and mode `0700` in `/var/lib/civiscope/operations/identity`. Run `sudo bash "$root/identity/install-identity.sh" "$LOOKUP_SA" "$VM_IP"`, then `sudo systemctl start civiscope-identity-refresh.service` and confirm the projection exists. This issues the citizen CA and leaf and enables the two-minute atomic refresh. Back up trust and signing material according to the approved key recovery policy and record expiry. Before the leaf expires, run `issue-private-tls.sh` with the identity directory, VM IP and `rotate`, validate the new SAN and restart the API. For CA rotation deploy overlapping web trust before changing the leaf chain. Pass the public CA PEM to Node with `NODE_EXTRA_CA_CERTS`. Only the API container reads the leaf key.

Create mode-0600 `api-read.env`, `api-write.env` and `worker.env` with distinct `DATABASE_URL` logins. Set `CHECKPOINT_ENVIRONMENT=hosted`, `HOSTED_API_ENABLED=true`, `HOSTED_PARTICIPATION=open`, `HOSTED_IDENTITY_PROJECT_ID=$PROJECT`, `HOSTED_WORKLOAD_AUDIENCE=$AUDIENCE` and `HOSTED_WORKLOAD_SUBJECT=$WORKLOAD_SUBJECT`. Set `HOSTED_TERMS_VERSION` to the same version sent to the web, matching the API's `^[A-Za-z0-9._-]{1,40}$` format. Keep `CHECKPOINT_ENABLED=false`, `DEVELOPMENT_IDENTITY_ENABLED=false` and `LIVE_PILOT_ENABLED=false`. Write the write-mode API file with a fixed `RECEIPT_SIGNING_KEY` from Secret Manager. Keep the same receipt key across restarts and restores. `worker.env` gets the key only while the worker runs an image up to Gate D, which asks for it at startup; from #129 on it has no `RECEIPT_SIGNING_KEY` line (see [Receipt key per release](#receipt-key-per-release)).

From D1, `api-read.env` and `api-write.env` also set `HOSTED_SIGN_IN_PROVIDERS=["google.com"]`. The API then refuses every session that didn't sign in with Google: it reads `sign_in_provider` from the verified ID token and answers `401 Valid sign-in required` before the account lookup, whatever Firebase's provider settings or the browser do. A Google session of an account that also has a password linked still passes, and the linked-method, revocation and closure checks are unchanged. Google only is also the default, but the files should say it. `["google.com","password"]` is for when password sign-in comes back. An API image built before this setting (C's digest, from `bf45a36`) ignores the variable and accepts password sessions, so check the digest as well as the file.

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

Verify `worker.active` is absent and the worker is inactive. Run one controlled worker restart and one VM reboot after D opens fixture writes. Record queue lease recovery and boot ordering from journals. Keep the queue, versions and receipts in PostgreSQL throughout. For a sustained stop, remove the relevant `.active` file before stopping its service so a boot honors the hold. Restore the file only after restarting and checking that service. Create an `.active` file or start a service under `sudo flock -n "$root/lifecycle.lock"`, as the D commands do, so it can't overlap the [early D1 rollback](#early-d1-rollback), which holds that lock while it runs.

```bash
gcloud compute firewall-rules create citizen-private-api --project="$PROJECT" --network="$NETWORK" \
  --allow=tcp:8443 --source-ranges="$WEB_CIDR" --target-tags=citizen-vm
```

Restrict other deployment identities from attaching to the web subnet. Verify actual Cloud Run source and destination from its candidate requests. The API also requires a Google-signed workload token for `$AUDIENCE` with subject `$WORKLOAD_SUBJECT`, independently of the Firebase ID token.

### Start the HTTPS web service

Set `citizen-web.yaml` as follows, with the approved actual values substituted. Start with `false` for the write switch. Pass the CA PEM by verified secret version mounted at `/var/run/citizen-ca/ca.pem`. Use the canonical Cloud Run hostname because the app enforces an exact Host and mutation Origin.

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
HOSTED_PASSWORD_AUTH_ENABLED: "false"
HOSTED_REGISTRATION_ENABLED: "false"
HOSTED_SYNTHETIC_AUTH_ORIGINS: '{"frame":"https://<AUTH_DOMAIN>","script":["https://apis.google.com"],"connect":["https://identitytoolkit.googleapis.com","https://securetoken.googleapis.com","https://<AUTH_DOMAIN>"]}'
NODE_EXTRA_CA_CERTS: "/var/run/citizen-ca/ca.pem"
```

`HOSTED_PASSWORD_AUTH_ENABLED` and the web's `HOSTED_REGISTRATION_ENABLED` only choose what the account pages show, and both are off unless set to exactly `true`. With password sign-in off, `/login` and `/register` offer Google only, `/recover` points to Google Account recovery and `/account/action` removes the code from the URL without sending it to Firebase. Registration is offered only when `HOSTED_WORKSPACE_WRITES_ENABLED` and the web's `HOSTED_REGISTRATION_ENABLED` are both `true`; set the latter to the same value as the API's switch. Neither flag protects anything: Firebase's provider and **Enable create (sign-up)** settings and the API's `HOSTED_REGISTRATION_ENABLED` and registration pause do. When they disagree with the web, the pages show the refusal as closed registration (`auth/admin-restricted-operation` from Firebase, `Registration is closed` from the API).

Start `HOSTED_SYNTHETIC_AUTH_ORIGINS` with `frame` equal to `https://$AUTH_DOMAIN`, `script` containing `https://apis.google.com`, and `connect` containing `https://identitytoolkit.googleapis.com`, `https://securetoken.googleapis.com` and `https://$AUTH_DOMAIN`. Confirm the exact required origins with a sanitized browser trace. Verify `HOSTED_NONCE_BUILD` is pinned by the synthetic build profile and leave emulator and local identity settings unset.

```bash
gcloud run deploy "$WEB" --project="$PROJECT" --region="$REGION" --image="$WEB_IMAGE" \
  --service-account="$WEB_SA" --ingress=all --no-invoker-iam-check \
  --network="$NETWORK" --subnet="$WEB_SUBNET" --network-tags=citizen-web \
  --vpc-egress=private-ranges-only --port=8080 --cpu=1 --memory=512Mi --cpu-throttling \
  --min=0 --max=2 --concurrency=8 --timeout=15s --env-vars-file=citizen-web.yaml \
  --startup-probe=httpGet.path=/healthz,httpGet.port=8080,periodSeconds=2,timeoutSeconds=2,failureThreshold=30 \
  --liveness-probe=httpGet.path=/healthz,httpGet.port=8080,periodSeconds=30,timeoutSeconds=3,failureThreshold=3 \
  --set-secrets="/var/run/citizen-ca/ca.pem=citizen-api-ca:$CA_VERSION"
PREFLIGHT_WEB_REVISION=$(gcloud run services describe "$WEB" --project="$PROJECT" --region="$REGION" \
  --format='value(status.latestReadyRevisionName)')
test -n "$PREFLIGHT_WEB_REVISION"
gcloud run services describe "$WEB" --project="$PROJECT" --region="$REGION" \
  --format='yaml(status.url,status.traffic)'
```

Open the canonical URL in a normal browser. The site loads anonymously over HTTPS. The browser sends Firebase ID tokens in `Authorization` when using the workspace. The server-side proxy adds the web service account's workload credential on its private API request. Verify 100% of traffic reaches `$PREFLIGHT_WEB_REVISION`. Save that name with its env file, image and secret versions before enabling writes. If project policy requires invoker IAM, resolve the project or policy choice before deployment. [Cloud Run URLs][run-urls] · [Public Cloud Run access][run-public]

Cloud Run calls `/healthz` on the container for startup and liveness. The public edge returned `404` on that path in staging. Use `/login` for external checks. Citizen readiness combines a usable `/login` page with working private API `/ready` and, during D, an end-to-end authenticated `GET /me`. The inherited `/readyz` only checks the optional publication catalog and can report `503` here. [Cloud Run container probes][run-health]

## Read-only infrastructure smoke

Run under C with API read-only, registration off, web writes off and the worker inactive. Record the exact Cloud Run revision, VM image, API image, role map, issuer entry, grants checksum and backup generation.

| Probe | Expected result |
| --- | --- |
| Public HTTPS | A signed-out browser reaches `/` and `/login` on the canonical HTTPS hostname. Protected application data still requires Firebase sign-in. |
| Web configuration | The internal startup and liveness probes pass. Canonical `/login` and `/account/action` return `200`, unique CSP nonces, `no-referrer` and `no-store`. Alternate host application routes fail closed. `/api/workspace/me` with no Firebase bearer is `401`. `POST /api/workspace/me/registration` with workspace writes off is `404`. `/readyz` may be `503` until there is a catalog. |
| Private service | Through IAP, verify private `/ready` with the CA and exact SAN, `200` and `read_only`. Direct API `GET /me` with no workload credential is `403`. From Cloud Run use an approved negative canary with a dummy bearer that passes the proxy's syntax gate and fails API verification. The expected `401` confirms the proxy reached the API with its workload credential. A generic `503` fails the smoke. Confirm VM IP/routes, no public listener or TCP PostgreSQL, and the API container's metadata deny. |
| VM dependencies | Registry pull by digests, active socket DB, private DNS/TLS, host lookup-token mint and refresh, protected secret and timer permissions. Verify the API can reach its certificate and lookup endpoints only through the approved Google route. Both IAP operators can reach the VM. |
| Backups and operations | Run the on-demand backup against initialized `0011`, verify the dump and marker by generation and check the next snapshot schedule. Test both operators receive a notification. Ensure registration and worker job processing are still closed and the tested initial web revision serves the canonical host. |
| Firebase admission | Run [closed signup verification](#verify-closed-signup-in-stage-c-containment-and-the-cutoff) with both providers enabled. Require direct password and first-time Google denial and successful existing-user sign-in with both providers. |

Check public liveness and anonymous application authorization separately.

```bash
curl --fail --silent --show-error --output /dev/null "$WEB_ORIGIN/login"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$WEB_ORIGIN/api/workspace/me")" = 401
```

## Hosted acceptance and go/no-go

D runs in three stages, each with its own go/no-go. Take and verify a backup first and record the C web revision, the API digest (`$C_API_IMAGE`) and `read_only` as the baseline. A failed check stops the sequence and goes to [containment](#backup-recovery-and-rollback).

The web revision of each stage sets these three account-page flags. They only choose what the pages show (see [the web service](#start-the-https-web-service)). Firebase and the API enforce.

| Web env | C | D1 | D2, D3 and after acceptance | Containment and cutoff (C revision) |
| --- | --- | --- | --- | --- |
| `HOSTED_PASSWORD_AUTH_ENABLED` | unset or `false` | `false` | `false` | as in C |
| `HOSTED_WORKSPACE_WRITES_ENABLED` | `false` | `false` | `true` | `false` |
| `HOSTED_REGISTRATION_ENABLED` | unset or `false` | unset or `false` | `true` | as in C |

Registration shows as open only when the write switch and the web's `HOSTED_REGISTRATION_ENABLED` are both `true`, so D2 needs both on the web revision as well as `HOSTED_REGISTRATION_ENABLED=true` in `api-write.env`. Without the web value, D2's pages would tell every new Google user that registration is closed.

On the API side, D1 step 1 moves the API to the image built with the D1 web image, and both API env files set `HOSTED_SIGN_IN_PROVIDERS=["google.com"]` from then on (see [the API](#start-the-private-api-and-worker)).

**D1, Google-only sign-in (API read-only, writes off, worker off).**

1. Move the API to the `$API_IMAGE` built from the same SHA as the web image, still on `api-read.env`, which now has `HOSTED_SIGN_IN_PROVIDERS=["google.com"]` (commands below). It adds no migration, so the schema stays at `0011_citizen_platform`, and `/ready` must still show `read_only`. Then, while Email/Password is still on, sign the password test account in through `accounts:signInWithPassword` and send that fresh ID token to `GET /api/workspace/me`: `401 Valid sign-in required`. An approved Google test account gets the same answer as under C (`200`, or `403 Registration required` without a Civiscope account). This shows the API refusing password sessions by itself, before Firebase changes anything. Record statuses only, and the digest as `$D1_API_IMAGE`. Before the switch, the commands keep C's `images.env` and `api.env` on the boot disk for the [early D1 rollback](#early-d1-rollback). If any part of this step fails, run that rollback and stop: Firebase and the web haven't changed yet.
2. Under the approved Firebase operator access, revoke the refresh tokens of the existing password test account without deleting it, then set `signIn.email.enabled=false` while `disabledUserSignup` stays `true`.
3. Deploy the accepted web image at 0% with the tag `d1-auth-check` and [stage it](#stage-and-promote-a-web-revision). Compared with the C revision, the spec differs by the image and `HOSTED_PASSWORD_AUTH_ENABLED=false` only (a C revision built before the flag existed doesn't have it). After promotion, canonical `/login` offers Google only and `/register` says "No new accounts right now". Record the revision as `$D1_WEB_REVISION`.
4. Set `disabledUserSignup=false` and read it back.
5. Go/no-go: [Google-only admission](#verify-google-only-admission-in-d1) passes, `/login`, `/register`, `/recover` and `/account/action` show no email or password control under the nonce CSP and `no-store`, a fake action code is removed from the URL, and the public reader's evidence pages still show their licence attribution.

**D2, registration and workspace writes (worker still off).**

1. Install `api-write.env` with `HOSTED_ACCESS_MODE=read_write`, `HOSTED_REGISTRATION_ENABLED=true`, the approved terms version and quotas, and restart the API. `/ready` must show `read_write` before the web changes.
2. Deploy a web revision at 0% with the tag `d2-write-check` and `HOSTED_WORKSPACE_WRITES_ENABLED=true`, `HOSTED_REGISTRATION_ENABLED=true` and `HOSTED_PASSWORD_AUTH_ENABLED=false`, and [stage it](#stage-and-promote-a-web-revision). Compared with `$D1_WEB_REVISION`, the spec differs by those two `true` values only. Right after promotion, canonical `/register` must offer Google registration (terms, locale and "Continue with Google"). Record the revision as `$D2_WEB_REVISION`.
3. Go/no-go: the citizen workflow, moderation, RC-1, provider-side revocation and recent-auth closure rows below, run with Google accounts.

**D3, fixture worker and restore exercise.** Start the worker with its separate env file and the pinned API digest, then run the worker, capacity and recovery rows below. The restore uses a backup taken after D2 and D3 wrote real rehearsal citizen data.

When D1 to D3 pass, don't return to C. Google registration, workspace writes and the fixture worker stay on until `STOP_UTC` (5 December 2026 18:00 UTC, 19:00 CET), with monitoring, daily verified backups, snapshots, quotas and the admin pauses. To let more people register, add their Google accounts to the OAuth Testing audience or publish the consent screen to In production with the `openid`, `email` and `profile` scopes only. Keep collection on the packaged fixture profile and leave Firebase emulator settings unset.

```bash
# D1 step 1, on the VM, from the operator inbox. First keep C's API files and the rollback
# script next to them. Go on only if this prints "C API files saved".
sudo grep -qx "API_IMAGE=$C_API_IMAGE" "$root/images.env" &&
  sudo grep -qx HOSTED_ACCESS_MODE=read_only "$root/api.env" &&
  sudo install -m 0600 "$root/images.env" "$root/c-images.env" &&
  sudo install -m 0600 "$root/api.env" "$root/c-api-read.env" &&
  sudo install -m 0700 restore-c-api.sh "$root/restore-c-api.sh" &&
  echo "C API files saved"
# Then the new API image, still read-only. api-read.env now sets
# HOSTED_SIGN_IN_PROVIDERS=["google.com"].
sudo env DOCKER_CONFIG=/var/lib/civiscope/docker docker pull "$API_IMAGE"
sudo rm -f "$root/api.active"
printf 'API_IMAGE=%s\n' "$API_IMAGE" | sudo sh -c 'umask 077; cat > "$1"' sh "$root/images.env"
sudo install -m 0600 "$root/api-read.env" "$root/api.env"
sudo systemctl restart civiscope-citizen-api
# The marker only comes back when /ready says read_only. Rerun this while the API is starting.
sudo curl --fail --silent --show-error --cacert "$root/identity/ca/cert.pem" \
  --resolve "$API_HOST:8443:$VM_IP" "https://$API_HOST:8443/ready" |
  grep -q '"access_mode":"read_only"' &&
  sudo flock -n "$root/lifecycle.lock" touch "$root/api.active" && echo "D1 API read_only"

# D1 step 3, from the approved release session, after the Firebase changes in step 2.
gcloud run deploy "$WEB" --project="$PROJECT" --region="$REGION" --image="$WEB_IMAGE" \
  --no-traffic --tag=d1-auth-check --update-env-vars=HOSTED_PASSWORD_AUTH_ENABLED=false

# D2, on the VM after preparing the protected profile.
sudo rm -f "$root/api.active"
sudo install -m 0600 "$root/api-write.env" "$root/api.env"
sudo systemctl restart civiscope-citizen-api
sudo curl --fail --silent --show-error --cacert "$root/identity/ca/cert.pem" \
  --resolve "$API_HOST:8443:$VM_IP" "https://$API_HOST:8443/ready"
sudo flock -n "$root/lifecycle.lock" touch "$root/api.active"

# D2, from the approved release session. The web needs its own HOSTED_REGISTRATION_ENABLED.
gcloud run services update "$WEB" --project="$PROJECT" --region="$REGION" \
  --no-traffic --tag=d2-write-check \
  --update-env-vars=HOSTED_WORKSPACE_WRITES_ENABLED=true,HOSTED_REGISTRATION_ENABLED=true,HOSTED_PASSWORD_AUTH_ENABLED=false

# D3, on the VM, under the lifecycle lock.
sudo flock -n "$root/lifecycle.lock" sh -c 'systemctl start civiscope-citizen-worker &&
  systemctl is-active civiscope-citizen-worker && touch "$1/worker.active"' sh "$root"
```

| Check | Evidence required |
| --- | --- |
| Network and identities | Preserve C's boundaries with writes on. Wrong Origin must be `403`. Wrong Firebase project, unverified/disabled account and unsigned emulator bearer fail closed. Confirm failed lookup/credential refresh yields bounded failure and service recovers. Restore the timer promptly after the authorized test. |
| Firebase sign-in and privacy | Verify Google popup registration, signed-in `/dashboard`, sign-out and reload persistence. Test account closure with a recent Google sign-in: the reauthentication popup comes before `POST /me/close`. Operator-bound admin `GET /me` with null locale works. Verify CSP and no-store, and that no token, UID, notes or action code is retained in unintended responses or logs. |
| Account email | Not part of the Google-only acceptance. Email/Password is off, so Firebase sends no verification or reset mail. Check `/account/action` with a fake code (code removed from the URL, no Firebase request), the sink exclusion with a harmless marker, and that actual Cloud Logging/export sinks retain no codes. Mail delivery is tested when password sign-in comes back. |
| Civiscope session cut, RC-1 | Keep a pre-cut session in browser A. In browser B, call `POST /me/sessions/revoke` for that same citizen, then repeat using the authorized admin cut on a test citizen. Force A to refresh with `getIdToken(true)` after the cut. With Google sessions, require newer `iat`, unchanged pre-cut `auth_time`, and `401 Valid sign-in required` on `GET /me` and an authenticated write using that refreshed token. Fresh Google sign-in after the cut's whole-second boundary must succeed. Record timestamps/statuses only. If refreshed pre-cut credentials can still act, stop and contain. |
| Firebase provider-side revocation | Separately, with a fresh disposable Firebase session, have the authorized Firebase operator revoke the test user's refresh tokens. After the provider cutoff propagates, verify old refresh credentials fail, the API rejects a pre-cut ID token even while it is unexpired, and a fresh sign-in succeeds. Check a disabled user is rejected. The password account's revocation was checked in D1. This exercises the live provider lookup and cutoff, while RC-1 exercises Civiscope's DB cutoff. [Firebase session controls][firebase-sessions] |
| Citizen workflow | Two citizens and an unrelated third account. Create a case and replay the same idempotency key. Confirm one job, private owner receipt, exact evidence spans and version history after worker processing. Contribute as another citizen, correct a machine suggestion with non-authoritative and disputed labels, check self-review denial and observed-relationship protection, follow/comment/retract and read own activity. Anonymous community reads and wrong-owner receipts fail. Confirm quotas under concurrent writes, including `429` and `Retry-After`. |
| Moderation | Non-admin denied on every admin route. Exercise suspend/lift, hide/restore, lock/unlock, owner or eligible citizen action discovery, stale/foreign target denial and dispute decisions. Visible withdrawal dispute is `422 Withdrawal corrections cannot be disputed`, its flag succeeds, and resolved request replay returns the immutable creation status while GET shows the resolution. Grant scoped admin permissions one at a time to a Google-authenticated admin. Verify operator-only grants, protected admin accounts, recent-auth limits and read-only rollback. |
| Worker and capacity | Queue a create plus contribution and verify reassembly with multiple artifact versions. Restart during a claim and prove lease recovery and one effective publication. Reboot the VM and verify both enabled services, the socket, metadata block and timers return unaided. Measure CPU, queue age, latency, peak RSS, disk and OOMs during fixture processing and backup. Require zero OOM and at least 1 GiB host RAM headroom. Target backlog drained in two minutes at the approved load. Record actual times rather than sizing from the emulator. |
| Recovery | Restore a verified backup with actual citizen case data from the candidate into an isolated replacement. Verify issuer, handles, roles, receipt replay, job states, versions and evidence. Measure elapsed recovery and age of the newest recovered data. Test a worker restart and a frontend revision rollback with fixture writes paused. |
| Operational readiness | Both operators connect over IAP and can pause access, receive alerts and recover the backup. Check venue sign-up capacity, the approved spend envelope and expiry/stop date. Record SHA, digests, Cloud Run revision, DB revision, backup generation and independent reviewer verdict. |

A failed signup denial, failed RC-1, ineffective privacy control, failed recovery, unsafe grant, unknown migration head or missing approval is a no-go: [contain](#backup-recovery-and-rollback) and keep the read-only candidate while the operator and reviewer resolve the finding. At `STOP_UTC`, or when containment is needed, close Firebase signup and repeat [closed signup verification](#verify-closed-signup-in-stage-c-containment-and-the-cutoff) with fresh signup identities. Remove temporary Firebase user-management access after the probes and test cleanup.

### Early D1 rollback

Only for a failed D1 step 1. Firebase still has Email/Password on, the web is still the C revision with writes off, the worker is off, and only the API image and `api.env` changed. So the rollback is C's API image with C's read-only profile, both saved in step 1, with the worker staying off.

Run it as a serialized maintenance step: one operator session on the VM, and nobody else changes services or markers until it has printed its result. The runbook's commands that create an `.active` file or start a service take `$root/lifecycle.lock` (`sudo flock -n`), and the script holds that lock from start to end, so those commands are refused while it runs and it refuses to start while one of them holds the lock. A reboot during the rollback ends it with `api.active` already removed.

`deploy/google-cloud/citizen/restore-c-api.sh`, installed in `$root` in step 1, does this in order:

1. Removes `api.active`, so a reboot from here on leaves the API stopped. Takes the lifecycle lock.
2. Checks the worker is positively stopped, and refuses otherwise:
   - no `worker.active`;
   - `systemctl show civiscope-citizen-worker.service` answers with exactly `LoadState` (`loaded`, or `not-found` when the unit isn't installed), `ActiveState=inactive`, `SubState=dead` and `MainPID=0`. Anything else counts as not stopped: `active`, `activating` (including `auto-restart`), `deactivating`, `reloading`, `failed`, `masked`, a process still there, a missing, repeated or unknown property, and a query that fails. A nonzero `systemctl is-active` isn't used, since it is also nonzero for `activating` and `failed`;
   - `docker ps --all` lists no worker container, by name or running `civiscope_api.worker` under another name, in any state but `exited` or `dead`. A failed `docker ps` counts as not stopped.
3. Checks the saved image is one digest equal to `$C_API_IMAGE`, and the saved profile sets `HOSTED_ACCESS_MODE=read_only` exactly once and doesn't turn `HOSTED_REGISTRATION_ENABLED` on. Nothing has changed if it stops at 2 or 3.
4. Pulls `$C_API_IMAGE` if the host dropped it, installs the saved files as `images.env` and `api.env` (mode 0600), checks the installed copies the same way and restarts the API.
5. Waits up to a minute for `/ready` to answer `200` with `"status":"ready"`, `"access_mode":"read_only"` and `"collection":"none"`, then checks the API container runs `$C_API_IMAGE`, the API unit is active and `images.env` and `api.env` haven't changed since the install. In read-only mode `/ready` is only ready when the database login can't write, and the API serves GET routes only, so registration and every write stay closed.
6. Checks the worker again as in 2, creates `api.active`, and checks the worker once more. If that last check fails, it removes `api.active` again. Then it prints `Rolled back: the API runs ... in read_only mode, and api.active is back.` and releases the lock.

If any check fails, or a command fails unexpectedly (a full disk, a permission), it prints `ROLLBACK FAILED: <reason>`, removes `api.active` and exits `1`. If even that removal fails, it says `api.active could NOT be removed`: the next boot would start the API, so remove the marker by hand. Report it as a failed rollback, not as C: the API may still be running whatever was there, but the next boot won't start it. The script doesn't touch `worker.active`, and the message says whether it is there. If it is, the next boot still starts the worker, even with the API stopped: the startup script starts each service whose marker is there. Then [contain](#backup-recovery-and-rollback): it removes `worker.active` before stopping the worker, and stops the API if confidentiality or integrity is in doubt.

```bash
# On the VM, from the only operator session that changes services until this prints its result.
sudo bash "$root/restore-c-api.sh" "$C_API_IMAGE"
```

From the release session, check `POST /api/workspace/me/registration` is `404` and the public reader still passes, as in containment. Firebase and the web need nothing.

The next VM boot keeps the outcome. The startup script reads `images.env` (C's digest) and starts the API unit, which reads `api.env` (C's read-only profile), only if `api.active` is there, and the worker only if `worker.active` is there. After a rollback that passed, the API comes back as C read-only and the worker stays off. After one that failed, the API stays stopped and the worker starts only if `worker.active` was left there. After the next reboot, check `/ready` shows `read_only`, `docker inspect --format '{{.Config.Image}}' civiscope-citizen-api` is `$C_API_IMAGE` and the worker is inactive.

The checks can't see something that starts the worker after the last one without taking the lock, which is why the procedure is one session. `apps/api/tests/test_citizen_api_rollback.py` runs the script against stubbed `systemctl`, `docker`, `curl` and `touch`, with a failure injected at each step (including `worker.active` appearing while it waits for `/ready`), then the real startup block from `prepare-vm.sh` as the next boot.

Once Firebase or the web changed (D1 step 2 or later), don't use this: the rollback is the [code rollback](#backup-recovery-and-rollback) with the D1 API image.

### Stage and promote a web revision

The tag URL has its own hostname, so exact Host enforcement answers `404` for every application route on it, `/register` included. That's expected. Don't add the tag hostname to the allowed hosts or point `HOSTED_WEB_ORIGIN` or `HOSTED_SYNTHETIC_ORIGIN` at it to look at pages before promotion. Only `/healthz` and `/readyz` are served outside the Host check. So the staged revision is checked by its configuration, its readiness and `/readyz`, and the pages are checked on the canonical hostname right after promotion, with the previous revision ready to take the traffic back.

1. Find the staged revision and its tag URL. Its `Ready` condition is `True` and its image is `$WEB_IMAGE`.
2. Compare its env with the revision serving now. Only the expected names may differ: for D1 `HOSTED_PASSWORD_AUTH_ENABLED` (none if the C revision already had it as `false`), for D2 `HOSTED_REGISTRATION_ENABLED` and `HOSTED_WORKSPACE_WRITES_ENABLED`. The secret references, volumes and mounts are unchanged.
3. `$TAG_URL/readyz` returns `200` (the public catalog mount works in the new revision) and `$TAG_URL/register` returns `404` (Host enforcement is on).
4. Move all traffic to the staged revision and remove the tag.
5. Immediately check the canonical pages for the stage (D1: Google-only `/login` and closed `/register`; D2: open Google registration on `/register`), each with a nonce CSP. If one fails, route all traffic back to `$SERVING_REVISION` and stop.

```bash
# From the approved release session. Set for the stage:
#   D1: STAGE_TAG=d1-auth-check  SERVING_REVISION=$PREFLIGHT_WEB_REVISION
#       EXPECTED_CHANGES='["HOSTED_PASSWORD_AUTH_ENABLED"]'
#       EXPECTED_VALUES='{"HOSTED_PASSWORD_AUTH_ENABLED":"false","HOSTED_WORKSPACE_WRITES_ENABLED":"false"}'
#   D2: STAGE_TAG=d2-write-check SERVING_REVISION=$D1_WEB_REVISION
#       EXPECTED_CHANGES='["HOSTED_REGISTRATION_ENABLED","HOSTED_WORKSPACE_WRITES_ENABLED"]'
#       EXPECTED_VALUES='{"HOSTED_PASSWORD_AUTH_ENABLED":"false","HOSTED_REGISTRATION_ENABLED":"true","HOSTED_WORKSPACE_WRITES_ENABLED":"true"}'
(
  set -euo pipefail
  revision_json() {
    gcloud run revisions describe "$1" --project="$PROJECT" --region="$REGION" --format=json
  }
  tagged() {
    gcloud run services describe "$WEB" --project="$PROJECT" --region="$REGION" --format=json |
      jq -er --arg tag "$STAGE_TAG" --arg field "$1" '.status.traffic[] | select(.tag == $tag) | .[$field]'
  }
  staged=$(tagged revisionName)
  tag_url=$(tagged url)
  revision_json "$staged" | jq -e '[.status.conditions[] | select(.type == "Ready")][0].status == "True"'
  test "$(revision_json "$staged" | jq -er '.spec.containers[0].image')" = "$WEB_IMAGE"
  jq -en --argjson want "$EXPECTED_CHANGES" --argjson values "$EXPECTED_VALUES" \
    --argjson old "$(revision_json "$SERVING_REVISION")" --argjson new "$(revision_json "$staged")" '
    def envmap: [.spec.containers[0].env[] | {(.name): (.value // .valueFrom)}] | add;
    ($old | envmap) as $a | ($new | envmap) as $b |
    ([($a + $b) | keys[] | select($a[.] != $b[.])] == $want)
    and all($values | to_entries[]; $b[.key] == .value)
    and $old.spec.volumes == $new.spec.volumes
    and $old.spec.containers[0].volumeMounts == $new.spec.containers[0].volumeMounts'
  test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$tag_url/readyz")" = 200
  test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$tag_url/register")" = 404
  printf '%s\n' "$staged"
)
# Record the printed name as STAGED_REVISION, then promote.
gcloud run services update-traffic "$WEB" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$STAGED_REVISION=100" --remove-tags="$STAGE_TAG"

# D2, immediately after promotion. D1 checks /login and the closed /register the same way.
(
  set -euo pipefail
  register=$(curl --fail --silent --show-error --dump-header - "$WEB_ORIGIN/register")
  grep -qi "^content-security-policy:.*'nonce-" <<<"$register"
  grep -q 'id="reg-locale"' <<<"$register"
  grep -q 'Continue with Google' <<<"$register"
  test "$(grep -cE 'No new accounts right now|type="password"|type="email"' <<<"$register")" = 0
)

# Only if a post-promotion check fails.
gcloud run services update-traffic "$WEB" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$SERVING_REVISION=100"
```

## Backup, recovery and rollback

- **Back up.** Run `sudo systemctl start civiscope-backup.service` before schema changes on a used database, before enabling hosted writes and at the end of testing. Require a matching dump and `.verified.json`, checksum, GCS generation and successful full archive restore. `pg_dump -Fc --no-owner --no-acl` archives data/schema, so keep the versioned grants, role creation inputs and key versions with the release manifest. Use the snapshots as a crash-consistent alternative and verify PostgreSQL replay. Keep daily dumps 30 days and snapshots seven days. The proposed targets are six hours of data loss with a healthy snapshot, 24 hours from the daily dump and two hours measured recovery time. Check actual backup/snapshot ages, including schedule delays, before recording that a target passed.
- **Contain.** On a failed D gate or an incident during live operation, close Firebase signup (`disabledUserSignup=true`, Email/Password stays off and the password account stays), use admin pauses for registration and affected actions, then route web traffic to the recorded C revision. Stop the worker, return the API to `api-read.env` and take a verified backup. Check `POST /api/workspace/me/registration` is `404`, direct signup is denied, the worker is inactive and the public reader's evidence pages still pass. If confidentiality or integrity is in doubt, stop the API listener (remove `api.active` before stopping for a sustained hold). On planned data-safe maintenance, use the tested read-only profile. Drain and stop the worker when healthy. Stop immediately and preserve leases and disk if processing corrupts state.
- **Roll back code.** The first-candidate rollback is the read-only C revision paired with `api-read.env` and a stopped worker. From D1 on, keep `$D1_API_IMAGE` (or the later accepted API digest) for that. C's API digest predates `HOSTED_SIGN_IN_PROVIDERS` and accepts password sessions again. Take it back only if the new API image itself is the problem, and then only Firebase (Email/Password off, the password account's tokens revoked) keeps password sessions out. A failed D1 step 1, before any Firebase change, uses the [early D1 rollback](#early-d1-rollback) instead. For future releases revert API and worker digests together only after confirming compatibility with the current schema, artifact data and receipt key. A worker taken back to an image before #129 needs the receipt key back in `worker.env`. Start the API, verify readiness and restart the worker only after data checks and approval. Keep admission closed through verification.
- **Recover data.** Quarantine the source disk/DB and preserve current evidence with a forensic snapshot or dump. Verify on a separate PG17 cluster and use the disk cutover below after incident approval. Reconcile changes since the recovery point before the replacement serves users. A database restore can rewind suspension, retirement and session cuts. Reconcile authority state and cut affected sessions while writes are fenced.
- **Stop for the event.** At `STOP_UTC` (5 December 2026 18:00 UTC, 19:00 CET, primary and fallback operator recorded under D), close Firebase signup and Civiscope registration, drain, verify the last backup, then stop worker, API and PostgreSQL cleanly. Set Cloud Run min instances to zero and stop routing workspace operations to the VM. If the approved stop also removes the default URL (`--no-default-url`), the public reader goes offline with it. The VM termination time is a backstop. Confirm the stop and retained storage. An idle public service can still incur charges from requests. At the spend deadline, stop serving the candidate if continued public hosting was outside the approved budget. Continued operation needs the recorded continuation decision.

```bash
# From the release session, restore the recorded read-only C revision.
gcloud run services update "$WEB" --project="$PROJECT" --region="$REGION" --min=0
gcloud run services update-traffic "$WEB" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$PREFLIGHT_WEB_REVISION=100" --clear-tags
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
sudo rm -f "$root/backup.active"
sudo systemctl stop civiscope-identity-refresh.timer
sudo docker stop --time 90 civiscope-postgres

# From the release session after the VM operator confirms final backup and graceful shutdown.
gcloud compute instances stop "$VM" --project="$PROJECT" --zone="$ZONE"
```

### Verify a recovered data disk

Use a separate PG17 cluster for the drill and recovery. Create a temporary VM (`$RECOVERY_VM`) with its own private IP in `$ZONE`, the pinned PostgreSQL image, the same socket and HBA configuration, and `civiscope-boot-mode=restore`. Attach only the replacement data disk (`$RECOVERY_DISK`) as device `civiscope-data` with auto-delete off. In restore mode the bootstrap starts PostgreSQL and exits before schema creation, service installation or timer activation. The scratch VM has no serving DNS record or Cloud Run ingress.

For snapshot recovery, create the replacement with `gcloud compute disks create "$RECOVERY_DISK" --project="$PROJECT" --zone="$ZONE" --source-snapshot="$VERIFIED_SNAPSHOT" --type=pd-balanced`. For archive recovery, use an empty disk. Download with `gcloud storage cp "gs://$BACKUPS/citizen/$BACKUP_NAME.dump#$BACKUP_GENERATION" "$LOCAL_DUMP" --project="$PROJECT"` as the recovery operator. Use private scratch storage with mode `0600` and remove the downloaded copy after verification under the retention policy.

For the archive path, confirm the exact dump generation and checksum against the verified marker. Transfer the verified dump to the recovery VM. After creating the SQL logins and database owner as above, run these checks from its protected operator inbox. On a snapshot, verify existing roles and permissions against the pinned grant files and skip the archive import.

```bash
printf '%s  %s\n' "$BACKUP_SHA256" "$LOCAL_DUMP" | sha256sum -c -
test "$(sudo docker exec --user postgres civiscope-postgres psql -XqAt -d civiscope \
  -v ON_ERROR_STOP=1 -c "SELECT to_regnamespace('civiscope_ops') IS NULL")" = t
sudo docker exec -i --user postgres civiscope-postgres pg_restore --exit-on-error \
  --no-owner --no-acl --role=citizen_migrate -d civiscope < "$LOCAL_DUMP"
sudo docker exec -i --user postgres civiscope-postgres psql -X -v ON_ERROR_STOP=1 \
  -d civiscope < hosted-runtime-grants.sql
sudo docker exec -i --user postgres civiscope-postgres psql -X -v ON_ERROR_STOP=1 \
  -d civiscope <<'SQL'
GRANT civiscope_operator TO citizen_operator;
GRANT civiscope_runtime TO citizen_api;
GRANT civiscope_read_only TO citizen_read;
SQL
sudo docker exec -i --user postgres civiscope-postgres psql -X -v ON_ERROR_STOP=1 \
  -d civiscope < worker-grants.sql
```

For either source, verify the pinned schema revision, roles, socket logins, issuer, receipt replay, case data and job state. For the archive, verify that the migration owner owns the restored application schema and that applying the grant files restored ownership of the definer functions to `civiscope_registrar`. Reconcile suspensions, retirements, session cuts and accepted writes after the recovery point and get incident approval for any unrecovered writes. Match the disk's runtime login passwords to the serving boot disk's pinned profiles before serving. Apply any needed password reset through the local peer admin using the approved secret versions. Keep temporary operator files under `/run/civiscope-operator`.

### Cut over on the existing serving VM

This procedure assumes the existing serving VM and its boot disk are available. They retain `$VM_IP` (`10.82.13.2`), `$API_HOST`, the pinned CA trusted by the C revision, the lookup identity, runtime profiles and receipt key. Confirm the CA fingerprint against the approved `citizen-api-ca` version. If the serving boot disk, trusted CA or pinned settings are unavailable, keep writes closed and obtain a separate recovery decision. [Compute Engine stop behavior][vm-stop]

1. Close Firebase signup and Civiscope registration and route all web traffic to `$PREFLIGHT_WEB_REVISION` with the command above. Confirm revision traffic and ensure write-enabled revisions have no live tags. The serving API and worker must be stopped before detaching the source disk. Finish healthy in-flight jobs or contain them immediately if corruption is suspected. On the serving VM, run as the operator with `root=/var/lib/civiscope/operations`.

   ```bash
   sudo rm -f "$root/api.active" "$root/worker.active" "$root/backup.active"
   sudo systemctl stop civiscope-citizen-api civiscope-citizen-worker \
     civiscope-identity-refresh.timer civiscope-identity-refresh.service \
     civiscope-backup.timer civiscope-backup.service
   sudo grep -qxF 'HOSTED_ACCESS_MODE=read_only' "$root/api-read.env"
   sudo grep -qxF 'HOSTED_REGISTRATION_ENABLED=false' "$root/api-read.env"
   sudo install -m 0600 "$root/api-read.env" "$root/api.env"
   sudo docker stop --time 90 civiscope-postgres
   sudo umount /mnt/disks/civiscope
   ```

   Preserve the original disk and any forensic snapshot or dump. If the serving VM is unreachable, stop it from the release session and confirm `TERMINATED` before touching either disk. In that case clear the markers and install the read-only profile on its first `restore` boot, before any `serve` boot.

2. After verifying the recovered data, run `sudo docker stop --time 90 civiscope-postgres` and `sudo umount /mnt/disks/civiscope` on the scratch VM. From the release session stop it and detach its verified disk. Set `$ORIGINAL_DISK` to the serving disk recorded before the swap.

   ```bash
   gcloud compute instances stop "$RECOVERY_VM" --project="$PROJECT" --zone="$ZONE"
   gcloud compute instances detach-disk "$RECOVERY_VM" --project="$PROJECT" --zone="$ZONE" \
     --disk="$RECOVERY_DISK"
   CURRENT_DISK=$ORIGINAL_DISK
   NEXT_DISK=$RECOVERY_DISK
   ```

   Run this swap with `set -euo pipefail` in the release session. If any check fails, halt and inspect the attachments before retrying. The replacement must have no other attachment.

   ```bash
   test "$VM" != "$RECOVERY_VM"
   test "$CURRENT_DISK" != "$NEXT_DISK"
   disk_users=$(gcloud compute disks describe "$NEXT_DISK" --project="$PROJECT" --zone="$ZONE" \
     --format='value(users)')
   test -z "$disk_users"
   vm_status=$(gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" --format='value(status)')
   if [[ "$vm_status" != TERMINATED ]]; then
     gcloud compute instances stop "$VM" --project="$PROJECT" --zone="$ZONE"
   fi
   gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" --format=json |
     jq -e --arg disk "$CURRENT_DISK" --arg ip "$VM_IP" '
       .status == "TERMINATED" and .networkInterfaces[0].networkIP == $ip and
       any(.disks[]; .deviceName == "civiscope-data" and .boot == false and
         (.source | endswith("/disks/" + $disk)))'
   gcloud compute instances add-metadata "$VM" --project="$PROJECT" --zone="$ZONE" \
     --metadata=civiscope-boot-mode=restore
   gcloud compute instances detach-disk "$VM" --project="$PROJECT" --zone="$ZONE" --disk="$CURRENT_DISK"
   gcloud compute instances attach-disk "$VM" --project="$PROJECT" --zone="$ZONE" \
     --disk="$NEXT_DISK" --device-name=civiscope-data --mode=rw
   gcloud compute instances set-disk-auto-delete "$VM" --project="$PROJECT" --zone="$ZONE" \
     --disk="$NEXT_DISK" --no-auto-delete
   gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" --format=json |
     jq -e --arg disk "$NEXT_DISK" --arg ip "$VM_IP" '
       .networkInterfaces[0].networkIP == $ip and
       any(.metadata.items[]; .key == "civiscope-boot-mode" and .value == "restore") and
       any(.disks[]; .deviceName == "civiscope-data" and .autoDelete == false and
         (.source | endswith("/disks/" + $disk)))'
   gcloud compute instances start "$VM" --project="$PROJECT" --zone="$ZONE"
   ```

3. On the serving VM, verify the mount and that services are held. Recheck the restored revision, data, scoped logins and authority state. Clear all three activation files and install `api-read.env` as above now if the source VM was unreachable. Once the checks pass, set only `api.active` and stop PostgreSQL cleanly. From the release session, stop the VM, change its mode and start it again.

   ```bash
   # Serving VM, in restore mode.
   device=$(readlink -f /dev/disk/by-id/google-civiscope-data)
   test -b "$device"
   test "$(findmnt -n -o SOURCE --mountpoint /mnt/disks/civiscope)" = "$device"
   sudo docker exec --user postgres civiscope-postgres pg_isready -d civiscope
   for unit in civiscope-citizen-api civiscope-citizen-worker \
     civiscope-identity-refresh.timer civiscope-backup.timer; do
     if sudo systemctl is-active --quiet "$unit"; then
       echo "Recovery service unexpectedly active: $unit" >&2
       exit 1
     fi
   done

   # After verifying data and authority state and installing the read-only profile.
   sudo test ! -e "$root/worker.active"
   sudo test ! -e "$root/backup.active"
   sudo cmp "$root/api-read.env" "$root/api.env"
   sudo touch "$root/api.active"
   sudo docker stop --time 90 civiscope-postgres

   # Release session, keeping all web traffic on the C revision.
   gcloud compute instances stop "$VM" --project="$PROJECT" --zone="$ZONE"
   gcloud compute instances add-metadata "$VM" --project="$PROJECT" --zone="$ZONE" \
     --metadata=civiscope-boot-mode=serve
   gcloud compute instances start "$VM" --project="$PROJECT" --zone="$ZONE"
   test "$(gcloud compute instances describe "$VM" --project="$PROJECT" --zone="$ZONE" \
     --format='value(networkInterfaces[0].networkIP)')" = "$VM_IP"
   ```

4. Repeat the C network, signup and read-only checks against the existing hostname and CA. Require `/ready` to report `read_only`, Cloud Run to reach private TLS with the pinned trust PEM, and the worker and backup timer to stay inactive. Run and verify a fresh backup before enabling ongoing backups.

   ```bash
   # Serving VM. Verify the archive and marker by generation before enabling the timer.
   sudo systemctl start civiscope-backup.service
   # After verification:
   sudo touch "$root/backup.active"
   sudo systemctl enable --now civiscope-backup.timer

   # Release session. Transfer the existing snapshot schedule to the active data disk.
   gcloud compute disks add-resource-policies "$NEXT_DISK" --project="$PROJECT" --zone="$ZONE" \
     --resource-policies=citizen-six-hourly
   gcloud compute disks remove-resource-policies "$CURRENT_DISK" --project="$PROJECT" --zone="$ZONE" \
     --resource-policies=citizen-six-hourly
   DISK=$NEXT_DISK
   ```

   Record the active disk, backup generation and next snapshot time. Keep the original disk detached for the approved retention period. Start the worker or install the write API profile only after separate approval to reopen writes. Keep Firebase signup closed unless that approval also opens a registration window.

5. If storage, schema, authority state, IP, TLS, read-only smoke or backup verification fails, keep signup and writes closed. Stop the services and PostgreSQL and remove the activation files as in step 1, then stop the VM and set `civiscope-boot-mode=restore` with the step 2 commands. If the original disk is verified safe and the replacement has accepted no citizen or worker writes, repeat the serving VM swap in step 2 with `CURRENT_DISK=$RECOVERY_DISK` and `NEXT_DISK=$ORIGINAL_DISK`, then repeat steps 3–4. Inspect the snapshot policies first. Add the policy to the active disk if missing and remove it from the rejected disk if present. If a failed command already detached the current disk, confirm the VM is stopped in `restore` with no device named `civiscope-data`, then continue at the attachment command with the approved disk. If the replacement has accepted writes or the original disk is unsafe, preserve both disks and keep the fence while preparing a new recovery decision and data reconciliation.

At shutdown, record which resources are retained, their expiry, and the owner of each cleanup. If public hosting ends with the event, include removal of the candidate Cloud Run service in the approved shutdown and record its final revision and digest first. Verify compute and any recovery VM are stopped or removed, and review residual disk, snapshots, bucket versions, registry and Secret Manager costs. Retain the verified backup through its approved window.

Monitor edge 5xx and p95 latency, API lookup/credential refresh failures, host memory/disk and oldest pending job. Alert both operators for OOM, under 1 GiB RAM headroom, data disk above 75%, pending jobs older than two minutes during writes, verification older than 26 hours, a missing snapshot run, and TLS expiry within seven days. Use a public HTTPS check for `/login` and a bounded VM-side check for private API, worker and database signals. Use metadata-free logs and metrics.

## Capacity and planning cost

| Resource | Candidate inventory |
| --- | --- |
| Project and identity | One dedicated Firebase/GCP project and web Auth app, four workload service accounts and two scoped custom roles. Infrastructure operators use individual Google principals. Test accounts use Firebase. |
| Network | One custom VPC, two dedicated subnets, private DNS record, IAP SSH ingress, Cloud Run-to-API listener ingress and a private Google HTTPS egress rule. |
| Web | One Cloud Run service, `europe-west9`, 1 vCPU, 512 MiB, min 0, max 2, concurrency 8 and 15 s timeout. Public HTTPS on the Cloud Run hostname. |
| Compute and database | One Shielded COS `e2-standard-2` in `europe-west9-a`, 10 GiB boot and 20 GiB data disk. One private API, one BM25 worker, socket-only PostgreSQL 17, plus time-limited scratch capacity for the recovery drill. |
| Storage and operations | One local-to-project Docker repository, private build staging bucket, versioned backup bucket, disk snapshot schedule, named Secret Manager entries, logging exclusions, monitoring and budget alerts. |

Estimate as of 28 November 2026. Paris on-demand Linux, 30 GiB balanced PD, one worker, request-billed web with min 0, up to 100,000 requests and 10 GiB edge transfer, 10 GiB stored backups, 20 GiB incremental snapshots and 5 GiB registry. Estimate one hosted build and one time-limited recovery drill. These USD allowances assume no credits and exclude tax. Confirm the billing-account EUR SKUs and recovery scratch estimate under A. [Google Cloud calculator][calculator]

| Item | Monthly USD | Basis |
| --- | ---: | --- |
| VM | ~57 | Paris `e2-standard-2`, about $0.078/hour, 2 vCPU and 8 GiB. The 4 GiB size would save about $28/month and needs a separate measured load decision. |
| Persistent disks | ~3.50 | 30 GiB at about $0.116/GiB-month. |
| Backups, snapshots, registry | ~2–5 | Depends on compression, unique changed blocks, soft-delete and retained digests. |
| Cloud Run, transfer, logs, secrets and builds | ~0–10 | Low-volume allowance. Check shared free-tier headroom, idle min instances, logging volume and build minutes. |
| Firebase Auth | ~0 | Password and Google only at the proposed test volume. An approved Identity Platform upgrade on Blaze includes a free tier of 50,000 monthly active users for these providers. Confirm pricing and available quota under A/B if needed. [Firebase Auth plans][auth-plans] |
| Total | **~$63–76/month** | **~$7–12 for 72 hours**, or **~$15–22 for seven days**, plus continuing storage after stop. The VM alone is about $5.62 for 72 hours or $13.10 for seven days at $0.078/hour. |

The single zonal VM can interrupt API, worker and database together. The 8 GiB shape leaves room for the 768 MiB API, 2 GiB worker, 1 GiB DB and 768 MiB backup verifier alongside the host. Cloud Run max 2 × concurrency 8 bounds web concurrency below the 19 ordinary PostgreSQL slots, leaving room for the worker and separate operator/peer reserves. Use one worker and the fixed queue limits. Check cold-start and Direct VPC behavior at min 0 before considering reserved capacity. The estimate uses Private Google Access and Direct VPC egress without a NAT, public VM address or external load balancer. Storage continues to bill after the VM stops. [Compute prices][compute-prices] · [Cloud Run prices][run-prices] · [Storage prices][storage-prices] · [Registry prices][registry-prices] · [Firebase prices][firebase-prices]

[coordination]: https://github.com/AnasAEA/civiscope/issues/98
[abdel]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7230172270
[operator-decision]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7236255515
[backend]: https://github.com/AnasAEA/civiscope/issues/98#issuecomment-7229875871
[frontend]: https://github.com/AnasAEA/civiscope/commit/99b98858612bef94dde0d23dae0cbd22eb57a77c
[frontend-acceptance]: https://github.com/AnasAEA/civiscope/pull/100#pullrequestreview-6098342155
[frontend-ci]: https://github.com/AnasAEA/civiscope/actions/runs/46082301939
[frontend-followup]: https://github.com/AnasAEA/civiscope/pull/100#issuecomment-7236621764
[system-review]: https://github.com/AnasAEA/civiscope/pull/100#issuecomment-7236590725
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
[firebase-users]: https://firebase.google.com/docs/auth/users#user_self-service
[firebase-import]: https://firebase.google.com/docs/auth/admin/import-users#import_users_without_passwords
[firebase-auth-errors]: https://firebase.google.com/docs/reference/js/auth#autherrorcodes
[idp-users]: https://docs.cloud.google.com/identity-platform/docs/concepts-manage-users#user_self-service
[auth-config]: https://docs.cloud.google.com/identity-platform/docs/reference/rest/v2/Config#Permissions
[get-auth-config]: https://docs.cloud.google.com/identity-platform/docs/reference/rest/v2/projects/getConfig
[auth-iam]: https://docs.cloud.google.com/identity-platform/docs/access-control
[auth-rest]: https://docs.cloud.google.com/identity-platform/docs/use-rest-api#sign_up_with_email_password
[auth-idp]: https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/signInWithIdp
[auth-plans]: https://firebase.google.com/docs/auth#identity-platform
[google-auth]: https://firebase.google.com/docs/auth/web/google-signin
[email-handler]: https://firebase.google.com/docs/auth/custom-email-handler
[sender]: https://firebase.google.com/docs/auth/email-custom-domain
[firebase-limits]: https://firebase.google.com/docs/auth/limits
[run-urls]: https://docs.cloud.google.com/run/docs/triggering/https-request
[run-public]: https://docs.cloud.google.com/run/docs/authenticating/public
[run-health]: https://docs.cloud.google.com/run/docs/configuring/healthchecks
[vm-stop]: https://docs.cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview#comparison-table
[postgres-connections]: https://www.postgresql.org/docs/17/runtime-config-connection.html
[calculator]: https://cloud.google.com/products/calculator
[compute-prices]: https://cloud.google.com/products/compute/pricing/general-purpose
[run-prices]: https://cloud.google.com/run/pricing
[storage-prices]: https://cloud.google.com/storage/pricing
[registry-prices]: https://cloud.google.com/artifact-registry/pricing
[firebase-prices]: https://firebase.google.com/pricing
