# Host the public-web investigation

The live web origin serves the redesigned investigation reader in Paris. An invited participant
starts from a public HTTPS article. The collector follows admitted publisher links, the analyzer
extracts rules-v4 claims and bounded comparisons, and a second authorized participant can submit
a primary source to publish V2. The owner can reopen V1 with the same quotes, sources and offsets.
A received candidate leaves the claim open for review. The backlog for the private citizen
platform remains on its existing Gate D workflow.

The four deployments are one public Next.js service, an IAM-protected gateway, a Cloud Run
collection job and an IAM-protected analyzer. The web service signs calls to the gateway. The
collector receives only its public URL, job reference and callback nonce. It has no VPC attachment,
bucket role, or credentials for the citizen platform. The gateway writes to a versioned regional
bucket and calls the analyzer. The analyzer uses Direct VPC egress for all ordinary network traffic
into a dedicated IPv4 subnet with an egress deny rule and no NAT, peering or Private Google Access.
Cloud Run metadata remains a platform endpoint. The analyzer service account has zero resource
grants. A separate service account and IAM policy protect each component. The deployment has no
path to the citizen VM or its PostgreSQL socket. [Cloud Run IAM](https://docs.cloud.google.com/run/docs/authenticating/overview) · [Direct VPC egress](https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc)

We considered a request-synchronous collector. It uses fewer components, but the client must keep
the request open through acquisition and offline analysis, and it makes resume and cancellation
harder. A request-based service that returns 202 before collection starts cannot rely on its
background process receiving CPU. Here the gateway commits the reservation, starts a single
Cloud Run execution, then returns 202. The job owns the deadline. Analysis happens within the
job's callback request to the gateway and the gateway's request to the analyzer. Collection and
analysis reuse the local runner's acquisition, validation and publication code. Cloud Tasks,
a database and a continuously running worker would add infrastructure for the one-slot workload.
[Cloud Run billing and CPU allocation](https://docs.cloud.google.com/run/docs/configuring/billing-settings) · [Cloud Run jobs](https://docs.cloud.google.com/run/docs/execute/jobs)

## Accounts, limits and recovery

- Give each participant a signed invite over a private channel. Signing in exchanges it for an
  HTTPS-only, host-only, HttpOnly cookie valid for at most one hour. The frontend checks the exact
  origin on writes. Only the server forwards the pseudonymous participant ID to the gateway.
  Investigations are private to the owner until they grant access to specific participant IDs.
  Gateway checks cover status, results, version lists, historical bundles, contribution and
  cancellation. The owner or the authorized person running the current operation may cancel it.
  The owner can revoke access. A contribution supplies the current publication record ID so a
  form left open on V1 cannot silently update V2. Historical versions and artifact views are
  accessed through the same checks. Invite rotation invalidates every session and prior invite.
- One active execution globally. A reservation is atomic across gateway instances and restarts.
  The default lifetime allowance is 32 collection attempts, including failed starts, with at
  most three attempts per participant per hour and two successful contributions per investigation.
  The initial collector fetches up to five documents across five origins, follows two link levels,
  and has a 22-second internal deadline. Contributions acquire one document. Each execution has
  one 1-vCPU, 512-MiB task, a 75-second task timeout, and zero retries. The analyzer subprocess
  has a 16-second deadline. Captures are capped at 5 MB and analysis input and output at 8 MB.
- The gateway admits at most 4,096 authenticated requests and serves at most 256 MiB of evidence
  downloads for the lifetime of the bucket. Both limits use generation preconditions in Cloud
  Storage. Request quota is reserved 32 at a time, so restarting an instance can burn unused
  requests without creating more. The web also limits bursts by participant. All three services
  have zero minimum instances and one configured maximum. The cutoff rejects new work and
  API reads. Close public ingress at cutoff to remove billable public traffic.
  [Cloud Storage preconditions](https://docs.cloud.google.com/storage/docs/request-preconditions) · [Cloud Run scaling limits](https://docs.cloud.google.com/run/docs/configuring/max-instances-limits)
- A cancellation reserves capacity until Cloud Run confirms the task is terminal. A failed
  contribution leaves the last published version available. Capture and bundle objects are
  written before the control object points at them, so an interrupted publication can leave
  unreferenced objects for the bucket lifecycle to remove. A dispatch with an ambiguous response
  holds the slot. The next valid callback can associate its own execution. An operator can
  reconcile through the Cloud Run execution list if dispatch never produces a callback and the
  gateway could not determine the execution name.

## Additional gross cost in Paris

For one demo window and one month of image and secret retention, budget **€0.65 additional
gross** including contingency. That puts the existing €23.73 projection at **€24.38**, with
**€0.62** remaining against €25. This assumes local or repository CI builds, 32 attempts, 4,096
authenticated requests, a small cohort, and no free-tier credits. The table uses public USD
list prices, €1 per USD for planning and 20% VAT.

| Item | Pre-tax allowance |
| --- | ---: |
| 32 job tasks at 75 s, 1 vCPU and 0.5 GiB | $0.046 |
| 32 callbacks at 40 s, 32 analyzer calls at 22 s, 4,096 web and gateway calls at 0.35 s on each hop, plus request fees | $0.132 |
| Up to 0.4 GiB internet egress including the 256 MiB evidence cap and static assets, at up to $0.23/GiB | $0.092 |
| Storage and object operations, including versioning and a restore rehearsal | $0.035 |
| Registry, up to 0.6 GB for a month | $0.060 |
| Two secret versions for a month, plus reads | $0.123 |
| **Total before VAT and contingency** | **$0.488** |

The 0.35 s per hop and static traffic allowance are planning assumptions. See the billing report
after the private smoke test. Cloud Run's spend cap, when available on the billing account, can
limit new paid usage in the live project. Budget alerts and spend caps have reporting delay,
and an internet-facing sign-in page can still incur request and asset charges. Use a project-only
Cloud Run cap of €0.45 before tax if supported, with a €0.55 pre-tax project alert and an operator
available to close ingress. The application ceilings continue through scale-to-zero and
replacements. The Google Cloud invoice can exceed a spend cap through in-flight work and delayed
reporting. Additional spending, including private cloud verification, needs authorization.
[Run pricing](https://cloud.google.com/run/pricing) · [Network pricing](https://cloud.google.com/vpc/network-pricing) · [Storage pricing](https://cloud.google.com/storage/pricing) · [Registry pricing](https://cloud.google.com/artifact-registry/pricing) · [Secret Manager pricing](https://cloud.google.com/secret-manager/pricing) · [Spend caps](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)

## Deploy after authorization

1. Set `LIVE_PROJECT` to an approved dedicated billing-linked project. The scripts reject the
   Gate D project. Run `deploy/google-cloud/live/cloud.sh plan` locally. Set the project spend
   controls and run `deploy/google-cloud/live/cloud.sh prepare` to create the bucket, isolated
   subnet, registry, secrets and service accounts.
2. On native AMD64, build the two images from the repository root with the Dockerfiles in this
   directory. Use `--platform linux/amd64`, push to
   `europe-west9-docker.pkg.dev/$LIVE_PROJECT/live`, and export `LIVE_API_IMAGE` and
   `LIVE_WEB_IMAGE` as digest references. The repository image workflow builds both images
   without cloud credentials. Use the same reviewed source tree for both runtime images.
3. Set `LIVE_STOP_EPOCH` to the approved cutoff, no later than 5 December at 18:00 UTC for
   this rehearsal. Run `deploy/google-cloud/live/cloud.sh deploy`. The web is initially IAM
   protected. Give named test operators Run Invoker on the live web for private verification.
   Configure their browser using an authorized identity proxy, or run the tests via an identity
   token and HTTPS requests on the canonical origin. Issue invites from a trusted terminal.

   ```bash
   gcloud --project "$LIVE_PROJECT" secrets versions access 1 --secret=live-invite |
     python3 deploy/google-cloud/live/invite.py --hours 8
   ```

4. Verify the Cloud Run service and job policies, identities, analyzer subnet attachment and deny
   rule. Attempt unauthenticated requests to the gateway and analyzer and expect rejection. Prove
   the analyzer egress restriction with an authorized temporary probe using its service account
   and subnet. Public HTTPS and Google API destinations must fail. Confirm the analyzer can still
   serve the gateway. Verify that only the gateway has bucket access. Run two invitations and
   a third uninvolved identity through start, V1, grant, anonymous and unauthorized access,
   contribution, V2, V1 replay, revoke, cancellation and another run. Restart the gateway and
   verify prior versions and quotas. Record the results before running
   `deploy/google-cloud/live/cloud.sh open`.

The standalone entry point is `/live-demo` on the live web origin. Only if the Gate D owner
authorizes a later website revision, set `CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN` to that origin
to add the homepage link. The existing hosted build continues to exclude the live routes.
The local fallback remains `scripts/hackathon-demo/run.sh <policy-v2-capture.json>`.

## Backup and rollback

At the cutoff or on incident, run `deploy/google-cloud/live/cloud.sh close`. Verify public
invocation returns 403, then check executions and cancel any active task in the live project.
The gateway and analyzer keep their private policies. For a live-only rollback, return traffic
to the previous verified revision and use its recorded image digests. Apply the same rollback to
the gateway or analyzer if their contract changed.

```bash
gcloud run services update-traffic civiscope-live-web --project "$LIVE_PROJECT" \
  --region europe-west9 --to-revisions="$LIVE_PRIOR_WEB_REVISION=100"
gcloud run jobs executions list --job=civiscope-live-collect --project "$LIVE_PROJECT" \
  --region europe-west9
```

The storage bucket versions the small control and quota objects. Result and capture objects are
immutable, with noncurrent objects retained seven days and payloads deleted after 14 days.
Before rollback, record generation IDs and secure a local export of the control and quota
objects and the exact objects referenced by the retained publications. Verify hashes and restore
into an isolated test bucket. Keep the highest verified quota counters when restoring. Rolling
them back could admit an extra run or result download. If a dispatch is uncertain, close
ingress, confirm every associated Cloud Run execution is terminal, and reconcile the control
object with a generation-match update before resuming. Never clear a slot or remove a
reservation based on the client timing out. Delete the live project after retention and billing
review to stop image and secret charges.
