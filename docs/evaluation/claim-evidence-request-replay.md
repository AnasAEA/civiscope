# Claim requests on acquired public documents

Replayed the three format-1 analysis bundles from the isolated acquisition run on 1 December.
The saved files passed their original SHA-256 manifest. The replay read captured text, metadata
and provenance from disk. [Acquisition and source notes](https://github.com/AnasAEA/civiscope/pull/138)

| Bundle | Sources | Claim passages | Related passages | Repeated passages |
| --- | ---: | ---: | ---: | ---: |
| WMO | 4 | 3 | 8 | 3 |
| NASA DART | 1 | 3 | 0 | 0 |
| MDN HSTS | 4 | 3 | 0 | 0 |

The replay checks the original relationship and reviewer spans against the captured text, then
checks the projected request spans and inline claim quotes against their own publication. The
counts describe these three snapshots.

## WMO from V1 to V2

Use the WMO compound claim at `[2677, 2866)` in artifact
`av_aec5e97a2496e0d8787be4d598bd74c7`. The two sentences say all six datasets ranked 2024
warmest and some put the anomaly at or below 1.5°C. The press-release URL carries the same
wording at `[3096, 3285)` in `av_b3982721ef43d3cdebc77665a555677e`. Show that link as repeated
wording by the same publisher. [WMO report](https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level) · [WMO press release](https://public.wmo.int/news/media-centre/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level)

For the replay, hold the captured Copernicus artifact out of V1. V1 contains the two WMO pages
and the Met Office article. Its HadCRUT5 passage at `[530, 1021)` gives a 1.53°C estimate with
±0.08°C uncertainty. A citizen addresses the primary-record request by submitting the already
captured Copernicus URL. V2 stores that exact artifact and adds its ERA5 passage `[2868, 3227)`,
which contains the 1.60°C estimate at `[3131, 3184)`. The request ID persists and changes from
no candidate to `candidate_received`. Its gap stays `open / needs_review`. The historical V1
response remains available with its original three sources. [Met Office](https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/weather-and-climate-news/2025/2024-record-breaking-watershed-year-for-global-climate) · [Copernicus](https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level)

A local hosted API test repeated this flow on disposable PostgreSQL with two test citizens. The
contribution endpoint returned HTTP 202. The actual worker stored the capture, assembled version
2, and left historical V1 unchanged. Only the test's source admission and collection were
substituted with the saved snapshots.

ERA5 answers what ERA5 reported. A publication that names all six series and their values for
the same baseline would help resolve the broader gap. Likewise, the HadCRUT5 estimate and its
uncertainty belong to that series. WMO includes the contributing analyses in its consolidation,
so these references leave independence for review. The separate WMO consolidated estimate
keeps 1.55°C and ±0.13°C together at `[394, 579)`.

## Findings from the snapshots

- **Content filtering and lexical overlap.** The Copernicus page's structural sidecar marked
  every body paragraph as CSS chrome. The previous projection offered a heading and missed the
  ERA5 passage. The fallback restored the measurement while keeping semantic chrome and link
  density filters. The WMO scope request now returns the two individual series and the repeat.
  A same-topic Paris Agreement passage can still appear for other temperature claims. Related
  passages remain reading material pending a human check of scope.
- **NASA sentence boundaries and units.** The old splitter stopped at `Oct.` and produced an
  incomplete caption claim. The article body now leads. The DART change and its uncertainty
  share `[1688, 1966)` in `av_4313f04ac270c25acf31a6da6cf96f29`. Within it, `[1754, 1807)`
  gives the 32-minute orbital-period change. The nearby 73 seconds is the minimum success
  criterion, and the 285 hours in the caption is time since impact. A reader can answer the
  32-seconds-versus-minutes question directly from the official measurement. The request gaps
  still use the same human review rule. [NASA](https://www.nasa.gov/news-release/nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/)
- **MDN compound condition and date.** The preload requirement at `[1247, 1377)` in
  `av_77042f9d6a10b065b594032c4a35c40c` keeps the minimum `max-age` and `includeSubDomains`
  together. Generic HSTS or subdomain explanations no longer count as related to that task.
  The 2015 availability statement is a separate dated claim. The 2026 HTML time matches MDN's
  visible modification label and is omitted from claim-reference publication metadata. [MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Strict-Transport-Security)
- **Publication metadata.** WMO's declared publication is 10 January 2025, while the claim
  concerns the 2024 observation year. Met Office's original HTML time is retained with
  `parsed: null`. Copernicus and NASA have `null` declared dates in the captured contract,
  even though they show dates in visible text. The replay leaves the stored artifacts intact.

## Reproduce and hand off to the dashboard

From `apps/api`, set `BUNDLES` to the directory holding the three saved acquisition bundles.
Use a private output directory because the resulting payloads contain the captured articles.

```sh
umask 077
OUT=$(mktemp -d)
uv run --locked python evaluation/replay_claim_requests.py \
  "$BUNDLES/wmo-analysis.json" "$BUNDLES/dart-analysis.json" "$BUNDLES/hsts-analysis.json" \
  --output-dir "$OUT" \
  --contribute 'https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level' \
  --claim-start 2677
```

Use `wmo-analysis-v1.json` and `wmo-analysis-v2.json` for the dashboard rehearsal.
The request ID `erq_1d29747eb560320c1a85a9f0c6dd65cf` names the scope claim in both files.
V2's candidate and related passage share the Copernicus artifact ID. Render the `addressed`
candidate and keep the open gap visible. The frontend parser needs the new request kind in its
comparison labels and must preserve reference roles and inline claim quotes. See the [API
contract](../architecture/claim-evidence-requests.md#api-contract-for-the-hosted-dashboard).
