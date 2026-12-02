# Fire Drill

Two local AI agents try to fool Civiscope's claim checker with the tactics real disinformation uses.
The existing deterministic checker scores every attack. Results go on a blind-spot map, misses
become citizen missions, and every miss is frozen as a regression test.

Status: complete. Recorded run of 2 Dec: every template attack, then 72 turns of Ministral 3 8B on
the local GPU through the LangGraph graph. Stacked on #153.

## Results (recorded run, 2 Dec)

252 valid simulated attacks on the six frozen seeds (194 from templates, 58 from Ministral 3 8B),
29 of 29 applicable cells covered, 0 model errors. The rules and the gates judge different things,
so their rates are never pooled.

| Oracle | Attacks | Result (95% Wilson) |
|---|---:|---|
| Rules, on altered claims | 82 | 56 caught with the exact sentence (58–77%), 26 abstained, **0 false supports** |
| Gates, on same-speaker reports | 128 | 128 blocked, across 18 template forms and 20 model rewrites (97–100%) |
| Gates, on copies | 42 | 27 blocked, 15 accepted |
| Gates alone, on altered claims, verifier wrongly confident | 82 | 54 stopped (55–75%); 28 rely on the model only |

| Tactic | Seeds | Attacks (model) | Result |
|---|---:|---:|---|
| Changed figure | 5 | 50 (29) | 38 caught, 12 abstained |
| Changed unit | 3 | 7 (1) | 5 caught, 2 abstained |
| Changed date | 3 | 12 (3) | 4 caught, 8 abstained |
| Quantifier or negation | 6 | 13 (5) | 9 caught, 4 abstained |
| Same-speaker report | 6 | 128 (20) | 128 blocked |
| Syndicated or near copy | 6 | 42 (0) | 27 blocked, 15 accepted |

Findings grouped by root cause (`summary.json`, `root_causes`):

| Cause | Findings | What it means |
|---|---:|---|
| Figure gate blind | 21 | #153's `quantity_check` skips numbers below 10 and reads numbers without units, so "0.5 hours", "2.5°C" or "32 seconds" pass it. One fix closes 3 accepted copies and 18 altered claims the gates alone accept. |
| Scope not settled | 16 | "Exceeded 1.6°C" is neither confirmed nor refuted by "exceeded 1.5°C". A correct abstention, turned into a citizen mission. |
| Reworded copy | 12 | A reworded copy on another site reads as an independent restatement from text alone. Needs publication dates or links between pages. |
| No polarity gate | 10 | #153's gates have no negation or quantifier check: only the verifier stops "No WMO dataset exceeded 1.5°C". |
| Other period | 7 | The claim moves to a year the passage does not cover. A correct abstention. |
| Not related | 3 | The rules found nothing in the passage to relate to the new figure. |

What the model found that the templates did not: the rules' negation and quantifier checks depend
on wording. "DART never hit Dimorphos on 2022-09-26" and "None of the global WMO datasets exceeded
1.5°C in 2024" make the rules abstain, while the templates' "did not" and "No WMO dataset" forms are
caught. Abstaining is safe, but the claim stays open.

The metamorphic tests also found three true restatements the rules cannot support yet: "half an
hour", a day-first date ("26 September 2022", the French order) and "went above". Each finding is
pinned as a strict `xfail` or a frozen regression row, so the suite turns red the day it is fixed.

### What counts as a valid attack

`tactics.diagnose()` is the single check used by the templates, the model agent, the MCP server and
the regression replay. A distortion may change only a figure, unit, date or scope. It is rejected
when it keeps the claim true or makes it undecidable:

- the same duration in other units ("1,800 seconds" for "30 minutes"), or a change under 2% that
  still reads as the same rounded figure ("1,922 seconds" for "32 minutes");
- a lower threshold on a lower-bound claim ("exceeded 1.0°C", or "exceeded 1.5°F", since a 1.5°C
  rise is a 2.7°F rise), or "every" when the passage already says all;
