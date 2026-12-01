# Live source activation: govuk-news under open participation

This is how the open citizen platform can collect real GOV.UK news and speeches instead of the
synthetic citizen fixture, and how we turn it off again. It covers one profile, `govuk-news`.
Nothing here is switched on: the profile has no recorded approval, so the API and the worker
refuse to start with it under open participation, and the network scripts are disabled until an
operator runs them.

## What the code allows

`hosted/config.py` decides at startup, for the API and the worker alike, and the worker checks
again before each job it claims.

| Settings | Result |
| --- | --- |
| open, `govuk-news`, release stage, approval recorded, retention and egress named | starts |
| open, `govuk-news`, no recorded approval (today) | refused: `no recorded approval` |
| open, `govuk-news`, anything in its approval manifest changed since | refused: `changed since its approval` |
| open, `govuk-news`, policy version changed since the approval | refused: `approved as policy version` |
| open, `govuk-news`, approved policy version not ending with its fingerprint | refused: `doesn't name its fingerprint` |
| open, `govuk-news`, its adapter collecting under another policy than the profile's | refused: `collects under another policy` |
| open, `govuk-news`, approval recorded with an older manifest version | refused: `manifest version` |
| open, `govuk-news`, rehearsal stage | refused: `in the release stage only` |
| worker, live, with a `RECEIPT_SIGNING_KEY` | refused: `never signs receipts` |
| worker, live, `HOSTED_LIVE_UNTIL` missing, without a time zone, or more than 7 days away | refused |
| worker, live, at or after `HOSTED_LIVE_UNTIL` | refused at start and before each claim: `live collection ended` |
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

The manifest (version 3) is canonical JSON. It binds what the profile does when it runs:

- the effective source policy, meaning the one the collector really uses: the collector checks
  every job against its adapter's policy, so the manifest takes that one and refuses a profile
  whose adapter carries another policy than the profile names. Origins and path prefixes,
  discovery endpoints, robots, pacing;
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
profile. Runs and queued jobs carry the policy by ID and version, so one version must never
stand for two behaviours. That is enforced, not left to review: the manifest leaves the version
out (it reads `named-by-fingerprint`), and an approved version must end with the first 16 hex
digits of the fingerprint, like `2026-12-05.8951bddb8660178f`. A different behaviour has a
different fingerprint, so it can only be approved under a different version. A job queued under
another version finds no registered profile and stops with `unknown_source_policy` before
anything is fetched. Stored runs keep the version they ran under, and the approval comment
keeps the manifest that version stands for.

What the reviewer reads, and the fingerprint to copy into the record:

```sh
cd apps/api && uv run python -m civiscope_api.hosted.approval govuk-news
```

On this change the fingerprint is
`sha256:8951bddb8660178f7698b3ba725cedc8cc54b4d98467d56af46f3bbd57c1df86` (manifest version 3),
so the approved policy version would have to end with `.8951bddb8660178f`; the command prints
that suffix. Other merged changes can move it (the cross-domain discovery work changes what the
GOV.UK index parser returns), so the fingerprint to approve is the one the deployed image prints.
The approval comment should contain the printed manifest in full. Recording the approval is its
own reviewed change to `hosted/sources.py`, which also sets the policy version. The record check
only accepts a comment URL on `AnasAEA/civiscope` and a full sha256, so a placeholder can't
pass, but it can't tell whether the comment really approves anything. That part is the review.

