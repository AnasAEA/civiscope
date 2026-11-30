# Live source activation: govuk-news under open participation

This is how the open citizen platform can collect real GOV.UK news and speeches instead of the
synthetic citizen fixture, and how we turn it off again. It covers one profile, `govuk-news`.
Nothing here is switched on: the profile has no recorded approval, so the API and the worker
refuse to start with it under open participation, and the network scripts are disabled until an
operator runs them.

## What the code allows

`hosted/config.py` decides at startup, for the API and the worker alike.

| Settings | Result |
| --- | --- |
| open, `govuk-news`, release stage, approval recorded, retention and egress named | starts |
| open, `govuk-news`, no recorded approval (today) | refused: `no recorded approval` |
| open, `govuk-news`, anything in its approval manifest changed since | refused: `changed since its approval` |
| open, `govuk-news`, policy version changed since the approval | refused: `approved as policy version` |
| open, `govuk-news`, approval recorded with an older manifest version | refused: `manifest version` |
| open, `govuk-news`, rehearsal stage | refused: `in the release stage only` |
| open, `govuk-news` without `HOSTED_RETENTION_POLICY` or `HOSTED_EGRESS_POLICY` | refused |
| open, `govuk-news` and `citizen-fixture` together | refused: fixture and live never mix |
| open, `external-public-web`, approved or not | refused: `never runs the live source profile` |
| open, `rehearsal-fixture` | refused: invited participation only |
| release stage in `read_only` or `closed` | refused, as before |

Only a profile marked `open_participation=True` can run open, and only `govuk-news` is. The flag
can't be set on a fixture or on a profile that takes any public URL (`dynamic_external`): the
dataclass refuses it.

### The approval and its manifest

`HostedProfile.approval` is a `ProfileApproval` (`hosted/approval.py`): the URL of the comment on
this repository where an independent reviewer approved the profile and the owner gave the go,
the fingerprint of the approval manifest they reviewed, the manifest version and the source
policy version.

The manifest (version 2) is canonical JSON. It binds what the profile does when it runs:

- the effective source policy: origins and path prefixes, discovery endpoints, robots, pacing;
- publishers: each origin, its page prefixes, and its aliases (none for govuk-news);
- discovery, in order: the Atom feed, then the search index with its endpoint, fixed parameters
  and parser mapping (which result fields become a link, title, summary and date, and how many
  results), then the planner: algorithm, revision and parameters;
- limits: per query (rounds, seed terms, hint length, the relevance threshold), per acquisition
  (both budgets, fetch limits, extraction options) and per execution (collection and analysis
  timeouts, leases, attempts);
- behaviour samples: what the policy and the page check say about a fixed list of URLs, what the
  planner proposes for fixed states, and what the index parser makes of a fixed body. A code
  change that keeps every number above but changes what these functions do still changes the
  fingerprint.

If anything in the manifest changes, the fingerprint changes and the release stage refuses the
profile. The new approval must also name a new policy version: runs and queued jobs carry the
policy by ID and version, so one version must always mean one reviewed behaviour. A job queued
under an older version finds no registered profile and stops with `unknown_source_policy`
before anything is fetched. Stored runs keep the version they ran under, and the approval
comment keeps the manifest that version stands for.

What the reviewer reads, and the fingerprint to copy into the record:

```sh
cd apps/api && uv run python -m civiscope_api.hosted.approval govuk-news
```

On this change the fingerprint is
`sha256:bf23ab33a8be845c815bb8d4acbba2227feb9065fb20c02dc82ffab84e8bf17e`, for manifest version 2
and policy version `2026-11-24`. The approval comment should contain the printed manifest in
full. Recording the approval is its own reviewed change to `hosted/sources.py`. The record check
only accepts a comment URL on `AnasAEA/civiscope` and a full sha256, so a placeholder can't
pass, but it can't tell whether the comment really approves anything. That part is the review.

