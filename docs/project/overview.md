# Project overview

**Status:** proposal accepted for the hackathon. Target users, MVP and architecture are still open.
Nothing below is a final product decision unless it is listed under non-negotiable principles.

## What Civiscope is

Civiscope aims to turn scattered citizen observations into structured, evidence-backed
investigations of information manipulation. Contributors report what they see. Reviewers consolidate
evidence into shared case files and write justified, revisable conclusions. Contributors see the
outcome, which gives them a reason to keep participating.

The main challenge is building a durable, trustworthy network of contributors and reviewers.
Detection and graph analysis are supporting tools, not the purpose.

## The problem

A post and its local reposts are usually observed separately, so nobody sees the whole pattern. A
wave of reports can also be an attack in itself, aimed at discrediting a source, so report volume
cannot decide anything. (Source: application, S7.)

## Proposed flow (from the application)

**Report** (citizen observation, URL, context) → **Link** (groupings, reposts, coordination
indicators) → **Document** (evidence consolidated by reviewers) → **Verify** (justified, revisable
human conclusion) → results go back to contributors and into shared memory.

## Intended users (provisional)

Personas are to be decided in the backlog.

| Candidate user | Possible role |
|---|---|
| Citizen contributors | Report observations and context. They do not vote on truth |
| Trained reviewers | Consolidate evidence and write conclusions |
| Local journalists, fact-checkers, educators | Candidate partners, named in the official Challenge 4 examples |
| Local councils, prefectures, public services | Candidate partners, named in the official Challenge 4 examples |

## Relationship to Challenge 4

Our assigned challenge is **Challenge 4, Building a sustainable citizen-led monitoring network**. It
asks how to build a sustainable, year-round network of vigilant citizens that resists political
infiltration and supports government services nationwide (S1, slide 27). The application also names
Challenge 1 (detecting and characterising threats) as a supporting challenge.

Official examples of expected projects are: a platform coordinating citizen watchdogs with safeguards
against infiltration, a transparency label for digital media, a turnkey local anti-disinformation kit
for councils and prefectures, and open OSINT-sharing infrastructure for local journalists,
fact-checkers and educators. Civiscope is closest to the first.

### Alignment gaps to resolve

This table compares the official wording with the application. It is an internal reading, not an
organizer's assessment.

| Challenge 4 asks for | What the application covers | What is missing |
|---|---|---|
| A sustainable, year-round network | Feedback to contributors and a shared memory | Recruitment, retention, governance, and activity outside crisis periods |
| Resistance to political infiltration | Deduplication, rate limits, review of suspicious surges | Who may become a reviewer, and how to detect or limit capture of the review process itself |
| Support for government services nationwide | Possible use of organizer or VIGINUM resources in the demo | Any defined handoff to public services, and a local-to-national structure |
| A network, first of all | A strong analysis pipeline: deduplication, clustering, propagation graph | The balance of the prototype may need to move from analysis toward coordinating people |

## Non-negotiable principles

These come from the application and hold regardless of the final scope.

1. A report's popularity is not evidence of truth. Volume may raise review priority, nothing more.
2. Content similarity and timing are not proof of coordination.
3. LLM output is not evidence.
4. Automated classifications are never presented as conclusions. A human reviewer decides, gives
   reasons, and can revise the decision.
5. Observations, machine inferences and human conclusions stay visibly separate.
6. Every conclusion rests on inspectable evidence with explicit uncertainty.
7. No automatic censorship and no unreviewed public accusations.

## Out of scope for now

Autonomous detection agents, model training, complex authentication, production cloud deployment,
and collection of real social-media data without source and usage review.