Another discovery adapter describes itself with `approval_scope(budget)`, called with the budget
the profile collects with, returning plain JSON: its publishers and aliases, its indexes in order
with their response mappings, its planner version and bounds, its redirect scopes and the fetch
limits it derives from the budget. `CrossDomainSource` from the cross-domain discovery work
(#130) has exactly this method, and the manifest puts its answer under `discovery.scope`.

Declared numbers aren't enough on their own: a query builder or a parser can change without any
of them changing. So the manifest also runs the adapter on fixed inputs, under
`discovery.samples`: each index's parser on fixed bodies (an ordinary one, odd shapes, and in
strict mode where it has one), its query builder on fixed seeds, and `publisher_for` and
`permits_search` on sample URLs. An adapter without `approval_scope`, indexes or a query builder
can't be fingerprinted, so a profile using it can't be approved. This needs nothing from #130.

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
  in as `citizen_worker`, a member of `civiscope_worker` only. Measured on a migrated schema with
  `hosted-runtime-grants.sql` and `worker-grants.sql` applied
  (`tests/citizen/test_worker_privileges.py`, which fails if this changes):

  | Object | Privilege |
  | --- | --- |
  | `contributions`, `corrections`, `investigations`, `investigation_jobs`, `identity_issuers`, `platform_mode`, `database_environment` | SELECT |
  | `artifact_versions`, `machine_versions`, `run_artifacts` | SELECT, INSERT |
  | `investigation_jobs` | INSERT on `id`, `request`, `investigation_id`, `kind`; UPDATE on its 14 lease and result columns |
  | `investigations` | UPDATE on `revision`, `applied_revision`, `current_version_record_id`, `applied_job_id` |
  | schema | USAGE, no CREATE; no sequence |
  | functions | EXECUTE on 10 trigger functions through PUBLIC, none `SECURITY DEFINER` |

  So it can read what citizens submitted (contribution text and attribution columns included)
  and what was collected, and write job results and versions. No DELETE or TRUNCATE anywhere,
  and nothing on receipts, moderation, citizen accounts or sessions, or the definer functions
  that register citizens.
- its own environment: the database password. Not the receipt key any more: a live worker
  refuses to start with one (see "The receipt signing key").

It still couldn't reach Google APIs, the metadata server (so no service-account token), the API,
the host, other VPC addresses, any resolver, or anything outside Fastly. The network layer can't
narrow this further while GOV.UK sits on shared Fastly addresses; a forward proxy that checks the
TLS server name would, at about $1.25 an hour (see Cost). We accept it for a five-day window with
the bounds below and the monitoring of the reject counters, and the `net_other_site_on_cdn`
probe reports it on every `open` run.

Two smaller designs would close it without a proxy, and neither is in this change. A fetch
service: a second container with no database credentials and the only one on the egress bridge,
enforcing the source policy and pinning the TLS name; the worker loses its network and asks it
over a Unix socket. Or scheduled ingestion: a job with no database access fetches the news feed
and its pages into a local cache on a timer, and investigations search only that cache, so the
worker never talks to the internet at all, at the cost of covering only what was cached. The
assessment, with effort and cost, is in the handoff for the owner to decide.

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
  write ourselves, with a stand-in gcloud that records what `apply` would create and can fail
  each read in eight ways (`tests/acquisition/test_cloud_egress.py`): no broken read leads to a
  change.
- `live-egress.sh` on a stand-in host (`tests/acquisition/test_live_egress_host.py`, Linux only):
  fake `iptables`, `iptables-restore`, `docker`, `systemctl` and `conntrack` that keep state, a
  systemctl that runs the unit's real `ExecStartPre` lines, B1's worker unit from `prepare-vm.sh`,
  a failure injected at each step of `enable` and `contain`, a worker that outlives its stop, and
  a reboot as COS does it.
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
  its resolver setup, `/etc` at boot), real systemd (drop-in order, `DropInPaths`, the timer and
  `Persistent=`), the VPC rule and Cloud NAT, GCP's connection tracking. That is the
  deployment's acceptance (handoff for B1).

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

## The host side and the cloud side

Each side turns off on its own, and everything is off by default.

Host side, on the VM as root (`live-egress.sh`):

- `plan` (default) and `status` change nothing. `status` shows the hold, `worker.active`, the
  drop-in, the cutoff timer, the worker's `HOSTED_LIVE_UNTIL`, the bridge, the chains with their
  counters, and where the worker runs.
