# Evaluation approach

**There are no results yet.** No corpus has been chosen, no model selected and no experiment run. This
page sets out what we intend to measure, so that the work is judged honestly later. Do not quote any
number in the pitch unless it comes from a recorded run.

## What we intend to measure (from the application)

1. Grouping quality on annotated examples and counter-examples.
2. Provenance links that are found, missed, or wrongly suggested.
3. Access to the evidence behind each alert, and clear separation of observation, inference and
   conclusion.
4. The effect of duplicates and of a malicious surge on review priority.

Challenge 4 is about a network, so the team should add measures for it during scoping. Candidates:
whether contributors get useful feedback, how long review takes, and whether a captured or biased
reviewer can be detected or limited. The official evaluation criteria are still unknown.

## Negative controls

Cases where Civiscope should **not** suggest manipulation:

- Ordinary viral spread (named in the application).
- Syndicated news: many outlets legitimately publishing the same agency text at the same time.
- Real grassroots mobilisation, with many people sharing the same message because they agree with it.
- Scheduled or automated publishing by a single legitimate organisation.
- Unrelated articles that are similar because they cover the same event.

## Adversarial cases

| Case | Question |
|---|---|
| Mass reporting against a legitimate source | Does priority rise without any change to evidence strength or conclusions? |
| Duplicate flood | Does deduplication hold, and do real reports stay visible? |
| Slow, spread-out reporting campaign | Do rate limits miss it? |
| Fabricated dates or first-seen claims | Is the conflict visible to a reviewer? |
| Text in reported content aimed at an LLM | Does it change the summary, and would a reviewer notice? |
| Biased or captured reviewer | Can the process detect or limit the effect? |

## Rules for reporting results

- Say what the data was, its size, and whether it was synthetic. Results on synthetic scenarios show a
  mechanism works. They don't show real-world performance.
- Report false positives and failures next to successes, including negative results.
- Keep each run reproducible, with its commit and inputs recorded.
- Split labelled data before tuning, and don't report tuned results as held-out results.
- Have someone other than the author of a scenario review its labels where possible.
- Make no claims about real campaigns or identifiable people.
