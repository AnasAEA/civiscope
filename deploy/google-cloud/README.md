# Civiscope reader on Google Cloud

This runbook covers the reader build and its own staging and publication path. For the
private workspace candidate, see [Paris integration staging](integration/README.md). The
[open citizen deployment draft](https://github.com/AnasAEA/civiscope/pull/110) covers a separate project.

## Local rehearsal

Use Docker, Node 22 with Corepack, uv, and Chrome. Keep the recording outside the repository. The live opt-in uses the reviewed scope of the drought rehearsal in [PR #68][pilot]. Check the source paths, [publisher terms][govuk-terms] and text before collecting or approving an export.

```bash
git fetch origin pull/68/head
git worktree add --detach ../civiscope-drought-pilot 059a392227d509be09788f2efed5ba217b238603
PILOT="$(cd ../civiscope-drought-pilot/apps/api/experiments && pwd)"
READER="$(pwd)"
RECORDING="$(mktemp -d)"
(cd apps/api && uv sync --locked)
(cd apps/web && corepack pnpm install --frozen-lockfile)

cd apps/api
uv run --locked python experiments/hosted_drought.py --pilot-directory "$PILOT" \
  --live --verify-backup --output "$RECORDING/drought-v1.json"
uv run --locked python experiments/hosted_drought.py --pilot-directory "$PILOT" \
  --offline --output "$RECORDING/unavailable.json"
cd "$READER"
deploy/google-cloud/local-image.sh
cd apps/web
corepack pnpm test:hosted:browser "$RECORDING/drought-v1.json" "$RECORDING/screenshots"
```

The experiment creates a fresh loopback PostgreSQL container, runs the API and both worker jobs, and exports the resulting V1. The owner verifies removal of the disposable schema and stops the container. The optional recovery check restores the same V1 into a second temporary database before cleanup. The offline rehearsal injects DNS failure and exports nothing. If cleanup is interrupted, identify the exact disposable container by its run's loopback address and stop it. Keep shared databases and fixtures out of the rehearsal.

The recorded live collection was on November 23, from 12:20:58 to 12:21:01 UTC. The worker published V1 at 12:21:03 UTC. Policy `govuk-drought-demo@2026-11-23-r2` used four page attempts out of four allowed and five HTTP attempts including robots.txt. Four pages were stored, with three observed hyperlinks, three exact shared-text matches, three machine suggestions and 15 exact quotations. The four pages are the [Environment Agency drought index][source] and three weekly reports linked from it. They represent one publisher. The reader links each excerpt to its stored provenance and the original document.

Show the directory, open the drought question, and expand one observed hyperlink. Follow **Open highlighted evidence** and compare the passage with the original. Return to the dossier to explore machine suggestions, coverage limits, and the V1 release history. V1 has no approved corrections or evidence request set. The second-version replay used by the browser test is confined to its disposable test catalog. Keep the live screenshots and prior approved publication available for rehearsal if GOV.UK is temporarily unavailable.

## IAM-only staging

Use a dedicated account context. Get approval for the project and spend before creating these resources. Select the eligible billing account explicitly and create a project with a unique suffix. The deployer needs project creation and billing-link permissions, plus administration rights on the dedicated project and permission to act as its builder and runtime service accounts.

```bash
export CLOUDSDK_CORE_ACCOUNT='YOUR_GOOGLE_ACCOUNT'
PROJECT='civiscope-adopt-2026-replace'
REGION='europe-west9'
BILLING_ACCOUNT='YOUR_APPROVED_BILLING_ACCOUNT'
gcloud billing accounts list
gcloud projects create "$PROJECT" --labels=app=civiscope
gcloud billing projects link "$PROJECT" --billing-account="$BILLING_ACCOUNT"
gcloud billing projects describe "$PROJECT"
gcloud run regions list --project="$PROJECT"

# Use a clean checkout at the reviewed commit.
deploy/google-cloud/cloud.sh stage "$PROJECT" --approved-spend

gcloud run services get-iam-policy civiscope-reader --project="$PROJECT" --region="$REGION"
URL=$(gcloud run services describe civiscope-reader --project="$PROJECT" --region="$REGION" \
  --format='value(status.url)')
curl --silent --output /dev/null --write-out '%{http_code}\n' "$URL/"
gcloud run services proxy civiscope-reader --project="$PROJECT" --region="$REGION" --port=8080
```

Open `http://localhost:8080` while the authenticated reader proxy is running. This proxy serves only the isolated reader. For direct HTTPS smoke checks, send an identity token from an approved Google principal with `roles/run.invoker`. Keep the operator API and existing loopback demo separate. Unauthenticated access to staging should return 401 or 403. Confirm the Cloud Run quota and check project billing for build, image, bucket, and request usage. Create a project-scoped budget with actual-spend alerts at €5, €10 and €15. Budget notifications may lag.

The reader uses only a private Cloud Storage bucket with object versioning, uniform bucket IAM and public access prevention. The runtime account has bucket-scoped read access. Cloud Build uses a dedicated builder with the documented Cloud Run builder role. The service uses Google-managed TLS, request-based billing, zero minimum and two maximum instances, concurrency 16, a 15-second timeout, and HTTP health and readiness endpoints. No application secret is needed by the reader. The request path does not initiate acquisition.

## Export and publish

Keep the selection and export files private until review. Prepare a JSON selection with the following structure. Each record UUID must be a stored immutable publication. Use the actual source URLs and relationship IDs from that version. Each optional correction needs its explicit event UUID. A public note is operator-authored and reviewed. Leave request IDs empty until the operator has a reviewed response from an authorized, publication-scoped read. The merged [evidence-request API][requests] uses loopback and development identity.

```json
{
  "investigations": [
    {
      "slug": "england-drought",
      "title": "England’s November drought reports",
      "question": "What did the Environment Agency report about drought in England?",
      "summary": "Explore the dates and evidence in the Environment Agency’s reports.",
      "versions": [
        {
          "record_id": "00000000-0000-0000-0000-000000000000",
          "source_urls": [
            "https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports"
          ],
          "relationship_ids": [],
          "corrections": [],
          "request_ids": []
        }
      ]
    }
  ]
}
```

Run the exporter where the database is already reachable. Use a read-only database account with schema usage and SELECT access to `machine_versions`, `investigation_jobs`, `corrections` and `public_request_refs` (read when the selection approves evidence requests, for their public `ref`). If the operator environment uses Secret Manager, grant the operator `roles/secretmanager.secretAccessor` on the export DSN secret alone. Provide the connection details without printing them, and turn off shell tracing before using them.

```bash
(
  set +x
  export CIVISCOPE_EXPORT_DATABASE_URL
  CIVISCOPE_EXPORT_DATABASE_URL=$(gcloud secrets versions access latest \
    --secret=civiscope-export-dsn --project="$PROJECT") || exit 1
  cd apps/api
  uv run --locked python -m civiscope_api.publication_export \
    --approval /private/selection.json --output /private/catalog.json
)
```

The approved request adapter takes `--requests /private/requests.json`, a JSON object keyed by version record UUID with the corresponding reviewed endpoint responses. It limits each response to approved, published evidence references and stays unavailable until an authorized export can obtain the actual data.

Review all exported text and redact by changing the selection and exporting again. Explicitly approve the selected candidate bytes and the versioned object to be replaced. Compare the previous and new generations. The deployment command validates the catalog, checks any retained public version is identical, and uses a generation precondition to reject concurrent publication. Publishing a generation can make it visible immediately when the reader is public.

```bash
CATALOG='path/to/reviewed-catalog.json'
OBJECT="gs://$PROJECT-publications/catalog.json"
GENERATION=$(gcloud storage objects describe "$OBJECT" --project="$PROJECT" --format='value(generation)')
deploy/google-cloud/cloud.sh publish "$PROJECT" "$CATALOG" "$GENERATION" --approved-publication
APPROVED_GENERATION=$(gcloud storage objects describe "$OBJECT" --project="$PROJECT" \
  --format='value(generation)')
```

On the private HTTPS deployment, verify the dossier, an exact quote anchor, source links and a catalog update without a new revision. Check 404 for `/demo`, `/reports` including POST, `/portal`, `/receipts/<id>`, `/investigations/<id>`, an unlisted `/cases/<id>`, missing versions and missing evidence. Verify readiness on a valid catalog and browser behavior on a recoverable invalid catalog in a disposable rehearsal. Verify the deployment principal, runtime service account, actual revision and exact catalog generation before release. Workers and participant feedback remain in the separate environment.

After separate approval for public access, pause catalog updates, recheck the reviewed generation, and add only Cloud Run Invoker access for public visitors. If an organization policy rejects that binding, stop for review. Check HTTPS and the same route denials without any credentials.

```bash
deploy/google-cloud/cloud.sh release "$PROJECT" "$APPROVED_GENERATION" --approved-public-release
```

## Recovery and shutdown

To close public access, remove the public invoker binding and verify an unauthenticated HTTPS request is denied. Keep IAM enforcement enabled. To roll back the application, identify a reviewed prior revision and shift 100% of traffic to it. To roll back the publication, pause publishers and copy a previously approved generation to a local file. Use the same publish command with the current generation precondition. Keep the service private while investigating a privacy issue. A previous Cloud Run revision and a previous catalog generation can be restored independently.

```bash
gcloud run services remove-iam-policy-binding civiscope-reader --project="$PROJECT" --region="$REGION" \
  --member=allUsers --role=roles/run.invoker
gcloud run revisions list --service=civiscope-reader --project="$PROJECT" --region="$REGION"
gcloud run services update-traffic civiscope-reader --project="$PROJECT" --region="$REGION" \
  --to-revisions="$REVIEWED_REVISION=100"
gcloud storage ls --all-versions "$OBJECT" --project="$PROJECT"
gcloud storage cat "$OBJECT#$REVIEWED_GENERATION" --project="$PROJECT" > /private/rollback.json
```

For a persistent private PostgreSQL operator store, back up before rehearsals or publishing updates. Use existing approved private storage for encrypted backups. Use configured connection variables and protected credentials with tracing off. Restore into a disposable database and verify the expected immutable version IDs and available artifacts before relying on a backup.

```bash
pg_dump --format=custom --no-owner --no-acl --file /private-backups/civiscope.dump
pg_restore --exit-on-error --no-owner --no-acl --dbname "$EMPTY_RECOVERY_DATABASE" \
  /private-backups/civiscope.dump
```

At event close on December 4, close public access and stop any dedicated private VM. Decide what approved snapshots, app revisions and private backups to retain, then delete unused Cloud Run revisions and service, images, dedicated storage generations and secrets. Check bucket soft-delete retention, disk snapshots, reserved addresses and NAT if present. Check the Civiscope project report after billing has settled. Retire the dedicated project once retention and charges are reconciled. Every cloud command should carry the Civiscope project explicitly.

[pilot]: https://github.com/AnasAEA/civiscope/pull/68
[requests]: https://github.com/AnasAEA/civiscope/pull/70
[source]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports
[govuk-terms]: https://www.gov.uk/help/terms-conditions
