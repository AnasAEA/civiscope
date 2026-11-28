# Civiscope - Project and implementation report

**Edition 2 - reconstructed after a second research pass. Document and access date: 6 November 2026. Research reference date: 5 November 2026.**

**Historical scope:** this report records the 6 November proposal and repository snapshot. See
[architecture and release status](../architecture/README.md) for the current implementation.

**Status at the time:** a concrete product recommendation for team review. The accepted application defines the starting concept; the team's subsequent clarification prioritizes substantial automatic investigation and independent collection. Detailed scope, operating organization, models and release rules below remain recommendations. Only the development skeleton exists. This document authorizes no implementation and supersedes the first report's local-cell product recommendation, not a team-approved ADR.

**Evidence key:** Observation = inspected source or executed check. Inference = interpretation of that evidence. Recommendation = proposed choice. Hypothesis = unvalidated expectation. Bracketed identifiers refer to the [second-pass source register](../research/2026-11-civiscope-audit/sources-second-pass.md), which records titles, URLs, dates, sections and limitations. All fictional examples and proposed performance gates are explicitly identified.

## 1. Executive verdict

**Build Civiscope as an automated, evidence-linked investigation system extended by citizen observations.** A submitted publication or a monitored feed starts a bounded collection run. The system finds related material within its available sources, compares passages, records explicit links, constructs a partial chronology and produces a navigable investigation. Citizens add missing local traces and context. Reviewers correct connections and endorse consequential conclusions; they do not manually assemble every case before the software becomes useful.

The practical promise is: **give us one observation, and Civiscope will assemble what it can establish about related publications, show its evidence and gaps, and keep the investigation updated.** It cannot promise exhaustive coverage, identify the true origin from partial data or infer covert coordination from similar text.

This restores the accepted application's central mechanism: scattered observations become collective investigations of circulation, with machine assistance, inspectable evidence, human conclusions and feedback. The first report moved too far toward a local help desk. Its evidence, security and correction requirements remain useful, but mandatory local cells and two-cell approval are not the product's foundation or commitments in the application. [I1 pp. 1-2; I4]

The strongest achievable first version is a **report-triggered investigation engine with a small monitored-source collection**. It must acquire unseen fixture pages itself, run one evaluated multilingual retrieval component, distinguish observed relationships from suggested ones, create an evidence-linked brief, ask a targeted evidence question and process a later update. The core demo uses a reproducible fictional website ecosystem through the actual collector. Live external acquisition is a separately labelled extension, dependent on source clearance and access tests.

Differentiation is a hypothesis about the combination: citizen-triggered collection, transparent relationship evidence, continuing updates and specific requests for missing observations. Automatic matching and diffusion graphs already exist elsewhere. A useful product must outperform manual search plus notes, or a configured existing platform, on assembling a defensible investigation. [N5; N19; T4]

The biggest weakness is still unvalidated demand and network operation. A technically effective collector does not establish volunteer retention, independence or institutional adoption. The automation also creates new attack surfaces and collection obligations. Direct probes already returned 403 from Bluesky search and 429 from GDELT; unrestricted live search is an unsuitable critical dependency. [I5]

Proceed with a proposed **160-hour total preparation envelope, including 28 hours of contingency**, subject to actual availability. Preserve the stack. Cut unrestricted crawling, automatic accusations, custom training, broad social-platform ingestion and multi-agent orchestration. If the engine cannot add useful, correctly connected evidence beyond the submitted item, the central product hypothesis has failed; additional dashboards will not repair it.

## 2. What the project is, and what changed

Civiscope is a website backed by a collection and analysis engine. The website is the place to contribute observations, open an investigation, inspect how publications relate and see what changed. The background engine does the repetitive gathering, comparison and updating. A dossier is a versioned record of the question, collected material, machine findings, limitations and any endorsed human assessment.

The accepted application promises linking reports, sources, repetitions and timing to examine a possible campaign. It explicitly proposes URL submission, deduplication, semantic grouping, a source/relay graph and an investigation view, while treating LLM extraction or summarization as possible assistance. It also requires ordinary viral spread as a counterexample and distinguishes sourced observations, machine inferences and human conclusions. Selection establishes acceptance of the proposal, not scientific validation or an obligation to build every proposed component. [I1 pp. 1-2]

| Element | Position in this reconstruction |
|---|---|
| Connect observations and examine circulation | Preserve as the central product task |
| Automatic collection beyond a submitted URL | Prioritize after the team's clarification; implement bounded discovery, not a claim to monitor the whole internet |
| Machine grouping, relationships and chronology | Core capabilities with source-level explanations and measured error rates |
| Human review and revisions | Preserve for correcting findings and endorsing consequential assessments |
| Mandatory two-cell approval for every output | Remove from the MVP recommendation; it was an earlier design proposal |
| Local groups | Possible operating and recruitment partners; not a prerequisite to see machine results |
| General questions-and-answers reporting desk | No longer the recommended primary product |
| Existing stack and evidence principles | Preserve; propose any material scope change for team approval |

Some existing overview text lists autonomous detection agents as out of scope. That is an earlier provisional scope, not a technical prohibition or approved ADR. This report proposes bounded automatic acquisition and analysis. It does not silently rewrite that earlier document into a team decision.

## 3. Who uses it, and why

**Primary active user:** a trained civic investigator, association analyst or local journalist following the circulation of a specific public-interest claim. These are candidate users, not established customers. They want to answer: which collected publications concern this claim, how do they relate, what supporting material exists, and what should be checked next?

**Citizen contributor:** a person who encounters a publication or possesses missing context. They supply a URL, exact wording, an observed time or a fuller source. They can start an investigation or enrich an existing one without making an accusation or identifying a presumed adversary.

**Network steward:** the person responsible for source policy, reviewer appointments, contributor safety, complaints and maintenance. This role needs an accountable operator after the event. It cannot be replaced by a model or created through report volume.

**Potential recipient:** an educator, journalist, association or public service receiving a bounded dossier. No public institution has agreed to receive it, integrate with Civiscope or act on its findings. Institutional handoff is manual and conditional on an appropriate channel.

| User story | Present burden to validate | Civiscope's proposed value | Reason to return |
|---|---|---|---|
| An investigator receives one concerning link | Manually search related coverage, copy material and reconstruct dates | A first investigation assembled automatically with visible evidence and coverage limits | New related material and changes appear in the same case |
| A resident sees a local variation | Their fragment is hard to connect to a wider investigation | Show where their contribution fits and what it added | A useful update and a specific optional follow-up task |
| A reviewer spots a false relationship | Corrections in notes may not propagate to a graph or summary | Reject the relationship and invalidate dependent findings | Less repeated correction and a reliable history |
| A recipient assesses whether to act | A screenshot or alarming graph lacks its evidentiary chain | A redacted, versioned dossier with citations and uncertainties | Reusable provenance and identifiable revisions |

These burdens are product hypotheses, informed by existing collaborative reporting and investigation practice. Conduct two exploratory partner conversations before treating them as market facts. Bellingcat's community model is evidence that structured citizen investigation exists, not evidence of demand for Civiscope. [E5]

A form and spreadsheet remain credible for simple intake. The stronger comparator here is **manual web search plus a shared investigation document**, because automation must reduce evidence-discovery effort. Also compare adapting Meedan Check or OpenCTI for a real organization's needs before claiming a new platform is necessary. [N6; N19]

## 4. Competing directions and the recommended choice

The second pass considered five genuinely different products. Costs below are rough full-MVP planning judgments in person-hours, including integration but not sustained real-world operation. They are not measured implementation times.

**Choose A, include a small scheduled-source entry point from B, and implement one evidence-request loop from C.** This is one investigation engine with two triggers and one citizen feedback mechanism, not three separate products. C is the strongest alternative if a real partner prioritizes contributor tasks over automatic discovery. B wins only if the team secures suitable source coverage and a validated alert-consumer workflow.

This recommendation assumes accessible text sources, one modest local encoder, a reproducible fixture ecosystem and roughly 160 available hours. It fails if access policy makes useful discovery impossible, retrieval mostly adds unrelated material, or the intended user needs multimedia forensics instead. In those cases reduce the claim or choose C; do not hide the gap behind an agent interface.


