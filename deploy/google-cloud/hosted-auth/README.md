# Hosted identity on the private API

This is the identity configuration for the staged API. Keep the current private VM listener and public-source egress closed until the hosted boundary, network path and source policy have passed independent deployment review. The public reader continues to build and run from `apps/web/hosted`.

## Identity and authorization

The browser sends a Firebase ID token as `Authorization: Bearer …` to a same-origin Next.js handler. The handler sends that token to the API and sets `X-Civiscope-Workload-Authorization: Bearer …` from its own Cloud Run metadata identity endpoint. Discard any browser-supplied workload header. Request the token for the fixed `HOSTED_WORKLOAD_AUDIENCE`; use the same exact value on the VM. Configure the permitted service account's immutable numeric `uniqueId` as `HOSTED_WORKLOAD_SUBJECT`. Obtain it by describing the reviewed reader service account. Use a distinct audience and service account for each environment. [Cloud Run service authentication](https://docs.cloud.google.com/run/docs/authenticating/service-to-service)

Use `HostedIdentity.authenticate(request.headers)` at the boundary of every hosted participant route before looking up a record or checking the user. It verifies the Google token signature, issuer, audience and exact service account subject. The Firebase verifier checks the configured project's Google-provider token, including provider-side revocation and disabled status. The signed `auth_time` is used for the database session cutoff. The database binding loader reads the enabled principal, binding revocation and timestamp cutoff and reloads under the authorization transaction. The #76 migration and runtime grants must provide that loader and preserve its locks without granting authority-column updates to the runtime role.

