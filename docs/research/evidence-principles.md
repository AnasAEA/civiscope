# Evidence principles

How Civiscope should treat evidence, uncertainty and abuse, whatever form the product takes. Field
names below are illustrations of the requirements, not a schema.

## Three kinds of statement

The system must never let one pass for another.

| Kind | What it is | Must carry |
|---|---|---|
| **Observation** | Something seen and recorded: an excerpt, a URL, a publication date, a link that really exists | Who or what collected it, when, how, and the inspectable original or its trace |
| **Machine inference** | Something a method suggests: a cluster, a similarity, a possible link, a coordination indicator | Method and version, inputs, score type if present, known limits |
| **Human conclusion** | A reviewer's judgment on a hypothesis: retained, corrected or inconclusive | Reasons, supporting evidence, the role of whoever decided, full revision history |

An inference never becomes an observation or a conclusion by being repeated, ranked or displayed
prominently. A confidence score is not a verdict.

## Provenance

- Keep publication time and collection time apart. They differ, and either may be unknown or wrong.
- Keep attested links (a post really cites this URL) apart from suggested links (two posts look alike).
- Record every step from a citizen's report to the evidence in a case file, including corrections.
- Treat a source's own statements, including timestamps and metadata, as claims.
- LLM summaries must cite their pieces of evidence, and a reader must be able to open them. An LLM
  output is never evidence by itself.

## Uncertainty and negative controls

- "Inconclusive" is a normal outcome and must be easy to choose.
- Graphs are partial. We see a fraction of any network, so show what is missing.
- Each indicator needs cases where it should stay silent. Ordinary viral spread is the first negative
  control named in the application. Others are in the [evaluation approach](../evaluation/README.md).
- An anomaly proves neither guilt nor identity.
- Coordination is only one part of the picture. VIGINUM's card in the mentor kit lists four criteria
  for foreign interference: harm to fundamental national interests, intentionality, coordination and a
  foreign link. Civiscope should not imply the others from evidence of coordination.

## Automatic work and human endorsement

Acquisition, extraction, related-material retrieval, typed relationship suggestions and a structured
brief may run and appear automatically inside an authorized workspace. A reviewer need not approve
every ordinary acquisition or analysis step. Those machine outputs remain separate from endorsed
human assessments. A model cannot expand source policy, grant roles or endorse an assessment.

A new run creates a machine version; it never silently rewrites an endorsed assessment. Corrected
interpretations stay corrected within their artifact/method scope. Similarity is neither agreement
nor a causal transmission link. Collection failures and coverage limits remain visible.

## Human responsibility

- A named role, not a model, is accountable for every conclusion.
- People affected need a way to contest a conclusion. Conclusions can be revised, and old versions
  stay visible.
- No automatic removal, automatic public alert, or public accusation without review.
- Reviewers' judgment can be biased too, so disagreement should be recorded rather than averaged away.

## Data collection and privacy

Requirements here are provisional until reviewed with the CNIL mentors.

- Collect the minimum needed. Public availability doesn't make personal data free to process.
- Posts about politics can reveal political opinions, which GDPR treats as a special category.
- Prefer pseudonymising accounts and working on behavioural metadata over tracking identities.
- Beware of re-identification when combining sources, and of contributors being exposed by their reports.
- Define retention before collecting anything.
- Respect the terms of the sources. No real social-media data enters the project without a review of
  the source and its permitted use.

## Threats

| Threat | Example | Direction to explore |
|---|---|---|
| Malicious mass reporting | A wave of reports to discredit a legitimate source | Deduplicate, rate-limit, review surges, and keep volume apart from evidence strength |
| Data poisoning | Planted evidence, fabricated "first seen" dates, seeded lookalike content | Cross-checked sources, provenance checks, robustness tests |
| Infiltration and capture | Partisan actors gain reviewer roles and steer conclusions | Reviewer vetting, separation of roles, audit, conflict rules. This is central to Challenge 4 |
| Content attacks on models | Reported pages with text that manipulates an LLM | Treat reported content as data, constrain outputs, always show sources |
| Harm to contributors | Exposure or harassment of people who report | Minimise and protect contributor data |
| Weaponisation | The tool's outputs quoted as accusations | Careful wording, visible uncertainty, restricted access |

These are hypotheses to test. The application is explicit that the protections still need testing, and
none has been tested yet.