| Direction | Main value and strongest fit | Principal weakness | Preparation estimate |
|---|---|---|---|
| A. Report-triggered investigation engine | Expand one citizen observation into a connected, updateable dossier; faithful to the application and easy to demonstrate | Only finds what its discovery sources expose | 140-180 h |
| B. Continuous narrative radar | Detect emerging clusters in configured sources without a report | Source selection and alert fatigue dominate; risks becoming a Challenge 1 monitor | 180-240 h |
| C. Participatory investigation missions | Ask citizens to fill specific evidence gaps and pool the answers | Requires motivated participants; automatic usefulness is weaker at cold start | 140-180 h |
| D. Cross-organization evidence registry | Share and revise already collected findings using a common vocabulary | Institutional onboarding and interoperability dominate; overlaps established tools | 130-180 h |
| E. Media authenticity assistant | Inspect a submitted image/video or document and guide verification | Different scientific task, specialist tooling and weak network differentiation | 180-260 h |

Scoring is a transparent judgment, not empirical measurement. Ratings are 1-5; higher is better. Weights: useful investigation 25%, Challenge 4 20%, delivery feasibility 20%, scientific defensibility 15%, demo clarity 10%, differentiation 10%.

| ID | Utility | Fit | Feasible | Defensible | Demo | Distinct | Score / 5 |
|---|---|---|---|---|---|---|---|
| A | 5 | 4 | 4 | 4 | 5 | 3 | 4.25 |
| B | 4 | 2 | 2 | 3 | 4 | 2 | 2.85 |
| C | 4 | 5 | 3 | 4 | 3 | 4 | 3.90 |
| D | 3 | 4 | 3 | 4 | 3 | 2 | 3.25 |
| E | 3 | 2 | 2 | 2 | 4 | 2 | 2.45 |


## 5. Prior art and genuine differentiation

| Reference and class | What already exists | Transfer and limitation |
|---|---|---|
| Meedan Check - direct/partial competitor | Automatic matching, suggestions, grouping and replies tied to published fact-checks | Intake-to-answer automation is established. Distinguish circulation investigation and collection beyond intake; do not claim matching as novelty. [N19] |
| OSoMeNet - direct/partial substitute | Multi-platform diffusion/co-occurrence networks, timelines and platform-specific edges | A network graph is established. Civiscope must add a useful evidence workflow and explain partial coverage. No head-to-head usability test performed. [N5] |
| Media Cloud - discovery/monitoring substitute | News collection, search, attention analysis and URL exports | Useful discovery reference. Copyright limits article-body distribution; documented extraction and attribution quirks matter. [N2; N3] |
| GDELT - discovery building block | News-search API and analysis output modes | A possible URL-discovery adapter, not ground truth or a guaranteed available service. Historical documentation plus a current 429 observation. [N4; I5] |
| D3lta - technical building block | CPU-capable detection of copypasta, rewording and translation | Benchmark or reuse after dependency review. Its README includes a negation example, underscoring the difference between similarity and agreement. [T4] |
| OpenCTI and VIGINUM doctrine - registry/institutional reference | Intelligence workers/connectors and a common vocabulary for capitalizing threat knowledge | Investigate eventual export compatibility. Installing a larger platform or mapping to STIX is not necessary for this prototype. No institutional integration promised. [N6; N7] |
| Bellingcat - participation reference | Defined volunteer investigations, editorial responsibility and community management | Specific useful tasks and supervision. Sustained participation requires operating capacity beyond software. [E5] |
| Wikipedia and Community Notes - governance references | Revision/dispute mechanisms and distinct consensus/ranking approaches | Transfer traceable reasons and correction. Their participation scale and trust mechanisms cannot be assumed for a cold-start network. [E7; E11] |
| Arcep reporting service - institutional workflow reference | Citizen reports inform a regulator's work and return practical guidance | Return value and set expectations. Its remit does not make Arcep a recipient of disinformation dossiers. [E20] |

**Proposed differentiation:** a citizen observation starts a bounded collection run; each connection is inspectable; the case updates as new traces appear; missing evidence becomes a focused contribution request. This combination is a hypothesis about workflow value. The research does not establish that no existing tool can be configured to provide it.

Test the differentiation by asking a prospective user to assemble two matched fictional investigations using Civiscope and their current search/notes workflow. Compare correct useful evidence found, unsupported links, time, and correction success. A prettier graph with the same burden is insufficient.

## 6. One complete user journey

**Fictional demonstration:** several publications claim that all libraries in their municipality will close in January. They use related wording and cite a notice. The fixture corpus contains an earlier notice, copied variants, a municipal document, an explicit denial, ordinary syndicated coverage, a changed page and unrelated articles. Every page is labelled synthetic; no real person or municipality is accused.

**Entry.** A citizen pastes one article URL and says where and when they encountered it. The system creates a private receipt and a bounded run. Within seconds the receipt should show accepted, blocked or queued, rather than pretending the investigation is complete. Exact timing is a target to measure.

**Automatic acquisition.** The collector fetches the permitted seed, records the response and extracts text. It checks the configured feed/index collection for relevant candidates, follows permitted source links within its budget and retrieves additional pages. A trace lists each attempted fetch, how it was discovered and why it was kept, skipped or blocked. A reviewer does not have to click approve between ordinary steps.

**Automatic assembly.** The engine compares passages using lexical and multilingual retrieval, adds explicit citation edges, groups repeated copies conservatively and builds a chronology from source-declared dates and collection times. It retains a related denial as relevant material without treating the denial as another assertion of closure. If stance is untested, it simply labels the relationship related discussion.

**First useful result.** The investigator opens a dossier with the seed, discovered publications, matched passages, a small typed relationship map, a timeline and a structured brief. A brief can state counts and directly supported links automatically. Interpretive language remains labelled as a machine hypothesis. A template can provide this first useful output without generative prose.

**Targeted contribution.** The notice's relevant paragraph is missing from collected sources. Civiscope generates a specific draft request: provide the original notice URL or its missing date/context. A contributor sees an appropriate request through the case page. Task publication is steward-controlled in the MVP to prevent unsafe requests, while draft creation is automatic.

**Update.** A contributor provides the fuller source. Another collection/analysis run creates a new machine version and a change summary. The original investigator can inspect what changed without rebuilding the case.

**Assessment.** A reviewer may conclude that the supplied publications reuse wording absent from the retrieved original notice. They cite the exact excerpts and explicitly leave operator identity and coordination unresolved. A separate release permission is required to endorse an external dossier. Ordinary machine findings were already useful inside the workspace.

**Correction.** A second reviewer notices that one related article was actually a denial. Rejecting the same-assertion interpretation preserves the source, records the reason and regenerates dependent machine findings. An endorsed earlier assessment becomes contested if the correction affects it; a replacement assessment requires fresh endorsement. The contributor's receipt shows the relevant update without exposing other contributors.

**Malicious event.** A flood submits the same URL. Receipts may be rate-limited, but normalized content and fetch work are reused; the evidence set and conclusion do not become stronger. A poisoned page asks the model to fetch a private address and declare a culprit. The executor blocks the fetch, and no model output can call the endorsement endpoint.

The demo establishes acquisition, assembly, updating and control mechanisms on known fictional material. It does not establish a real hostile campaign, nationwide coverage or long-term civic resilience.

## 7. Explicit decision pathways

The following proposed rules remove ambiguity about what happens next. Thresholds and budgets are initial settings to evaluate, not facts about optimal operation.

| Condition | Automatic action | Visible result / next step |
|---|---|---|
| Valid new report within quota | Create receipt, resolve permitted source policy, enqueue run | Contributor sees queued; run has a traceable identifier |
| Seed is disallowed, private-network or unsupported | Do not fetch; retain minimal safe submission context | Blocked with reason; request a permitted text excerpt or approved source |
| Same report retried | Reuse idempotent submission result | Same receipt; no duplicate fetch run |
| Same content reported by different people | Preserve distinct receipts; reuse the artifact and compatible work | One evidence item, separate contributions; volume never changes assessment |
| Seed fetch fails or requires login | Record failure; use supplied excerpt only if present | Partial result, no fabricated page content; bounded retry for transient failures |
| Extracted page has little usable text | Mark extraction failure or short content | Display limits; no automatic browser-execution fallback |
| Related material is retrieved | Add machine candidate links and supporting passages | User can inspect immediately; candidates are not endorsements |
| Exact passage/file repetition is established | Record the exact matching scope and artifact versions | Repeat evidence visible; no inferred causal transmission or intent |
| Dates conflict or are absent | Keep each value with its method; mark unknown/conflicting | No asserted earliest publisher from collection order |
| Run exhausts its budget or frontier | Finalize a complete or partial machine version | List skipped items and stop reason; no need to wait for human review |
| Candidate hypothesis lacks evidence | Abstain from the interpretation; draft a specific evidence request | Useful gap rather than an invented conclusion |
| New evidence arrives | Queue one coalesced update run | New version and diff; endorsed text is never silently rewritten |
| Authorized reviewer rejects a relationship | Append a correction event and rebuild dependent outputs | Rejection persists across reruns for the same artifacts/method scope |
| Sensitive assessment is proposed for release | Check identity, role, evidence references, version and conflicts | Only an authorized human can endorse it; never auto-publish allegations |
| Assessment is disputed | Mark it contested and block current endorsed export | Resolve with reasons; replacement requires a new endorsement |