- `enable <address> --until <time>`, refused while the worker is held. In this order: the worker
  off the bridge if it is on it, the files, the rules (one commit, then checked in the kernel),
  the cutoff timer (unit files, started and checked active), and the worker's drop-in last. Any
  failure removes all of it, and a worker it had stopped stays stopped and held. It never starts
  the worker: a running worker stays on `--network=none` until its next start.
- The drop-in runs `preflight` before every live start: no hold, before `<time>`, the timer
  armed for `<time>`, a `worker.env` whose `HOSTED_LIVE_UNTIL` is in the future and no later than
  `<time>`, then `worker-egress-rules.sh apply` (which refuses while held, after `<time>`, or with
  a container on the bridge). So from `enable` on, the worker only starts live, and only with both
  cutoffs in place.
- `contain`: the hold first (a marker on the stateful disk, a drop-in that fails every start,
  `worker.active` moved aside so a boot doesn't start the worker), then the fence (every chain
  rejects or drops, in one commit, checked; plain DROP rules at the top of `DOCKER-USER` and
  `INPUT` if that fails), then the worker stopped and its container killed if it outlives the
  stop, conntrack entries deleted, and the fence checked again. Every step runs whatever happened
  to the ones before. It only prints `contained:` (exit 0) once the container is gone, the unit
  is down, the fence is checked and the hold is in place; otherwise `CONTAINMENT INCOMPLETE`
  names what failed and the last line says whether the worker's container still runs.
