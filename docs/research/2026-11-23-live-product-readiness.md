# Live acquisition and public preview

November 23, 2026 · base `3b86cf41234b6edc3612d3707ca7768c16637016`

**Recommend a public read-only hosted preview plus a controlled local live demo.** The local demo can run
now. The hosted preview needs Anas's approval of the exact files and hosting account. If that
approval or the export review slips, use the controlled local demo for December 2. Keep the
interactive beta gated.

The question for the live demo is what the Environment Agency documented about dry weather and
drought in England in the three weeks ending November 19. Civiscope starts at the Agency's GOV.UK
index and follows its links to the approved weekly reports. The index and the reports represent
one publisher's account. [Source index][govuk-drought]

## What the pinned main can do

| Area | Code and behavior at the pinned revision |
| --- | --- |
| Network | [`network.py`][network] keeps the public and fixture connectors separate. The public resolver checks every DNS answer and the socket factory checks the address used for the connection. Non-global destinations, ambiguous numeric addresses and private IPv6 forms are refused. The fixture connector uses a development/test-only map to loopback. |
| HTTP | [`fetch.py`][fetch] normalizes URLs and checks scheme, host, port and paths on every hop. It issues GETs without environmental proxies, cookies or forwarded credentials. It rechecks redirects, caps the redirect chain at five hops, accounts for attempts per host and bounds compressed and inflated bodies. Connect/read/request defaults are 5/10/20 seconds, clipped by the run deadline. |
| Collection and discovery | [`collector.py`][collector] checks robots before the seed, discovery and redirect targets. It ranks links by seed vocabulary, filters feed/index candidates, and records decisions, coverage limits, fetch/extraction outcomes and budget use. [`planner.py`][planner] is a deterministic gap planner with two rounds. It can propose a bounded search string or stop. Only the adapter builds a URL for the fixed search endpoint. |
| Live profile | [#61][pr61] wired the opt-in `govuk-live-pilot` collection into the API, store and worker. It accepts one fixed GOV.UK speech, uses the declared Atom and JSON search endpoints, and freezes the trusted policy and budget. Live and fixture intake are mutually exclusive. The original validation measured eight successful pages, seven topical suggestions and one exact shared-text match. That match was repeated speaker attribution. [Pilot measurements][pilot] |
| Time and capacity | The merged live run allows depth 2, 8 page attempts, 3 discovery requests, 18 s elapsed, 1 MB per response, 2 concurrent requests and 1 retry per URL. The GOV.UK policy limits each run to 40 requests per host, at least 1 s apart. The worker wraps live collection in 20 s with a 40 s job lease, up to 10 s for analysis and a 5 s finish margin. Fixtures use 15 s collection and a 30 s lease. Reassembly uses a 30 s lease and stored inputs. Up to 3 job attempts are allowed after execution or lease failures. Expected fetch failures can be committed as terminal or partial results. [Profile][govuk-policy] · [Worker][worker] · [Queue][store] |
| Storage | The store checks current schema, search path, resolved tables and collection history. The live operator migrates a dedicated `govuk_live_pilot_*` schema and drops it with the owner connection after the run. A non-owner runtime role can insert evidence and publications with limited queue updates. Lease tokens and revisions fence writes. The run retains source URLs, collection times, HTTP metadata, extraction version, text and digests. The stored text supports exact code-point spans. The transaction checks spans before publishing a numbered, append-only machine version. [Checkpoint lifecycle][checkpoint] · [Queue][store] |
| Report intake and receipt | The Next.js form submits `checkpoint-fixture` from a server action. `POST /reports` runs only with the checkpoint enabled in development/test and a receipt key. A new idempotency key can create a new anonymous report and job even for an accepted seed. The bearer token scopes the private receipt and its artifacts to that run. Next saves it in a path-scoped HttpOnly cookie for 24 hours. Backend receipt tokens have no expiry or per-token revocation. The receipt displays its collection result. Shared version history is a different, role-gated surface. [API][api] · [Form action][form] |
| Citizen flow | [#63][pr63] demonstrates an attributed operator seed, manager invitation, invited fixture source submission, a later version and a scoped reviewer correction with history. `/demo` credentials stay in the Next server. The API requires development/test identity and checks for a direct loopback client, rejecting forwarding headers. Live mode rejects development identity and invited contribution storage uses the fixture-policy registry. Keep the operator sessions on loopback. [Citizen runbook][citizen] |
| Invitation and review controls | [#67][pr67] requires a named contributor-only recipient and checks recipient and issuer scope again on use. A row lock protects the 8-admission cap per invitation and accepted idempotent retries still work. The issuer and named recipient can be counted as suppliers for self-review checks. An invitation token remains a bearer capability and naming the recipient records the issuer's attribution. The audit still records anonymous intake without admission limits (GAP-6) and one reviewer able to suppress an observed link (GAP-3). Multiple valid invitations can still stall publication. [Abuse audit][abuse] |
| Evidence requests | [Draft #65][pr65] adds an evidence-needed section and a candidate-response path backed by isolated browser fixtures. It reports requests unavailable until [#41][issue41] produces the deterministic read projection with stored evidence references and gap resolution semantics. Neither change is needed to view the live receipt. |

The opening status in the collector document predates worker integration. The pinned code and
checkpoint lifecycle describe the live path after #61. The November 13 experiment also describes
an earlier 30-second lease. The merged live contribution lease is 40 seconds. [Collector notes][acq-doc]
· [Checkpoint lifecycle][checkpoint]

### Remaining work for live cases

- The stock pilot binds exactly one seed and one reviewed policy. The prototype uses the same entry
  points with a fixed, smaller policy in the experiment process. A maintained local mode would
  register a reviewed profile in the server and use the same profile in intake, leasing, reassembly
  and the worker verification. Persist the resolved policy version and budget with each job. Use
  a separate schema for each profile and fail stale or unknown configurations before networking.
- A completed run means the eligible frontier was exhausted. Policy exclusions, unreachable
  documents, failed extraction, dates and model suggestions still need the coverage and evidence
  reader. The first drought run also showed lexical ranking can prefer September or August reports
  when the November links are present. The rehearsal policy pins three reviewed periods.
- Audit robots semantics with the actual runtime before adding hosts. The current adapter treats
  4xx and unsupported content as no rules and blocks if robots cannot be reached. A hosted profile
  should fail closed for ambiguous content and access/rate responses such as 401, 403 and 429, and
  test wildcard precedence, redirects and temporary failures. Keep publisher limits across runs
  and across workers. The existing rate limit resets with each fetch session.
- The prototype covers HTML text and link anchors. PDF tables/images need a reviewed extraction
  and reuse policy. Public-site uploads, browser rendering, arbitrary URLs and automatic external
  follow-ups have no role in this demo.
- A fresh run can capture a changed version of the publisher's page. Dated titles are report
  periods. The chronology's declared date comes from page metadata and collection time is when
  we fetched it. Record both. A digest difference is a cue for operator review before replay or
  export.

### A second source policy

For this dossier, the National River Flow Archive hosts a current October summary with separate
analysis by UKCEH and BGS. Its report credits Environment Agency measurements among its inputs and
restricts reproduction of text and maps. Its public HTML news page is a possible reference to link
to after review. Leave automated acquisition out until text reuse, exact paths, robots rules and
period/geography comparability are independently reviewed. A shared gauge record remains shared
evidence even if two publishers analyze it. [NRFA news][nrfa-news] · [October report, p. 12][nrfa-pdf]
· [Data terms][nrfa-terms]

For a separate case, the Office for National Statistics is a practical candidate. Pick an aggregate
bulletin with an HTML methodology page, two or three exact paths and a fixed release. ONS publishes
most text under OGL with exceptions. Its robots URL returned HTTP 404 with HTML from this machine.
Resolve the robots behavior with the publisher before setting a hosted policy. The second review
must confirm the specific page terms,
content type and robots response before acquisition. Keep the source, policy version, collection and
limits distinct, test redirects and unavailable responses offline, then do an isolated live run.
A different publisher alone does not establish corroboration of a particular claim. [ONS release
calendar][ons-calendar] · [ONS terms][ons-terms]

## Hosting options

### A. Public read-only preview

Upload one reviewed static directory to a separate Cloudflare Pages Direct Upload project. Use the
provided HTTPS `pages.dev` address and leave the demo machine on loopback. The static bundle is a
landing page, a dossier, an evidence view with reviewed excerpts, a version list and a real 404.
An index with only V1 is enough for the first release. A local workflow can rebuild the directory
from reviewed presentation data. The judges' site serves files with no application credentials or
database connection. The collector makes network requests only during the local operator run.
Cloudflare lists static asset requests as free and includes a hosted subdomain. Estimate **$0/month**
on the free plan for the static bundle, with a custom domain optional. [Direct Upload][pages-upload]
· [Pricing][pages-price] · [Limits][pages-limits]

The publication boundary is the handoff from the local run to the static directory. Review each
displayed URL and excerpt, licence, collection time, date, evidence meaning and status. For eligible
text credit the Environment Agency via GOV.UK and link OGL v3.0. Keep the batch to approved
institutional text and omit third-party media, logos, contact details, intake notes, raw captures,
private identifiers, traces and credentials. Mark the snapshot with the collection date and
single-publisher scope. Generate escaped HTML and validated HTTPS links. Serve local assets with
a CSP that denies scripts, connections and form submissions and with framing disabled. [GOV.UK
terms][govuk-terms] · [OGL v3.0][ogl] · [Pages headers][pages-headers]

Store the versioned release directory and its checksum manifest with the operator. Approve the
bundle before upload. Verify the public alias, 404s for guessed application paths, response
headers, absence of forms and external requests on load, and quote links on mobile. Record the
deployment ID. Roll back to the last approved deployment. If content needs removal, take down or
replace it and remove affected deployment URLs too. Confirm old aliases are gone and purge caches
under team control. Public copies can persist elsewhere. [Rollback][pages-rollback] ·
[Deployment URLs][pages-deployments]

### B. Limited interactive beta

A plausible pilot stack is one public Next.js app, one private API, one worker and same-region
private PostgreSQL. Keep the migration owner separate from each runtime role. On Render, three
$7/month starter services plus the $6/month entry paid Postgres put the compute floor at
**$27/month** before storage, usage, tax, identity, email or egress enforcement. A $25/month
team/workspace tier makes that floor $52 if its isolation features are needed. Size the worker
and the database after a load test. The plan estimate is for comparison only. [Pricing][render-price]
· [Service types][render-services] · [Private network][render-private] · [Postgres][render-db]

Gates before opening even a selected beta:

1. Add a hosted-mode security design and tests. Use authenticated server sessions with verified
   account identity, binding invitations to the signed-in recipient and tenant/case. Scope and
   revoke roles server-side. Add session expiry, secure cookies, CSRF protection and explicit
   private exports. Keep local `/demo` and its principals off the hosted router.
2. Put admission checks ahead of inserts and scheduling. Use atomic per-account, per-case,
   per-host and global quotas, queue depth and concurrency ceilings, idempotency and fair worker
   scheduling. Apply rate limits to invitations and login as well. Start with manual admission
   and reviewed sources. Test #67's residual queue starvation and GAP-6 under load.
3. Require moderation and publication approval, auditable corrections, a challenge and takedown
   route, and a policy for suppressing observed links that resolves GAP-3. Bind evidence requests
   to the version and scope through #41/#65. Keep submission text and contributor identity out of
   general reads and public caches. Define lawful reuse, retention, minimization and how to handle
   deletion requests against append-only history.
4. Restrict worker egress independently of application checks. Allow DNS through a controlled
   resolver and HTTPS only to reviewed destinations, denying private/link-local/metadata egress.
   Keep the public app's outbound access to the private API and identity services and PostgreSQL
   off the public internet. Validate enforcement on the chosen provider, including redirects,
   address changes and TLS. An egress IP guarantees an address for traffic leaving a provider.
   Destination restrictions require a separate control.
5. Store separate, rotatable identity, session/receipt, database and migration secrets. Set
   storage and log caps, alerts for queue age and quota rejections, and a kill switch for intake
   and collection. Test a restore, a schema-compatible rollback and revocation. Book a named
   operator for incidents and moderation. Pause writes and drain or stop workers before a
   rollback that changes migrations.

Option A removes the anonymous intake and queue from the public threat surface. It is the only
hosting proposal that fits the rehearsal window with a small review. A beta needs the gates above
and a separate release decision.

## Integration and release

- `apps/api/experiments/drought_demo.py` installs a fixed policy in the experiment process, starts
  a loopback-only API and Next.js, and runs the real collection and reassembly jobs against a fresh
  PostgreSQL container. It checks role privileges, stored rows and exact spans. The opt-in flag is
  mandatory. There is no new service route, dependency, CI network job or schema migration.
- `apps/web/tests/live-dossier.mjs` captures the private receipt and evidence reader in a fresh
  browser and checks the missing-cookie, live and unavailable paths.
- `apps/web/components/investigation-dossier.tsx` gives the submitted page a title in the summary,
  labels public web sources and explains links, suggestions and common publisher origin.
  `apps/web/app/receipts/[receiptId]/page.tsx` describes
  blocked or failed collection in words that also cover an unreachable seed.
- The prototype is ready for local rehearsal after another teammate reviews the fixed GOV.UK
  paths, exact quote context and retention. External release requires Anas's approval, a
  reviewed static export and the rollback rehearsal above. Keep the collector local for
  the event. See the [runbook and measurements][runbook].

[network]: ../../apps/api/src/civiscope_api/acquisition/network.py
[fetch]: ../../apps/api/src/civiscope_api/acquisition/fetch.py
[collector]: ../../apps/api/src/civiscope_api/acquisition/collector.py
[planner]: ../../apps/api/src/civiscope_api/acquisition/planner.py
[govuk-policy]: ../../apps/api/src/civiscope_api/acquisition/govuk.py
[worker]: ../../apps/api/src/civiscope_api/worker.py
[store]: ../../apps/api/src/civiscope_api/checkpoint_store.py
[api]: ../../apps/api/src/civiscope_api/main.py
[form]: ../../apps/web/app/actions.ts
[checkpoint]: ../architecture/checkpoint.md
[acq-doc]: ../architecture/acquisition.md
[citizen]: ../project/citizen-update-demo.md
[abuse]: ../evaluation/abuse-resistance-2026-11-22.md
[pilot]: ./2026-11-13-live-source-experiment.md
[runbook]: ../evaluation/2026-11-23-live-drought-demo.md
[pr61]: https://github.com/AnasAEA/civiscope/pull/61
[pr63]: https://github.com/AnasAEA/civiscope/pull/63
[pr65]: https://github.com/AnasAEA/civiscope/pull/65
[pr67]: https://github.com/AnasAEA/civiscope/pull/67
[issue41]: https://github.com/AnasAEA/civiscope/issues/41
[govuk-drought]: https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports
[govuk-terms]: https://www.gov.uk/help/terms-conditions
[ogl]: https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/
[nrfa-news]: https://nrfa.ceh.ac.uk/news-and-media/news/hydrological-summary-october-2026-published
[nrfa-pdf]: https://nrfa.ceh.ac.uk/sites/default/files/2026-11/HS_202610.pdf
[nrfa-terms]: https://nrfa.ceh.ac.uk/help/costs-terms-and-conditions
[ons-calendar]: https://www.ons.gov.uk/releasecalendar
[ons-terms]: https://www.ons.gov.uk/help/terms-conditions
[pages-upload]: https://developers.cloudflare.com/pages/get-started/direct-upload/
[pages-price]: https://developers.cloudflare.com/pages/functions/pricing/
[pages-limits]: https://developers.cloudflare.com/pages/platform/limits/
[pages-headers]: https://developers.cloudflare.com/pages/configuration/headers/
[pages-rollback]: https://developers.cloudflare.com/pages/configuration/rollbacks/
[pages-deployments]: https://developers.cloudflare.com/pages/configuration/preview-deployments/
[render-price]: https://render.com/pricing
[render-services]: https://render.com/docs/service-types
[render-private]: https://render.com/docs/private-network
[render-db]: https://render.com/docs/postgresql-creating-connecting