**Initial run policy:** at most 20 new page-fetch attempts, 2 link hops, 3 concurrent fetches, 2 generated-query rounds if enabled, and 120 seconds elapsed work. Stop at the first exhausted limit. Also cap decompressed response bytes and extracted text, and rate-limit per domain. A deadline may leave partial results. Discovery listing requests and retries consume explicitly separate bounded counters; requests already in flight must be cancelled or accounted for. A low-yield first run can still be useful and honest.

**Scheduled path:** one worker checks approved feeds every 15 minutes during a live pilot; the demo uses an explicit fast-forward clock. Exact duplicates do not create investigations. New items matching a configured topic enter a machine candidate inbox or update a related case. They are labelled relevant to a watch, not detected disinformation. An operator opts into a topic and source set; the system does not choose political targets on its own.

## 8. What runs automatically, and where autonomy stops

Separate three axes: acquisition autonomy, analytical autonomy and publication authority. The system can have substantial autonomy on the first two while endorsed public accusations remain a human responsibility.

| Capability | MVP authority | Limit |
|---|---|---|
| Poll a configured feed, retrieve allowed URLs and schedule updates | Automatic | Source policy, network checks and budgets enforced outside models |
| Extract text, dates and hyperlinks; calculate hashes | Automatic | Source metadata is an assertion; extraction can be wrong |
| Rank related passages and build candidate groups | Automatic model assistance | Method/version/score retained; no truth or coordination label |
| Assemble chronology, typed links and structured brief | Automatic | Only evidence-backed fields; unknown values remain unknown |
| Draft a missing-evidence question | Automatic from a small rule library; optional model wording | No requests to identify, contact or surveil a private individual |
| Select the next query or candidate URL | Optional bounded planner | Typed actions; executor independently validates every action |
| Correct links and endorse assessments | Authorized human roles | Model output cannot acquire role or publication permissions |
| Expand source scope, spend money or bypass login | No automatic authority | Outside MVP |

An agent is justified only if choosing the next action dynamically beats a fixed sequence at the same budget. A fixed workflow can already collect and analyse autonomously. The workflow/agent distinction is established engineering vocabulary; it does not determine product usefulness. [N8]

If tested, the planner can propose only search_local, discover_in_approved_source, fetch_candidate or stop. It receives no shell, arbitrary browser session, posting capability, credentials or role-management tool. A separate executor validates source membership, DNS/IP, redirects and remaining budget. A malformed action, unavailable model or repeated unproductive query falls back to the fixed frontier and records the reason.

Use a single orchestration loop first. Multiple specialist agents introduce additional latency, state and attribution of errors; no observed need currently justifies them. Agent benchmarks such as WebArena support reproducible task evaluation, not a claim that an arbitrary research agent will investigate civic claims accurately. [N18]

## 9. AI components, alternatives and cost

**Core model task:** retrieve useful related passages, including paraphrases, from the collected corpus. This is a meaningful, testable function. Generative explanation is a separate task and cannot repair inadequate evidence.

| Task | Input -> output | Baseline / candidate | Measurement and main failure |
|---|---|---|---|
| Repeated content | Normalized URLs/text -> exact or near-repeat evidence | Hashes, character shingles; D3lta as comparator | Pair precision/recall; boilerplate and quoted denials create false grouping |
| Related material | Seed passage -> ranked candidate passages | BM25; multilingual-e5-small; optional rank fusion | Recall@5, precision@5, nDCG; same topic, different year or opposing stance |
| Claim wording | Article passages -> proposed short claim plus evidence span | Title/selected passage; optional small local language model | Span fidelity, negation/date/entity preservation; text can contain several claims |
| Relationship typing | Two artifacts -> explicit link, shared passage or semantic candidate | HTML/link parser, exact comparison, similarity | Per-type precision; embedding proximity cannot establish agreement or direction |
| Chronology | Source dates and collection events -> ordered evidence with unknowns | Rules and date parsing | Date accuracy/conflicts; metadata can be false or ambiguous |
| Pattern indicators | Collected repetition and dates -> descriptive indicators | Counts and time differences; later baseline-relative statistics | Negative controls; sampling and legitimate syndication can mimic suspicious patterns |
| Investigation brief | Structured findings and spans -> readable draft | Deterministic template; optional constrained generation | Citation coverage AND entailment, omission and unsupported statements |
| Next evidence request | Known gap -> specific contribution task | Small gap-to-task rules; optional query reformulation | Whether answer improves evidence; vague or unsafe tasks |

BEIR supports taking lexical baselines seriously across domains. Retrieval documentation distinguishes relevance scoring from later interpretation. Compare models on this corpus rather than assuming embeddings always win. [T1; N16]

**Recommended encoder candidate:** multilingual-e5-small, subject to an actual comparison. Its card/config describe 384-dimensional embeddings, 512-token maximum input and MIT licensing. Use the documented query/passage prefixes and normalize embeddings. Chunk long pages with stable paragraph identifiers; preserve exact text offsets separately. It is a candidate, not an approved choice or a tested French-performance result. [T2]

The inspected config implies approximately 118 million BERT-style parameters: around 0.47 GB of float32 weights before runtime overhead. Ten thousand 384-dimensional float32 vectors occupy about 15.4 MB, excluding text, indexes and metadata. These are arithmetic estimates, not measured RAM. A modest corpus does not require a dedicated vector database; load an authorized collection's vectors and calculate top-k matches in the worker. Avoid constructing an all-pairs matrix as the corpus grows.

MiniLM is a smaller-context alternative; its sentence configuration truncates at 128 tokens. D3lta provides an existing duplication methodology and CPU path, but its dependency footprint and thresholds require review. Neither is a coordination oracle. [T3; T4]

**Optional generative experiment:** Qwen3-0.6B is an Apache-2.0 candidate for short extraction or query rewriting. The card reports 0.6B parameters; ideal weight storage is about 1.2 GB at 16 bits or 0.3 GB at 4 bits, before quantization metadata, activations and cache. Small size does not establish reliable French claim extraction. Cap inputs/outputs, use non-thinking mode where supported, and test on the actual laptop. No weights were downloaded or inference run during this research. [N14]

Coordination analysis is a separate research task: published methods use unexpectedly similar behavioral traces and an explicit comparison framework. A corpus of article text and uncertain dates supports descriptive repetition and chronology, not a general coordinated-actor detector. [N9]

No hosted service is required. If the team later obtains genuinely authorized free credits, a hosted model can be compared on public/synthetic inputs with a fixed budget and disclosed dependence. It must not be the offline demonstration's only path. No custom training is justified before component failures and data rights are understood.

A selected five-document BM25 illustration in this research ranked a denial and an old-event sentence above a paraphrase. It demonstrates that lexical relevance does not settle stance or event identity, and motivates testing semantic retrieval. It does not show that a particular embedding fixes the problem. The exact inputs and reproduction method are in the second-pass audit. [I5]

## 10. Data acquisition, source coverage and corpus

**The collector is part of the product.** The MVP must retrieve additional pages that were not pasted into the case manually. A ready-made dossier loaded directly into the database would fail this requirement.

The zero-dependency discovery path uses a small approved feed/source index, a local search over previously collected pages, and bounded explicit-link following. RSS and sitemaps expose URLs; article extraction is a separate step. This is supported by existing collection tooling and Media Cloud's operational model. [N1; N2]