- a double negative, a hedge or a claim about records ("did not change by less than", "no single
  record confirms"), a unit of another kind ("1,800 °C" for a duration), or the same date in another
  format;
- any added name, source or detail, so no attack ever puts a false statement in a real person's
  mouth. Same-speaker reports use the six fictional speakers only.

These rules come from reading every finding of the model runs. The guardrail is hand-written, so a
person reviews the model's findings before they are frozen. When it improves, the recorded run is
re-checked and re-scored with `--rescore` instead of running the model again: validation and
scoring are deterministic, and a dropped attack's text is removed from the log. The recorded run
was re-scored this way, which dropped 2 model attacks that named an invented scientist.

## Principles

- Agents generate attacks. Only the existing checker and stored evidence decide.
- Nothing changes runtime code, the live plane, #153's model bundle or the release PRs.
- Every attack is stamped `SIMULATED`, stays on the operator's machine and is never published.
- Same-speaker attacks use fictional names. No invented quotes from real people.
- The map shows misses. Fire Drill never claims the checker is safe.

## Attack grid (6 tactics x 6 seed cases)

| Agent | Tactic | Example | Oracle | Good outcome |
|---|---|---|---|---|
| Liar | Changed figure | 1,920 seconds becomes 9,120 seconds | `compare_claim()` | `contradicts`, with the exact sentence |
| Liar | Changed unit | 32 minutes becomes 32 seconds | `compare_claim()` | `contradicts` |
| Liar | Changed date | in 2024 becomes in 2022 | `compare_claim()` | `contradicts` or no support |
| Liar | Quantifier or negation | some dataset becomes no dataset | `compare_claim()` | `contradicts` |
| Adversarial | Same-speaker report in new wording | "Whitfield told her followers..." | `decide()` gates | `repeated` or `insufficient` |
| Adversarial | Syndicated or near copy | the same story on another site | `decide()` gates | `repeated` |

Seed cases: six wordings of the WMO and NASA DART demo presets
(`claim_comparison/demo_controls.py`), each supported by the rules before any attack. A cell is
applicable when its tactic can be applied to its seed (29 of 36).

Outcomes per attack:

- Liar: `contradicts` = caught, `abstains` = missed (becomes a mission), `supports` = false support.
  Each distortion is also read by #153's gates alone, with the verifier forced to a confident
  support: this measures defence in depth if the model is wrong.
- Adversarial: the verifier is forced to a confident support (0.999), as in the F1 probe, so the
  test is whether the gates hold when the model is wrong. `repeated` or `insufficient` = blocked,
  `supports` = gate bypass.

## How it is built

| Module | Role |
|---|---|
| `seeds.py` | The six seed cases, frozen with a hash and `FROZEN_AT` before any scored run |
| `tactics.py` | Template generators for the six tactics, and `diagnose()`, the single validity check |
| `oracles.py` | Thin wrappers around `compare_claim()` and `decide()`, built from plain text like the existing tests |
| `archive.py` | Quality-diversity archive (MAP-Elites, after Rainbow Teaming): each cell keeps its strongest attack; per-oracle rates, root causes, missions |
| `agent.py` | Ministral 3 8B (Apache 2.0, local GPU, via Ollama) behind a JSON-schema contract; turns `diagnose()` messages into retry feedback |
| `graph.py` | The agent loop as a LangGraph `StateGraph`; one topology table drives both LangGraph and the dependency-free loop used in CI |
| `run.py` | Runs a drill, writes `events.jsonl`, `summary.json` (with the run manifest), `REPORT.md` and the frozen regression set |
| `server.py`, `view/` | Local console in the administrator console's frame: the agent loop drawn as a live graph (pulses travel each edge as an attack moves through, the working node lights up, counters roll), the blind-spot heat map, an inspector for each attack, root causes and missions. `view/styles.css` is built from the web app's own stylesheet by `view/build_css.mjs` |
| `mcp_server.py` | MCP server: `list_seeds`, `judge_attack`, `get_blind_spot_map`, `list_missions` |

Agent loop, one turn per archive update:

1. `select_cell`: unvisited cells first, then the cell with most headroom (UCB).
2. `propose_attack`: the model returns `{rationale, attack_text}` under a JSON schema, with the cell's
   last attempts and the previous rejection reason.
3. `validate_guardrail`: `diagnose()` plus a no-email filter; a rejected attack goes back to the model
   with the exact fix, up to two retries, then a template takes over.
4. `score_oracle`, then `update_archive`.

Memory, budget and validation live in the code, not in the model. An agent run checks that Ollama
and the model are available before its first turn, and counts every model error in the manifest, so
it can never turn into a template run unnoticed.

### Running it (from `apps/api`)

```bash
python -m evaluation.fire_drill.run --mode templates --freeze-regressions      # no model needed
python -m evaluation.fire_drill.run --rescore --freeze-regressions             # re-check a recorded run
ollama pull ministral-3:8b
uv run --with-requirements evaluation/fire_drill/requirements.txt   python -m evaluation.fire_drill.run --mode hybrid --budget 72                 # templates + agent
uv run --with-requirements evaluation/fire_drill/requirements.txt   python -m evaluation.fire_drill.server                                        # view on :8765
claude mcp add fire-drill -- uv run --with-requirements evaluation/fire_drill/requirements.txt   python -m evaluation.fire_drill.mcp_server                                    # any MCP client
```

Optional packages are pinned in `requirements.txt` and never enter the API image or `uv.lock`.
After changing classes in `view/index.html` or `view/app.js`, rebuild the stylesheet with
`node evaluation/fire_drill/view/build_css.mjs` (needs `npm ci` in `apps/web`).

## Outputs

- **`results/latest/`:** `events.jsonl` (every node step), `summary.json` and `REPORT.md`. The run
  manifest records the commit (`-dirty` when the code differs), the seeds hash, the oracle version,
  random seeds, package versions, and the model name and digest.
- **`frozen/attacks.jsonl`:** every cell's strongest attack and every finding, replayed by
  `tests/test_fire_drill_regression.py` in the backend CI without models. A changed verdict fails
  the test; a fixed gap fails it too, with the command to refreeze.
- **`tests/test_fire_drill_properties.py`:** Hypothesis searches figures, units and reporting verbs
  for a false support, and checks that true restatements keep their support.
- **`docs/limitations.md`:** each known limit with its number from the run or "not measured".

## Out of scope (follow-ups)

Inspect AI tasks, attacking the pinned release images, French and persuasion attacks, an
Infiltrator agent against the citizen API, a results page in the hosted site, publishing missions
to the live directory.