Invalid workload access returns `403` with `Workload access required`. The Next.js handler treats that as a private service failure and gives the browser a generic `503`. Invalid or revoked tokens and sessions older than the database cutoff return `401` with `Valid sign-in required`. A disabled account, disabled principal, or an absent or revoked binding returns `403` with `Participant access required`. A missing grant returns the scoped `403` or `404` from the investigation authorization layer. Certificate, provider or metadata failures return `503` with `Hosted identity is unavailable`. Use `Cache-Control: no-store` and keep both tokens out of URLs, response bodies and logs. [Firebase session checks](https://firebase.google.com/docs/auth/admin/manage-sessions)

## Keyless runtime and outbound access

- Use the dedicated `civiscope-stage-api` service account with the custom role in `identity-reader-role.yaml`. The account lookup requires `firebaseauth.users.get`. Keep `GOOGLE_APPLICATION_CREDENTIALS`, SDK emulator settings and metadata endpoint overrides out of the hosted environment. [Identity Platform account lookup](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/projects.accounts/lookup)
- Enable Identity Toolkit for the dedicated project. Route `identitytoolkit.googleapis.com` for account lookup and `www.googleapis.com` for the Firebase and Google signing certificates through Private Google Access. Use private DNS records, routes and the approved HTTPS egress to the private Google APIs VIP on the dedicated subnet. Verify both hostnames from the actual API container. Private Google Access does not give that process permission to write Firebase accounts. [Private Google Access configuration](https://docs.cloud.google.com/vpc/docs/configure-private-google-access)
- The host uses its metadata service to call `iamcredentials.googleapis.com` through Private Google Access. Give the attached VM identity only `iam.serviceAccounts.getAccessToken` on the dedicated API account for this action. `project-lookup-token.sh` writes a read-only projection of a ten-minute, Identity Toolkit-scoped token to `/run/civiscope-credentials/firebase.json`. Run the script as root on a two-minute timer after enabling hosted staging. Bind-mount its parent directory read-only into the API container with group 10001. The API can only refresh from that projection. It fails closed if the file is unavailable or expired. [Service account impersonation](https://docs.cloud.google.com/iam/docs/service-account-impersonation)
- Block the API and collector namespaces from metadata and keep the VM backup identity on the host. The API container needs HTTPS to `identitytoolkit.googleapis.com` and `www.googleapis.com`. The collector needs no Firebase credential. The reader gets its own workload ID token from Cloud Run metadata. This uses neither service account keys nor an outbound call to `oauth2.googleapis.com`.
- `api-env.example` shows the stage inputs. Keep the API root filesystem read-only and give the Firebase certificate cache a 16 MiB writable `/tmp` tmpfs with `noexec,nosuid,nodev`. Certificate and account lookup attempts and the Google signing certificate fetch use a five-second HTTP timeout. Set an overall request deadline and bounded authentication concurrency at the hosted listener, and test slow or unavailable provider responses before accepting traffic.

The current Paris VM uses its attached identity for registry reads and backup writes. The projected API identity has only Firebase lookup access. Keep the metadata block in the VM bootstrap for the reviewed API container's fixed bridge subnet. Verify the block and backup bucket denial again after every network or runtime configuration change.

## Private hop

Use Direct VPC egress on the dedicated staging reader subnet `10.81.12.0/26`. Allow that subnet to reach only TCP 8443 on the tagged stage VM. Bind the TLS listener to its private address, `10.81.13.2`, and use the private name `civiscope-integration-api.internal` in the certificate and fixed workload audience. Trust that certificate chain in the reader. The Firebase participant token and independently verified workload token remain required. PostgreSQL stays unreachable from the reader subnet. Preserve the VM's deny-by-default internet egress. [Cloud Run Direct VPC egress](https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc)

## Operator enrollment

Agree the person's identity and exact requested grants through the operator's existing out-of-band contact. Have the person sign in to the dedicated project with their Google account and prove possession in a private enrollment session using a fresh token. The operator verifies it with the same Firebase verifier, including provider revocation and recent `auth_time`, and confirms the proof with the person. A copied email address or UID alone is insufficient. Do not ask for a password, token in chat, or reuse an access token from another project.

Over IAP, use the separate enrollment role to bind the verified issuer and subject to a named principal and issue only the agreed collection or investigation grants. Record the operator action in the audit log without the token or provider claims. Verify that the participant can access only their own grant and that a second account cannot claim that binding. Use the same role to disable the principal, revoke a binding or advance its session cutoff, then verify the old session is refused. Keep enrollment and grant mutation out of the HTTP API and API runtime grants.

## Acceptance before traffic

Build the hosted artifact and run `node hosted/tests/assert-isolated-build.mjs hosted/.next` from `apps/web`. Confirm `/demo` and its subroutes return 404 in the deployed candidate and that its environment contains no development credentials. In private staging, verify missing or forged workload tokens, another service account, an incorrect audience, a disabled Firebase account, a revoked database binding, and provider/metadata failure. Verify the reader and VM with their attached identities, their exact private route and the reviewed role grants. Hosted writes and traffic promotion need separate approval.

### Assemble a reviewed candidate

Use exact, reviewed SHAs for the three changes. Put the integration branch in a fresh worktree and resolve contract conflicts there. The backend needs persistent issuer/subject bindings, token cutoff, lock-only runtime grants and a deployment marker. For authentication-only staging, require the backend to start with participant mutations disabled and without enabling a live source. The frontend needs the hosted handlers and the authenticated private API origin. Run the backend with the reviewed runtime role on a disposable PostgreSQL database before applying migrations on the VM.

```bash
git fetch origin main "$AUTH_REF" "$BACKEND_REF" "$FRONTEND_REF"
git worktree add -b integration/hosted-staging ../civiscope-combined origin/main
cd ../civiscope-combined
git merge --no-ff --no-edit "$AUTH_SHA"
git merge --no-ff --no-edit "$BACKEND_SHA"
git merge --no-ff --no-edit "$FRONTEND_SHA"
(cd apps/api && uv run --locked --extra hosted pytest)
(cd apps/web && corepack pnpm build:hosted && node hosted/tests/assert-isolated-build.mjs hosted/.next)
```

Publish both reviewed images by digest in the dedicated registry. Take and verify a private backup first using `civiscope-backup.service`. Apply only the reviewed migration and role scripts supplied by the backend branch. Keep live collection and participant writes off. On the VM, install the reviewed API with the token projection, metadata block, TLS and the fixed audience. Start the listener on the private IP before adding ingress. Use the dedicated staging subnet and VM tag, and verify the port with the read-only security probe.

```bash
PROJECT=civiscope-adopt-2026-anas
REGION=europe-west9
STAGE=civiscope-integration
PREVIOUS=civiscope-integration-00002-pd9
gcloud compute firewall-rules create civiscope-stage-private-api \
  --project="$PROJECT" --network=civiscope-integration --direction=INGRESS \
  --allow=tcp:8443 --source-ranges=10.81.12.0/26 --target-tags=civiscope-stage-vm
gcloud run deploy "$STAGE" --project="$PROJECT" --region="$REGION" \
  --image="$FRONTEND_IMAGE_DIGEST" --no-traffic --tag=combined-candidate \
  --min=0 --max=1 --concurrency=8 --timeout=15s \
  --invoker-iam-check --no-allow-unauthenticated
```

Use the reviewed hosted environment values and TLS trust configuration from the frontend branch. Confirm that the service still has the private catalog mount, Direct VPC settings and the staging reader identity. Test the tagged candidate through IAM first. Record both image digests, the prior revision, the database migration and backup marker. Run desktop and mobile checks, private-route denials and the workload and Firebase denial cases. Independent acceptance and approval are required before assigning staging traffic to that revision.

### Roll back staging

First close admissions and stop the private hosted worker if it was started. Move staging traffic back to the baseline revision and remove the candidate tag. Close the scoped API ingress and stop its listener and token refresh timer. Keep the verified archive and data disk. If a schema change prevents reuse of the prior API, restore the verified backup to a separate database and verify it before repointing the service. Avoid downgrading the only persisted copy in place.

```bash
gcloud run services update-traffic "$STAGE" --project="$PROJECT" --region="$REGION" \
  --to-revisions="$PREVIOUS=100" --remove-tags=combined-candidate
gcloud compute firewall-rules delete civiscope-stage-private-api --project="$PROJECT" --quiet
```

Check the staging IAM binding and readiness again. Compare the public reader's serving revision and catalog generation with their recorded values.