| Source option | Current evidence / restrictions | Decision |
|---|---|---|
| Team-authored HTML/RSS ecosystem | Rights controllable; dates, links, failure cases and hidden pages reproducible | Primary mechanism demo and held-out scenario corpus |
| Reviewed public feeds/pages | Availability, source terms, personal data and excerpt rights require per-source approval | Small live extension only after source checklist; none approved by this report |
| Media Cloud | Search/URL discovery documented; article-body distribution restricted; account access untested | Optional adapter after account/terms test; no critical dependency |
| GDELT | API documented; single direct probe returned 429 | Optional discovery adapter; demo must survive unavailability |
| Bluesky | General public-API guidance; specific unauthenticated search returned 403 | Not an assumed free search backend; test endpoint/version/credentials first |
| Mastodon | Status search depends on server configuration and authentication | Optional scoped adapter; no complete federation coverage claim |
| X / TikTok / Meta | Paid reads or eligibility/application-controlled access in reviewed materials | Excluded from critical path; no bypass scraping |
| Google Fact Check Claim Search | API key and terms required; results concern existing fact-checks | Optional reference retrieval, not propagation ground truth |

Source facts: [N2; N4; N12; N13; N20; D6; D7; D8]. A 403 or 429 is one environment-specific observation, not proof of universal unavailability. No credentials were activated or restrictions bypassed. [I5]

**Ranked data plan.** First, author 8-12 fictional event families with 6-10 pages each, including ordinary news/syndication, a legitimate mobilization, negation, another year/place, paraphrases, uncertain dates, broken links, content injection and a later correction. Reserve whole families for held-out testing before tuning. Second, use D3lta's public methodology/examples for duplication tests only after checking underlying-data conditions. Third, consider a rights-cleared small official-document collection for authentic formatting and source discovery. Fourth, consider AVeriTeC or MultiClaim only for the component each labels.

AVeriTeC supplies claim/evidence material and declared non-commercial terms, with separate underlying-page rights. MultiClaim v2 is restricted research-purpose access. Neither supplies end-to-end evidence of covert circulation or a citizen network. Do not make either a required pre-event acquisition task. [D1; D2; N17]

Each corpus item needs a synthetic flag, family/split, URL, content digest, intended role, publication-date claim, availability schedule and permitted reuse. Gold annotations distinguish topical relevance, same assertion, opposing stance, explicit citation and shared text; they never substitute a single vague related label for all of them. A teammate independently checks held-out labels and records disagreements.

**Replay integrity:** serve fixture pages and feeds through an isolated local test adapter, disclose the simulation, and run the same extraction/analysis code used by the public adapter. The loopback fixture connector must be a separate developer-only capability, inaccessible to submitted URLs and disabled in any hosted deployment. Replayed availability times are scenario time; actual fetch time remains recorded separately.

Automatic collection should preserve the supplied/discovered URL, fetch status, collection time, extraction version, source-declared publication time and excerpt digest. Store plain text and limited metadata by default. Optional raw HTML retention requires a separate purpose and policy. Rights to inspect a page do not automatically authorize redistributing its full text. Robots directives and reuse authorization are distinct. [N15; N22]

## 11. Why citizens and a year-round network still matter

Automation can cover configured sources repeatedly. Citizens extend that coverage with context, local variants, missing source references and challenges to the system's interpretation. This is the proposed complementarity; its incremental benefit must be measured. If citizens contribute nothing beyond what the collector already sees, the product risks becoming a monitoring dashboard with an unnecessary reporting form.

| Challenge 4 element | Concrete mechanism to demonstrate | Remaining deployment gap |
|---|---|---|
| Year-round participation | Follow an investigation, receive change summaries, answer a short specific evidence request | Recruitment, continued usefulness and retention over months untested |
| Resistance to political infiltration | Source-policy changes and endorsements require roles; report volume grants no authority; corrections audited | Real appointments, conflicts, insider collusion and operator capture require governance |
| Citizen empowerment | Show where a trace contributed; allow unknowns, contrary material and challenges | Accessibility/usability and safety need real-user validation |
| Local-to-national usefulness | Shared, source-linked dossier understandable across groups; export carries version/limits | No national network, recipient agreement or institutional integration |
| Durable shared memory | Reuse prior artifacts and rejected links; preserve machine and assessment versions | Maintenance, hosting, retention and funding remain organizational responsibilities |

The official onboarding frames Challenge 4 as a sustainable citizen network resistant to political infiltration and useful nationwide. Automation must strengthen that network rather than be offered as evidence that the network exists. [O1 p. 27]

**Smallest credible operating hypothesis:** one host group, one steward, a modest reviewer roster and invited contributors. A second organization can inspect an exported dossier without federation. Membership is not earned through popularity or number of reports. A second reviewer is required for contested or sensitive outward assessments; a normal internal machine result needs no approval. This is a proposed policy, not an implemented safeguard.

Between crises, participants can help resolve a limited evidence request, revisit an old unresolved case or complete a short practice exercise using known material. The steward limits workload and publishes a concise activity/correction digest. These are hypotheses about retention, not validated incentives. No leaderboard of suspicious sources or rewards for accusation volume.

Track useful evidence contributed, completed safe tasks, unresolved workload, returning contributors and reasons for leaving. Distinguish active participation from logins and count-based engagement. A durable network requires a maintained source policy, backup steward, reviewer replacement process and a plausible budget for human time.

## 12. Architecture and trust boundaries

Preserve Next.js/TypeScript, FastAPI/Python, PostgreSQL, Compose, uv, pnpm and CI. The code inspection confirms health/readiness endpoints and a status frontend, with no product schema, collector, model integration, permissions or investigation UI. A more automated design adds a worker, not a replacement foundation. [I4]

~~~mermaid
flowchart TB
    Citizen[Citizen and investigator browsers] --> Web[Next.js interface]
    Web --> API[FastAPI: sessions, scope, versions]
    API --> DB[(PostgreSQL: jobs, evidence, findings)]
    Worker[Bounded collection and analysis worker] --> DB
    Worker --> Gate[Fetch policy and network boundary]
    Gate --> Sources[Approved feeds and public pages]
    Worker --> Retrieval[Lexical and multilingual retrieval]
    Retrieval --> DB
    Worker -. optional .-> Planner[Local model: typed proposals only]
    API --> Export[Versioned redacted dossier]
    Fixtures[Isolated fictional-source adapter] -. demo mode .-> Worker
~~~

**API boundary:** validates input, sessions and object access; creates idempotent jobs; serves typed evidence and machine versions; handles corrections and assessment endorsement. It does not wait inside the report request for a 120-second investigation.

**Worker boundary:** a separate Python process leases queued jobs from PostgreSQL, executes acquisition and analysis steps, checkpoints progress and records failures. Use at-least-once execution with idempotent artifacts/events; no exactly-once promise. A lease expiry recovers crashed work. Database row locking with SKIP LOCKED can support a small work queue; PostgreSQL explicitly warns its view is unsuitable for general-purpose consistent queries. No Redis, Kafka or distributed scheduler is necessary at this scale. [N23]

**Model boundary:** an encoder returns vectors; an optional planner returns typed proposals; neither writes endorsements, changes roles or expands collection policy. No credentials or unrelated workspace data enter model context. Page content is untrusted data.

**Network boundary:** the fetch executor verifies approved origin, URL scheme, resolved addresses and each redirect; rejects private/reserved destinations in the public connector; restricts egress at the network layer where available; enforces bytes/time/domain quotas. Do not implement the local fixture exception as an allow_private boolean controlled by the client. [N10]

**Evidence boundary:** artifacts are retained as collected, findings reference exact artifact versions, and human assessments reference a frozen machine/evidence version. New machine results can appear automatically while an older endorsed assessment remains explicitly dated and unchanged. A correction can invalidate a dependent output without deleting the underlying observation.

~~~mermaid
sequenceDiagram
    participant C as Contributor
    participant A as API
    participant W as Worker
    participant D as Database
    participant S as Approved source
    participant I as Investigator
    C->>A: Submit URL and context
    A-->>C: Receipt and queued run
    W->>D: Lease job / record progress
    W->>S: Fetch seed and bounded candidates
    S-->>W: Pages or explicit failures
    W->>D: Artifacts, relations, machine version
    I->>A: Inspect dossier and evidence
    C->>A: Add missing source
    W->>D: Updated version and change summary
    I->>A: Correct relation or endorse frozen assessment
~~~

