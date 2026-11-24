# Synthetic demonstration corpus

These authored HTML and RSS fixtures let the collector start from a seed and discover other pages.
They are for local development and controlled component checks. See [MVP contract](../../docs/project/mvp.md) and
[evaluation](../../docs/evaluation/README.md).

## Corpus contract - settle in issue #3

Reserve entire event families, including close variants, before tuning. Record who has seen a family
and what they used it for before claiming held-out performance.

Each file must identify itself as synthetic in its filename and content. JSON manifests use a
synthetic flag; HTML fixtures include a visible synthetic notice and metadata marker. Use invented
people/organizations and reserved domains such as town-a.example. Never make allegations about real
identifiable people or organizations.

The manifest should record: stable item/family ID, split, fictional source URL, local fixture path,
content digest, source-declared publication date, scenario availability time, intended evidence role,
expected explicit links and reuse permission. Ground truth distinguishes topical relevance, same
assertion, opposing stance, shared text and explicit links. Uncertain cases stay uncertain.

## Corpus revision `2026-11-21-pr48-r1`

The nine training families and the development smoke fixture use `replay_mode: static_snapshot`.
The source HTML, its RSS feed and the fixture response behavior together define the input.
The checkpoint verifies each HTML `sha256` and the `feed_sha256` for the implicit `feed.xml`
when it loads a versioned manifest. Record the Git tree and corpus revision in run reports.
The corpus revision identifies the inputs separately from the source policy version.

| Scope | Behavior in this revision |
|---|---|
| Publication dates | Keep #48's machine-readable dates and the syndicated/archived Boue titles. Add dates to the two demo pages. Publication dates are source claims. Collection records its own clock time. |
| Discovery | Keep the authored feed files and seed feed endpoints. Remove alternate RSS tags that point at unserved feeds. The demo works through its single hyperlink. Its second page is a smoke-test page and has no claim relation to the seed. |
| Login controls | A manifest can set `fixture_http_status: 401` on an in-policy non-seed HTML page. If the collector reaches that URL within budget, it records `login_required` with HTTP 401 and no acquired artifact. Fixture HTML remains in the repository for inspection. The server sends an empty response. A candidate skipped by relevance or budget measures discovery, so count it separately from an attempted login failure. |
| PulseX | Restore the earlier article markup and extracted text, with the new date tags in the head. At B6 the paywall candidate again precedes the topical English control and takes the sixth page attempt. The attempt now ends in 401. At B8 the topical page can still be fetched. |
| Scenario time | `scenario_availability_time` describes the authored scenario. Every in-scope response is available from the start of a fixture run. This revision supports static acquisition and declared-date checks only. Claims about evidence available as of an event time, staged releases or time-to-discovery need a separate protocol and a time-aware fixture server. |

### Registered discovery evaluation

PR #44 registered its experiment in `4071919549a3f0a4bdb36658328bc1a9b439578f` and ran
code `58313c961f6351200fa7d4e5585b11b6dd35ab57` on corpus tree
`ad87eee63780800827e4cd8eaa908216e98b5538`. The archived results and E2 selection belong to
that pin. The training replay and reports for this corpus revision are collector compatibility
checks. They use the default gate and do not change the registered protocol.

`satellite_pathogene` and `tgv_sismique` were used to choose E2 and remain training families.
`ville_a` is byte-for-byte the registered reserve, including its manifest. Its original protocol
has a conditional one-family comparison after review and an exposure check. Keep it out of
checkpoint runs and routine article inspection. Use fresh, independently reviewed event families
for a broader held-out result.

The semantic labels inherited from the original families were checked in a
[second-pass annotation review](../../docs/evaluation/corpus-second-pass-review.md)
(covering the `opposing_cause` scope in `ia_education`, `maxiburger_insectes`, and
`montre_pulsex`, English paraphrase amounts/locations, and real-entity references while
keeping `2026-11-21-pr48-r1` digests intact). Claims about stance or assertion-level
accuracy still require reviewed claim-level annotations before benchmark scoring (`#40`, `#7`).

## Required scenarios

- A seed discovers additional previously unseen pages through a feed/index and explicit links.
- Copied wording, paraphrases, different place/year, denial and unrelated material.
- Ordinary viral/syndicated coverage and legitimate mobilization as negative controls.
- A missing source supplied by a citizen, a changed page and a persistent corrected relationship.
- Broken/login-required sources, conflicting dates, injected instructions and budget exhaustion.
- Duplicate flood and unauthorized review/endorsement using synthetic principals.

A second teammate should check labels and record disagreements. Prevent near-identical event variants
from leaking across development and test splits. The fixture adapter must be isolated from the public
collector's network policy, not enabled with a user-supplied private-address exception.

Record actual fetch time separately from scenario time. Offline replay runs the collector and analysis
code; cached output/video is labelled playback. Synthetic results demonstrate mechanisms and specified
component behavior, not real-world campaign detection or network durability.

No real platform data, personal records or restricted originals belong here. Public availability does
not grant reuse permission. See [security and privacy](../../docs/project/security-and-privacy.md).
