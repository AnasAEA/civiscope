# Claim extraction and evidence requests

We should keep the request wording experiment in review. The useful change is to ask for the
record that can answer the quoted claim. A regulation gives the rule, an award gives the decision
and its reasoning, and a party’s submission gives that party’s position. We can use the citizen’s
question to order suggestions in the reader once we have measured it on more cases. It should have
no role in scoring evidence or deciding which outcome is supported.

## What the current path does

- [`gaps/claims.py`](../../apps/api/src/civiscope_api/gaps/claims.py) scans the stored seed, prefers
  body paragraphs when DOM metadata is available, and considers the first 16 eligible passages, up
  to 1,000 characters each. It takes sentence-sized spans of 22–320 characters with at least five
  words and drops some metadata, questions and headings. It deduplicates by NFC-normalized text
  with case and whitespace folded. Scope exceptions can carry their preceding sentence and come
  first. The remaining selection is in passage order, with a total cap of three claims.
- The extractor labels a digit sequence followed by an ordinary word as a quantity after masking
  some dates and years. That admits measurements in both languages and also catches `82 et` and
  `84 des`. Month names in both languages are recognized, but the mask can leave the tail of an
  ISO date behind and month/day without a year can be treated as a count. There is no separate
  decision, attribution, regulation or qualitative claim label in rules v4.
- `match_claims` ranks already stored passages using BM25, term overlap and a few matching rules
  for units, dates and technical directives. It tracks repeated wording separately. French and
  English stop lists are used together. Translation and legal authority matching are outside that
  retrieval step. [`compare_requests`](../../apps/api/src/civiscope_api/claim_comparison/projection.py)
  runs after claim selection. It binds the existing request ID and spans to the same publication.
  The bounded comparison can abstain outside its supported statements. The semantic comparison
  path in #162 also starts from the published request set, with the same extractor and cap.
- [`gaps/rules.py`](../../apps/api/src/civiscope_api/gaps/rules.py) gives scope, date and quantity
  claims fixed English wording, then orders requests by kind and deterministic request ID. That
  order is useful for stable comparison across versions. It carries no relevance score. The
  generic link templates repeat for distinct URLs, and the link rule can call an untried linked
  page a missing primary source even when the link only leads to another page on the publisher’s
  site. The limit of 25 document requests is separate from the three-claim cap.

