# Release the public-web investigation

B1 is the cloud operator. Run the cloud commands in this document after explicit deployment
authorization. The release manifest delivered with the two OCI archives binds their exact Git
commit, tree and image digests. The public Gate D service keeps its separate deployment and
citizen database.

## What participants can do

An invited participant can investigate a public HTTPS article, follow admitted publisher links,
read exact quotes and compare claims. The owner can give another participant access. A successful
evidence submission publishes a new version while the earlier versions stay readable. A source
that yields no stored evidence fails without changing the last publication. Comparison v2 and
rules v4 are the release methods.

## Paris resources

| Component | Warm / max | CPU and RAM | Execution |
| --- | ---: | --- | --- |
| Public web | 2 / 6 | 2 vCPU, 1 GiB | Request based, concurrency 24 |
| Gateway | 1 / 3 | 2 vCPU, 1 GiB | Request based, concurrency 24 |
| Analyzer | 1 / 5 | 4 vCPU, 8 GiB | Request based, one analysis per instance, 45 s subprocess deadline |
| Collector | Five admitted executions globally | 2 vCPU, 1 GiB per task | One task per execution, 120 s task timeout, zero retries |

The hosted analyzer has CPU and memory headroom for an offline semantic model after separate
evaluation. This release uses the current rules and packages no model weights. Collector checks
still bound every initial run to five pages, five origins, depth two, a 22-second collection
window and zero retries. A contribution fetches one page. Capture, analysis input and analysis
output are capped at 6 MB, 24 MB and 16 MB respectively. The gateway rejects new collection
attempts from 17:58 UTC on December 5, so the final accepted task has its full task window before
shutdown. Authentication and reads expire at 18:00 UTC.