- `cutoff` is `contain`, run by the timer at `<time>`.
- `disable` removes the drop-in first, fences, holds and stops a worker that is on the bridge
  (and stops right there, fence kept, if it won't stop), then removes the timer, the bridge, the
  chains, the DROPs and the installed files. It never starts the worker and never ends a hold.
- `release` ends a hold, and only after `disable` and with `worker.env` back to the fixture. It
  doesn't start the worker either.
- `boot`, after a reboot: fences the worker bridge if anything of live egress is left, and
  nothing else.

Cloud side, from a workstation (`cloud-egress.sh`): `plan`, `status`, `apply`, `close` (the
firewall rule only), `remove` (rule, NAT, router). Changing anything needs the project id twice.

- `status` and `apply` read the project first: instances, the subnet, firewall rules, routers,
  and the VM's effective firewalls with any firewall policy. Each read must exit 0 with no
  warning and print the JSON type gcloud prints for it, and the effective listing must include
  the deny-all rule. Otherwise nothing is decided: `inventory incomplete`, `state: unknown`, and
  `apply` refuses before any change.
- `cloud_state.py` compares a complete read with three known states: the deny-all and Google VIP
  rules exactly as recorded, no other egress allow rule or firewall-policy rule reaching the VM,
  no other router on the VPC, the VM the only instance under its tag and in its subnet, with no
  external or IPv6 address, and our router, NAT (only the citizen-vm subnet) and rule either
  absent or exactly as `apply` creates them. `apply` refuses on any difference, creates only what
  is missing, reads again, and deletes its rule if the result isn't exact.
- `close` and `remove` delete without asking first: a resource that isn't there counts as gone,
  any other error stops with exit 1 and says it may still exist. `remove` goes rule, NAT, router,
  and never deletes the router while the NAT may still be there.

`check-fastly-ranges.sh` compares the range list with Fastly's published list.

With the host side off, the worker has no network whatever the VPC says. With the cloud side off,
the bridge has nowhere to go. Closing the cloud side doesn't end connections that are already
open (the VPC firewall is stateful), so every way back starts on the VM.

## Procedures

These are the only versions; the handoff for the VM follows them. Keep every command's output.

### Going live (fixture to live)

1. Pause new work: `investigations` and `contributions` in `platform_controls`, so the queue
   only drains.
2. VM: `live-egress.sh enable <pin> --until <T>`, with `<T>` before the VM's scheduled stop.
   From here a worker restart refuses until step 5, which is fine with work paused.
3. Workstation: `cloud-egress.sh apply`, ending with `state: applied`.
4. VM: `verify-worker-egress.sh open` and `api`, both exit 0.
5. Let the fixture worker finish what is queued, or leave it: a queued fixture job that reaches
   the live worker fails after its retries without anything fetched. Then switch `api.env` and
   `worker.env` together to the live settings. `worker.env` also gets `HOSTED_LIVE_UNTIL=<T>` (or
   earlier) and loses `RECEIPT_SIGNING_KEY`. Restart the API, then the worker: its journal shows
   `verify open: ok` before the start.
6. Canary, then lift the pauses.

Fixture investigations stay readable after the switch; new fixture investigations and
contributions to them are refused with 422, because the fixture profile is no longer enabled.
`tests/citizen/test_live_transition.py` checks this on the database, with the real API, worker
and queue.

### Containment (something looks wrong)

1. VM: `live-egress.sh contain`, until it prints `contained:`. If it says
   `CONTAINMENT INCOMPLETE`, fix what it names and run it again; if the worker's container still
   runs, `docker kill civiscope-citizen-worker` and check with `status`.
2. Workstation: `cloud-egress.sh close`, until it exits 0.
3. Pause `investigations` and `contributions`.
4. Leave the VM as it is for a look. The hold survives reboots.
5. To go back to the fixture: "Rollback" below from step 2. To go live again after a false alarm:
   the rollback, then "Going live" again.

### The cutoff

At `<T>` the timer runs `live-egress.sh cutoff`, which is containment with the reason in the
hold marker. Separately, the worker stops at `HOSTED_LIVE_UNTIL`: it refuses its next claim and
exits, and every restart refuses too, so this holds even if the timer never ran. Right after:
`cloud-egress.sh remove` so the NAT stops billing. When someone is there: "Rollback" from step 2.

### Rollback (live to fixture)

1. Pause `investigations` and `contributions`.
2. VM: `live-egress.sh disable`, until it exits 0. The worker, if it was live, is now stopped and
   held.
3. Workstation: `cloud-egress.sh close`, or `remove` when done for good (it must end with
   `state: baseline`).
4. `api.env` and `worker.env` back to the fixture values: no `HOSTED_LIVE_UNTIL`, fixture
   collection on.
5. VM: `live-egress.sh release`, then `systemctl start civiscope-citizen-worker` and check
   `status` shows it on `none`. Restart the API.
6. Lift the pauses.

Live investigations stay readable and take nothing new. A queued live job that reaches the
fixture worker fails without a boundary ever being built; the second test in
`test_live_transition.py` checks this.

### After a reboot

Container-Optimized OS rebuilds `/etc` at boot, so the drop-ins (live and hold) and the cutoff
timer go, `iptables` starts empty, and Docker keeps the worker bridge with nothing on it. B1's
startup script starts the worker only if `worker.active` exists:

- held (contained, cut off, or disabled while live): `worker.active` is aside, the worker isn't
  started, and the marker is still on the stateful disk;
- otherwise the worker comes back on `--network=none`, so with live settings its collections fail
  closed, and past `HOSTED_LIVE_UNTIL` it doesn't start at all.

Docker puts its own rules for the worker bridge back, and ours don't come back, so a container
someone put on that bridge would have the VPC's egress. `live-egress.sh boot` fences it again
and starts nothing: run it after any reboot while live egress is installed (or add it to the
startup script, B1's call). Live egress only comes back through `enable` again. If `<T>` passed
while the VM was off, the cutoff never ran on the host: run `disable` (and
`cloud-egress.sh remove`), then the rollback.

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

Only the API signs and checks receipts (report and contribution paths). The worker calls
`claim`, `finish`, `retry_or_fail`, `union_for`, `lease_seconds_for` and `previous_version`, none
of which uses the key. So `check_mode` now takes the role: the API still needs
`RECEIPT_SIGNING_KEY` in `read_write`, the worker doesn't, and a live worker in the release stage
refuses to start with one, so the key can't sit in the environment of the process that reads the
internet. The API keeps its key exactly as it is (changing it would break every private receipt
link); only `worker.env` loses the line. The transition test runs the live worker with no key
and signing made to fail, and the API's receipt still reads.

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
