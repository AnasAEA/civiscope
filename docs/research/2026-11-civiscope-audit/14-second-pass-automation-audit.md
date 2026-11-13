# Second-pass audit: automatic investigation and citizen evidence

**Date/access: 6 November 2026. Research reference: 5 November 2026. Status: recommendations for team review.**

This pass responds to a material correction: Civiscope should preserve its accepted circulation-investigation concept and perform substantial collection and analysis automatically. It reconstructs the [standalone report](../../project/civiscope-project-and-implementation-report.md). It supersedes the first pass's recommendation to make a two-cell review workflow the product centre. It does not erase useful first-pass evidence, change an ADR, implement features or claim the team approved every proposed choice.

## Executive finding

Recommend a **report-triggered investigation engine, a small scheduled source collection, and a focused citizen evidence-request loop**. The engine retrieves additional material, identifies related passages, records observed and inferred relationships separately, creates a partial chronology, assembles a structured evidence brief and updates it when evidence changes. Citizen observations extend coverage and correct the system. Human endorsement is distinct from useful automatic findings.

This is a stronger fit to the accepted mechanism than a help desk. Its Challenge 4 fit remains conditional: automatic collection is not itself a durable citizen network, so the demonstration must make a citizen's incremental contribution and feedback visible. Potential users and operating partners remain unvalidated. [I1; O1 p. 27; I4]

## What was audited again

Revisited the complete two-page submitted application and rendered pages; requested project/roadmap/evidence/evaluation/privacy/mentor/ADR documents; application source, dependency manifests and Compose; open issue titles #1-#10 and the existing draft PR description. Reviewed onboarding pages 17, 23 and 27 directly and the relevant mentor cards with contact details excluded. Public Agorize challenge, rules and resources pages were read through direct HTTPS after web-reader failures. The application baseline is a68b45a on research/challenge4-product-architecture-audit. Product application behavior remains unchanged.

The public challenge page names the four tracks and emphasizes realistic scenarios; the detailed Challenge 4 text is in onboarding page 27. The rules still say challenge-specific final criteria will be communicated. No detailed final Challenge 4 rubric was found in these materials. Private Discord/Agorize notices were not checked; do not infer they contain no updates. English onboarding versus French-or-English rules and the specific State-use grant versus the broader Sponsor-IP disclaimer remain recorded conflicts. [O1; O4; O5]

## Recommendation changes and reasons

| First-pass recommendation | Second-pass recommendation | Reason / evidence |
|---|---|---|
| Coordinator workflow as product centre | Automatically assembled circulation investigation | Restores the submitted linking/diffusion mechanism and the team's clarification. [I1] |
| No live acquisition; pasted excerpts only | A real bounded collector, with reproducible fictional sources first | Independent acquisition is central to the intended value; rights and external access are separate gates. [N1; N2; N15] |
| Mandatory two-cell approval | Machine results appear without approval; human-only endorsement and extra check for sensitive/contested release | Separates investigation utility from publication authority; two cells were a proposed operating choice, not an application requirement. |
| Encoder after a manually complete review workflow | One encoder comparison in the core investigation workstream | Linking paraphrased observations is part of the accepted mechanism; keep a lexical baseline and measured fallback. [T1; T2; T4] |
| Graph largely excluded | Small typed relationship inspection view | A source/relay view is in the application; its edges must explain evidence and avoid invented causality. [I1; N5] |
| Network mainly represented by review roles | Network represented by complementary observations, evidence requests, feedback and governance | Automation should make citizen contributions more actionable, not remove their purpose. |

## Broad opportunity exploration

This pass deliberately considered ideas beyond the recommended MVP. Estimates are additional effort after a basic acquisition/evidence pipeline and depend heavily on integration; they are planning judgments.

