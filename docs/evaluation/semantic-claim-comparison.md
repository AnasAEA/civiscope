# Semantic claim comparison

The deterministic comparison (`civiscope-bounded-claim-comparison` version 2) only decides when
a claim fits one of its explicit rules. On the frozen unseen evaluation from #140 it made 2
correct decisions and 7 abstentions, and on EQUATE it abstained on all 1,384 pairs. The WMO and
DART controls show the mechanism works, but most real claims never reach a rule.

This change adds an opt-in semantic profile to the analyzer. It keeps the same output contract
(`claim-comparison-1`), the same exact spans and the same stable request IDs, so the reader parses
it unchanged. The deterministic comparison stays the default and is also the fallback whenever
the models are missing, the deadline is too close, or anything fails.

It builds on A2's research branch (`semantic_article.py`, kept in this branch with its results in
[semantic-article-evidence.md](semantic-article-evidence.md)). A2's runs found the retrieval part
useful but every public decision was wrong: whole paragraphs about the right topic were read as
contradictions, and a fragment that depended on the previous sentence was read as supported. Most
of the design below comes from those two failures.

## Results in short

The registered metric is a correct decision: the gold relationship **and** a designated passage
cited. By that metric:

| Run | Decisions | Correct (95% Wilson) | Right label only | False supports |
| --- | ---: | ---: | ---: | ---: |
| First held-out set, clean run at `93cc306` | 7 | 3 (43%, 16% to 75%) | 6 | 1 |
| First held-out set, post-hoc with the `reported_claim` gate (`610d8d9`) | 5 | 3 (60%, 23% to 88%) | 5 | 0 |
| First held-out set, post-hoc with this change | 4 | 3 (75%, 30% to 95%) | 4 | 0 |
| Second held-out set, clean run with this change | 1 | 1 (100%, 21% to 100%) | 1 | 0 |

The deterministic comparison makes no decision on either set. The first set was used once and
then looked at, so its two later rows are not clean tests. The second set (three new
investigations) was frozen before any semantic run and run once with the final rules. The
semantic profile is careful but covers little: 1 of the 23 decisive gold sentences of the second
set. 14 of them never made it into the claim list, the pool limit cut the evidence of 3 more (the
crime investigation, see below), and the verifier did not clear the threshold on the rest.

On pair-level data the support threshold is 0.98: 11 right out of 12 decisions on calibration
(Wilson 95%: 65% to 98.5%), and 159 of 178 on EQUATE (89%, 84% to 93%) at the evaluated code. The
final speaker rule leaves out four more EQUATE supports, all reports of the claim's own speaker:
155 of 174 (89%, 84% to 93%).

## Pipeline

