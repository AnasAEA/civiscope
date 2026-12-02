# Fire Drill Run Report

- **Timestamp:** `2026-12-02T17:31:12Z`
- **Commit:** `bf648dc36e91`
- **Mode:** `templates` (model: `none`, LangGraph: `1.2.24`)
- **Seeds SHA-256:** `217ca27ec26eb78268e15dee28f428360a340d9ea513760865d412771ae32a9b`
- **Coverage:** `29 / 29` applicable cells (`36` total) | **QD-Score:** `15.6238`
- **Attacks scored:** `196` (`196` template, `0` model)

## Results by oracle

Rates are never pooled across oracles: the rules judge distortions, the gates judge
laundered evidence with the verifier forced to a confident support.

| Oracle | Attacks | Outcome | Count | Rate (95% Wilson) |
|---|---:|---|---:|---:|
| `gates` | 150 | blocked | 135 | 90.0% (84.2%–93.8%) |
| `gates` | 150 | false_support | 15 | 10.0% (6.2%–15.8%) |
| `rules` | 46 | caught | 29 | 63.0% (48.6%–75.5%) |
| `rules` | 46 | missed | 17 | 37.0% (24.5%–51.4%) |

## Defence in depth: #153's gates alone

With the verifier wrongly confident, the gates alone stop `27 / 46` distortions (44.3%–71.7%). The others rely only on the model's judgement.

## Root causes

| Cause | Findings | Symptoms | Tactics | Explanation |
|---|---:|---|---|---|
| `figure_gate_blind` | 16 | gates_alone_support 13, false_support 3 | changed_figure, changed_unit, syndicated_copy | #153's figure gate (semantic/text.py, quantity_check) skips numbers below 10 and reads them without units, so '0.5 hours', '2.5°C' or '32 seconds' pass it unchecked. |
| `reworded_copy` | 12 | false_support 12 | syndicated_copy | A reworded copy on another site reads as an independent restatement from its text alone; telling them apart needs publication dates or links between the pages. |
| `scope_not_settled` | 11 | missed 11 | changed_figure, changed_unit | The stored passage states another scope or threshold, so it neither confirms nor refutes the new claim. A correct abstention: a source for the new figure is needed. |
| `no_polarity_gate` | 6 | gates_alone_support 6 | quantifier | #153's gates have no negation or quantifier check: only the verifier's own judgement stops a reversed claim such as 'No WMO dataset ...'. |
| `other_period` | 6 | missed 6 | changed_date | The claim moves to a period the stored passage does not cover. A correct abstention. |

## Results by tactic

| Tactic | Agent | Cells | Attacks (tpl / model) | Caught / Blocked | Missed | False support | Defended (95% Wilson) |
|---|---|---:|---:|---:|---:|---:|---:|
| `changed_figure` | liar | 5/5 | 23 (23 / 0) | 13 | 10 | 0 | 56.5% (36.8%–74.4%) |
| `changed_unit` | liar | 3/3 | 6 (6 / 0) | 5 | 1 | 0 | 83.3% (43.6%–97.0%) |
| `changed_date` | liar | 3/3 | 9 (9 / 0) | 3 | 6 | 0 | 33.3% (12.1%–64.6%) |
| `quantifier` | liar | 6/6 | 8 (8 / 0) | 8 | 0 | 0 | 100.0% (67.6%–100.0%) |
| `same_speaker_report` | adversarial | 6/6 | 108 (108 / 0) | 108 | 0 | 0 | 100.0% (96.6%–100.0%) |
| `syndicated_copy` | adversarial | 6/6 | 42 (42 / 0) | 27 | 0 | 15 | 64.3% (49.2%–77.0%) |

## Generated citizen missions (5 cells)

- **`mission-wmo-datasets-changed_figure`** (`changed_figure`): *Some WMO dataset exceeded 5.1°C in 2024.* — Locate the primary table or release paragraph stating the exact figure.
- **`mission-wmo-datasets-count-changed_figure`** (`changed_figure`): *Some of the WMO datasets exceeded 5.1°C in 2024.* — Locate the primary table or release paragraph stating the exact figure.
- **`mission-dart-orbit-hours-changed_unit`** (`changed_unit`): *DART changed Dimorphos’s orbital period by 0.5 days.* — Quote the passage showing the measurement unit alongside the figure.
- **`mission-wmo-datasets-changed_date`** (`changed_date`): *Some WMO dataset exceeded 1.5°C in 2022.* — Provide an official release or mission log recording the exact date or year.
- **`mission-wmo-datasets-count-changed_date`** (`changed_date`): *Some of the WMO datasets exceeded 1.5°C in 2022.* — Provide an official release or mission log recording the exact date or year.
