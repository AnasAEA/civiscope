# Project overview

**Working direction, updated November 6, 2026:** automated, evidence-linked investigation extended
by citizen observations. The accepted application is our starting point; the project owner's
clarification puts substantial automatic collection and analysis at the centre. Detailed contracts,
models, operating partners and delivery estimates still need team review. See
[ADR 0002](../decisions/0002-automated-investigation-direction.md).

## What Civiscope provides

A citizen submits one publication or an approved source feed brings in a new item. Civiscope would
collect additional permitted material, compare passages, record explicit links, build a partial
chronology and assemble a source-linked investigation. It would update that investigation as new
material arrives. Citizens add missing traces and context; reviewers correct connections and endorse
consequential assessments. Machine findings become useful before human endorsement.

**Observe -> collect -> connect -> inspect -> contribute missing evidence -> update -> review.**

The website is the contribution and investigation workspace. A background worker performs bounded
acquisition and analysis. The [MVP contract](mvp.md) defines the first complete journey; the
[architecture status](../architecture/README.md) describes the local demo, the gated hosted
workspace and the open citizen candidate.

## Concrete example

In the fictional demo, a citizen supplies one article claiming local libraries will close. The
collector independently finds related fixture pages and their source document through a feed/index
and permitted links. Retrieval surfaces copied and paraphrased passages, including a denial. The
workspace shows why each item is connected, what dates are known, and what remains uncertain.
A citizen supplies a missing source; the engine produces an updated version. A reviewer can correct
a false interpretation and endorse a bounded assessment. Similarity never establishes coordination.

A preassembled dossier inserted into the database does not demonstrate this acquisition mechanism.
Fictional replay and live external collection must be labelled separately.

## Intended users and responsibilities

| User | Useful action | Boundary |
|---|---|---|
| Citizen contributor | Start a case, add a local trace, answer a specific evidence request, follow an update | No accusation or truth vote required; no authority gained through volume |
| Investigator | Inspect automatically assembled material, follow chronology/links and resolve gaps | Source coverage is partial; findings are not endorsements |
| Reviewer | Correct relationships, assess a frozen evidence version and record uncertainty | Cannot silently replace evidence/history or bypass release permissions |
| Steward | Maintain source policy, invitations, safe task publication and complaints | Real governance and operator demand remain unvalidated |
| Potential recipient | Examine a redacted, versioned dossier | No institution has agreed to accept or integrate it |

## Relationship to Challenge 4

Challenge 4 asks for a sustainable citizen network, resistance to political infiltration and usefulness
across France. The original application also names detection/characterization as a supporting angle.
See [official event information](hackathon.md) and [source register](sources.md).

### Alignment gaps to resolve

| Requirement | Planned mechanism | Still unvalidated |
|---|---|---|
| Durable participation | Followed investigations, useful updates and focused evidence requests | Recruitment, returning contributors and long-term operating capacity |
| Anti-infiltration | Roles, source-policy controls, correction history and separate endorsement authority | Reviewer appointments, independent oversight and insider collusion |
| Useful local-to-national evidence | Understandable dossiers with citations, limits and versions | Recipient demand, partnerships and any institutional handoff |
| Citizens add value to automation | A contribution supplies evidence outside the monitored collection | Incremental evidence benefit and task comprehension |

## Evidence principles

Observations, machine inferences and human assessments remain separate. Collection and analytical
findings can appear automatically; an endorsed assessment requires an accountable human role.
Reports and similar wording do not establish truth, intent or coordination. No automated censorship
or unreviewed public accusation. See the [evidence principles](../research/evidence-principles.md).

## Scope boundary

The working MVP includes bounded independent acquisition, lexical and multilingual retrieval,
inspectable relationships, a structured brief, a citizen evidence request, updates and corrections.
A model-selected next action is a conditional experiment, not a prerequisite for automation.

Unrestricted crawling, private-group collection, actor attribution, automatic truth scores, custom
training, public accusation feeds, federation and multi-agent orchestration are excluded from the
first version. Existing FastAPI, Next.js and PostgreSQL infrastructure stays in place.

## What exists

Only the stack foundation exists: health/readiness API, status page, PostgreSQL, development tooling,
CI and documentation. None of the collection, investigation, model or review workflow is implemented.
The [report](civiscope-project-and-implementation-report.md) supplies detailed recommendations;
GitHub issues and the [roadmap](roadmap.md) track remaining work.