Another discovery adapter describes itself with `approval_scope(budget)`, called with the budget
the profile collects with, returning plain JSON: its publishers and aliases, its indexes in order
with their response mappings, its planner version and bounds, its redirect scopes and the fetch
limits it derives from the budget. `CrossDomainSource` from the cross-domain discovery work
(#130) has exactly this method, and the manifest puts its answer under `discovery.scope`. An
adapter without one can't be fingerprinted, so a profile using it can't be approved.

`HOSTED_RETENTION_POLICY` and `HOSTED_EGRESS_POLICY` work the same way: they must name the
recorded retention decision and the egress rule in place. We don't have either yet. They are not
set in any file of this change.

## Where a live worker can connect

Two layers decide it, and neither is enough alone.

The application layer is the source policy and the public boundary, in the worker process:

- `govuk-news` allows `https://www.gov.uk` only, under `/government/news`,
  `/government/speeches`, the news Atom feed and `/api/search.json`. Every request and every
  redirect hop is checked before it is sent (`acquisition/fetch.py`).
- IP-literal hosts and URLs that parsers read differently are refused.
- The public boundary refuses private, loopback, link-local (the metadata server), shared and
  reserved addresses where the socket is opened, after DNS, so rebinding can't move a connection
  inside.
- No proxy from the environment, no cookies, bounded bodies and decompression.

The network layer is outside the worker:

- On the VM, the worker gets its own Docker bridge (`civiscope-citizen-worker`, 172.30.86.0/28).
  Three chains: one in `DOCKER-USER` for what the worker sends (TCP 443 to Fastly's published
  IPv4 ranges in `deploy/google-cloud/live-egress/fastly-ipv4.txt`, 21 ranges, everything else
  rejected, the metadata server explicitly), one in `DOCKER-USER` for what comes back (replies
  from port 443 and related ICMP, everything else dropped), and one in `INPUT` that rejects
  everything from the bridge to the host. The first chain has no "established" exception, so
  narrowing it applies to open connections too.
- Each change is one `iptables-restore` commit: a chain is never empty or half built while its
  jump is in place. `apply` refuses while any container is on the bridge, then compares the
  rules in the kernel with the expected ones before the worker may start.
- The worker has no DNS. `www.gov.uk` is pinned to one CDN address in its hosts file
  (`--add-host`), resolved on the VM when the host side is enabled, and its resolver is
  `--dns=192.0.2.53`, a documentation address nothing answers on. That second part matters:
  without `--dns`, Docker's embedded resolver forwards the container's queries to the host's
  resolvers from the host itself, past every `DOCKER-USER` chain. With `--dns`, it sends them
  from the container, where the worker's chain rejects them (tested, see below).
- In the VPC, the deny-all egress rule stays. One allow rule at priority 900 admits TCP 443 to
  the same ranges, and Cloud NAT gives the VM a way out, since it has no external address.
  `cloud-egress.sh` refuses to add them unless the project's firewall rules, policies, routers,
  NAT scope and instances are exactly as expected.

Fastly is shared infrastructure. Those ranges serve every site on Fastly, so the network layer
limits the worker to Fastly, not to GOV.UK. It is not domain-level isolation. Only the
application layer pins the host name, and the network layer is what stops a worker that has
lost its application checks from reaching anything outside Fastly. Together:

| Destination | Application | Network | Result |
| --- | --- | --- | --- |
| `https://www.gov.uk/government/news/...` | allowed | allowed (pinned Fastly address) | reached |
| `www.gov.uk` page outside the prefixes, or a redirect there | refused | allowed | refused, no request |
| `http://www.gov.uk/...` (a redirect GOV.UK really sends) | refused | refused (port 80) | refused |
| another site on Fastly, by name | refused before DNS | allowed | refused, no request |
| another site on Fastly, by address, from code that skips the checks | not consulted | allowed | **reached: the residual** |
| any name over DNS | refused | no resolver, queries rejected | refused |
| metadata server (HTTP and DNS), by name, address or redirect | refused | refused | refused |
| VPC, API bridge, the API's published port, the host (sshd included) | refused | refused | refused |
| any address outside Fastly, public DNS resolvers, the Google VIP | refused | refused | refused |
| IPv6 | refused | no IPv6 on the bridge or the VM | refused |

### The residual, honestly

If the worker's own code were bypassed (a compromised dependency, say), it could open TCP 443 to
any service on Fastly, including one an attacker sets up there. That is an exfiltration path,
and what could leave through it is what the worker can read:

- the database, through the Unix socket it mounts. The mount is read-only, but that only stops
  it from replacing the socket file; it says nothing about database privileges. The worker logs
  in as `citizen_worker` with the `civiscope_worker` role (`deploy/google-cloud/citizen/
  worker-grants.sql`): SELECT on investigations, contributions, corrections, jobs, artifact and
  machine versions, run artifacts and the identity markers, INSERT and UPDATE on jobs and the
  version tables. So it can read what citizens submitted and what was collected, and write job
  results. It can't read receipts or moderation, and it can't register citizens.
- its own environment, which includes its `RECEIPT_SIGNING_KEY` (a worker-only value, see
  below) and the database password.

It still couldn't reach Google APIs, the metadata server (so no service-account token), the API,
the host, other VPC addresses, any resolver, or anything outside Fastly. The network layer can't
narrow this further while GOV.UK sits on shared Fastly addresses; a forward proxy that checks the
TLS server name would, at about $1.25 an hour (see Cost). We accept it for a five-day window with
the bounds below and the monitoring of the reject counters, and the `net_other_site_on_cdn`
probe reports it on every `open` run.

## Network acceptance

`civiscope_api.acquisition.egress_check` runs 19 probes in a throwaway container with the
worker's image and hardening, on the network being checked and with the same DNS and hosts
entries as the container it stands in for (`deploy/google-cloud/live-egress/
verify-worker-egress.sh open|closed|api`; in `api` it copies them from the running API
container). Each probe names the layer it tests: DNS (the pin, an unpinned name, a public
resolver, the metadata server's resolver), the pinned CDN address by address, TLS (GOV.UK's
certificate, and a wrong name refused), a real policy fetch, both redirects GOV.UK sends today
(`/government/news` to `/government/announcements`, and `/government/news/` to `http://`), the
metadata server (application and network), the host's sshd, the API's listener and container,
an address outside Fastly, the Google VIP, IPv6, and another Fastly site.

Each probe lists the outcomes it accepts in each mode, and there is no wildcard: anything else,
an error, or a probe missing from the run makes the command exit 1. A name that doesn't resolve
is reported as `no_answer`, never `blocked`, and every network check that matters connects to an
address, so a missing resolver can't hide an open path. Another Fastly site may be reached only
in `open`, where it is reported as the residual; in `closed` or `api` it fails the run.

What we checked, and where:

- Unit tests run offline in CI: every counterexample from the acceptance review, every probe and
  mode with an error or an unknown outcome, the missing-resolver case end to end
  (`tests/acquisition/test_egress_check.py`), and the cloud checks against gcloud output we
  write ourselves, with a stand-in gcloud that records what `apply` would create
  (`tests/acquisition/test_cloud_egress.py`).
- On Linux, in a privileged Docker-in-Docker container (Docker 29.10.1, iptables 1.8.13 nf_tables)
  with B1's real API network script, a COS-like `INPUT` policy, the VM address, an sshd and a
  metadata stand-in, a stand-in Google VIP one routed hop away, and a chain standing in for the
  VPC firewall (stateful, never filtering the metadata server):
  - replacing the rules 150 times while a container on the bridge kept trying the metadata server
    and the host's sshd: no connection got through. With the old flush-and-rebuild script, one
    got through to the metadata stand-in during 30 runs (a bare bridge let about 5,900 through in
    the same 10 s, so the window is small but real);
  - a keep-alive TLS connection to GOV.UK survived closing the VPC stand-in (as a stateful
    firewall does), and died at the next request after `fence`;
  - the operator sequence: `closed` before enable and with only the host side on, `open` with
    the residual reported, `api`, restart into the bridge, tampering ahead of our jump or inside
    our chain refused at start, a new pin, the cutoff, `contain`, `disable`;
  - Docker's embedded resolver: with no `--dns`, queries left from the host (counted in `OUTPUT`,
    none in `DOCKER-USER`) and resolved; with `--dns=192.0.2.53` they left from the container and
    were rejected.