The deployed creation form sends the citizen title and optional question, and the gateway stores
them on the job and directory entry. Collection receives the seed URL and run controls. Initial
analysis receives the recorded capture. The claim extractor receives the stored seed and passage
structure. When the citizen omits the question, `directory_entry` can fill it from the first
published claim after analysis. Feeding that fallback back into ranking would reinforce the previous
selection. #170 also has a *publisher title* in its query generator, supplied by the stored source.
[Gateway code at #165](https://github.com/AnasAEA/civiscope/blob/d3b2bf9b6922dd4c2ae30f1419fb017a7d1cba5c/apps/api/evaluation/public_web_live.py#L130)
[Claim-driven search #170](https://github.com/AnasAEA/civiscope/pull/170)

## What to ask for

| Claim | What the record can show | Primary record to request |
| --- | --- | --- |
| Quantity | Value, unit, period, population or scope | Original measurement, count, dataset or table with its method |
| Date or chronology | When an event occurred or which step came first | Dated event log, docket, minutes or organizer’s original notice |
| Legal or regulatory | Wording of a cited provision at the relevant time | Issuer’s official instrument and version, with article or subsection. For application to a particular case, add the decision’s reasons |
| Attributed statement | Who said or submitted what, when and in which context | Original statement, recording, transcript or written submission. The proposition inside it may need its own evidence |
| Qualitative factual | What happened, or what state held, with no necessary numeric value | Claim-specific record such as a match sheet, inspection finding, register or contemporaneous footage |
| Institutional decision | What a body decided and at which stage | Issuing body’s order, decision, judgment or award, with case reference and date. Include a later order when it changes the outcome |

A bare identifier or a section heading can be useful for retrieval. The presence of a number alone
provides no assertion to check. A score in an award and a score in a match sheet can both be
accurate for their date and procedural stage. The identity of the record matters for legal text too.
For example, the EU Publications Office uses separate identifiers for legislation and case law.
[EU Publications Office identifiers](https://op.europa.eu/en/web/webguide/identifiers)

## CAN 2025 replay

We read the published V1 bundle without writes. Its 30 requests cover 20 untried links, five
inaccessible links, one publication-date conflict, one independent-corroboration request and three
claims. All 25 document links target the same host, and the bundle flags that the document list was
truncated. All three claim cards repeat “Find the source of this figure”. The request IDs and offsets identify the original passages below.
[Public dossier V1](https://civiscope.cloud.run/investigations/272fc7f8650b4b3d9fb19d5dcbae6d0f?v=1)

| Published claim span | What it is asking us to check | Record that fits |
| --- | --- | --- |
| `[1370, 1584)` | FRMF argued there was a breach of articles 82 and 84 | The FRMF submission, or the attribution in the award if the submission is unavailable |
| `[2459, 2710)` | The award’s reading of when the articles apply | The relevant part of the TAS reasons, alongside the official CAF regulation |
| `[469, 577)` | The final result was confirmed | The TAS award and its operative disposition, with the CAF Appeal Board decision for the earlier stage |

The full award, **TAS 2026/A/12295**, gives the reasoning and the disposition. Its published
account of the parties’ positions can help when their submissions are unavailable, with the
attribution visible. The CAF Appeal Board’s earlier statement documents its own decision. CAF’s
page for this edition links the competition regulations. The numbers 82 and 84 identify provisions.
The match score remains part of the decision’s exact quote.
[TAS award, reasons and disposition](https://www.tas-cas.org/generated/assets/lists/feb900ba-1137-4b78-a9ff-d68af7869087/12295%20sentence%20finale.pdf#page=53)
[CAF Appeal Board statement](https://www.cafonline.com/news/caf-appeal-board-media-statement)
[CAF competition regulations, English](https://www.cafonline.com/media/bl2lhb3v/bm58fa2qjh76asriri5s.pdf#page=36)
[Règlements de la CAN, français](https://www.cafonline.com/media/0igd4eek/cfekbfbtgtnryamimg9c.pdf#page=38)

The preview finds nine candidate spans. The three existing claims keep their original request IDs
and exact offsets while receiving three different French actions in the preview. Using the public
question moves the confirmed result from second to first in the preview. The appeal’s requested
remedy and the FRMF position then rank ahead of the actual annulment, which drops to fifth. This
is a useful failure case for question-based ordering. The award chronology still needs to be easy
to reach. The candidate also admits a postal address as a quantity and keeps a merged bullet
passage under the baseline sentence splitter.

## Development results

[`development.json`](../../apps/api/evaluation/claim_request_audit/development.json) contains 52
hand-labeled synthetic examples, 26 in each language. Each example has one expected exact span or
no claim. Positive labels specify the primary record required for the main assertion. For example,
a quote about a measurement requires the original statement when the claim is about what was said.
The regulation limit in a rule is labeled legal. An event dates the event even when the number is
written with hyphens. The two ranking vignettes are separate from these examples.

The baseline is the ordinary rules-v4 publisher on the same input. A missed claim means no exact
span match. A false positive means a negative example produced at least one candidate. Record type
accuracy reads the wording of baseline requests and the type and wording in the preview, on exact
matches. Coverage counts all gold claims in its denominator so missing a difficult claim cannot
inflate that measure. This is a single annotation pass on development data. There was no tuning or
scoring against #162’s frozen sets.

| Language | Method | False positives | Missed claims | Right type among exact claims | Right type among all gold claims |
| --- | --- | ---: | ---: | ---: | ---: |
| English | Rules v4 | 3/7 (42.9%) | 6/19 (31.6%) | 4/13 (30.8%) | 4/19 (21.1%) |
| English | Preview | 1/7 (14.3%) | 3/19 (15.8%) | 16/16 (100%) | 16/19 (84.2%) |
| French | Rules v4 | 3/7 (42.9%) | 5/19 (26.3%) | 5/14 (35.7%) | 5/19 (26.3%) |
| French | Preview | 1/7 (14.3%) | 3/19 (15.8%) | 16/16 (100%) | 16/19 (84.2%) |
| Total | Rules v4 | 6/14 (42.9%) | 11/38 (28.9%) | 9/27 (33.3%) | 9/38 (23.7%) |
| Total | Preview | 2/14 (14.3%) | 6/38 (15.8%) | 32/32 (100%) | 32/38 (84.2%) |

| Gold type | Examples | Exact claims, rules v4 → preview | Right record type, rules v4 → preview |
| --- | ---: | ---: | ---: |
| Quantity | 6 | 6 → 6 | 6 → 6 |
| Date | 6 | 6 → 6 | 3 → 6 |
| Legal | 8 | 8 → 8 | 0 → 8 |
| Attributed | 6 | 4 → 6 | 0 → 6 |
| Qualitative | 6 | 0 → 0 | 0 → 0 |
| Institutional decision | 6 | 3 → 6 | 0 → 6 |

The French examples include decimal commas, narrow context around articles, accents, curly
apostrophes and `L. 12-3`. The English examples include article lists, nested subsections, short
month/day dates and an ISO date. The remaining development false positives are numbered calls to
browse or discover other coverage, one per language. The six remaining misses are qualitative
assertions with no cue the experiment handles. In the two ranking vignettes, relevance at three
went from 0/3 for both rules v4 and the unranked preview to 2/3 with focus in each language. Both
competing decisions remained visible in the pool. There is no evidence here of a general lift on
new topics, search success, citizen task completion, or performance from one language to another.

## Reader and search handoffs

- In the reader, give the record type and action on the first line. Keep the claim passage a link
  to its stored citation. Group repeated collection requests by host and state, retaining each URL,
  request ID and action within the group. Grouping by title alone merges different documents. The
  preview returns contribution IDs only for already published requests in the selected version.
  The statutory-reference cue in the reader draft can guide wording. A blanket priority penalty
  for those references would push two central claims down in this case.
  [Reader handoff](https://github.com/AnasAEA/civiscope/pull/175#issuecomment-7364306692)
- The exact #170 generator at `dcf382a` emits `FOOTBALL COUPE AFRIQUE 2025 1 0 2026 cons` and
  `FOOTBALL COUPE AFRIQUE 82 84 2026 FRMF estim` on this capture. The split score and clipped words
  use space that could identify the record. Test queries that keep the issuer, record kind, and
  provision or case number together, using terms attested in the seed. Compare the rate of finding
  the expected issuer’s document under the same query/fetch cap in French and English. The replay
  ran query generation locally and made zero provider calls.
  [Search handoff](https://github.com/AnasAEA/civiscope/pull/170#issuecomment-7364196124)

For relevance, use the explicit citizen question, then an explicitly supplied investigation title
if the question is absent. Prefer a local, inspectable score based on topic and entity overlap.
The preview accepts either as `--focus`, considers the first 280 characters, and keeps lead order
on ties. It ignores raw numbers, common polarity words and the decision verbs it recognizes. It
keeps the complete candidate list. A production trial should expose the full list and all the
relevant stages of a case even when a leading question names one party. Keep the focus out of
external queries, evidence retrieval, support/contradiction, gap closure and identity. Compare
neutral and leading questions over the same publication before considering deployment.

CheckThat! treats claim selection and evidence retrieval as distinct tasks, and research on
cross-topic check-worthiness shows why a fit on one theme needs a topic-separated evaluation.
Before promoting this, use independently annotated French and English articles from new case
families, with quoted allegations, conflicting or superseding decisions, bare references and mixed
claims. Score exact spans, class and record-type accuracy, relevance at three, and successful
retrieval of the cited primary record under a fixed budget. We should also check whether readers
can find the intended record from the request on its own.
[CLEF 2025 CheckThat! overview](https://research.tudelft.nl/en/publications/overview-oftheclef-2025-checkthat-lab-subjectivity-fact-checking-/)
[Cross-topic check-worthiness evaluation](https://pmc.ncbi.nlm.nih.gov/articles/PMC10280541/)

## Reproduce

Run these commands from `apps/api` with the locked development dependencies installed.

```bash
uv run --locked --offline python -m evaluation.claim_request_audit
uv run --locked --offline pytest -q tests/gaps/test_claim_request_audit.py

bundle=$(mktemp /tmp/civiscope-can-v1.XXXXXX)
curl -fsS 'https://civiscope.cloud.run/api/investigations/v1/demo/jobs/272fc7f8650b4b3d9fb19d5dcbae6d0f/versions/1' -o "$bundle"
shasum -a 256 "$bundle"
jq '.evidence_requests.requests | group_by(.kind) | map({kind: .[0].kind, count: length})' "$bundle"
jq '.evidence_requests.requests[] | select(.kind == "claim_primary_evidence")' "$bundle"
uv run --locked --offline python -m evaluation.claim_request_audit --bundle "$bundle"
uv run --locked --offline python -m evaluation.claim_request_audit --bundle "$bundle" \
  --focus 'who really win the CAN 2025 ?'
```

The audited bundle has SHA-256 `32b4ed61e949ef412b23345d122a62902193c4c687a9dbafd576f1b5dcda7f63`,
version record `6a985e9b-aa24-5f19-9631-0cdb20d0189a`, and machine version
`mv_49b6c3668e8344032ce69e6ca37c53d8`. The rules-v4 replay from `main` reproduced all 30 request objects exactly. The raw capture stays
outside the repo. The offline preview
requires one matching publication and uses its stored citations. The machine and version record IDs
come from the input. The test reassembles V2 from V1 and checks the parent, stable IDs, exact
French offsets and the original V1 request bytes. A new preview claim carries a `preview_claim_id`
and a null `published_request_id`.

The candidate is confined to `evaluation/` and its tests. It reuses the bounded scan and falls
back to the permissive quantity rule after masking dates and provision identifiers. That still
allows some captions and addresses. The short decision and attribution patterns miss unlisted
formulations and can misread negation, conditional language and embedded quotes. Mixed claims use
one dominant record type chosen by local cues. Article wording supports pasting citations as they
appear, but the experiment does not resolve instrument editions or which body had jurisdiction.
French wording is selected from the stored language tag with English as the fallback. Lexical
ranking has a small bilingual vocabulary and can favor literal matches over a paraphrase or later
ruling, as in the CAN replay. All of these are reasons to keep the preview offline for review.
