# MVP contract

**Working baseline, November 6, 2026.** Product direction follows
[ADR 0002](../decisions/0002-automated-investigation-direction.md). Detailed source policy,
thresholds, model choice and role rules were proposed at that point. See
[architecture and release status](../architecture/README.md) for the code on `main` and current
acceptance gates.

## Product promise

One citizen observation starts an automatic investigation of related information within a declared
source scope. The investigator receives evidence, typed relationships, a partial chronology and a
structured brief. Citizens can add missing evidence; the system updates the same case.

## One end-to-end journey

1. A seeded contributor submits a fictional article URL and context; the API returns a private
   receipt and queues a run without waiting for acquisition to finish.
2. A worker fetches the allowed seed, discovers unseen pages through the configured feed/index and
   permitted links, and records each acquisition decision. No per-page human approval is needed.
3. Lexical retrieval and one evaluated multilingual encoder surface related passages. Explicit
   hyperlinks, exact shared text and semantic candidates remain different relationship types.
4. The workspace presents a machine version: source excerpts, provenance, chronology, findings and
   gaps. Every displayed fact resolves to supporting material. Uncertainty remains visible.
5. A specific missing-evidence request is drafted automatically and published by a steward. A citizen
   contributes the missing source; another run creates a new version and change summary.
6. A reviewer rejects an incorrect relationship; rerunning does not restore the rejected
   interpretation for the same artifacts/method scope. Endorsed text references a frozen version.
7. An authorized human may endorse a bounded assessment. Sensitive/contested outward release needs
   a separate eligible check under an agreed policy. A dispute flags the assessment and blocks its
   export as currently endorsed until resolved.

## Acceptance criteria

- Additional source pages are acquired by the collector rather than pasted manually into a dossier.
- The same acquisition/extraction/analysis path runs against an isolated fictional-source adapter;
  fixture identity, scenario time and actual collection time are explicit.
- A run produces partial useful findings without waiting for human endorsement; failures and stop
  reasons are visible. No fabricated page content or implied exhaustive coverage.
- An observed hyperlink opens its supporting source span; a semantic match is labelled as a
  suggestion and never becomes a causal propagation edge or a coordination finding automatically.
- A denial, old event and ordinary syndication remain usable controls; relevant does not mean agrees.
- An evidence addition and a correction produce traceable updates and safe contributor feedback.
- Duplicate flooding reuses evidence/work without strengthening an assessment; another case can
  still make progress. Unauthorized fetch, role change and endorsement attempts fail server-side.
- The complete journey uses the real frontend, API and database; the cached replay works offline.
- Retrieval and error results are recorded, including an encoder comparison against the lexical
  baseline. A fallback is disclosed and does not count as completing the semantic component.

## Priorities

| Priority | Capability |
|---|---|
| Essential | Safe bounded acquisition, durable runs, evidence/provenance, lexical baseline plus encoder evaluation, typed links, structured brief, contribution receipt/request, updates, correction and endorsement boundary |
| If measured benefit and time | One restricted model planner, generated prose with checked citations, a rights-cleared live adapter, richer graph interaction |
| After the event | Public registration, production hosting/identity operations, federation, notifications, institutional integrations, broader formats |
| Excluded from MVP | Unrestricted social scraping, private groups, automated attribution/truth verdicts, public accusation feed, custom training, agent swarm |

Use a small authored HTML/RSS ecosystem as the reliable demonstration. A live source is an additional
reviewed adapter, not an assumed entitlement or a replacement for replayability. No paid service or
GPU is required. See [corpus requirements](../../data/synthetic/README.md),
[workflow contract](../architecture/investigation-workflow.md) and
[evaluation](../evaluation/README.md).
