# Bounded source acquisition

**Implemented as a library and tested offline, November 13, 2026 (issue #14). Not yet called by a
worker, not connected to the database, and not reviewed by the team.** Types are described in
[integration contracts](integration-contracts.md).

## What it does

```python
from civiscope_api.acquisition import FeedSource, collect, public_boundary

result = await collect(
    request,                                     # AcquisitionRequest
    sources={policy.policy_id: FeedSource(policy)},  # trusted configuration
    boundary=public_boundary(),                  # trusted configuration
)                                                # -> InvestigationRunResult
```

Given one permitted seed URL, a run:

1. refuses the seed without any request if the policy or its version is unknown or does not permit it;
2. reads the origin's `robots.txt`, fetches the seed, and extracts plain text, passages, declared
   date, feed links and hyperlinks with their exact text spans;
3. discovers candidates from the seed's content links and from the adapter (policy feeds plus feeds
   the seed page advertises, RSS 2.0 / RSS 1.0 / Atom);
4. ranks candidates by vocabulary shared with the seed and skips feed items below a threshold;
5. fetches level by level up to `max_depth`, within page, discovery, time, byte, concurrency,
   per-host and retry limits;
6. returns artifacts, every attempt (including failures), the discovery trace, observed
   relationships (`explicit_hyperlink`, `shared_text`), budget use, stop reason and coverage limits.

Expected failures are returned as data. `collect` holds no state between runs and opens no database
connection, so a worker can call it and persist the result.

A source adapter implements `discover(context) -> list[Candidate]`. It can only reach the network
through `context.fetch`, which applies the policy, `robots.txt`, the boundary and the discovery budget.

`PlannedSource` (`acquisition/planner.py`) runs feed discovery first and then allows up to two
searches of one approved JSON search index chosen by a restricted planner (`GapQueryPlanner`) whose
only actions are `search_index(query)` or `stop`. One reviewed live source configuration, GOV.UK
news and speeches (`acquisition/govuk.py`), uses this adapter when the controlled live pilot is
explicitly enabled; see the [live-source experiment and pilot report](../research/2026-11-13-live-source-experiment.md).

## Security boundary

| Control | Where it is enforced |
|---|---|
| Reviewed origins and path prefixes; exact host, scheme and port; no wildcards or IP hosts | `SourcePolicy.permits`, on the seed, every candidate and every redirect hop |
| GET only; no cookies, credentials, proxy settings, referrer or JavaScript | `Fetcher` session configuration |
| http/https only; no userinfo; IP-literal hosts refused; URL must parse identically in the policy check and the HTTP client | `normalize_url`, `Fetcher` |
| Only globally routable addresses, judged after unwrapping IPv4-mapped, NAT64, 6to4 and Teredo forms | `is_public_address` |
| DNS validation bound to the connection | Resolver refuses a host if any answer is non-public; the socket factory checks the address the socket is actually opened to; DNS cache off, one resolution per connection |
| Redirects | Never automatic; each hop passes the policy and the boundary again; at most 5 |
| Size and time | Declared length, received bytes and decompressed bytes capped; gzip/deflate inflated incrementally with a hard bound; other encodings refused; connect, read, request and run deadlines |
| Rate | Concurrency limit, per-host minimum interval and request quota, bounded retries counted against the page budget; `Retry-After` honoured up to 30 s, otherwise capped backoff, and the host held back after a 429 or 503 |
| Interstitials | Access checks and sign-in pages served instead of the document are recorded as `access_check` or `login_required`, never stored, never passed and never retried; the host gets no further request in that run (`interstitial.py`) |
| Untrusted content | Parsed as data; scripts, frames and forms dropped; XML entities and external references never resolved; nothing in a page can add a source, change a policy or trigger a command |

**Fixture isolation.** `fixture_boundary` maps reserved `.example`/`.test` host names to loopback
ports from trusted configuration, performs no DNS lookup and reaches nothing else. It raises unless
the environment is `development` or `test`; `AcquisitionSettings` defaults to `hosted` and the
public connector. A request has no field that selects a connector, and the public boundary has no
option to admit private addresses. Both connectors share the same fetch, extraction and collection code.

## What the tests show, and what they do not

`apps/api/tests/acquisition/` runs against local servers over real sockets. Loopback, link-local,
private, mapped-IPv6 and legacy numeric destinations, DNS answers that point inside, a rebinding
answer on a second connection, redirects to prohibited targets, decompression bombs and stalled
responses are refused, and the server standing in for the internal service records zero requests.

An independent review on November 13 tried to break these guarantees. It found no way to reach a
non-public address, leave the source policy or misuse the fixture connector. It did find that page
content could crash a run (nested anchors, extreme dates), stall it (quadratic link and
shared-passage handling), slip past `robots.txt` through a redirect, overshoot the per-host quota
under concurrency, and hide text in a second gzip member. Each is fixed and has a regression test
in `test_review_regressions.py`.

Limits of that evidence:

- Tests cover the cases we thought of on macOS and (in CI) Linux. They are not a security audit, and
  the collector has not been reviewed by anyone outside this workstream.
- The public path against real DNS and TLS is exercised only by the separate live experiment.
- There is no network-level egress restriction yet. The workflow contract asks for one as defence in
  depth; that is a deployment task.
- A page attempt can make up to six requests (five redirect hops). Hops count against the per-host
  quota and `http_requests`, not against `max_page_fetches`.
- Extraction runs on the event loop. It is linear in page size, but a 10 MB page still blocks other
  work for its duration.
- A `robots.txt` served with a type other than `text/plain` is treated as publishing no rules,
  unless it is an access check, which keeps the collector out of that origin.
- Internationalised host names are refused rather than supported.
- Extraction is a simple main-content heuristic. It keeps exact spans but can include boilerplate on
  pages without `<article>` or `<main>`. An opt-in v2 leaves out hidden blocks, share bars and
  similar page chrome; PDF text is opt-in too and runs in a separate process. See the
  [reliability contract](acquisition-reliability-contract.md).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CIVISCOPE_ENVIRONMENT` | `hosted` | `development` or `test` are the only values that permit fixtures |
| `CIVISCOPE_ACQUISITION_CONNECTOR` | `public` | `fixture` selects the fixture boundary |
| `CIVISCOPE_FIXTURE_HOSTS` | empty | JSON map, e.g. `{"town-a.example": "127.0.0.1:8901"}` |
| `RUN_RESULT_FORMAT` | `1` | Stored run result format; `2` only after the staged rollout in the [reliability contract](acquisition-reliability-contract.md#stored-run-results-rollout-and-rollback) |

Tests: `cd apps/api && uv run pytest tests/acquisition`. The synthetic site in
`tests/acquisition/acq_support.py` is a development fixture and does not replace the authored corpus (#3).