The release defaults to **600 collection attempts**, **five simultaneous investigations**,
**12 attempts per participant per hour**, **five successful contributions per investigation**,
**12 granted participants per investigation**, **64,000 authenticated requests**, and **8 GiB**
of evidence downloads. Firestore in Paris stores each investigation in a separate document.
A conditional atomic commit reserves capacity and writes the investigation together. Its
lifetime counters survive new gateway instances. The gateway leases request quota in blocks of
128. A restart can burn unused quota and cannot add more. Versioned regional Cloud Storage
holds immutable captures and publications. Cloud Run verifies workload identity at ingress.
[Firestore locations](https://docs.cloud.google.com/firestore/native/docs/locations) · [Firestore preconditions](https://docs.cloud.google.com/firestore/docs/reference/rest/v1/Precondition)

| Identity | Access |
| --- | --- |
| Web | Invokes gateway, reads the proxy and invite secrets |
| Gateway | Invokes analyzer, reads its proxy secret, controls only the collector Job, reads/writes the live bucket and Firestore in the dedicated project |
| Collector | Invokes gateway with a workload token and a per-operation callback nonce |
| Analyzer | Zero resource grants and no secret mounts |
| Cutoff | Can update the three named live Cloud Run services through Cloud Scheduler |

The collector and gateway have no VPC attachment. The analyzer uses Direct VPC egress for
all ordinary traffic, a dedicated IPv4 subnet with an egress deny rule, and no NAT, peering or
Private Google Access. Platform metadata remains reachable to the sandbox and the analyzer
identity has no resource grants. The defense-in-depth socket guard is also enabled in the
analysis process. Neither the live network nor a live identity is connected to Gate D.
[Cloud Run IAM](https://docs.cloud.google.com/run/docs/authenticating/overview) · [Direct VPC egress](https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc)

## Gross cost and billing gate

Budget **€43 additional gross** for the selected 600-attempt profile and at most 96 hours of warm
capacity. Combined with the existing €23.73 gross projection, that is **€66.73**, with **€8.27**
remaining against €75 through December 5 at 18:00 UTC. This is a conservative planning scenario
using public USD list prices, €1 per USD, 20% VAT, no free tier, and no promotional credit deduction.

| Item | Pre-tax allowance |
| --- | ---: |
| Warm idle instances, at most 96 h | $18.15 |
| 600 collector tasks at the 120 s ceiling | $2.74 |
| 600 analyzer calls at 60 s and 600 gateway callbacks at 85 s | $6.76 |
| 64,000 requests through web and gateway at 0.35 s per hop, plus request fees | $2.40 |
| 10 GiB public egress including the evidence cap and static assets | $2.30 |
| Firestore and backups, storage, registry, secrets, Scheduler and logs | $2.15 |
| **Pre-tax planning subtotal** | **$34.50** |

€43 includes tax and a contingency over the subtotal. Request time and anonymous asset traffic
are planning assumptions. Billing alerts and spend caps can lag. Before starting warm services:

1. Verify the selected project is linked to the intended EUR billing account. Confirm the
   Welcome credit has a usable balance and expires after December 5. Confirm the exact credit
   scope on the Credits page and verify actual SKU credit treatment after the private smoke test.
   Keep the budget gross regardless of credit treatment.
2. Keep the existing Citizen event €25 gross alert. Set a new live-project alert at €35 before
   tax, excluding all credits, with 50%, 80% and 100% thresholds. Set a combined event alert
   for the relevant Civiscope projects at €62.50 before tax, excluding credits. At 20% VAT this
   corresponds to the €75 gross ceiling. If the account supports the Cloud Run spend-cap
   feature, set a **€35 live-project Cloud Run cap** in addition to the alerts.
3. Save the IDs and scope of the controls in the private release record. Confirm Scheduler,
   Cloud Run and Firestore are eligible in the project. Set an operator alert for unexpected
   service usage and review costs before opening public ingress.

Once the approved live project exists, these create new alerts. If matching alerts exist,
update them in the billing console with the same scope instead of creating duplicates.

```bash
gcloud billing budgets create --billing-account="$LIVE_BILLING_ACCOUNT" --billing-project="$LIVE_PROJECT" \
  --display-name='Civiscope live • gross alert' --budget-amount=35EUR \
  --filter-projects="projects/$LIVE_PROJECT_NUMBER" \
  --credit-types-treatment=exclude-all-credits --start-date=2026-12-01 --end-date=2026-12-06 \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1
gcloud billing budgets create --billing-account="$LIVE_BILLING_ACCOUNT" --billing-project="$LIVE_PROJECT" \
  --display-name='Civiscope hackathon • combined gross alert' --budget-amount=62.50EUR \
  --filter-projects="$CIVISCOPE_BUDGET_PROJECTS" \
  --credit-types-treatment=exclude-all-credits --start-date=2026-11-28 --end-date=2026-12-06 \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1
```

Export the two created budget IDs as `LIVE_PROJECT_BUDGET_ID` and `LIVE_TOTAL_BUDGET_ID`.
The deploy and open commands verify the account, amount, project scope and credit exclusion.
Set `CIVISCOPE_BUDGET_PROJECTS` to the comma-separated `projects/NUMBER` resources included
in the existing projection and the dedicated live project. Budget dates cover the selected
days. The shutdown below enforces the event’s exact UTC cutoff.
[Cloud Run pricing](https://cloud.google.com/run/pricing) · [Firestore pricing](https://docs.cloud.google.com/firestore/native/docs/pricing) · [Network pricing](https://cloud.google.com/vpc/network-pricing) · [Credit scope](https://docs.cloud.google.com/billing/docs/how-to/resolve-issues#view_promotional_credits_applied_to_your_account) · [Spend caps](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)

## Build and stage

The **Live release images** workflow runs on a native Linux x86-64 runner and exports single
AMD64 OCI manifests. Download its artifact with `gh run download RUN_ID -D RELEASE_DIR`.
Verify it from the download directory with `sha256sum -c SHA256SUMS`. Confirm `release.json`
matches the handoff's commit and tree. The archive hashes are separate from the OCI manifest
digests. Preserve the manifest bytes during registry upload.

If a repeat build is needed, check out the exact recorded commit on native x86-64 and follow
the export commands in [.github/workflows/live-images.yml](../../../.github/workflows/live-images.yml).
A repeat build needs its own recorded digests. Prefer promoting the verified archives.

After authorization, select or create the dedicated billing-linked live project. Set
`LIVE_PROJECT` and `LIVE_STOP_EPOCH=1796493600`. Run the following from the release checkout.

```bash
deploy/google-cloud/live/cloud.sh plan
deploy/google-cloud/live/cloud.sh prepare
```

Finish the billing gate above before launching warm services. From the directory holding
`release.json` and the archives:

```bash
registry="europe-west9-docker.pkg.dev/$LIVE_PROJECT/live"
source_commit="$(jq -er .source_commit release.json)"
gcloud auth configure-docker europe-west9-docker.pkg.dev
for component in api web; do
  archive="$(jq -er --arg c "$component" '.images[$c].archive' release.json)"
  digest="$(jq -er --arg c "$component" '.images[$c].manifest_digest' release.json)"
  expected="$registry/$component@$digest"
  skopeo copy --preserve-digests "oci-archive:$archive" "docker://$registry/$component:$source_commit"
  test "$(skopeo inspect --format '{{.Digest}}' "docker://$expected")" = "$digest"
done
export LIVE_API_IMAGE="$registry/api@$(jq -er .images.api.manifest_digest release.json)"
export LIVE_WEB_IMAGE="$registry/web@$(jq -er .images.web.manifest_digest release.json)"
```

Back in the pinned checkout:

```bash
deploy/google-cloud/live/cloud.sh deploy
deploy/google-cloud/live/cloud.sh schedule-cutoff
```

### Staging a gateway behind a revision tag

The collector does not answer the gateway that started it. It posts every capture to its own
`LIVE_GATEWAY_ORIGIN`, which `cloud.sh deploy` sets to the gateway's untagged URL. If a new
gateway is staged with `--no-traffic --tag` and a web service talks to the tag URL, jobs start
on the new revision but finish on whichever revision serves untagged traffic. On 2026-12-02
that left public investigations from the #165 stage out of the public directory, because
the older revision finishing them had no public index.

So before sending real users to a tagged gateway, either point the collector at the same tag
or route the untagged traffic to it:

```bash
gcloud run jobs update civiscope-live-collect --project "$LIVE_PROJECT" --region europe-west9 \
  --update-env-vars "LIVE_GATEWAY_ORIGIN=https://TAG---GATEWAY_HOST"
```

Then check that the web service's `LIVE_GATEWAY_ORIGIN` and the collector's serve the same
image. Public jobs that an older revision finished can be listed again from their stored
bundles, without changing their visibility. This is a dry run unless `--apply` is given:

```bash
cd apps/api
uv run python evaluation/public_web_reindex.py --project "$LIVE_PROJECT" \
  --bucket "$LIVE_PROJECT-live-state" JOB_ID...
```

## Private cloud verification

- Record the deployed revision, immutable image reference, principal and resource configuration
  for each service and the collector job. Confirm Paris Firestore and its gateway-only Data API
  access. Check the three private IAM policies and the gateway-only bucket grant. Verify an
  unauthenticated caller cannot invoke gateway or analyzer or access Firestore or the bucket.
- Run a short, authorized probe with the analyzer identity and the same subnet and all-traffic
  egress. Public TLS and Google API destinations must fail. Confirm the gateway can still reach
  the analyzer and the collector has no VPC attachment. Remove the probe after recording results.
- Grant Cloud Run Invoker on the still-private web only to named testers, and send application
  invites privately. The invite obtains a host-only HTTPS HttpOnly session cookie for up to an
  hour. Use two participants and an unrelated participant. Verify V1, access grant, contribution
  to V2, V1 byte-for-byte replay, version-specific quotes, revocation, denied routes, cancellation,
  and a failed contribution with the last publication intact. Sign in through the invitation form
  in a real browser with no header rewriting: the web serves `Referrer-Policy: same-origin`, so the
  form sends the exact `Origin` and lands signed in on `/live-demo`. Verify the redesigned layout
  in a mobile browser. Use an authorized identity proxy for browser access while Cloud Run IAM is
  still enforced.

  ```bash
  gcloud --project "$LIVE_PROJECT" secrets versions access 1 --secret=live-invite |
    python3 deploy/google-cloud/live/invite.py --hours 8
  ```

- Submit five distinct investigations together and confirm they each reach collection. Confirm a
  sixth is rejected while all slots are held. Cancel one run before its task starts and one while
  it runs, and observe a verified slot release for each. Run never sets a completion time on an
  execution cancelled before its task started, so the gateway also releases a slot on a final
  `Completed` condition (cancelled, or a failed task) once nothing runs or reconciles. A
  cancelling or unclear execution keeps its slot.
  Restart the gateway and check counts, grants, versions, and continued admission. Record cold and
  warm browser-to-job and job-to-dossier times.
- Verify all three cutoff jobs have the fixed UTC schedule, OAuth identity and exact targets.
  Try the cutoff once in private staging, verify minimum instances are zero and all three URLs
  stop serving, then restore the private configuration with `deploy`. Recheck the schedule and
  credit coverage before opening.

After private acceptance, B1 may use `deploy/google-cloud/live/cloud.sh open` for the invite-gated
public origin. The homepage link on the separate Gate D service requires its own authorized
revision. The offline fallback is `scripts/hackathon-demo/run.sh <policy-v2-capture.json>`.

## Cutoff, rollback and cleanup

At 18:00 UTC on December 5, the web and gateway stop admitting users and Cloud Scheduler disables
all three live default URLs and sets the warm minimums to zero. Scheduler can retry transient
failures. B1 verifies all three state changes and runs `cloud.sh close` if any target remains
open. Review the detached job's executions and cancel any leftover task. There is no public
traffic on the previous revision during a private rollback. Preserve Firestore and the bucket.

```bash
gcloud run jobs executions list --job=civiscope-live-collect --project "$LIVE_PROJECT" --region europe-west9
gcloud run jobs executions cancel "$LIVE_EXECUTION" --project "$LIVE_PROJECT" --region europe-west9
gcloud run services update-traffic civiscope-live-web --project "$LIVE_PROJECT" \
  --region europe-west9 --to-revisions="$LIVE_PRIOR_WEB_REVISION=100"
```

Before cleanup, record Firestore point-in-time recovery coverage and export the `live` collection
to approved storage. Export immutable captures and publications referenced by that snapshot.
Verify checksums and test an isolated restore. Keep the highest verified quota counters on a
restore. An uncertain dispatch keeps its slot until the exact Cloud Run execution is found and
verified terminal. GCS retains payloads for 14 days. After retention, cleanup includes Scheduler
jobs, temporary invoker grants and cutoff IAM, registry, secrets, Firestore and bucket. Confirm
final billing and obtain authorization before deleting retained data or the project.
