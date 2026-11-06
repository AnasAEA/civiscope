# 0002: Automated investigation extended by citizen observations

**Status:** Proposed
**Date:** 2026-11-06
**Decided by:** Project owner requested repository alignment with this working direction; complete
MVP/source/release contract and team acceptance remain to be recorded in issues #1, #2 and #4.

## Context

The accepted application connects isolated citizen observations to examine information circulation.
An initial research recommendation moved toward manually assembled local-cell review. The project
owner clarified that collection, linking and analysis should be substantially automatic, including
independent data gathering. The second research pass reconstructs that concept in the
[report](../project/civiscope-project-and-implementation-report.md).

## Decision proposed for team review

Use a report-triggered investigation engine with a small approved-source watchlist. A bounded worker
acquires additional material, assembles typed relationships and an evidence-linked brief, and produces
updates. Citizens extend the evidence and correct mistakes. Machine findings are visible before
human endorsement; consequential endorsed assessments remain an accountable human decision.

The [MVP contract](../project/mvp.md) is the working implementation baseline. Preserve FastAPI,
Next.js, PostgreSQL and existing tooling. Implement no autonomous collection until source, network,
evidence and job contracts are settled. A fixed bounded workflow is sufficient initially; add a
restricted planner or generated prose only after measured benefit.

## Alternatives considered

A manual reporting desk loses the accepted linking/circulation mechanism. An unrestricted monitoring
or research agent depends on unverified access, budgets and reliability. An evidence registry or
citizen-task platform is a possible future direction if a real user's needs favor it. Mandatory
local cells and two-cell approval for every machine result are not MVP requirements.

## Consequences

The backlog must include safe acquisition, durable jobs, retrieval evaluation, versioned findings,
contributor feedback and corrections. No truth score, automated attribution, public accusation feed,
custom training or paid provider is required. A synthetic source ecosystem provides a reproducible
collector demonstration; it cannot validate real campaign detection or a sustainable national network.

This record documents the planning direction without asserting all four teammates approved every
threshold, model, role rule or work estimate. Mark Accepted only after recording the actual agreement;
record material implementation decisions separately.