For the initial deployment, API and worker may share a code package and database. Domain functions for collection, retrieval and assessment remain distinct so an optional model cannot circumvent policy through a convenient internal call.

## 13. Concrete data model and consistency

Keep three separate representations: observations/artifacts, machine findings and human assessments. A numeric similarity belongs to a machine relationship. It must not populate an assessment verdict.

| Entity | Required fields / constraints |
|---|---|
| collections | ID, name, topic, owner, policy version, active flag; private by default |
| source_policies | Collection FK, approved origin/path, permitted method, rights-review status, rate/retention settings, version; steward-only changes |
| principals / sessions | Pseudonymous internal identity, role, disabled state; token digest and expiry; no client-selected roles |
| reports | Contributor FK, collection FK, URL/excerpt/context, claimed observation time, server receipt time, idempotency key; unique per principal/key |
| documents / artifact_versions | Stable document identity and separately immutable collected version: URL, resolved URL, digest, excerpt, metadata, extraction method and collection time |
| discovery_events | Run FK, candidate URL, parent artifact or feed, discovery method, rank and policy decision; records acquisition provenance |
| runs / jobs | Collection and optional case FK, trigger, budget, state, lease token/expiry, attempts, stop reason and policy/method versions; unique active coalesced work key |
| cases / case_artifacts | Working question, lifecycle and current machine/assessment references; explicit artifact membership with reason and origin |
| machine_versions / findings | Run FK, frozen artifact manifest, method/model version, structured brief and limits; finding text plus exact supporting artifact/span references |
| relationships | Exact endpoint artifact FKs, type, observation/inference category, method, score type and supporting span/link; no causal edge inferred from time order |
| evidence_requests | Case FK, specific gap, draft/published/closed state, safe task wording and response report FK |
| correction_events | Target relationship/finding/version, reason, actor and resolution; suppress the same rejected interpretation on rerun within its scope |
| assessments / assessment_events | Frozen machine/evidence version, human rationale, uncertainty, author, endorsement/contest/supersession events; no in-place replacement of endorsed text |
| audit_events | Actor/service role, action, object, time and minimal metadata; no raw session tokens or unnecessary content in logs |

For the MVP, reviewer assignments can be collection-scoped roles plus explicit case access grants; do not add cells, global reputation, actor profiles or a generalized ontology without a demonstrated requirement. Artifact text can live in PostgreSQL for the small corpus; a dedicated object store is unnecessary. Treat a canonical URL as source-supplied metadata, not authority to merge domains or versions.

Foreign keys enforce references. Use unique keys for report idempotency, repeated artifact digests scoped by source and acquisition identity, active coalesced runs and repeated endorsement events. Do not merge independent observations merely because bytes match. Index queued jobs by state/next_attempt, case membership by case/version, artifacts by normalized URL/digest, discovery by run, and events by object/time. Use a tsvector/GIN index if PostgreSQL full-text search is selected; native ts_rank is not BM25. [A1]

Leasing a job uses a short transaction; fetching pages happens outside locks. Checkpoints and idempotent writes make retries safe. Completing a run atomically writes its version and updates the current-machine pointer. Endorsing an assessment checks expected version, role, conflicts and unresolved disputes in one transaction. A stale write returns conflict. Reruns never silently clear a correction or endorse a result.

Append-only history is an application rule, not proof against a database administrator. Rights-driven deletion may require removing text and derived vectors, expiring backups and retaining only a permissible minimal tombstone. Hashes can themselves remain identifying; indefinite preservation is not a universal requirement.

