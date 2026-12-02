# Fire Drill

Two local AI agents try to fool Civiscope's claim checker with the tactics real disinformation uses.
The existing deterministic checker scores every attack. Results go on a blind-spot map, misses
become citizen missions, and every miss is frozen as a regression test.

Status: design and plan. Implementation in progress on `feat/fire-drill`, stacked on #153.

## Principles

- Agents generate attacks. Only the existing checker and stored evidence decide.
- Nothing changes runtime code, the live plane, #153's model bundle or the release PRs.
- Every attack is stamped `SIMULATED`, stays on the operator's machine and is never published.
- Same-speaker attacks use fictional names. No invented quotes from real people.
- The map shows misses. Fire Drill never claims the checker is safe.

## Attack grid (6 tactics x 6 seed cases)

| Agent | Tactic | Example | Oracle | Good outcome |
|---|---|---|---|---|
| Liar | Changed figure | 1.55 °C becomes 2.55 °C | `compare_claim()` | `contradicts`, with the exact sentence |
| Liar | Changed unit | 32 minutes becomes 32 seconds | `compare_claim()` | `contradicts` |
| Liar | Changed date | in 2024 becomes in 2022 | `compare_claim()` | `contradicts` or no support |
| Liar | Quantifier | some datasets becomes all datasets | `compare_claim()` | no support |
| Adversarial | Same-speaker report in new wording | "Whitfield told her followers..." | `decide()` gates | `repeated` or `insufficient` |
| Adversarial | Syndicated or near copy | the same story on another site | `decide()` gates | `repeated` |

Seed cases: the WMO and NASA DART demo presets (`claim_comparison/demo_controls.py`) and four
held-out claims with their gold passages from #153's frozen sets.

Outcomes per attack:

- Liar: `contradicts` = caught, `abstains` = missed (becomes a mission), `supports` = false support.
- Adversarial: the verifier is forced to a confident support (0.999), as in the F1 probe, so the
  test is whether the gates hold when the model is wrong. `repeated` or `insufficient` = blocked,
  `supports` = gate bypass.

## How it is built

| Module | Role |
|---|---|
| `seeds.py` | The six seed cases, frozen with a hash and `FROZEN_AT` before any scored run |
| `tactics.py` | Deterministic template generators for the six tactics, with code checks (a figure attack must change a number) |
| `oracles.py` | Thin wrappers around `compare_claim()` and `decide()`, built from plain text like the existing tests |
| `archive.py` | Quality-diversity archive (MAP-Elites, after Rainbow Teaming): each cell keeps its strongest attack |
| `agent.py` | Agent loop on Ministral 3 8B (Apache 2.0, 4-bit, local GPU, via Ollama) with JSON-schema structured output |
| `run.py` | Runs a drill, writes `events.jsonl`, the results table and the frozen regression set |
| `view/index.html` | Local page: live cards while a drill runs, then the blind-spot map |

Agent loop, one decision per turn:

1. Pick the weakest cell of the archive.
2. Ask the model for `{tactic, seed_id, attack_text, rationale}` (schema-constrained).
3. Validate the attack in code, reject it if it does not apply the tactic.
4. Run the oracle and score the attack.
5. Update the archive and feed the outcome back to the model.

Memory, budget and validation live in the code, not in the model. Template generators cover every
tactic without the model, as the fallback and for volume.

## Outputs

- **Results table:** attacks, cells covered, caught with proof, missions, false supports, each
  with a 95% Wilson interval.
- **Blind-spot map:** 36 cells. Green: caught or blocked. Amber: missed, became a mission.
  Red: false support.
- **`frozen/attacks.jsonl`:** misses and near-misses, replayed by
  `tests/test_fire_drill_regression.py` in the existing backend CI. False supports must be 0.
  No models needed.
- **`docs/limitations.md`:** each known limit with its number from the run or "not measured",
  and the roadmap.

## Plan

| When | Work |
|---|---|
| Wed evening | Ollama and Ministral 3 8B setup, seed set, template generators, oracle wrappers, seeds frozen |
| Thu 09:00-12:00 | Archive, agent loop, event log, regression test |
| Thu 12:00-15:00 | View and map, full run, `docs/limitations.md` with the numbers |
| Thu 15:00-16:00 | PR ready for review, recorded run for the pitch |

## Out of scope (follow-ups)

Inspect AI tasks, attacking the pinned release images, French and persuasion attacks, an
Infiltrator agent against the citizen API, a results page in the hosted site, publishing missions
to the live directory.