| Idea | Potential usefulness | What could defeat it / decision |
|---|---|---|
| Report-triggered investigator | Gives immediate work from a specific starting observation | Needs reachable evidence and good candidate ranking; recommended core |
| Continuous narrative radar | Finds relevant emerging material without citizen input | Unknown coverage and alert fatigue; include a small watchlist, not an internet-wide detector |
| Model-directed research planner | Chooses next query/source when a fixed frontier stalls | Search access, hallucinated actions, cost/injection; 12-24 h experiment only after core loop |
| Cross-language narrative comparison | Helps connect translated/paraphrased observations | Entity/date errors, false same-claim links; evaluate one multilingual encoder, no translation service dependency |
| Change monitoring | Shows edits, corrections and disappearing evidence | Retention/rights and dynamic-page noise; include one controlled update case |
| Evidence-gap missions | Turns missing context into meaningful citizen work | Unsafe/vague requests, no responders; one rule-generated safe task is core |
| Contradiction/stance assistant | Helps distinguish a denial from a repeating assertion | Model reliability and domain shift; retain related-discussion label unless evaluated; 10-20 h follow-up |
| Shared investigation memory | Avoids rediscovering prior work and rejected matches | Old claims/new context, access boundaries; reuse artifact/correction history, defer semantic global memory |
| Source-independence analysis | Warns that several domains may not independently corroborate | Ownership attribution and weak ground truth; show independence unknown, do not score it automatically |
| Browser extension | Easier contribution at point of observation | Permission footprint and extra client integration; 12-24 h later, not essential |
| Image/OCR/reverse-image workflow | Connects visual variants that text misses | OCR languages, costs, licenses, authenticity overclaim; link existing tools later, no multimodal MVP |
| OpenCTI/STIX export | Common vocabulary for eventual partner exchange | Mapping choices and unvalidated recipient need; 8-16 h later, not a guaranteed handoff |
| Automated public alerts | Rapid outward communication | Amplification, error and attribution harms; excluded for MVP |
| Agent swarm | Parallel investigation roles | No demonstrated benefit over one orchestrator; excluded unless an equal-budget evaluation proves value |

The five strongest product-level directions and weighted judgments appear in report section 4. Report-triggered investigation wins on the stated constraints; participatory missions are its strongest competitor. The recommendation would change with evidence of different user demand or newly secured platform access.

## New research findings that affect design

**Observation: automatic matching is established.** Meedan's primary wiki describes automatic matching, lower-confidence suggestions, no-match outcomes and returning a published answer to matching tipline submissions. Its recent-content setting explicitly addresses old-versus-current context. A new project should not claim basic matching/reply automation as novel. **Inference:** the more defensible product hypothesis is transparent, continuing collection and circulation investigation with citizen evidence requests. [N19]

**Observation: spread visualizations already exist.** OSoMeNet documents diffusion/co-occurrence networks, timelines and multiple platform sources, with limited results and platform-specific edge meanings. **Inference:** Civiscope needs evidence inspection and useful investigation outcomes; drawing a graph alone adds little differentiation. No feature-complete comparison or usability test was performed. [N5]

**Observation: autonomous acquisition has ordinary engineering building blocks.** Feed/sitemap discovery, link traversal and extraction are documented in Trafilatura; Media Cloud collects mainly through RSS and supplements with sitemaps. **Inference:** automatic collection does not require an unconstrained LLM agent. Fixed orchestration can provide the required autonomy; a model can help rank or reformulate queries. [N1; N2; N8]

**Observation: data access cannot be assumed.** The specific Bluesky endpoint returned 403 and a GDELT query returned 429 in this environment. General public-API documentation does not guarantee a particular endpoint, pagination or deployment. **Recommendation:** design adapter contracts, failures and a replayable corpus before promising live broad search. Do not interpret these observations as global service outages. [N4; N13; I5]

**Observation: source quality errors occur in established infrastructure.** Media Cloud documents attribution and extraction problems and cautions source-level research. **Inference:** collected page metadata, body extraction and apparent source counts need provenance and inspection. A model does not remove these acquisition errors. [N3]

**Observation: research methods address different tasks.** D3lta concerns duplicated text; coordination methods use unexpectedly similar behavioral traces; AVeriTeC evaluates claim/evidence verification. **Recommendation:** distinguish textual relatedness, factual support and coordination as separate tasks with separate evidence requirements. Do not transfer a benchmark score from one into a claim about another. [T4; N9; N17]

**Observation: existing intelligence platforms offer workers, connectors and sharing vocabulary.** OpenCTI's documented services increase setup requirements; VIGINUM's doctrine addresses capitalization and interoperability. **Recommendation:** retain the existing lightweight stack, borrow the separation of connectors/evidence/analysis, and defer ontology/export work until a recipient requires it. [N6; N7]

