# Live public-web demonstration

The demo starts from one public article URL. It follows relevant article links from the fetched
pages, including links to publishers absent from the job at intake. It stores a format-1 run with
publisher URLs, fetch outcomes, collection time, and exact relationship spans. A second container
runs the existing BM25 investigation pipeline and evidence-request rules with its network disabled.
The demo is a separate command and policy with no hosted profile, citizen store or receipt key.

## Run a case

From the root of this branch, with Docker and `uv` available:

```sh
cd apps/api
sh evaluation/public_web_demo.sh build
umask 077
seed='https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level'
sh evaluation/public_web_demo.sh collect "$seed" > /tmp/wmo-run.json
sh evaluation/public_web_demo.sh analyze \
  --quote "$seed" 'not all show the temperature anomaly above 1.5 °C' \
  < /tmp/wmo-run.json > /tmp/wmo-analysis.json
jq '{format, budget: .run_result.budget, review_spans, analysis_seconds,
     evidence: [.run_result.acquisitions[] | {requested_url, final_url, fetch_status,
                                             discovery_parent_url}]}' /tmp/wmo-analysis.json
```

Run without `--quote` when a publisher edits an article. The flag anchors reviewer-selected text
only when it appears exactly once in the acquired original. Quotes, offsets, and artifact version
IDs refer to that particular snapshot. Reuse an existing `*-run.json` for offline replay.

## Live results

These runs were observed on 1 December 2026. HTTP counts include robots and redirect requests.
The timer includes DNS lookup time. The HTTP count excludes resolver calls. Both exclude Docker
startup.

| Seed | What happened | Collection / offline analysis |
| --- | --- | ---: |
| WMO 2024 temperature report | The WMO article linked to Copernicus and the UK Met Office. Both were fetched and extracted. A second WMO URL shared explicit wording. A DOI was blocked by the robots policy and the UN returned 202. | 9.625 s / 84 ms, 10 HTTP requests |
| MDN HSTS article | The MDN article led to Chromium's HSTS documentation, the standards author's public blog, and Wikipedia. The Mozilla Hacks result returned 403. The links show how the references were reached. | 8.079 s / 116 ms, 10 HTTP requests |
| NASA DART release | NASA's original yielded an exact span for the reported change of 32 minutes. A linked NASA article redirected outside the job's admitted paths and stopped. | 5.222 s / 83 ms, 3 HTTP requests |
| European Commission charger article | The publisher returned 429. The run carries the refusal and supplies no evidence text or machine version. | 2.543 s, 2 HTTP requests |

Use any of these seeds with the same `collect` command:

```text
https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level
https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Strict-Transport-Security
https://www.nasa.gov/news-release/nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/
https://commission.europa.eu/news-and-media/news/eu-common-charger-rules-power-all-your-devices-single-charger-2024-12-28_en
```

### Evidence for the demo

- **Human reading.** Ask whether every dataset put 2024 above 1.5°C. The WMO original explicitly
  says some did not. Copernicus reports 1.60°C and the Met Office reports 1.53°C with ±0.08°C
  uncertainty. These point estimates support the narrower claim about those series. WMO pools
  multiple datasets. The three publisher names therefore do not establish three independent
  observations. The stored review spans in the measured run were WMO `[2785,2834)`, Copernicus
  `[3131,3184)`, and Met Office `[574,620)`. [WMO](https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level) · [Copernicus](https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level) · [Met Office](https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/weather-and-climate-news/2025/2024-record-breaking-watershed-year-for-global-climate)
- **Human reading.** Ask whether DART changed Dimorphos's orbital period by 32 seconds. NASA
  reports 32 minutes and names both bodies. The captured NASA passage at `[1754,1807)` is the
  evidence for the unit correction. Later estimates and different orbital quantities require their
  own provenance. [NASA](https://www.nasa.gov/news-release/nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/)
- **Machine observations.** The pipeline emits hyperlinks, exact shared wording and BM25 topical
  relationships. It verifies every emitted relationship span against its artifact. The gap rules
  produced an independent-account request for WMO and a readable-copy request for the inaccessible
  NASA link. A targeted contribution can name the existing evidence request ID. The demo exposes
  the existing request contract and keeps contribution submission local to the future reader wiring.

## Reader handoff

The analysis bundle carries `machine_version`, `run_result.artifacts`, `version_record_id`, and
`evidence_requests`. Feed `machine_version` through `parseInvestigation` and map each `parseArtifact`
result to `version_id → text` for `InvestigationDossier`. Use the demo record ID and parsed machine
version with `parseEvidenceRequests`. The existing reader highlights a version's exact text
using those artifact IDs and code-point offsets. A demo route can read a local bundle and serve
its captured articles by artifact ID. Keep the existing hosted citizen endpoints and store separate.

The compatibility check uses the redesigned reader's actual parsers. It passed for WMO
(4 artifacts, 16 exact spans), HSTS (4 artifacts, 9 exact spans), and DART (1 artifact, 1 exact span),
including the evidence-request payloads. Run with the Node version required by the reader:

```sh
node evaluation/public_web_demo_check_reader.mjs \
  /path/to/reader-checkout/apps/web /tmp/wmo-analysis.json
```

## Bounds and limitations

- Each collection gets its own Docker network. A kernel filter denies private and special-use IPv4,
  IPv6 and outbound traffic except public IPv4 TCP 443. The collector starts with an empty
  capability bounding set, a cleared environment, a read-only filesystem, and no mounts or
  published ports. The analysis container uses `--network none`. A synthetic private peer was
  reachable before fencing and refused with the exact demo rules in place.
- The collector checks DNS answers and socket addresses, verifies TLS, evaluates robots on every
  origin, and permits document redirects only to already admitted URLs on the same origin. The
  demo accepts canonical HTTPS article URLs without query strings, and follows anchored links
  into article paths. It allows five document attempts, five origins, depth two, a 22-second wall
  budget and zero retries. A private-address refusal is independent of page content.
- Discovery is link-based. Pages with few useful links, language mismatches, navigation chrome,
  paywalls or access checks can leave useful evidence undiscovered. Publisher buckets are origins,
  so aliases may still share a publisher. Search-provider calls and paid credits used are zero.
  The existing gap rules can include navigation links. Start the demo with inaccessible-document
  and independent-account requests.
- Use local public snapshots only for the rehearsal and reader checks. Public excerpt or text
  redistribution requires its own permission. Preserve the source URL and original evidence spans.