- `cloud-egress.sh status` against the real project, read-only: `baseline`, no problem.
- Not checked: Container-Optimized OS (its iptables flavour, `iptables-restore`, `conntrack`,
  its resolver setup), real systemd (drop-in order, the transient cutoff timer), the VPC rule
  and Cloud NAT, GCP's connection tracking. That is the deployment's acceptance (handoff for B1).

### The API bridge, found on the way

Two things were already there before this change, on B1's API bridge, and the `api` check now
fails on both:

- A container on the API bridge can open the host's port 22, through the bridge gateway and the
  VM's address. Traffic to the host's own addresses goes through `INPUT`, never through
  `DOCKER-USER`, and COS admits SSH on every interface. SSH still needs an OS Login key, so this
  is a path for a pre-authentication bug in sshd, not a login. The worker bridge has its own
  `INPUT` chain for this.
- The API has DNS to the internet. Its unit has no `--dns`, so Docker's embedded resolver
  forwards its queries from the host, past `CIVISCOPE-CITIZEN-API`. A compromised API could leak
  data in DNS names even though it can only connect to the Google VIP.

The proposed fix, for B1 to decide and own: an `INPUT` chain that rejects new connections from
172.30.85.0/28 (replies to connections the host opened still come back), and
`--dns=192.0.2.53` next to the API's two `--add-host` pins. Both tested on the stand-in: the API
still serves its published port and reaches the VIP, port 22 and DNS are refused, and `api`
passes. Until B1 applies it, `verify-worker-egress.sh api` exits 1 on the real VM.