**Observation: agent execution increases the consequence of untrusted input.** OWASP identifies indirect injection through fetched material and SSRF through server-side fetching. **Recommendation:** keep network and publication authority outside models; a page cannot authorize a fetch or endorsement. Prompt instructions, grounding or a second model are insufficient as the permission boundary. [N10; N11]

## Challenge fit: implemented versus proposed

| Requirement | Existing implementation | Second-pass proposal | Necessary later / unnecessary now |
|---|---|---|---|
| Useful citizen contributions | Absent | Seed reports, context and a specific evidence request | Validate task comprehension and incremental value with actual users |
| Automatic investigation | Absent | Bounded acquisition, retrieval, links, brief and updates | Broader source coverage only after policy/access review |
| Sustained participation | Documented hypothesis only | Receipts, followed cases and visible contribution impact | A maintained operator, recruitment, training and months-long measurement |
| Anti-infiltration | Principles only | Scoped roles, no authority through volume, endorsement separation, audit | Vetting, appointment/removal and oversight; reputation scoring unnecessary for MVP |
| Nationwide usefulness | No institution agreement | Portable redacted dossier and understandable source vocabulary | Recipient validation/local partnerships; federation unnecessary for MVP |
| Corrections and contestability | Documented only | Persistent rejected links, versioned findings and contested assessments | Rights/complaint operations and response commitments |
| Accessibility and privacy | Loopback infrastructure/privacy documentation | Minimal contributor data, own-only receipts, text alternatives | Real accessibility tests and lawful live-data operating model |

No row is classified implemented because a rule exists in Markdown. The stack foundation is implemented; the product mechanisms above are not. [I4]

## Decision register with explicit defaults

| Decision | Proposed default | Alternative / change trigger |
|---|---|---|
| Investigation trigger | Citizen report plus scheduled approved-feed refresh | Continuous discovery becomes primary only with validated alert demand/coverage |
| Discovery scope | Configured feeds/index, existing collection and bounded explicit links | Add a provider only after endpoint, account, terms and reliability tests |
| Matching | Lexical baseline and one multilingual encoder comparison | Keep lexical method if encoder does not improve the held-out task |
| Graph | Small typed evidence view alongside an equivalent list | Defer visual graph interaction if it delays evidence inspectability |
| Brief | Structured source-linked findings | Enable generated prose only after statement-level entailment checks |
| Planner | Fixed bounded frontier first | Typed model planner only if useful evidence yield improves at equal budget |
| Review | Immediate internal machine output; human-only endorsed assessment | Extra reviewer for sensitive/contested release; no mandatory cell topology |
| Citizen request | Rule-generated draft, steward approves publication | Broader automatic task publication after safety/usability validation |
| Corpus | Authored replay ecosystem with hidden held-out families | Rights-cleared live sources remain a separately labelled extension |
| Persistence | PostgreSQL and one worker | External broker/vector service only with measured scale need |
| Scale claim | Partial monitored collection | No origin, actor attribution or national coverage claim from this prototype |
| Success criterion | Correct useful evidence assembled with less manual work | Stop/re-scope if acquisition adds no value or unsupported links dominate |

## Feasibility checks and reproduction

These are actual small checks, not product validation. No model weights were downloaded, trained or deployed. No social-media content, contributor identities or restricted raw documents were committed. HTTP response bodies from the search probes were not retained as a corpus.

### Access checks

Executed one unauthenticated GET per endpoint on 6 November 2026 with a descriptive research User-Agent and a 12-second timeout:

| Endpoint | Observation | Interpretation |
|---|---|---|
| https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=bibliotheque&limit=1 | HTTP 403, about 0.19 s | Specific search access unverified; general public API guidance is insufficient |
| https://api.gdeltproject.org/api/v2/doc/doc?query=bibliotheque&mode=artlist&format=json&maxrecords=1&timespan=1d | HTTP 429, about 10.74 s | Do not depend on this route for a reliable workstation demo |
| https://raw.githubusercontent.com/wiki/meedan/check/similarity-matching.md | HTTP 200 | Primary matching documentation inspected despite web-reader failure |
| https://huggingface.co/intfloat/multilingual-e5-small/raw/main/config.json | HTTP 200 | Inspected 384 hidden size, 250037 vocabulary, 12 layers, intermediate size 1536, 512 positions |

