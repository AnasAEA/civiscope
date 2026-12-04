# Question-focused findings replay

We froze the question at admission, passed a closed set of focus codes to collection, and sent the original wording only to the private analyzer. A contribution reuses the frozen question. The sidecar carries the opaque question reference and the exact machine and publication version IDs. Its passages are code-point ranges on saved artifact versions. The existing claim comparison continues to use the original comparison inputs and language guard.

The collector uses Tavily with up to two queries. It derives names and dates from the public seed and combines them with bilingual category and measure cues. It admits search results before the seed's links fill the origin budget. Provider text is used for ranking and discarded from the saved trace. The analyzer checks scope before multilingual E5 ranks the saved passages. Covered shapes include published award results, CPI and temperature measures, and records of a launch or reopening. An unresolved supported question exposes one scoped request through the existing contribution route. Technical failures stay in the acquisition trace.

## Replay results

| Case | Result |
| --- | --- |
| Saved CAF V1 | No direct passage. The focused view returned one request for the official result instead of the 28 requests in the published bundle. |
| CAF, live search with English and French questions | Both automatic runs stored CAF's official result and cited the men’s club result for Mamelodi Sundowns. Each used two provider requests, five fetch attempts and zero retries. Collection took 4.94 s and 4.95 s. Both had zero actionable requests. |
| CAF, French original | Both question languages selected the exact French result with its preceding named subject. The shortlist-only runs were partial and each asked for the official result. |
| US CPI, live search | The saved result gave the October monthly headline 0.4%, with core 0.3% in the same quote. The collector could not store the linked BLS page under its robots policy. The direct answer came from a collected secondary page. Two queries, five fetches, zero retries and 5.73 s collection. |
| Other originals | All four question and source language combinations worked for the paired WMO temperature, Statistics Canada CPI and ESA launch pages. Both question languages returned the French Notre-Dame reopening passage. |

Across 30 replays, the first answer-bearing passage was relevant in all 20 direct-answer cases. The other ten cases yielded four partial and six insufficient results. No case produced an incorrect decisive result in the final run. Nine cases produced one useful request and the unrelated question produced none. The evaluator checked every returned quote against its saved artifact and offsets. Cold local subprocess runs with the existing semantic comparisons enabled took 5.10–6.69 s end to end across the two CAF runs and CPI. These are small, scoped probes. Unseen question wording, ambiguous source layouts and untested publishers still need wider coverage.

Earlier runs found two errors worth retaining in the regressions. French headline CPI was confused with the change in gasoline prices. A question in a publisher's headline about a missing annual CPI rate made the monthly figure look annual. The final replay rejects both. Matched synthetic tests also cover competing entities, a different year or category, nominees, missing factual context, a direct conflict, and a contribution that turns an open question into a direct result without changing V1.

## Requests and provenance (question evidence rules 2)

A context passage no longer closes the question's request. The request keeps the stable ID of the reported page's corroboration request, so a contribution made against an earlier version still lands on it. It stays open until a direct answer exists, and direct answers are off, so for now it stays open. When a contribution is shown as context in the next version, the comparison says `candidate_received`, not `withdrawn`.

What changes from one version to the next is the wording. R2's scope check already says why a shown passage only partly fits the question. When every shown passage leaves the same part open, the request names that part:

| Need | When | What the request asks for |
| --- | --- | --- |
| No passage | Retrieval found nothing | A source that answers the question directly |
| Outcome | Every passage is a nomination, a forecast or a "could" or "would" statement | The official outcome |
| Period | No passage states the year, month or period asked about | G2's "same subject and period" sentence |
| Names | No passage, with its page title and heading, mentions every name in the question | A source that mentions every name |
| Unchecked | The passages cover every part these checks can see | The original record, without sending saved pages again |
| Unavailable | Retrieval did not run | A direct source, without sending saved pages again |

Every sentence is fixed. The question's own words never go into a request, because a public bundle must not reveal a question whose owner later changes the public wording. The request cites the passages already shown (`related_passage`), so a contributor can see what is saved. The deployed reader doesn't map the new sentences to its locale switch yet, so they show in the question's language.

`question_findings` keeps method version `"1"` because the deployed reader rejects any other. So a bundle with a question also carries `question_retrieval`: a `method` named `civiscope-question-retrieval` with version `2-` followed by a hash of the retrieval and request modules and the model bundle fingerprint, the two stages, the fingerprint and the request rules. The gateway copies the method into each published version's record as `question_retrieval_method`. Bundles without the record come from G2's retrieval (generation 1, up to `4ac0b1f`). Without a question, the bundle and the version record are unchanged.

## Run the replay

From `apps/api`, use the existing pinned analyzer model directory in `SEMANTIC_MODEL_DIR`. Run `uv run --frozen --extra semantic python evaluation/question_findings_replay.py OUTPUT --baseline CAF_BUNDLE` to score saved captures. Add `--collect` and the existing `TAVILY_API_KEY_FILE` for a fresh local collection. The script saves captures, bundles and `scores.json` in `OUTPUT`. `--baseline` takes the public CAF format-1 bundle or its `run_result` and is needed for the original failure and shortlist controls.

The gateway flag `LIVE_QUESTION_FINDINGS=1` is for rehearsal with a matching collector and a semantic analyzer that already ships the pinned model bundle. The hosted request limits and collector quotas still apply. The model path needs cold timing and a live V1/V2 rehearsal on the deployable image. Check the collector callback origin when staging behind a gateway revision tag. The findings tab can be tested locally with the existing browser suite. The shared site locale hookup belongs with PR #190.