## Turning it on and off

Everything is off by default, and each side turns off on its own:

- Host side, on the VM (`live-egress.sh`): `plan` (default), `status`, `enable <address> --until
  <time>`, `contain`, `disable`.
  - `enable` writes a systemd drop-in made from the installed worker unit by replacing its one
    `--network=none` (it refuses if the unit changed). Before each worker start the drop-in
    removes a stale container, then runs `worker-egress-rules.sh apply`, which refuses on any
    mismatch so the worker never starts unchecked. `enable` doesn't restart a worker that is on
    `--network=none`; one that is already on the bridge is stopped first and started again.
    `--until` is a UTC time at most 7 days ahead: after it, `apply` refuses, and a transient
    systemd timer runs `disable` at that time.
  - `contain` is the emergency stop: both directions fenced in one commit, the worker stopped,
    its conntrack entries deleted, and a marker that makes `apply` refuse, so nothing restarts
    live until someone runs `disable`.
  - `disable` fences first, stops the worker if it is on the bridge, deletes conntrack entries,
    stops the cutoff timer, removes the drop-in, then the bridge, then the rules and the
    installed files, and starts the worker again on `--network=none` if it stopped it.
- Cloud side, from a workstation (`cloud-egress.sh`): `plan`, `status`, `apply`, `close` (the
  firewall rule only), `remove` (rule, NAT, router). Changing anything needs the project id
  twice. `status` and `apply` first read the project and compare it with three known states
  (`cloud_state.py`): the deny-all and Google VIP rules exactly as recorded, no other egress
  allow rule or firewall-policy rule reaching the VM, no other router on the VPC, the VM the only
  instance under its tag and in its subnet, with no external or IPv6 address, and our router,
  NAT (only the citizen-vm subnet) and rule either absent or exactly as `apply` creates them.
  `apply` refuses on any difference, creates only what is missing, reads again, and deletes its
  rule if the result isn't exact.
- `check-fastly-ranges.sh` compares the range list with Fastly's published list.

With the host side off, the worker has no network whatever the VPC says. With the cloud side
off, the bridge has nowhere to go. A worker still configured for govuk-news with either side off
fails its collections (network errors, then the usual retries) and fetches nothing.

Closing the cloud side doesn't end connections that are already open: the VPC firewall is
stateful. So every way back starts on the VM: stop the worker, or `contain`.

### Containment, rollback and the December 5 cutoff

- Containment, when something looks wrong: `live-egress.sh contain` on the VM, then
  `cloud-egress.sh close`, then pause `investigations` and `contributions`. Keep the VM as it is
  for a look; `disable` once done.
- Rollback to the fixture: pause, `live-egress.sh disable`, `cloud-egress.sh close`, switch the
  API and worker settings back, restart both, `cloud-egress.sh remove` when done for good.
- The cutoff: the VM stops on 2026-12-05 at 18:00 UTC. Enable with `--until` before that (for
  example `2026-12-05T17:00:00Z`), so the timer disables the host side first, and run
  `cloud-egress.sh remove` right after so the NAT stops billing. If the VM is started again
  later, the worker refuses to start live: the cutoff has passed.

### From the fixture to live

1. Pause new work: `investigations` and `contributions` in `platform_controls`, so the queue only
   drains.
2. Let the fixture worker finish what is queued, or leave it: a queued fixture job that reaches
   the live worker fails after its retries without anything served or fetched, and its
   reassembly runs without collecting.
3. Switch both the API and the worker to the live settings at once, then lift the pauses.