Observed times are individual wall-clock requests from this machine, not latency distributions or provider performance benchmarks. Do not retry a restricted route to circumvent a block. Reproduction should record current status separately; changes do not invalidate the historic observation.

### Model and storage arithmetic

Using the inspected BERT-style E5 config gives approximately 118 million parameters, around 0.47 GB at float32 before runtime overhead. A 10000 x 384 float32 embedding array needs 15360000 bytes, about 15.4 MB in decimal units. No inference timing, peak memory or accuracy was measured. Qwen3-0.6B's ideal 16-bit/4-bit weight arithmetic is similarly only a lower-bound planning estimate. [T2; N14]

### Five-document lexical counterexample

Executed a standard-library BM25 illustration with k1=1.2, b=0.75, lowercase word tokens, no stemming and the five authored sentences below. Query: La mairie fermera toutes les bibliotheques en janvier.

| Synthetic document | BM25 score | Interpretation |
|---|---|---|
| La mairie fermera toutes les bibliotheques en janvier | 3.8751 | Exact repeat |
| La mairie ne fermera pas toutes les bibliotheques en janvier | 3.5580 | Denial shares wording |
| En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux | 3.4182 | Other event/date |
| La mairie annonce un concert au jardin municipal | 0.6266 | Unrelated municipal wording |
| Les etablissements municipaux de lecture cesseront leur activite au debut de l annee | 0.2562 | Authored paraphrase poorly ranked |

Reproduce with Python 3, no packages:

~~~python
import math
import re
from collections import Counter

query = 'La mairie fermera toutes les bibliotheques en janvier'
docs = [
    query,
    'La mairie ne fermera pas toutes les bibliotheques en janvier',
    'En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux',
    'La mairie annonce un concert au jardin municipal',
    'Les etablissements municipaux de lecture cesseront leur activite au debut de l annee',
]
def tokens(text):
    return re.findall(r'\w+', text.lower())

n = len(docs)
df = Counter(t for doc in docs for t in set(tokens(doc)))
avg = sum(len(tokens(doc)) for doc in docs) / n
for doc in docs:
    ts = tokens(doc)
    tf = Counter(ts)
    score = sum(
        math.log(1 + (n - df[t] + .5) / (df[t] + .5))
        * tf[t] * 2.2 / (tf[t] + 1.2 * (.25 + .75 * len(ts) / avg))
        for t in set(tokens(query)) if tf[t]
    )
    print(round(score, 4), doc)
~~~

**What it establishes:** this selected lexical method conflates wording with relevant event/stance, and misses this paraphrase. **What it does not establish:** embedding superiority, production ranking performance, automatic fact verification or campaign detection. The chosen examples are illustrative, not random or held-out. This check motivates evaluation; it is not the evaluation result.

## Validation and research limitations

The reconstructed report includes concrete triggers, branching outcomes, acquisition budgets, API shapes, schema constraints, screens, roles, evaluation gates, dependency-ordered work and cut rules. Source IDs resolve through the companion register. Product-side restrictions, legal uncertainty and competition conflicts remain visible. No issues were edited, no outreach sent, no paid services activated and no application dependencies or behavior changed.

The research is not a user study, legal clearance, security audit of a working collector, model benchmark or full deployment comparison with competitors. Some current documentation was read only at its relevant sections or README. No new institution commitment, source entitlement or sustainability result was obtained. A final detailed rubric may exist in uninspected private organizer channels.

The main validation tasks before implementation are to approve the proposed scope, confirm actual capacity, ask a plausible operating user about the recurring task, approve the synthetic corpus contract and agree which claims will be evaluated. Model choice and an autonomous planner remain conditional on evidence; no approval for product implementation is implied by this research package.

## Verification of this documentation revision

Executed backend tests: 9 passed. Lint, formatting checks, frontend type checks and repository safety passed. Checked 154 local Markdown links across 18 changed/new documents, source-identifier resolution, balanced code fences, whitespace and attribution/privacy markers. Only documentation changed; runtime smoke/build checks from the earlier pass were not repeated because application behavior and dependencies remain unchanged.

The reconstructed PDF is stored outside Git. Its content check resolves all 637 paragraph/list/table-cell units from the report, with valid internal/external link destinations and no out-of-page text. Rendered pages were visually reviewed and diagram/table breaks corrected. These checks verify document integrity, not any proposed product mechanism.