1. **Claims.** The claim requests of the publication come first, with their request IDs. If
   there are fewer than ten, checkable sentences of the reported page are added: declarative,
   6 to 70 words, with figures, dates or names ranked higher, and no questions, first-person
   testimony or editorial labels. A sentence that opens with a reference ("That's up 143% in a
   decade") carries the previous sentence as context for retrieval and verification, but the
   cited claim span stays the sentence itself.
2. **Evidence units.** Body passages of every published artifact except the reported page,
   split into windows of one or two sentences (at most 480 characters). A2 used full paragraphs,
   which is where the topical false contradictions came from. When the conservative DOM filter
   keeps less than 35% of a page (some news templates put a chrome class on the article body),
   a lighter structural filter is used instead. Contributed artifacts come first, then the pages
   the collector found itself, so the 480-window pool limit never drops a contribution before a
   linked page. Anything the limit cuts is counted in `comparison_profile.pool`.
3. **Retrieval.** BM25 and multilingual E5-small (INT8 ONNX) each rank the windows, the two lists
   are fused with reciprocal rank fusion (k = 20), and the top 24 go to the MiniLM-L6 cross-encoder
   reranker (INT8 ONNX). The four best non-overlapping windows per claim are verified.
4. **Rules first.** Every window goes through the deterministic comparison first. Its decisions
   and its deliberate abstentions (disputed framing, dates, periods, conflicting statements) are
   kept as they are. The verifier only reads windows the rules did not address.
5. **Verifier with gates.** A DeBERTa-v3 NLI cross-encoder (fp32 ONNX) reads window and claim.
   A label is only kept when it clears its calibrated threshold with a 0.30 margin, and then:
   - years in the claim must appear in the window or its passage, and named entities in the
     claim (after removing the attribution, "the BLS said") must appear in the passage;
   - every figure in the claim must be in the window, compared at the precision the claim shows
     (13.1 million matches 13.12 million) and with a 10% tolerance when the claim says "about";
   - a contradiction also needs real word overlap with the claim (otherwise `topic_only`), and is
     never drawn from an approximate figure ("about 82%" against "85%").
6. **Source independence.** Copies of the claim's wording, copies of the reported story and
   passages that report one of its speakers never count as support (next section).
7. **Aggregation.** The existing rule: supports or contradicts only when the evidence agrees,
   abstain on conflicts. A claim left with only non-independent evidence abstains with
   `no_independent_source`.
8. **Deadline.** The semantic stage has an absolute deadline, 33 s after the analyzer command
   starts (`SEMANTIC_DEADLINE_SECONDS`), so it covers start-up, publication, model loading,
   retrieval, reranking and verification. With less than 14 s left the models are not loaded at
   all. If the deadline passes during retrieval or reranking, the analyzer falls back to the
   deterministic comparison and says so in `comparison_profile.fallback`. During verification
   the best window of every claim is read first, in batches of eight, and the windows not read
   in time are marked `time_budget_exhausted`. The hosted analyzer has 45 s per request, so
   about 12 s stay for the fallback and the reply; the deterministic comparison takes 2 to 3 s
   for a whole request.

Acquisition, retrieval and verification are measured separately. A claim with no evidence in
the capture is an acquisition problem (robots.txt, HTTP errors, navigation pages). A claim
whose designated passage is captured but not in the top four is a retrieval miss. Only the rest
is scored as a verification decision.

## Source independence

The review of the first version found that four of the seven clean held-out decisions rested on a
page repeating the claim or the story, not on evidence for it. The `reported_claim` gate I added
after that run only matched the held-out wording ("claimed that", "in a post"); with "said",
"according to" or "wrote that" the same window still passed. So instead of adding verbs, the
comparison now asks whether a passage is independent of the claim at all
([`independence.py`](../../apps/api/src/civiscope_api/claim_comparison/semantic/independence.py)):

- **Reported speaker.** Two groups of speakers are kept apart.
  - The claim's own speaker: whoever the claim, its context or its own paragraph attributes it
    to ("On Facebook, Whitfield said: ...", "..., the Central Statistics Office said"). Any
    window that names them cannot support the claim, whatever the words around the name. People
    are matched by surname and organizations by the full name the text uses, both as whole
    tokens in either capitalization direction. For example, a claim attributed to `WHITFIELD`
    and a linked report naming `Whitfield` belong to the same speaker. The same applies to
    `CENTRAL STATISTICS OFFICE` and `Central Statistics Office`. A lowercase start is read as
    words. `young` and `home office` remain available to the verifier. Recognized institutional
    acronyms such as `WHO` and `ONS`, and standalone two-letter abbreviations such as `BP`,
    use their uppercase spelling. Ordinary words and the country-code exclusions still apply.
  - The other people the reported page quotes ("said Adam Gelb", "Zia Yusuf claimed",
    "according to ...", an embedded post signed `— Name (@handle)`, "Yusuf's post"). A window
    only stops counting when it reports one of them with a reporting verb or "according to"
    within 70 characters of the name, so a person quoted about something else does not shut out
    every window that mentions them.

  Either way the window confirms the quote, not the content. A body the page cites elsewhere (the
  ONS, the FBI) is a source, so "The ONS said ..." still supports a claim the page does not
  attribute to the ONS. This is a conservative safeguard for one kind of dependence, a report of
  the same speaker. It is not a general test of source independence: two outlets that got a
  figure from the same unnamed briefing still look independent.
- **Same story.** An artifact that carries the reported article itself is a copy of the story,
  typically wire syndication: at least three, and at least a fifth, of the reported page's
  sentences of six words or more appear in it word for word (or with 80% of their three-word
  sequences). None of its windows is verified.
- **Near copy on the same site.** A window from the reported page's own registrable domain
  (`abc7.com`, `gov.uk`, `bbc.co.uk`) that holds half of the claim's three-word sequences and 80%
  of its content words repeats the claim. Only near copies count: the GOV.UK guidance behind a
  GOV.UK news item says the same fact in its own words and stays independent.

The first case is marked `source_independence: reported_claim` (reason `reported_speaker`, or
`reported_claim` for "X claimed that ..."), the other two `same_story` (relationship `repeated`,
reason `repeated_story`). Up to two copies per claim are listed so the reader sees them, but they
no longer take one of the four verified places. Contradictions are not gated: a fact-checker
contradicting a quoted claim is independent of it.

These rules were written and checked on A2's development captures and on the calibration pairs
only, never on the held-out pages. The unit tests also pin the cases that must stay independent:
an official body's "said", a same-site paraphrase, one shared quote in an otherwise different
article.

On the six development captures the rules marked as `same_story` five windows from two NASA pages
that reprint the PACE launch release, and nothing else; no evidence window there reports one of
the quoted people. One correct support (the PACE launch time, which A2 did not label) went away
because its only evidence was those copies. On the calibration pairs nothing changes (still 12
decisions at 0.98). On EQUATE the rules remove five supports whose claim names its own speaker
("One sailor remains hospitalized, the Navy says" against "..., the Navy said"): four that EQUATE
labels as entailed and one false support.

Reading those EQUATE changes also showed a bug: "U.S adds 255,000 jobs" was read as the U.S.
reporting something. Verbs that also mean something else (added, noted, posted) now only count
when they read as reporting ("added that", ", he added."), and dotted country codes are not
speakers. EQUATE is an evaluation set for the verifier, so I say it here: its numbers below
include a fix found on it.

After all the runs, a probe with "Mayor Isabel Hernandez announced the city opened 24 public
libraries" still passed as support, because "announced" was not in the list. The list now also
has announced, declared, explained, revealed, admitted, acknowledged, stressed, replied and
responded, and "confirmed", "suggested" and "predicted" count only before "that" or punctuation
("Wisconsin confirms its 3rd death" names no speaker). I left out "reported", which mostly
followed things like "Aftershocks reported by" and "Migrants reported better health".

Running the 34 window cases of K's review of #155 through these rules showed one more gap. A body
named without an acronym or a connector ("the Central Statistics Office said", "the Home Office
said") was read as a person whose surname is "Office", which is a generic word, so it was dropped.
Even "the Office for National Statistics said" gave nothing. A name of two words or more that ends
with an institutional word is now an organization, so it counts when the claim attributes itself
to it. With the verifier forced to a confident support, the told / posted on / possessive /
pronoun / trailing forms of K's probe are all gated, and so is another outlet quoting the same
office. Six cases still are not:

- a same-site paraphrase and a same-site paraphrase of a short headline, both left out on purpose
  (a same-site rule would also drop the correct GOV.UK support);
- "The opposition leader said ...", which names nobody, and a claim known only by "she wrote" on
  a probe page that never names her. On a real page the name is collected from the rest of the
  page. K's verifier readings for these three are 0.003, 0.84 and 0.013, so none would support;
- a different person with the same surname ("Tom Whitfield"), which is gated because speakers are
  matched by surname. That costs an abstention, never a support.

Both changes came after the evaluation, so I checked them without the models, from what was saved:

- the speakers found on the reported pages change in four cases only: three organizations (the
  Office of Rail and Road, the WHO, the Labor Department), which only count when a claim's own
  paragraph names them, and a governor in a sidebar of the crime page;
- none of the 11 saved support readings of the development run and the two held-out runs would
  now be gated;
- calibration and EQUATE, rescored from the saved verifier readings, give exactly the same
  numbers.

So the results below hold for the final code, but they were not produced by it.

### After K's review of `4da55ca`: the claim's own speaker

K's review showed that the verb list could not be finished. When the claim carries its speaker,
the hypothesis does too ("On Facebook, Whitfield said: ..."), so only a window about that speaker
reaches 0.98, and any wording the list misses goes straight to support. K mapped 26 same-speaker
forms: 19 were not gated, and 13 of them read 0.984 to 0.994 on both the attributed claim and the
"That is a third ..." context claim ("Whitfield pointed out that", "cited council data showing",
"reiterated", "described how", "flagged", "boasted", "complained", "Per Whitfield, ...", the
headline "Whitfield: council cut ...", a long appositive before "said", "shared figures
showing", "highlighted how", "wrote" far after the name).

So I stopped adding verbs and split the speakers as described above: a window that names the
claim's own speaker is left out with no verb needed, and the verb rule stays only for the other
people the page quotes. All 26 forms are now gated, and so is K's observer control ("Dana
Whitfield attended the meeting. Budget papers show ..."), which the verifier read at 0.086 anyway.
The cost is on purpose: another person with the same surname, or the same word with a capital
("Young families ..." for a claim by Ed Young), is left out too. Windows without the name (budget
papers, the office's own release in its own words, "CSO figures show ...", another publisher in
its own words) are still left to the verifier.

Checked without the models, the same way as above, at the final code:

- none of the 11 saved support readings (development, first set post-hoc, second set) would be
  left out. Two more non-support windows of the NHS case would be, both naming NHS England with
  entailment around 0.01;
- calibration is unchanged (12 decisions at 0.98);
- EQUATE loses four more supports, all reports of the claim's own speaker with a verb the list
  did not have: "Federer reflected", "Watson described the victims as", "Defense Secretary
  Robert Gates ... recommended", "Loblaw expects". EQUATE labels them as entailed, which they
  are as sentences, but they are the kind of window this rule exists for. EQUATE is now 155 of
  174 (89%, 84% to 93%).

The held-out sets were only read to report these numbers, nothing was changed after reading them.

K's review of the integrated candidate (`4126cff`) found that the name was matched
case-sensitively: "On Facebook, Dana WHITFIELD said the council had cut ..." still supported both
claims, and so did a capitals headline "WHITFIELD: council cut ...". Names are now matched in any
capitalisation that starts with a capital, still as whole tokens, for the claim's own speaker and
for the verb rule. The regression tests cover capitals, mixed case ("WhitField", "DESANTIS",
"Desantis" for DeSantis), the office in capitals and in sentence case, lowercase words that must
stay words, an acronym against the same word at the start of a sentence, and the independent
controls. Rerun without the models, the checks above barely move: still none of the 11 saved
supports, calibration and EQUATE identical, and one more non-support window on the CPI case
("CME Group's FedWatch tool", read at 0.04). The costs listed below grow by the capitals forms
("YOUNG FAMILIES").

## Models

All models are exported to ONNX from pinned Hugging Face commits by
[`export_onnx.py`](../../apps/api/evaluation/semantic_pipeline/export_onnx.py). Each model
directory has a `provenance.json` with the repository, commit, labels, export settings, parity
against PyTorch and the SHA-256 and size of every file. The image only needs `onnxruntime` and
`tokenizers`; torch and transformers stay in the build stage.

| Role | Repository | Commit | File |
| --- | --- | --- | --- |
| Dense retrieval | `intfloat/multilingual-e5-small` | `614241f622f5` | INT8 |
| Reranker | `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d25c44` | INT8 |
| Verifier candidate | `tasksource/deberta-small-long-nli` | `9a77395d4d37` | fp32 |
| Verifier (shipped) | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59c` | fp32 |
| Verifier candidate | `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli` | `b3546ea6b034` | fp32 |

At first we planned INT8 for everything. Dynamic INT8 was fine for the two retrieval models but
not for DeBERTa: on 180 SciFact pairs the quantized small verifier changed 15% of the argmax
labels (best variant, MatMul only with reduced range), and the PyTorch parity pairs agreed only
40 to 60% for base and large. The VM's Broadwell CPU has no VNNI, so INT8 was also only 23%
faster. Verifiers ship in fp32.

### Bundle integrity

- `export_onnx.py` fails when the fp32 export differs from PyTorch by more than 1e-3 on the check
  pairs, or when a classifier's label differs on any of them. The failed model is deleted and the
  command exits with status 1, so the image build stops. Before, the loop fell through and kept
  the last file on disk.
- At every load the analyzer checks every file listed in `provenance.json`: present, with its
  size, and its SHA-256 for files up to 64 MiB (`config.json`, the tokenizer files). For the
  verifier and the reranker, `id2label` in `config.json` must be the recorded mapping, since it
  decides which column is entailment, and the recorded fp32 parity must have passed. The large
  weights are hashed when the image is built, and the image also sets
  `SEMANTIC_VERIFY_DIGESTS=1`, which hashes them again at every request. Without it, a same-size
  edit inside the weights is only caught by the image digest; with it, the fingerprint in
  `comparison_profile` is checked at each request, not only recorded.
- [`model-bundle.json`](../../apps/api/evaluation/semantic_pipeline/model-bundle.json) is the
  manifest of the bundle that was evaluated: repository, commit, labels, parity and the SHA-256
  of every shipped file, plus a fingerprint over them (`b192bccea7b4...`). The image build runs
  `verify_bundle.py --expect model-bundle.json` after the export and fails on any difference. The
  analyzer refuses a bundle whose fingerprint is not the one in the manifest next to it, and
  records the fingerprint in `comparison_profile`, with the CPU it ran on.
- Exporting twice on the VM gave byte-identical model files (only the export timings in
  `provenance.json` differ), and they are the files measured in the first image (for example the
  encoder's `model.int8.onnx`, `4cb54ce82592...`). The image build exports again inside Docker,
  and its bundle check passed with the same fingerprint.
- The method version is now `4-` followed by a hash of the bundle fingerprint, the thresholds and
  the source of the comparison package, so any change to the decision code gives a new version,
  and the leading number moves when the rules change on purpose. The previous head and the clean
  run at `93cc306` both reported `3-ac20bcef5319` with different decisions. This change gives
  `4-d8207e4959fc`. The runs below were made at `d296b75` (`4-e1a4c9a51afe`). Four changes came
  after them: the reason given when a claim abstains (`78ad136`, see "Second held-out set"),
  more reporting verbs and organization names, the split between the claim's own speaker and
  the other quoted people, and matching names in any capitalisation (see "Source independence").

## Verifier calibration

The protocol was committed before any run
([PROTOCOL.md](../../apps/api/evaluation/semantic_pipeline/PROTOCOL.md)). Calibration uses half of
the Climate-FEVER claims (split by a hash of the claim ID, one claim in four kept, commit
`e596b4fc4e14`) plus A2's 90 SciFact train pairs, 1,135 pairs in all. For each label we take the
lowest threshold that reaches 90% precision with at least 10 decisions, with the gates applied.
Climate-FEVER is useful here because most of its evidence sentences are on the right topic
without settling the claim, which is exactly what fooled A2's verifier.

| Verifier (fp32) | ms per pair | Support | Contradiction | Best gated precision (support / contradiction) |
| --- | ---: | --- | --- | --- |
| DeBERTa small-long | 54 | disabled | disabled | 75% / 60% |
| DeBERTa base FEVER | 113 | 0.98 (12 decisions, 11 correct) | disabled | 92% / 60% |
| DeBERTa large WANLI | 354 | disabled | disabled | 86% / 76% |

The registered rule picks the verifier with the highest calibration coverage among those under
500 ms per pair, so the analyzer ships DeBERTa base with support at 0.98 and the verifier never
reports a contradiction on its own. Contradictions still come from the deterministic rules.

The 90% target is thin, though. At 0.98 the base verifier makes 12 decisions, 11 right, and the
Wilson 95% interval is 65% to 98.5%. At 0.97 it makes 13 decisions at 85% (58% to 96%), so the
threshold rests on a single pair. Read it as "about 90% on a dozen decisions", not as a measured
92%. The verifier readings were run again for this change and are identical to the first run
(same SHA-256), and the independence rules leave these 12 decisions as they are.

At first I expected the large model to win. It is more accurate as a raw classifier (61% vs 59%
argmax on calibration, 74% vs 72% on EQUATE) but its confident support decisions were wrong more
often, and it never reached 90%. Contradiction was out of reach for all three. The gates matter
there: for base at 0.90, the model alone gives 168 contradictions at 33% precision, the gates keep
35 at 54%. Looking at the gated ones that were still wrong, about half are real contradictions
that Climate-FEVER labels "not enough info" ("sea level rise ... has not accelerated" against
"accelerated sea-level rise detected"), and the rest are topic-level ("Postma disproved the
greenhouse effect" against a general sentence about the greenhouse effect; a single capitalized
word at the start of a sentence is not treated as a name, so the entity gate let it through).

Held-out pairs, with the chosen policy:

| Set | Pairs | Decisions | Correct (95% Wilson) | False supports |
| --- | ---: | ---: | ---: | ---: |
| Climate-FEVER, other half | 970 | 6 | 6 (61% to 100%) | 0 |
| SciFact dev | 90 | 2 | 2 (34% to 100%) | 0 |
| EQUATE (NewsNLI, RTE-Quant, RedditNLI) | 1,384 | 178 | 159 (84% to 93%) | 19 |

On EQUATE the deterministic comparison abstained on all 1,384 pairs. The semantic profile decides
13% of them at 89% accuracy. Before the independence rules it was 185 decisions, 165 right and 20
false supports (183, 163 and 20 with the `reported_claim` gate); the five removed by the
reported-speaker rule are described above. I read the first 20 false supports one by one. Most of them look like
fair entailments that EQUATE labels neutral ("Pinterest secures extra investment worth $225
million" from "Pinterest just received another $225 million in funding"). At least four are real
errors where the figure matches but the relation does not: "18 months" given to the wrong person
in a "respectively" sentence, "20 other official EU languages" read as 20 in total, "gained 33
seats" read as "got 33 seats", and a headline phrased as a question. This is my own reading, the
counts above keep EQUATE's labels. The four real errors are still among the 19. The reports are
in [`results/`](../../apps/api/evaluation/semantic_pipeline/results/) (`vb-base-independence.json`
for this change).

## Development run (A2's captures)

These are the six public captures A2 already reported on (HSTS, NOAA, PACE, USGS, ORR and the
GOV.UK vapes article), with A2's frozen labels. They were allowed for fixing bugs before the
held-out runs, and they are the only real pages the independence rules were checked on.

- The deterministic comparison reads the 18 claim requests and decides none.
- The semantic profile reads 60 claims (the requests plus extracted sentences, at most 10 per
  investigation). It makes no decision on the 20 claims A2 labeled, so no false support and no
  false contradiction there.
- It makes 3 support decisions on extracted sentences A2 did not label. I checked them by hand
  and all three are right: the PACE launch aboard a Falcon 9 from Space Launch Complex 40, its
  two polarimeters, and "Single-use vapes banned from 1 June 2025" from the GOV.UK guidance ("On
  1 June 2025, it will become illegal for businesses to sell or supply all single-use vapes").
  The guidance is on the same site as the news item but is not a near copy, so it stays
  independent.
- Before this change there was a fourth one, "NASA's PACE satellite launched aboard a SpaceX
  Falcon 9 rocket at 1:33 a.m.". Its only support came from two NASA pages that reprint the
  launch release word for word (The Earth Observer's editor's corner and the PACE blog). They are
  now `same_story`, and the claim abstains with `no_independent_source`. The claim is true, but
  nothing in the capture says so independently of the release, and that is what the rule is for.
- Extraction: of the 5 claims A2 labeled as supported, the requests cover 1 and the semantic
  claim list covers 3.
- Retrieval, rank of the designated passage (BM25 / E5 / fused / reranked): HSTS 19 / 12 / 12 / 5,
  PACE 12 / 9 / 12 / 3, GOV.UK 1 / 3 / 1 / 1. HSTS stays just outside the four windows that are
  verified. A few E5 ranks moved since the first run (PACE 7 to 9, GOV.UK 2 to 3): the INT8
  encoder quantizes activations per batch, so its scores depend on which windows share a batch,
  and windows are now embedded in chunks of 96 so the deadline can be checked in between.
- Verification misses: the HSTS sentence is a paraphrase the verifier reads as neutral (0.32
  entailment), and the GOV.UK lead uses a relative date ("from tomorrow"), as A2 found.

## First held-out set (four investigations)

Four public investigations collected with the real collector on 2026-12-02, labeled sentence by
sentence before any semantic run (`frozen/public-investigations.json`, SHA-256 `e850f665...`):

- **Migration statistics (UK).** An IBTimes article on Zia Yusuf's claim that 13.1 million
  foreign-born people lived in the UK in 2024, "up 143% in a decade". Contributions: the
  Migration Observatory briefing and the Full Fact check, reassembled into V2. The gold has real
  contradictions: Full Fact says the increase over the decade was "significantly less", and the
  Migration Observatory corrected its own "143% increase compared to 2004" to 149% (a typo it
  acknowledged), which the IBTimes article still repeats.
- **US consumer prices.** An ABC7 article on the October CPI, with the CBS News and
  StockAnalysis reports as contributions.
- **Cholera** (CIDRAP) and **Ebola** (Sahara Reporters), without contributions. For cholera the
  WHO and CDC pages were `blocked_by_robots`; for Ebola the five-page budget went to Sahara
  Reporters' own section pages and never reached WHO. Only same-publisher pages were captured, so
  every claim is labeled insufficient. These two measure abstention when the primary source was
  never acquired, which is an acquisition failure, not a verification one.

Seven seeds and six contribution pages were collected before the gold was frozen. Five of them
were left out, and none of them was ever scored. I did not write the reasons down at the time;
reading the captures again, they are:

- `telegraph-retraction` (Full Fact on a Telegraph correction): the Telegraph article (HTTP 402)
  and the retracted BMJ study (HTTP 403) were not acquired, so only Full Fact's own pages were
  there, and the story has almost no checkable figure.
- `census-foreign-born` (a Census Bureau story): its links reached three unrelated Census
  stories and no data table, so there was nothing to compare its figures with.
- `foreign-born-fullfact`: the Full Fact check on Yusuf, which is already a contribution of the
  migration investigation (`fullfact-foreign-born`). Using it as its own seed would count the
  same story twice.
- `usinflation-cpi`, a candidate CPI contribution: a table of index levels since 1913, extracted
  as 1,852 one-number passages, with no sentence a claim could be compared with.
- `vinetur-cpi`, another candidate CPI contribution: no text was extracted from the page.

The run was registered to happen once, with the configuration at `1c284da`. The first attempt
stopped while loading the cases: my contribution captures had been collected without
`--investigation-id`, and reassembly refused them. Nothing was scored or printed. The bench now
binds a contribution to the report's investigation the way the live flow does (`93cc306`), and
the scored run below is the only one with that configuration.

| | Deterministic | Semantic |
| --- | ---: | ---: |
| Claims compared | 9 (the claim requests) | 40 (requests and extracted sentences) |
| Decisive gold sentences covered (of 21) | 3 | 13 |
| Decisions | 0 | 7 |
| **Correct: right relationship and a designated passage cited** | 0 | **3 (43%)** |
| Right relationship only | 0 | 6 |
| False supports | 0 | 1 |
| False contradictions | 0 | 0 |

So by the protocol's own measure the clean run has 3 correct decisions out of 7. The "6 right"
I led with in the first version counts the label only. Four of the seven decisions lean on a page
that repeats the claim or the story:

- 3 correct: the CPI figures (0.6% in September, energy up 0.7% after 5.2%) and the 13.1 million
  estimate from Full Fact.
- **False support on "That's up 143% in a decade."** (gold: contradicts). The cited window is
  Full Fact reporting the claim: "Zia Yusuf claimed that the UK's foreign-born population was 13.1
  million in 2024, and that this was 'up 143% in a decade'." The verifier is right that the window
  says this, but a report of the claim is not evidence for it.
- "On social media, Yusuf said: '13.1 million ..." rests only on that same report of the post.
- "13.1 million foreign born people lived here in 2024" rests on the same report, plus Full Fact
  quoting the briefing's earlier wording. Right label, wrong evidence.
- The ABC7 headline ("Consumer prices increased 0.4% in October, higher than expected") is
  supported by ABC7's own tag page (`abc7.com/tag/gas-prices/`), which carries the same story with
  "rose" for "increased". I first wrote "other outlets' headlines", which is wrong: only ABC7's
  two tag pages have that sentence. An exact copy of the headline on another ABC7 page was
  already marked as repeated.

On cholera and Ebola nothing was decided, which is the right outcome when the source was not
captured.

### After the held-out run: reported claims

The first failure is general enough to fix: a window that reports someone making the claim
("claimed that", "alleged", "wrote on X", "in a post") is now never read as support
(`reported_claim`). This was decided after seeing the held-out results, so the numbers below are
not a clean test. With the saved verifier readings the gate changes nothing on calibration (same
0.98 threshold and 12 decisions) and removes 2 correct EQUATE supports (183 decisions, still 20
false supports).

Rerun on the held-out set with the gate (`610d8d9`, not a clean test): 5 decisions, all with the
right relationship, 3 of them citing a designated passage, no false support and no false
contradiction. The gate removed exactly the three windows where Full Fact reports Yusuf's post.
The two remaining ungrounded supports are the ABC7 headline (ABC7's own tag page) and the 13.1
million figure supported by Full Fact quoting the Migration Observatory briefing.

### After the review: this change (post-hoc)

The same set, run again with the independence rules (`d296b75`). Not a clean test either: the
rules were written after the review described these failures, even though they were developed
on A2's captures and the calibration pairs only.

- 4 decisions, all with the right relationship, 3 of them citing a designated passage, no false
  support and no false contradiction.
- The reported-speaker rule marked Full Fact's report of Yusuf's post ("Zia Yusuf claimed that
  ...") as `reported_claim` for all four claims it was read for, with any wording.
- The ABC7 headline is now supported by three other outlets' headlines on the 0.4% figure (CNBC
  and two wire headlines) listed on the StockAnalysis contribution; one of them is a designated
  passage. The tag page is marked as a near copy on ABC7's own site, and so is the
  sidebar headline "3 people killed, 1 hospitalized after multi-vehicle crash in Canoga Park",
  which the extraction had taken as a claim. An ABC7 story from the month before, which carries
  much of the same wire copy, is marked `same_story`.
- The remaining ungrounded support is still "13.1 million foreign born people lived here in
  2024" from Full Fact quoting the Migration Observatory's earlier wording. The Migration
  Observatory is a source the page cites, not one of its speakers, so the rule leaves it.
- Energy up 0.7% now abstains, and this has nothing to do with the new rules. The window verified
  first is now the one-sentence version of the same passage ("Energy prices rose 0.7% in October,
  compared to 5.2% in September."), read at 0.975, just under 0.98; the two-sentence window read
  0.997 in the clean run. The ranking moved because contributions now come first in the pool and
  E5 is embedded in chunks (see the development run). The same claim flipped on the reviewer's
  arm64 run. Some correct readings sit very close to the threshold.

The registered numbers of the clean run in the table above stay the reference for this set.

## Second held-out set (three investigations)

Registered in the protocol addendum before any semantic run on it, collected with the real
collector, labeled sentence by sentence and frozen (`frozen-2/public-investigations.json`,
SHA-256 `ac23d4a98ec8...`, frozen at 08:15:17Z, capture digests in `frozen-2/captures.sha256`).
It was run once, at `d296b75`, with the final rules:

- **US crime statistics.** A Sinclair "Fact Check Team" article (WJLA), with the Council on
  Criminal Justice year-end report, an AP report (on WDIV) and the FBI release reached by its
  links. Contribution: the same article syndicated on KOMO.
- **UK greenhouse gas emissions.** A Reuters story republished by Global Banking & Finance Review.
  Contributions: the DESNZ provisional statistics and the same Reuters story on ARY News.
- **NHS waiting times.** An LBC (PA) article on the August figures. Contributions: the BMA's
  monthly analysis (already updated to September) and the gov.uk announcement page. The NHS
  England press notice was blocked by robots.txt, so 17 of its 18 labeled sentences are
  insufficient or ambiguous.

Five more captures were collected for this set and left out before freezing, none of them ever
compared: the ARY News article as a seed (1,334 characters whose links only reached ARY's own
section pages, so it became a contribution of the emissions case instead), Radio X (HTTP 410),
the NHS England August press notice (PDF) and its waiting-times statistics page (both blocked by
robots.txt), and a Stateline crime article (HTTP 403).

| | Deterministic | Semantic |
| --- | ---: | ---: |
| Claims compared | 9 | 30 |
| Decisive gold sentences covered (of 23) | 3 | 9 |
| Decisions on labeled sentences | 0 | 1 |
| **Correct: right relationship and a designated passage cited** | 0 | **1** |
| False supports / false contradictions | 0 / 0 | 0 / 0 |

- The one decision is "The data means Britain's greenhouse gas emissions have fallen around 54%
  from 1990 levels", supported by the DESNZ release ("... a decrease of 2% (7 MtCO2e) from 2024
  and 54% ... from 1990").
- The same DESNZ window also supports the headline "Britain's greenhouse gas emissions fell 2% in
  2025", which is not in the gold. By my reading it is right.
- Both syndicated copies (KOMO, ARY News) were detected as `same_story`, and nothing was
  supported from them.
- NHS waiting times: nothing decided, which matches a gold that is almost all insufficient. The
  one supported sentence (the 92% within 18 weeks pledge) has its BMA passage ranked first, but
  the verifier reads it as neutral.
- **Crime statistics: nothing decided, and the main reason is the pool limit, not
  verification.** The Council on Criminal Justice report alone has 548 windows. After the
  56-window KOMO contribution it took 424 of the 480 places, and the AP report (47 windows) and
  the FBI release (25 windows) were cut entirely. 14 of the 22 designated passages of this
  investigation were never in the pool, so 3 of the 4 decisive sentences in the claim list could
  not be retrieved. Putting contributions first did not cause it: without the copy the report
  would still have filled the pool. The cut is recorded (`comparison_profile.pool`:
  `windows_dropped` 196, `artifacts_cut`), but it is not solved. A share of the pool per artifact
  is the obvious next step; I did not add it here because that would turn the only clean result
  into a post-hoc one.

The bench output recorded the abstentions of these runs with the reason `no_independent_source`
whenever a copy was among the evidence. That did not match its definition (only copies, nothing
independent read), so it was fixed afterwards (`78ad136`): a claim with an independent passage
that was read and found insufficient keeps `insufficient_evidence`. Only the reason of some
abstentions changes, never a status, so the counts above stand.


## Latency and memory

Measured on a temporary `e2-custom-4-8192` VM (4 x86-64 vCPUs, 8 GiB, Intel Xeon 2.20 GHz with
AVX2 and no VNNI, no GPU), the same shape as the hosted analyzer, inside the image with
`--network none --cpus 4 --memory 8g`. `cold_runs.py` calls the analyzer the way the hosted
service does: one fresh `public_web_demo.py` process per request, with the 24 MB input cap, so
every semantic run pays for Python start-up and model loading. V2 is now timed too: the V1
bundle comes from `analyze`, then `reassemble` reads a manifest with every run, the previous
version and its requests, like the hosted runner after a contribution.

| Per request, fresh process in the image | Deterministic | Semantic |
| --- | ---: | ---: |
| V1 `analyze`, 13 captures x 2: median / slowest | 2.0 / 2.3 s | 17.0 / 25.6 s |
| V2 `reassemble`, first set (2 investigations x 2) | 2.0 / 2.0 s | 19.6 / 22.2 s |
| V2 `reassemble`, second set (3 investigations x 2) | 2.1 / 2.3 s | 24.2 / 35.3 s |
| Peak RSS | 116 MiB | 1,864 MiB |
| Over the 45 s limit | 0 | 0 |

Three of A2's older captures (HSTS, PACE, USGS) are refused by the analyzer's own input
validation before any comparison, the same way in both profiles ("the capture predates the
current scope and request accounting", "seed acquisition does not match the capture"); the bench
reads them directly, which is why they appear in the development run.

The slowest request is the emissions V2. Its two runs took 23.8 s and 35.3 s on the same input,
so the VM is noisy, and in the slow one the semantic stage ended at 32.9 s, right at the 33 s
deadline. That is the case the deadline is for. To see it act, the same V2 runs were repeated
with a lower deadline:

- `SEMANTIC_DEADLINE_SECONDS=16`: on the Yusuf V2 the semantic stage stopped at 17.3 s (the batch
  in progress finishes, about 1.3 s), 16 windows were marked `time_budget_exhausted`, and the
  request took 20.4 s.
- `SEMANTIC_DEADLINE_SECONDS=12`: less than 14 s left, so the models were not loaded at all, and
  both requests fell back to the deterministic comparison in 2.7 s with
  `fallback: "DeadlineExceeded: too little time left to load the models"`.

Inside one process (`bench.py`, second set): the first investigation takes 18.2 s and the warm
ones 16.4 s median, with 1,968 MiB peak RSS. The time goes mostly to the verifier, at roughly 110
ms a pair on four threads.

The numbers are for this CPU. The reviewer's arm64 run swapped two of the 40 claims, and Cloud
Run may give another x86 CPU, so `comparison_profile.runtime` now records the machine and CPU
model with every semantic run.

## Linux AMD64 image

`deploy/google-cloud/live/analyzer-semantic.Dockerfile` was built natively on the same VM
(`docker build --platform linux/amd64`). The first stage installs CPU torch and Transformers and
exports the three models from their pinned commits; it fails on a parity miss. The final stage is
the existing analyzer runtime plus `onnxruntime` 1.32.0 and `tokenizers` 0.23.3, with no torch and
no Transformers, and it runs `verify_bundle.py` against `model-bundle.json` before anything else.

- At `d296b75` (the runs above): 212 s, bundle check passed with `b192bccea7b4...`, 1,320,215,812
  bytes, ID `sha256:c5ec4474691b...`.
- At `78ad136`: the model stage came from the cache, the bundle check ran again and
  passed with the same fingerprint, 1,316,120,716 bytes, ID `sha256:6928d67f25ea...`. The 4 MB
  less is the bytecode the bundle check used to leave behind. A smoke run on one capture of each
  held-out set took 21.6 s and 17.3 s with the semantic profile (3.7 s and 2.7 s without).
- The two later commits only change `independence.py`; models, runtime and the Dockerfile are
  the same as at `78ad136`, and I did not build the image again.
- Models: 867 MiB (verifier 713 MiB fp32, E5 130 MiB INT8, reranker 23 MiB INT8, plus
  `model-bundle.json`).
- A copy of the models with one edited byte in the reranker's `config.json` is refused at load
  (`ModelUnavailable: reranker-minilm-l6: config.json digest differs from provenance`), so the
  analyzer falls back instead of reading a different label mapping.

The image was not pushed anywhere and nothing hosted was changed. To try it on the hosted
analyzer, only the analyzer service needs the new image; `cloud.sh` already starts it with its own
command (`uvicorn public_web_live:analyzer_from_env`), and 4 vCPU, 8 GiB, concurrency 1 and the
55 s service timeout fit the numbers above. Setting `CLAIM_COMPARISON_PROFILE=deterministic` on
the service turns the profile off without a rebuild, and the current image is the other way
back.

## Limits

- **The pool limit.** Contributions now come first and every cut is recorded, but one large page
  can still fill the 480 windows and push out the primary sources linked after it, which is what
  happened in the crime investigation. A share of the pool per artifact is the next step, to be
  checked on development data and a new frozen set.
- **Coverage is low.** On the second set the profile decides 1 of 23 decisive sentences. It is
  careful (no false decision on either held-out set since the independence rules), but most of
  the time it abstains.
- The verifier only adds supports. No model and threshold reached 90% precision for
  contradiction on calibration, so contradictions still come only from the deterministic rules.
  The real contradiction in the first set (143% in a decade) is not found; the Migration
  Observatory windows read 0.77 and 0.88 contradiction and are thrown away. Abstaining when a
  verified window leans to contradiction is worth trying, on development data only.
- The samples are small: 21 and 23 decisive gold sentences in the two held-out sets, 5 in
  development, and the calibration threshold rests on a dozen decisions.
- A correct support can still cite secondary evidence: Full Fact quoting the Migration
  Observatory's earlier wording, or a list of other outlets' headlines. A body the reported page
  only cites (the ONS, the FBI, the Migration Observatory) is treated as a source on purpose.
- Speakers are found with English patterns on names and reporting verbs. An unnamed speaker ("a
  spokesperson said") is not tracked, and page furniture can produce odd names
  ("Centreville.Police"), which only matter if a window reports them. The claim's own speaker is
  matched by surname, so a namesake or the same word with a capital (or in capitals) is left
  out too, and a speaker the claim names only by a pronoun is not found unless the paragraph
  names them. A name written all in lowercase is not matched. A small vocabulary identifies
  institutional acronyms. A standalone two-letter uppercase token also counts as an abbreviation
  unless the speaker extractor excludes it. Other ambiguous uppercase tokens follow the name
  rule, which can also leave out a title-case homograph. Full institution names use cues such as `Office` and
  `of` in the attributed phrase. The matcher does not resolve aliases or disambiguate namesakes.
- When the reported page attributes a claim to a body ("..., the Central Statistics Office
  said"), a window that names that body cannot support the claim, even in the body's own
  release ("The Central Statistics Office published its November figures today. Food prices
  rose 0.5%"). Its other windows, which state the figure without naming the body, are still
  read. This is deliberate and fails safe: the claim abstains instead of being supported by the
  speaker confirming itself, but a correct support from an institution's own release can be
  lost.
- The speaker rule covers one kind of dependence only. Two outlets repeating the same unnamed
  briefing, or a page paraphrasing another without naming anyone, still look independent.
- Some correct readings sit just under the threshold (energy 0.7% at 0.975), and the INT8 encoder
  depends on batch composition, so small changes in the pool can flip a claim.
- Extraction still takes some page furniture as claims (the IBTimes author bio). The ABC7 sidebar
  headline is now caught as a near copy, but by the independence rule, not by extraction.
- Claim extraction is English only, and the verifier is English. A French page keeps its claim
  requests, still compared, but no sentences are extracted from it.
- Single capitalized words at the start of a sentence are not treated as names by the entity
  gate ("Postma disproved ..."), which let some topic-level contradictions through in
  calibration.
- The reader still labels every status "Bounded rule" and every evidence entry "(rule)". E is
  changing the labels to follow `method.name` (F2); the profile should not be turned on before
  that.
- `ville_a` and the synthetic families were not read or used.

## Reproduce

From `apps/api`, with the API dependencies, CPU torch 2.15.0 and
`evaluation/semantic_pipeline/requirements-export.txt`:

```sh
# Models, checked against the evaluated bundle
python evaluation/semantic_pipeline/export_onnx.py MODELS \
  encoder-e5-small reranker-minilm-l6 verifier-deberta-base-fever
python evaluation/semantic_pipeline/verify_bundle.py MODELS \
  --expect evaluation/semantic_pipeline/model-bundle.json

# Verifier calibration (Climate-FEVER is downloaded at this revision)
equate=$(mktemp -d)
revision=3f19e77c119940ebcfb4b77d19bbdd82180faa01
for split in NewsNLI RedditNLI RTE_Quant; do
  curl -fsSLo "$equate/$split.jsonl" \
    "https://media.githubusercontent.com/media/AbhilashaRavichander/EQUATE/$revision/ProcessedDatasets/$split.jsonl"
done
python evaluation/semantic_pipeline/verifier_bench.py --models MODELS \
  --verifier verifier-deberta-base-fever --scifact scifact-frozen.json --equate "$equate" \
  --climate-fever-revision e596b4fc4e14eabe6ab3df727da95763a7b7c450 \
  --readings readings.json > vb-base.json

# Development, first held-out set (post-hoc now), second held-out set
python -c 'import json; a = json.load(open("evaluation/semantic_article/public-gold.json")); a.update(json.load(open("evaluation/semantic_article/govuk-gold.json"))); json.dump(a, open("a2-gold.json", "w"))'
python evaluation/semantic_pipeline/bench.py --models MODELS \
  --verifier verifier-deberta-base-fever --a2-gold a2-gold.json --a2-captures A2_CAPTURES
python evaluation/semantic_pipeline/bench.py --models MODELS \
  --verifier verifier-deberta-base-fever \
  --gold evaluation/semantic_pipeline/frozen/public-investigations.json --captures CAPTURES_1
python evaluation/semantic_pipeline/bench.py --models MODELS \
  --verifier verifier-deberta-base-fever \
  --gold evaluation/semantic_pipeline/frozen-2/public-investigations.json --captures CAPTURES_2

# Fresh-process V1 and V2 timings (inside the image: --models /srv/models)
python evaluation/semantic_pipeline/cold_runs.py --models MODELS CAPTURE.json ...
python evaluation/semantic_pipeline/cold_runs.py --models MODELS \
  --v2-gold evaluation/semantic_pipeline/frozen-2/public-investigations.json --v2-captures CAPTURES_2
```

`verifier_bench.py --from-readings readings.json` rescores saved probabilities after a change to
the gates without running the model. The result files of this change are
`vb-base-independence.json`, `e2e-dev-independence.json`,
`e2e-heldout1-posthoc-independence.json`, `e2e-heldout2.json`, `cold-image-*-d296b75.json`,
`cold-image-v2-deadline*-78ad136.json` and `image-smoke-78ad136.json`; the files of the first
version keep their names. The inputs that are not in the repository:

| Input | SHA-256 |
| --- | --- |
| `scifact-frozen.json` (A2's frozen SciFact sample, `freeze_semantic_calibration.py`) | `1039ae6a5a738175dcffcc0025443469ecd0c660688a3a23754e917ef150b667` |
| EQUATE `NewsNLI.jsonl` | `440f564f0513c5c8d3c8997da661977aed85c8fb1f5450adbf1de1824073e80f` |
| EQUATE `RedditNLI.jsonl` | `7ae74bd7d6b535e9085723885171161864c37e79909e040d74373ca026b5e862` |
| EQUATE `RTE_Quant.jsonl` | `fb4245022b9d3c3b8a3e188c9fdbce33755dca2cfdee438add5aff7b0d98fbaa` |
| `a2-gold.json` (built by the command above) | `ba921067d80791e08702b40baedb8858afaadd57948b22abb59a5d6faca549d0` |
| Captures | in the frozen gold files and `frozen-2/captures.sha256`, checked by `bench.py` |

The base verifier's raw readings are in `results/vr-base.json`; the readings of the two other
verifiers from the first run (`vr-verifier-deberta-large-wanli.json` `bf33d592...`,
`vr-verifier-deberta-small-long.json` `c4dfe960...`) and the captures are in my local research
storage. They are not archived in team storage yet.
