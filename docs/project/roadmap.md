# Roadmap and implementation order

Updated November 6, 2026. The working direction is an automated investigation engine extended by
citizen evidence. Detailed acceptance and source/role contracts still need team review; these dates
are internal targets, not organizer requirements. Start with the [MVP](mvp.md),
[workflow contract](../architecture/investigation-workflow.md) and GitHub issues. This page
records the planning baseline. See [architecture and release status](../architecture/README.md)
for current implementation status.

## Milestones

| Milestone | Due | Evidence required |
|---|---|---|
| M1: Scope and acquisition slice | Nov 13 | One circulation question, roles/source policy and fixture/split approved; submission queues durable work and collector retrieves an unseen permitted fixture page |
| Integration checkpoint | Nov 16 | Real browser/API/database path: submit -> collect -> basic machine dossier -> private receipt |
| M2: Complete working loop | Nov 20 | Related-material retrieval evaluated, typed evidence/brief visible without endorsement, citizen addition -> update -> correction; permission boundary exercised |
| M3: Evaluated demo candidate | Nov 27 | Held-out/negative-control results, flood/capture/injection scenarios and offline recovery recorded, including failures |
| M4: Event-ready freeze | Dec 1 | Sanitized submission bundle, restored second-laptop demo, English pitch and labelled playback fallback rehearsed |

The existing numbered GitHub milestones remain in use. Their detailed interpretation is the table
above; no milestone is complete merely because a planning document exists. See
[event information](hackathon.md) for official dates and the unconfirmed detailed rubric.

## Dependency order

1. #1 confirms users and scope; #2 signs off the MVP; #4 freezes evidence/run/version/authority rules.
2. #3 designs the authored source ecosystem and held-out labels. Corpus work can begin in parallel
   with contract review; live-data selection is not a blocker for the fictional demo.
3. Safe acquisition and durable runs implement those contracts. #5 supplies persistence, session/
   object access, submission, receipt and the first real vertical slice.
4. Retrieval evaluates BM25 and one multilingual encoder. Evidence assembly produces typed links,
   chronology and a source-linked machine version. #6 integrates the investigator/contributor UI.
5. Corrections, versioned endorsement and one citizen evidence request complete the loop. #7
   evaluates the engine and workflows; the offline bundle makes runs reproducible.
6. #8 resolves mentor questions early; #9 logistics continues independently; #10 prepares the demo.

## Live workstream index

Existing issue numbers remain stable. Dependencies and acceptance criteria are in the live issue
bodies; no issue is closed or claimed implemented by this alignment.

| Workstream | Issue | Main dependency |
|---|---|---|
| Bounded discovery / safe acquisition | [#14](https://github.com/AnasAEA/civiscope/issues/14) | #3 corpus and #4 policy/evidence contract |
| Durable runs / scheduled refresh | [#15](https://github.com/AnasAEA/civiscope/issues/15) | #5 persistence/intake; integrates #14 |
| Lexical and multilingual retrieval | [#16](https://github.com/AnasAEA/civiscope/issues/16) | #3 split/labels and #4 artifact spans |
| Typed evidence / versioned brief | [#17](https://github.com/AnasAEA/civiscope/issues/17) | #14, #15, #16 |
| Correction / scoped endorsement | [#18](https://github.com/AnasAEA/civiscope/issues/18) | #4, #5 and #17; UI in #6 |
| Offline replay / recovery | [#19](https://github.com/AnasAEA/civiscope/issues/19) | #3, #6, #7 and engine workstreams |

#5 is intentionally the persisted intake/identity/receipt path, so #15 can build on it without a
circular dependency. The integrated autonomous slice combines #5, #14 and #15, then #16/#17 supplies
the useful investigation. An intake-only API is not the completed MVP.

## Capacity and cut gates

The report's 160-hour total envelope, including 28 hours of contingency, is an availability
assumption, not a team commitment. Existing assigned responsibilities remain in [team.md](team.md).
Confirm individual hours before allocating optional work. Keep the integration path staffed rather
than assuming four full-time contributors.

If the Nov 13 acquisition checkpoint slips, drop optional planner/live providers and extra formats.
If Nov 16 slips, stop polish and focus on the baseline engine. If Nov 20 slips, cut generated prose,
additional adapters and rich graph interactions. Preserve real acquisition, inspectable evidence,
updates/corrections and permission boundaries. A model-disabled fallback does not satisfy the planned
semantic component; record the missed criterion explicitly.

No custom training, paid dependency, actor attribution, public accusation feed, unrestricted crawling,
federation or multi-agent orchestration is required. Nov 27 freezes features; Dec 1 is recovery and
rehearsal. Mentors are volunteers; no outreach is sent by repository maintenance work.
