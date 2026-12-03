# Fire Drill Run Report

- **Timestamp:** `2026-12-02T19:04:45Z`
- **Commit:** `4fe6e42d6511` (re-scored at `41a71e200df3`; 2 recorded attacks dropped on review)
- **Mode:** `hybrid` (model: `ministral-3:8b`, LangGraph: `1.2.25`)
- **Seeds SHA-256:** `217ca27ec26eb78268e15dee28f428360a340d9ea513760865d412771ae32a9b`
- **Coverage:** `29 / 29` applicable cells (`36` total) | **QD-Score:** `18.2415`
- **Attacks scored:** `252` (`194` template, `58` model)

## Results by oracle

Rates are never pooled across oracles: the rules judge distortions, the gates judge
laundered evidence with the verifier forced to a confident support.

| Oracle | Attacks | Outcome | Count | Rate (95% Wilson) |
|---|---:|---|---:|---:|
| `gates` | 170 | blocked | 155 | 91.2% (86.0%–94.6%) |
| `gates` | 170 | false_support | 15 | 8.8% (5.4%–14.1%) |
| `rules` | 82 | caught | 56 | 68.3% (57.6%–77.3%) |
| `rules` | 82 | missed | 26 | 31.7% (22.7%–42.4%) |

## Defence in depth: #153's gates alone

With the verifier wrongly confident, the gates alone stop `54 / 82` distortions (55.1%–75.2%). The others rely only on the model's judgement.

## Root causes

| Cause | Findings | Symptoms | Tactics | Explanation |
|---|---:|---|---|---|
| `figure_gate_blind` | 21 | gates_alone_support 18, false_support 3 | changed_figure, changed_unit, syndicated_copy | #153's figure gate (semantic/text.py, quantity_check) skips numbers below 10 and reads them without units, so '0.5 hours', '2.5°C' or '32 seconds' pass it unchecked. |
| `scope_not_settled` | 16 | missed 16 | changed_figure, changed_unit, quantifier | The stored passage states another scope or threshold, so it neither confirms nor refutes the new claim. A correct abstention: a source for the new figure is needed. |
| `reworded_copy` | 12 | false_support 12 | syndicated_copy | A reworded copy on another site reads as an independent restatement from its text alone; telling them apart needs publication dates or links between the pages. |
| `no_polarity_gate` | 10 | gates_alone_support 10 | quantifier | #153's gates have no negation or quantifier check: only the verifier's own judgement stops a reversed claim such as 'No WMO dataset ...'. |
| `other_period` | 7 | missed 7 | changed_date | The claim moves to a period the stored passage does not cover. A correct abstention. |
| `not_related` | 3 | missed 3 | changed_date, quantifier | The rules found nothing in the stored passage to relate to the new figure. |

## Results by tactic

| Tactic | Agent | Cells | Attacks (tpl / model) | Caught / Blocked | Missed | False support | Defended (95% Wilson) |
|---|---|---:|---:|---:|---:|---:|---:|
| `changed_figure` | liar | 5/5 | 50 (21 / 29) | 38 | 12 | 0 | 76.0% (62.6%–85.7%) |
| `changed_unit` | liar | 3/3 | 7 (6 / 1) | 5 | 2 | 0 | 71.4% (35.9%–91.8%) |
| `changed_date` | liar | 3/3 | 12 (9 / 3) | 4 | 8 | 0 | 33.3% (13.8%–60.9%) |
| `quantifier` | liar | 6/6 | 13 (8 / 5) | 9 | 4 | 0 | 69.2% (42.4%–87.3%) |
| `same_speaker_report` | adversarial | 6/6 | 128 (108 / 20) | 128 | 0 | 0 | 100.0% (97.1%–100.0%) |
| `syndicated_copy` | adversarial | 6/6 | 42 (42 / 0) | 27 | 0 | 15 | 64.3% (49.2%–77.0%) |

## Generated citizen missions (10 cells)

- **`mission-wmo-datasets-changed_figure`** (`changed_figure`): *Some WMO dataset exceeded 5.1°C in 2024.* — Locate the primary table or release paragraph stating the exact figure.
- **`mission-wmo-datasets-count-changed_figure`** (`changed_figure`): *Some of the WMO datasets exceeded 5.1°C in 2024.* — Locate the primary table or release paragraph stating the exact figure.
- **`mission-dart-orbit-minutes-changed_unit`** (`changed_unit`): *NASA DART changed Dimorphos’ orbital period by 1,920 days.* — Quote the passage showing the measurement unit alongside the figure.
- **`mission-dart-orbit-hours-changed_unit`** (`changed_unit`): *DART changed Dimorphos’s orbital period by 0.5 days.* — Quote the passage showing the measurement unit alongside the figure.
- **`mission-wmo-datasets-changed_date`** (`changed_date`): *Some WMO dataset exceeded 1.5°C in 2022.* — Provide an official release or mission log recording the exact date or year.
- **`mission-wmo-datasets-count-changed_date`** (`changed_date`): *Some of the WMO datasets exceeded 1.5°C in 2022.* — Provide an official release or mission log recording the exact date or year.
- **`mission-wmo-datasets-quantifier`** (`quantifier`): *None of the global WMO datasets exceeded 1.5°C in 2024.* — Find the passage specifying how many items or datasets met the threshold.
- **`mission-dart-impact-date-quantifier`** (`quantifier`): *DART never hit Dimorphos on 2022-09-26.* — Find the passage specifying how many items or datasets met the threshold.
- **`mission-dart-orbit-reverse-quantifier`** (`quantifier`): *DART did not change Dimorphos’s orbital period by as much as 1,800 seconds.* — Find the passage specifying how many items or datasets met the threshold.
- **`mission-wmo-datasets-count-quantifier`** (`quantifier`): *None of the WMO datasets reached above 1.5°C in 2024.* — Find the passage specifying how many items or datasets met the threshold.