Fixture investigations stay readable after the switch; new fixture investigations and
contributions to fixture investigations are refused with 422, because the fixture profile is no
longer enabled. `tests/citizen/test_live_transition.py` checks this on the database, with the
real API, worker and queue.

### Back to the fixture

The same in reverse: pause, switch the API and the worker back, `disable` the host side, `close`
or `remove` the cloud side. Live investigations stay readable, and take nothing new. A queued
live job that reaches the fixture worker fails without a boundary ever being built. The second
test in that file checks this.

## Format 1 and BM25

Nothing changes here. The worker stores every fresh run with `RUN_RESULT_FORMAT=1` (the
default): an access check becomes `login_required`, a partial page `extracted`, and the side-car
is not stored. govuk-news collects HTML only, so no PDF run can be refused. The transition test
stores a run with a page cut short and checks it lands as `extracted`, with B1's own format-2
query returning 0, so the rollback image can still read every row. `RETRIEVAL_MODE` stays
`bm25` and `RETRIEVAL_PASSAGE_FILTER` stays `none`.

## Resource bounds and monitoring

Per collection: 8 pages, 3 discovery requests, 18 s, 1 MB per response, 2 connections, 1 retry
per URL, one request a second, at most 40 requests to the host. The worker gives a collection
20 s and a job 40 s of lease, 3 attempts, and runs one job at a time in 2 GB and 1.5 CPUs.
Admission keeps at most 8 collections pending (2 per investigation); a new citizen starts one
investigation a day, an established one three, and the service at most 20 an hour.

So the worker sends at most one request a second to GOV.UK, and a few hundred kilobytes per
collection in practice: on 2026-11-30 the pilot seed took 10.3 s, 7 pages and 119 KB stored, and
a news seed 10.3 s and 145 KB. The hard bound is 40 requests of at most 1 MB each.

What to watch:

- `deploy/google-cloud/live-egress/live-jobs.sql`, read-only: collections in the last hour,
  the queue, today's failure codes, fetch outcomes, format-2 rows (must be 0) and every host a
  live page came from (must be `www.gov.uk` only).
- `live-egress.sh status`: packet counters on the worker's reject rules. Rejects other than
  the probes' mean the worker tried to go somewhere else: `contain` first, look after.
- Worker logs: one line per job (`Checkpoint job ... pages= acquisition= total=`) and
  `Checkpoint execution failed: <type>`.
- Cloud Logging: the allow rule's firewall log and Cloud NAT errors (dropped connections).

## The receipt signing key

The worker needs `RECEIPT_SIGNING_KEY` to start in `read_write` mode, but it never signs or
checks anything with it: only the API's report and contribution paths sign receipts, and the
worker calls `claim`, `finish`, `retry_or_fail`, `union_for`, `lease_seconds_for` and
`previous_version`. Today both get the same value.

The worker is the part that now reads content from the internet, so it gets its own random value
and the API keeps its key exactly as it is. Changing the API's key would break every existing
private receipt link, so the switch only touches `worker.env`. Nothing the worker stores depends
on the key: the transition test runs the worker with a different key and with signing made to
fail, and the API's receipt still reads. If the worker ever has to sign something, it will need
the API's key back, which the test would catch. Dropping the worker's key requirement from
`check_mode` is a small follow-up.

## Licence and retention

GOV.UK news and speeches are under the Open Government Licence v3.0, with attribution. The
reader's evidence page already shows it. The citizen dossier's stored-text view does not yet
show the source link or the licence for a stored page; that needs to be in the web app before
live text reaches citizens. It is not in this change, to stay clear of the open sign-in work.

Retention needs its own decision: how long live page text stays in the hosted database and the
backups (30 days today), and what happens on deletion requests. `HOSTED_RETENTION_POLICY` must
name it before the release stage starts.

## Cost

With Cloud NAT on one VM in europe-west9: about $0.0014 an hour for the gateway, $0.005 an hour
for one automatically allocated address, and $0.045 per GiB processed. Five days is about
$0.77, plus cents of data even at a few thousand collections. The firewall rule is free; its log
lines and NAT error logs stay far below the free logging allowance. A Secure Web Proxy, which
could check the TLS server name and close the shared-CDN residual, costs about $1.25 an hour
(about $150 for five days); we don't use it. Prices are list prices checked on 2026-11-30.