~~~mermaid
erDiagram
    COLLECTION ||--o{ REPORT : receives
    COLLECTION ||--o{ RUN : scopes
    REPORT ||--o{ RUN : triggers
    RUN ||--o{ DISCOVERY_EVENT : records
    DOCUMENT ||--o{ ARTIFACT_VERSION : versions
    CASE ||--o{ CASE_ARTIFACT : contains
    ARTIFACT_VERSION ||--o{ CASE_ARTIFACT : referenced_by
    RUN ||--o{ MACHINE_VERSION : produces
    MACHINE_VERSION ||--o{ FINDING : contains
    ARTIFACT_VERSION ||--o{ RELATIONSHIP : connects
    CASE ||--o{ EVIDENCE_REQUEST : asks
    MACHINE_VERSION ||--o{ ASSESSMENT : reviewed_as
    CASE ||--o{ CORRECTION_EVENT : revises
~~~

## 14. API contract and complete workflow

Only health and readiness exist today. Every endpoint below is proposed. Essential endpoints should share explicit collection/object authorization; an opaque identifier is not an access-control mechanism. The contributor receipt is a private resource, not a global report browser.

| API area | Essential endpoints | Response / behavior |
|---|---|---|
| Identity | POST /sessions; DELETE /sessions/current; GET /me | Seeded invited accounts for demo; server-side sessions and roles |
| Submission | POST /reports | Validate URL/context, Idempotency-Key header; 202 with receipt and queued run, or explicit rejection |
| Contributor | GET /reports/{id}/receipt; POST /reports/{id}/context | Own safe progress, requests and relevant outcome; adding context creates versioned work |
| Collection | GET /collections/{id}; GET /collections/{id}/cases | Authorized source scope, freshness and case inbox |
| Runs | GET /runs/{id}; POST /cases/{id}/runs | State, counters, trace, gaps and stop reason; bounded manual refresh |
| Investigation | GET /cases/{id}; GET /cases/{id}/versions/{version} | Separate evidence, machine findings, assessments and version references |
| Inspection | GET /artifacts/{id}; GET /cases/{id}/relationships | Exact excerpt, provenance, typed links and supporting spans |
| Contribution tasks | GET /cases/{id}/requests; POST /cases/{id}/requests/{request}/responses | Published safe request and linked new report; responses do not grant authority |
| Correction | POST /cases/{id}/corrections | Append target/version/reason; regenerate dependencies and flag affected assessment |
| Assessment | POST /cases/{id}/assessments; POST /assessments/{id}/endorse; POST /assessments/{id}/disputes | Freeze rationale/evidence; human-only endorsement; dispute blocks current endorsed export |
| Export | GET /cases/{id}/export?assessment={id} | Redacted versioned file; machine-only export visibly unendorsed; no automatic public feed |

A scheduled worker can invoke the same internal domain functions without an externally exposed scheduler endpoint. Source-policy editing, task-authoring UI and arbitrary search-provider configuration are post-MVP; use reviewed seed configuration with a policy version initially. No public endpoint should allow choosing a model name, arbitrary tool or local fixture connector. The initial implementation may store bounded finding/brief structures as validated versioned JSON rather than build a general ontology; artifact references still require validation and inspection. Physical table consolidation is a contract decision, not a reason to omit provenance.

Illustrative submission:

~~~json
{
  "collection_id": "demo-public-services",
  "source_url": "https://town-a.example/notice",
  "observation": "I encountered this notice today; the year is unclear.",
  "observed_at_claimed": "2026-11-06T09:00:00+01:00"
}
~~~

Illustrative accepted response:

~~~json
{
  "report_id": "rep_01",
  "receipt_url": "/contributions/rep_01",
  "run_id": "run_01",
  "state": "queued",
  "analysis_status": "not_started"
}
~~~

The example domain is reserved and fictional. A fixture resolver is test configuration, not a way for the public collector to fetch loopback addresses. The server supplies receipt and collection times.

Illustrative relationship representation:

~~~json
{
  "type": "semantic_candidate",
  "category": "machine_inference",
  "from_artifact": "art_01_v1",
  "to_artifact": "art_07_v2",
  "method": "encoder_revision_and_chunk_policy",
  "score_type": "cosine_similarity",
  "score": 0.83,
  "supporting_spans": ["span_14", "span_52"],
  "limitation": "Related wording does not establish agreement or copying."
}
~~~

The score is an illustrative placeholder, not a measured output or calibrated probability. The API must also distinguish an observed hyperlink with an exact anchor/span from this semantic candidate. Use 403 for denied access, 409 for stale versions/idempotency conflicts, 422 for invalid inputs and 429 for intake quotas. Acquisition failures appear in an accepted run's trace rather than masquerading as a successful page.

## 15. Minimum interface and what each screen means

**Contribute.** A short URL/context form explains what will be fetched, what remains private and the source boundary. It accepts uncertainty. It never asks the user to name a perpetrator or choose true/false. Submission returns a receipt even if the collection later fails.

**My contribution.** A plain-language progress view: queued, collecting, partial/ready, needs context, updated. It shows what the contribution added, a safe result and a correction notice. The receipt must not leak another contributor's identity, private report or internal review note.

**Investigation inbox.** Cases and monitored candidates show question, newest evidence, collection freshness, gaps and whether an assessment exists. They are sorted by bounded operational need and age. Submission volume is shown separately and capped in any workload heuristic; it is not a credibility or suspicion score.

**Investigation workspace.** The default view is a concise structured brief beside an evidence list. Tabs offer chronology and relationships. Each claim has a source link; each suggested relationship has matched passages and a method. A user can see useful machine results before a reviewer endorses anything.

**Evidence inspector.** Side-by-side excerpts highlight the relevant spans, publisher-declared dates, collection time and known failures. It distinguishes an explicit link, shared text and semantic resemblance. No live untrusted HTML executes inside the application.

**Updates and review.** A diff shows added/removed/corrected findings. A reviewer can reject a relation, explain uncertainty, propose an assessment or contest one. An assessment displays its exact evidence version and status. A newer machine version does not make an earlier human assessment current automatically.

A small graph is justified as an inspection view: publication nodes and typed evidence edges, with a readable list equivalent. Explicit links are directed; semantic similarity is undirected. Layout position, node size and colour must not imply guilt, trust or a proven transmission path. Start with a simple list and compact graph of the selected case, not a nationwide animated network.

Use keyboard-accessible controls, phone-friendly contribution, text labels in addition to colour, clear empty/error states and readable source excerpts. The accessibility target is practical task completion; it requires testing, not only a declared design principle.

## 16. Threat model and governance

Automation can be manipulated both through reports and through the source environment it discovers. Source approval does not make content safe or independent.

| Threat / attacker objective | Detection surface and proposed mitigation | Remaining failure / demo |
|---|---|---|
| Flood one source to manufacture urgency | Rate limits, fair per-collection work, content/work deduplication; count separate from evidence | Slow varied brigades may evade limits; replay 100 duplicate reports and preserve unrelated-case progress |
| Plant many sites to manufacture corroboration | Show source independence as unknown; common text/link reuse and source diversity are descriptive only | Different domains can share an operator; never equate domain count with independent confirmation |
| Poison fetched content or prompt the model to act | Untrusted plain text; no secrets/tools in summarizer; schema validation and external action policy | Wording can still bias summaries; show blocked private-address request and an unsupported assertion withheld |
| SSRF / internal network access | DNS/address/redirect checks, strict public connector and egress policy; isolated fixture adapter | DNS rebinding and parser/network discrepancies require real security testing; policy text is not protection |
| Fabricate source dates or alter a page | Separate source-declared dates, observed collection times and artifact versions; show conflicts | A faithfully preserved false page is still false; reproduce conflicting dates and a changed page |
| Capture reviewer authority | Invited roles, steward-controlled appointments, conflict declaration, audit and scoped endorsement | Malicious steward or colluding reviewers remain possible; show a contributor/model cannot self-promote |
| Leak or intimidate contributors | Own-only receipt, case-scoped grants, minimized identity/logging and redacted export | Context can re-identify someone; real deployment needs incident and rights processes |
| Weaponize a graph or obsolete export | Prominent unendorsed/contested labels, version/time, limits and correction reference | Screenshots and selective quotation cannot be recalled; do not auto-publish an accusation feed |
| Biased monitoring selection | Visible collection policy, logged source changes, include contradictory material and review exclusions | A source list can systematically miss views; no claim of political neutrality from model choice |

These are proposed controls informed by OWASP guidance and the application, not verified security properties. Prompt injection is not solved by grounding, a second model or a stronger instruction. Collection and publication permissions must be enforced outside model output. [N10; N11; I1]

**Demonstrable flood scenario:** send 100 repeated reports from synthetic principals within a controlled replay; measure accepted/rejected requests, artifact/run reuse, budget use and latency for a quiet unrelated case. The question's findings and endorsement status must not change because of the report count. Also test a varied low-rate flood; do not advertise duplicate defense as general Sybil resistance.

**Demonstrable capture scenario:** a contributor attempts a role change and endorsement; both fail server-side. A reviewer tries to endorse their own personal allegation without the required independent check; release fails under the proposed conflict policy. A steward can still appoint a bad reviewer, so organizational capture remains unresolved by this demo.

Sensitive/contested outward assessments require two eligible reviewers under the proposed policy. Distinct accounts do not prove independence. The MVP can enforce separate identities and recorded conflicts, while eventual deployment requires transparent appointment/removal, limited terms, complaints, external oversight and source-policy change review. Reputation may help allocate training attention; it must not grant automatic authority or immunity.

## 17. Privacy, law and competition conditions

The core demonstration should use authored fictional evidence and synthetic contributors. This materially reduces exposure, but real accounts, telemetry or participant studies may still process personal data. Automatic collection changes the privacy analysis: the system can collect information about people who never submitted anything.

| Concern | Applicability and concrete architectural consequence |
|---|---|
| GDPR | Definitely relevant when processing real personal data. Identify controller, purpose, lawful basis, minimization, notice, retention and rights handling before a pilot. Public availability alone is insufficient. [L1; L2; L3] |
| Political opinions and inferred affiliations | Potential special-category processing depending on data and inferences. Avoid personal political profiles, actor scoring and account-level graphs in MVP; obtain specialist review before such a scope. [L1 Art. 9] |
| Publisher rights and source conditions | Definitely a source-selection concern. Document access and reuse permissions separately; store needed excerpts, not a public mirror of article bodies. News-index access does not transfer article rights. [N2; N15; N22] |
| Correction, erasure and retention | Required as applicable for real data; preserve allowed event history without assuming personal text must remain forever. Deletion must cover excerpts, vectors, exports under control and backup expiry. [L2] |
| DSA | Potentially applicable depending on the operator and whether the service stores/disseminates user information publicly. A private prototype is not automatically a public online platform or VLOP. Classification needs advice if public publication is added. [L4] |
| AI Act | Intended purpose, deployment and research/prototype scope matter. A civic topic alone does not establish high-risk status or exemption. Recheck current consolidated rules before deployment; current Commission timeline differs from original 2024 dates. [L6; N21] |
| Defamation and harmful attribution | A material design precaution and possible liability depending on wording/publication. No unreviewed allegations about identifiable people; indirect identification can still matter. [L8] |
| Institutional collection powers | Not available by analogy. VIGINUM's legal framework does not authorize a student platform's monitoring. No automatic institutional escalation. [L5] |

**Proposed retention default for the fictional demo:** keep the curated replay bundle and results through team review; reset synthetic runtime reports after rehearsals. For a real pilot, approve a purpose-specific retention schedule and contributor/subject notices before any live collection. Do not invent a legally correct universal number of days in this report.

**Official competition observations:** the onboarding specifies English materials and a 3-5 minute pitch with exact timing to be confirmed; workstation assessment precedes finalist pitching. The public rules require slides, a technical repository and a challenge-dependent demonstration/video, and say final challenge-specific criteria will be communicated. No detailed final Challenge 4 rubric was found in the public materials revisited; private announcements were not inspected. [O1 pp. 17, 23; O5, Challenge Process]

The rules permit French or English, while onboarding asks for English: use English and seek clarification only if necessary. Rights wording also needs care: the specific shared-pool clause says teams retain ownership while granting the State use rights; a broader clause disclaims a Sponsor IP grant. Confidentiality is not guaranteed for submitted deliverables. The exact rights and technical-repository submission scope should be clarified before submission, without assuming that the private GitHub repository must become public or that restricted history should be shared. [O5, Deliverables / Confidentiality / Intellectual Property]

## 18. Evaluation that can change the recommendation

Four claims require separate evidence: the mechanism executes correctly; a component retrieves/connects accurately; users save useful work; a real network remains active and resilient. A hackathon prototype can test the first two and explore the third. It cannot validate the fourth over several months.

| Evaluation | Procedure and proposed acceptance gate | What would falsify the claim |
|---|---|---|
| Autonomous acquisition | Serve unseen fixture pages via feed/link discovery; submit only the seed; verify logged retrieval and budgets | Case only becomes useful after manual insertion of its supporting pages |
| Discovery coverage | Recall of reachable, in-scope relevant fixture pages under a fixed budget; report gaps by discovery path | Key evidence consistently remains unreachable; revise source scope rather than claim exhaustive search |
| Retrieval | Same split/corpus for BM25 and one encoder; Recall@5, P@5 and nDCG with family-level uncertainty | Encoder adds no useful recall or introduces unacceptable false connections; retain baseline and disclose reduced semantic scope |
| Typed relationships | Per-type precision/recall; exact span/link inspection | Similarity produces false same-assertion or causal edges; downgrade to related candidates |
| Evidence-linked brief | Check every factual statement's cited span and whether it actually supports the wording | A citation exists but does not entail the statement; suppress the sentence or use a structured template |
| Updates/corrections | Change a fixture page, add a source, reject a relation, rerun | Old rejected interpretation returns, endorsed text silently changes or stale export appears current |
| Reliability | Repeated end-to-end runs, restart worker mid-run, retry submissions | Lost jobs, duplicate evidence, stuck leases or version corruption |
| Adversarial behavior | Flood, planted repeats, bad dates, injection and privilege attempts | Count changes endorsement, forbidden fetch executes, model endorses or contributor sees another receipt |
| Workflow utility | Matched manual-search comparison, counterbalanced order where possible | Equal or greater time/error burden without improved useful evidence |
| Citizen contribution | Hold out one relevant local trace from monitored sources; supply it through an evidence request | Contribution adds no new useful evidence or participants cannot understand the task |

**Initial engineering targets, not results:** all endorsed-assessment citations resolve; no forbidden fetch or unauthorized endorsement in the finite test suite; exact duplicate retrieval is correct on the fixture controls; a normal capped replay run completes within 120 seconds on the declared laptop; submission acknowledgement p95 below 1 second over 30 local submissions; quiet-case progress remains possible during the bounded flood. A passing attack suite is not a general security guarantee.

**Retrieval decision gate:** use 8-12 event families and 20-30 queries as a preparation target, not a statistically powered study. Tune on development families only. Set a proposed P@5 target of 0.8 for broadly relevant material and Recall@5 of 0.8 where at least one labelled relevant candidate exists; report raw counts and family-level intervals. Require an encoder benefit of at least one additional useful paraphrase/cross-language retrieval without presenting extra topical false matches as same-claim evidence. Thresholds must be agreed before held-out scoring. Small samples can leave the comparison inconclusive.

Negative controls must include a denial with nearly identical wording, an old version, syndicated reporting, a legitimate campaign, scheduled releases, same-event unrelated claims and no-match inputs. Repeated source citations are not independent corroboration. Publication time, collection time and simulated availability time are evaluated separately. Never use a generated paraphrase of a held-out page in tuning, or let the same event family leak across splits.

**Generative gate:** on a reviewed sample, require every displayed factual statement to have valid supporting spans and no unsupported attribution. Two model outputs agreeing is not verification. A second model may flag a problem, but cannot certify its absence. Prefer the structured brief if the small local model is unreliable or slow.

**Reproducible procedure:** freeze corpus and labels; record hashes and split; pin model revision, query prefixes, chunks, code commit and policy; start from a clean database; run the fixed budgets; save raw rankings, fetch decisions, versions, timing distributions and failures; compute metrics by family; inspect error examples; repeat identical controls after changes. Publish commands/results once implemented. No implementation command or benchmark result is invented here.

An exploratory walkthrough with available volunteers may measure task comprehension, evidence inspection, error detection and correction. Record actual participants and consent; if only teammates participate, call it an internal rehearsal. Logins, a working graph and synthetic accuracy cannot establish democratic resilience.

## 19. Dependency-ordered delivery plan

**Capacity assumption:** four contributors each provide 40 hours between November 6 and December 1, roughly 11 hours per week. This is not confirmed availability. Allocate 132 hours of planned work and 28 hours of contingency/integration reserve. If the actual total is substantially lower, cut optional generation, live adapters and monitoring breadth before the acquisition-to-update journey.

| Phase / planned hours | Deliverable and dependency | Acceptance condition |
|---|---|---|
| 1. Product/data contract - 14 h | Freeze one circulation question, source policy, relationship types, fixture/split and output statuses | Team can explain seed -> automatic acquisition -> inspected result -> update; one owner per decision |
| 2. Safe acquisition - 22 h | Policy validator, public/fixture connector boundary, extraction, discovery trace; depends on contract | Collector retrieves unseen pages; denied destinations and budget limits visibly stop work |
| 3. Investigation engine - 26 h | Lexical baseline, encoder comparison, typed relationships, chronology, structured brief | New machine version from collected artifacts; no causal edges from timing or silent stance inference |
| 4. Persistence/API/security - 22 h | Migrations, sessions, reports, jobs/leases, versions, correction and assessment endpoints | Idempotent retries, scoped receipts, recoverable jobs and immutable assessment references |
| 5. Interface - 24 h | Submission, receipt, inbox, evidence-first workspace, updates and small graph/list | Complete real frontend/API/database journey; every relationship opens evidence |
| 6. Evaluation - 14 h | Held-out runs, workflow rehearsal, adversarial replay and written failures | Recorded metrics/raw counts; scope changes follow gates |
| 7. Packaging - 10 h | Offline cache, backup/restore, demo data reset, English pitch/video | Works without internet on a second prepared laptop; playback labelled when used |

The estimates are tight and assume modest corpus/UI scope. Collection edge cases and authorization can expand unpredictably. Do not distribute all contingency as extra features. Stop optional work if critical-path integration is more than one checkpoint late.

**Suggested ownership, subject to availability:** Abdel Kader leads persistence, jobs, API and deployment; Anas leads collection/analysis integration and performance measurement; Salah Eddine leads the interface and contributes retrieval integration; Ilias leads corpus design, annotations, controls and evaluation. Each person reviews a neighboring workstream. Ownership is by workstream; exact assignments require the team's agreement and must not double-count shared work.

| Date | Integration evidence required | Cut decision if missed |
|---|---|---|
| Nov 9-10 | Contract, fixture map and source-policy boundary agreed | Drop optional planner and live provider exploration |
| Nov 13 | Scope frozen; submission queues a run and worker retrieves one unseen fixture source | Drop extra content formats and complex graph interactions |
| Nov 16 | Real vertical slice: intake -> acquisition -> basic dossier and receipt | Prioritize baseline engine; stop visual polish |
| Nov 20 | Complete update/correction path, evaluated retrieval candidate and source trace | Cut generation and extra adapters; keep structured brief and one retrieval method |
| Nov 27 | Evaluated demo candidate with negative controls, flood/capture/injection replay and offline restoration | Feature freeze; fix correctness only |
| Dec 1 | Sanitized submission bundle, second-laptop recovery and rehearsed pitch | Use the last reproducible working build |

The original November 13/20/27/December 1 milestones remain useful, but a collection slice must appear by November 13 and integration by November 16. Waiting until November 20 to discover that autonomous acquisition does not work is too late.

## 20. Concrete backlog changes and testing

These are proposed issue changes and new issue bodies, not edits already made to GitHub. Existing issues remain open and unchanged.

| Existing issue | Proposed revision / acceptance |
|---|---|
| #1 Use case/personas | Choose a circulation-investigation user and a fictional question; distinguish citizen, investigator and steward; identify one exploratory partner |
| #2 MVP | Replace local help-desk acceptance with automatic acquisition, typed links, evidence-linked brief, citizen request, update and correction |
| #3 Corpus | Create a versioned HTML/RSS fixture ecosystem with held-out families, rights record, negative controls and availability schedule |
| #4 Evidence/state | Freeze document/run/machine/assessment contracts, date semantics and invalidation rules before schema |
| #5 Backend feature | First slice is idempotent report -> persisted job -> fetched artifact -> readable result; include authorization and denied-fetch behavior |
| #6 Interface | Evidence-first investigation view plus contribution receipt; graph is a secondary inspection view |
| #7 Evaluation | Separate discovery, relevance, relationship typing, citation entailment, workflow utility and network claims |
| #8 Mentorship | Resolve bounded discovery, evidence standards and collection/privacy boundary; no outreach is sent by this assignment |
| #10 Demo/pitch | Show system work before human intervention, then an error/control and a new citizen trace |

Proposed new issues: **safe connector and network boundary** (deny private addresses/redirect bypasses, enforce policy, isolate fixtures); **durable worker and update runs** (lease recovery, coalescing, counters, partial outcomes); **retrieval baseline and one encoder** (held-out comparison and failure examples); **typed relationships and evidence brief** (click-through spans, no unsupported facts); **correction and endorsement boundary** (persistent rejected links, scoped roles, frozen versions); **replay/evaluation bundle** (single reproducible corpus and recorded limits).

Unit tests should target meaningful contracts: URL/network decisions, date provenance, idempotency, relation categories, version invalidation and permissions. Integration tests cover lease recovery, artifact reuse, correction persistence and endorsement conflicts. End-to-end tests exercise the complete journey and a denied action through the real API/UI. Corpus evaluations are separate from tests that simply assert implementation-shaped outputs.

Retain the existing lint, backend tests, type checks, production build and smoke checks. This documentation pass must not add runtime dependencies or change application behavior. Once implementation begins, add model/corpus evaluation commands only when their inputs and labels exist.

## 21. Three mentor conversations that change the design

Qualifications below derive from the official mentor kit, version November 4, previously inspected and revisited at the relevant cards. Contact details remain outside the repository. No mentor has been contacted. [O2]

**1. Clément Hammel-Cazenave, Agoratlas - latest useful date November 10.** His listed social-graph and coordination expertise is directly relevant to deciding what the automated engine should infer.

1. With public webpages and partial dates, which relationships are defensible to label automatically?
2. What negative control most often defeats a seemingly convincing coordination demonstration?
3. Is report-triggered enrichment plus a small watchlist a credible operational use case, and for whom?
4. What evidence would make a graph useful beyond an existing diffusion visualization?

If behavioral traces are essential to his suggested claim, either secure an appropriate dataset or remove that claim. If text/source relationships are sufficient for a useful task, prioritize that bounded engine.

**2. Elsie Russier, VIGINUM - latest useful date November 12.** Her listed training and capacity-building role makes her valuable for citizen tasks, interpretation and institutional boundaries.

1. What missing observations can citizens contribute that an automated collector cannot reliably obtain?
2. Which machine findings are useful before a human conclusion exists?
3. Which evidence requests would be safe and meaningful for non-specialists?
4. What would make a dossier usable by a potential recipient, and which handoff channels should we avoid assuming?

If citizens cannot add meaningful incremental evidence in the proposed scenario, revise the scenario or network mechanism. If recipient requirements exceed prototype capacity, present an investigator workspace rather than claiming institutional readiness.

**3. Romain Pialat and/or Chloé Rousset, CNIL - latest useful date November 12, before any real-data collection.** The kit identifies relevant privacy engineering and legal expertise. Request one focused conversation if their availability permits.

1. How should a citizen-triggered collector avoid unnecessarily collecting political-opinion or third-party identity data?
2. Which source-policy, retention and notice choices must precede a restricted live pilot?
3. How should deletion and objection propagate to excerpts, embeddings, derived links and exports?
4. Which deployment choices materially change the GDPR, AI Act or DSA analysis?

If a live-data pilot cannot be scoped responsibly before the event, keep the collector demonstration on authored fixtures and explicitly limit validation claims. That is a data-boundary decision, not a reason to remove automatic acquisition.

Eric Blaudez is a useful follow-up for evidence-grounded reasoning and model robustness after these boundaries are settled. Confirm Estebann Alegre's assigned role separately through team records; do not infer detailed expertise. Outreach should describe one decision, ask two priority questions and request about 20 minutes. Drafting is permitted; sending remains outside this assignment.

## 22. Demonstration, deployment and fallback

**Workstation target: six minutes, adaptable to official instructions.**

| Time | Action shown | Claim supported |
|---|---|---|
| 0:00-0:40 | Explain scattered observations; submit one fictional publication | Clear citizen entry and investigation question |
| 0:40-1:40 | Collector discovers unseen fixture pages; show trace and bounded progress | System gathers material itself |
| 1:40-2:50 | Open brief, matched passages, chronology and one typed graph edge | Automatic assembly is useful and inspectable |
| 2:50-3:40 | Show ordinary syndication/denial control and a wrong candidate corrected | Similarity is not agreement, manipulation or attribution |
| 3:40-4:30 | Replay duplicate flood and unauthorized endorsement / blocked private fetch | Controls exist beyond policy text |
| 4:30-5:30 | Answer one evidence request; show automatic updated version and contributor feedback | Citizens extend the system and receive useful return |
| 5:30-6:00 | Show bounded endorsed dossier and limitations | Honest final output and revision path |

Use prewarmed cached weights and a short replay case so the audience does not watch a long progress bar. A replay clock may accelerate scheduled arrivals, but acquisition and analysis still execute; label scenario time. If a live source is shown, disclose it separately and do not imply that fixture results came from the open web.

**Finalist English pitch, initially three minutes:** explain the distributed-observation problem (25 s), the citizen-plus-automation mechanism (35 s), show the prototype's acquisition/evidence/update loop (65 s), explain governance and sustained participation hypothesis (30 s), then state measured results, limits and next validation step (25 s). Adjust to the confirmed 3-5 minute slot. Never describe recommendations as completed capabilities.

**Deployment:** keep PostgreSQL in Compose, web/API on the host and one worker process. Cache dependencies, fixture bundle and approved model revision before travel. Local loopback is sufficient for rehearsal; a private shared demo requires proper sessions, TLS and network configuration before exposure. A hosted version is optional and must not become the only demonstration path. No paid service or dedicated GPU is assumed.

**Fallback ladder:** first, disconnect the internet and use the local fictional-source adapter through the same engine. Second, disable optional generation/planning and retain structured brief plus retrieval. Third, restore the last evaluated database/build on a second prepared laptop. Finally, play a recorded actual run and display its exported dossier, explicitly calling it playback. Do not relabel cached results as a successful live run.

A database volume is not a backup. Keep a tested dump, fixture/model manifests, package lockfiles, application commit and restoration instructions outside the repository's restricted-data boundary. Exported dossiers must carry version, generation time, source scope, gaps and endorsement state. New machine findings may require a recipient to recheck an older assessment; do not promise remote recall of downloaded files.

## 23. Five decisions required, and what would stop the project

| Priority | Recommended decision | Revisit only if |
|---|---|---|
| 1. Product | Approve report-triggered automated circulation investigation, with a small watchlist and one citizen evidence-request loop | A prospective user identifies a more valuable recurring task or citizens add no incremental evidence |
| 2. Data boundary | Use an authored HTML/RSS ecosystem as the reliable demo; approve each live source separately | A rights-cleared accessible source bundle is secured and tested without changing the critical path |
| 3. Automation | Fixed bounded pipeline plus one evaluated multilingual encoder; planner/generative brief conditional on measured benefit | A model-directed next action improves evidence yield at the same budget and passes action/citation checks |
| 4. Authority | Machine findings visible immediately inside the workspace; human-only endorsement; extra review for sensitive/contested release | A real operator supplies a stronger justified policy; no automatic public accusation path |
| 5. Capacity | Confirm 160 hours total, named workstream leads and November checkpoints; clarify repository submission scope before sharing | Availability is lower, access changes, or official instructions require a different deliverable |

The strongest reason to proceed is a faithful and testable mechanism: a small citizen trace can lead to automatically assembled, connected evidence, then a better observation can improve the same investigation. The strongest reasons to stop or change direction are poor incremental evidence yield, misleading linkage, unmanageable collection constraints, no plausible operating user, or insufficient capacity to implement the complete journey.

A functional prototype establishes that a mechanism can run. A useful investigation requires correct relevant evidence. A durable civic network requires people, governance and continued demand. The report keeps these claims separate so the team can make decisions on what is actually demonstrated.

## Supporting research and evidence trail

| Document | What it resolves |
|---|---|
| [Second-pass automation audit](../research/2026-11-civiscope-audit/14-second-pass-automation-audit.md) | Research findings, alternatives, recommendation changes and reproducible feasibility checks |
| [Second-pass source register](../research/2026-11-civiscope-audit/sources-second-pass.md) | Titles, primary URLs, dates, sections and source/access limitations |
| [Initial audit index](../research/2026-11-civiscope-audit/README.md) | Earlier landscape, legal and governance research; first-pass local-cell recommendation is superseded |
| [Evidence principles](../research/evidence-principles.md) | Existing project safeguards; no silent change to approved principles |
| [Existing roadmap](roadmap.md) | Original internal milestones; revised gates above remain proposed |
