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
| open, `govuk-news`, approval recorded but the profile changed since | refused: `changed since its approval` |
| open, `govuk-news`, rehearsal stage | refused: `in the release stage only` |
| open, `govuk-news` without `HOSTED_RETENTION_POLICY` or `HOSTED_EGRESS_POLICY` | refused |
| open, `govuk-news` and `citizen-fixture` together | refused: fixture and live never mix |
| open, `external-public-web`, approved or not | refused: `never runs the live source profile` |
| open, `rehearsal-fixture` | refused: invited participation only |
| release stage in `read_only` or `closed` | refused, as before |

Only a profile marked `open_participation=True` can run open, and only `govuk-news` is. The flag
can't be set on a fixture or on a profile that takes any public URL (`dynamic_external`): the
dataclass refuses it.

### The approval

`HostedProfile.approval` is a `ProfileApproval` (`hosted/approval.py`): the URL of the comment on
this repository where an independent reviewer approved the profile and the owner gave the go,
and the fingerprint of the profile they approved. The fingerprint covers the source policy
(origin, prefixes, request interval, robots), the page prefixes, depth, both budgets, the search
index, and the participation flags. If any of these change after the approval, the release stage
refuses the profile until the approval is recorded again.

What the reviewer looks at, and the fingerprint to copy into the record:

```sh
cd apps/api && uv run python -m civiscope_api.hosted.approval govuk-news
```

On this change the fingerprint is
`sha256:7ca0f09a1508fb6150dad56fcabb66dd4f7cec9c787f09e2fe306237ce4897b8`. Recording the
approval is its own reviewed change to `hosted/sources.py`, with the comment URL. The record
check only accepts a comment URL on `AnasAEA/civiscope` and a full sha256, so a placeholder can't
pass, but it can't tell whether the comment really approves anything. That part is the review.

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
  Its chain in `DOCKER-USER` rejects the metadata server, admits TCP 443 to Fastly's published
  IPv4 ranges (`deploy/google-cloud/live-egress/fastly-ipv4.txt`, 21 ranges) and rejects
  everything else. A second chain in `INPUT` rejects everything from the bridge to the host.
- The worker has no DNS. `www.gov.uk` is pinned to one CDN address in its hosts file
  (`--add-host`), resolved on the VM when the host side is enabled, the same way the API pins the
  Google endpoints. A name that isn't pinned doesn't resolve.
- In the VPC, the deny-all egress rule stays. One allow rule at priority 900 admits TCP 443 to
  the same ranges, and Cloud NAT gives the VM a way out, since it has no external address.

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
| metadata server, by name, address or redirect | refused | refused | refused |
| VPC, API bridge, the API's published port, the host | refused | refused | refused |
| any address outside Fastly, public DNS resolvers, the Google VIP | refused | refused | refused |
| IPv6 | refused | no IPv6 on the bridge or the VM | refused |

The residual row is what we accept: if the worker's own code were bypassed (a compromised
dependency, say), it could reach other Fastly customers on 443. It still couldn't reach Google
APIs, the metadata server, the database (a read-only socket mount, no network path), the API, or
anything outside Fastly. The `net_other_site_on_cdn` probe below shows this residual on purpose.

## Network acceptance

`civiscope_api.acquisition.egress_check` runs 16 probes in a throwaway container with the
worker's image and hardening, on the network being checked
(`deploy/google-cloud/live-egress/verify-worker-egress.sh open|closed|api`). Each probe names the
layer it tests: DNS (the pin, an unpinned name, a public resolver), TLS (GOV.UK's certificate,
and a wrong name refused), a real policy fetch, both redirects GOV.UK sends today
(`/government/news` to `/government/announcements`, and `/government/news/` to `http://`), the
metadata server (application and network), private targets (the API's listener, the API
container, the host's port 22), an address outside Fastly, the Google VIP, IPv6, and another
Fastly site (application refuses, network admits, reported as a residual warning).

What we checked, and where:

- Unit tests (`tests/acquisition/test_egress_check.py`) run offline in CI.
- On a developer machine with an unrestricted network: the application probes pass, and the
  probe correctly fails 5 network checks (it detects that nothing restricts that network).
- On Linux iptables, in a privileged Docker-in-Docker container with Docker 29.10 and B1's real
  API network script: a control run on a plain bridge reached the API port, the host and the
  outside; `closed` passed before enable; `live-egress.sh enable` then `open` passed 16/16;
  `api` showed the API bridge still reaches only the Google VIP; `disable` put the worker back on
  `--network=none`, removed every rule and the bridge, and `closed` passed again.
- Not checked: Container-Optimized OS, the VPC rule, Cloud NAT. That is the deployment's own
  acceptance (HANDOFF for B1).

The `api` run also showed something that was already there: a container on the API bridge can
open the host's port 22 through the bridge gateway, because only forwarded traffic is filtered
there. This change doesn't touch the API network; the worker bridge has an `INPUT` chain for it.

## Turning it on and off

Everything is off by default, and each side turns off on its own:

- Host side, on the VM (`live-egress.sh`): `plan` (default), `status`, `enable <address>`,
  `disable`. `enable` writes a systemd drop-in made from the installed worker unit by replacing
  its one `--network=none` (it refuses if the unit changed), installs the rules script that runs
  before each worker start, and never restarts the worker. `disable` removes the drop-in,
  restarts the worker on `--network=none` if it was on the bridge, and removes the rules and the
  bridge.
- Cloud side, from a workstation (`cloud-egress.sh`): `plan`, `status`, `apply`, `close` (the
  firewall rule only), `remove` (rule, NAT, router). Changing anything needs the project id
  twice.
- `check-fastly-ranges.sh` compares the range list with Fastly's published list.

With the host side off, the worker has no network whatever the VPC says. With the cloud side
off, the bridge has nowhere to go. A worker still configured for govuk-news with either side off
fails its collections (network errors, then the usual retries) and fetches nothing.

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
  the probes' mean the worker tried to go somewhere else.
- Worker logs: one line per job (`Checkpoint job ... pages= acquisition= total=`) and
  `Checkpoint execution failed: <type>`.
- Cloud Logging: the allow rule's firewall log and Cloud NAT errors (dropped connections).

## The receipt signing key

The worker needs `RECEIPT_SIGNING_KEY` to start in `read_write` mode, but it never signs or
checks anything with it: only the API's report and contribution paths sign receipts, and the
worker calls `claim`, `finish`, `retry_or_fail`, `union_for`, `lease_seconds_for` and
`previous_version`. Today both get the same value.

The worker is the part that now reads content from the internet, so it shouldn't hold the
API's key. We can give it its own random value now, without a code change: nothing it stores
depends on the key, and receipts keep verifying with the API's. The transition test runs the
worker with a different key and with signing made to fail, and the API's receipt still reads.
Two things to keep in mind: the API's key must not change (existing private receipt links would
stop working), and if the worker ever has to sign something, it will need the API's key back,
which the test would catch. Dropping the worker's key requirement from `check_mode` is a small
follow-up.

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
lines and NAT error logs stay far below the free logging allowance. We don't need Secure Web
Proxy ($1.25 an hour) or FQDN firewall objects for one host on a CDN. Prices are list prices
checked on 2026-11-30.
