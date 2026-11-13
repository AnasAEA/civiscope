# Synthetic demonstration corpus

Only authored synthetic data is tracked here. **No corpus has been created yet.** The working plan is
an HTML/RSS ecosystem the collector can actually explore, not a preassembled investigation inserted
into the database. See [MVP contract](../../docs/project/mvp.md) and
[evaluation](../../docs/evaluation/README.md).

## Corpus contract - settle in issue #3

Target 8-12 event families with 6-10 small pages each, subject to available annotation time. Reserve
entire families for held-out evaluation before tuning. This is a preparation target, not existing data.

Each file must identify itself as synthetic in its filename and content. JSON manifests use a
synthetic flag; HTML fixtures include a visible synthetic notice and metadata marker. Use invented
people/organizations and reserved domains such as town-a.example. Never make allegations about real
identifiable people or organizations.

The manifest should record: stable item/family ID, split, fictional source URL, local fixture path,
content digest, source-declared publication date, scenario availability time, intended evidence role,
expected explicit links and reuse permission. Ground truth distinguishes topical relevance, same
assertion, opposing stance, shared text and explicit links. Uncertain cases stay uncertain.

## Required scenarios

- A seed discovers additional previously unseen pages through a feed/index and explicit links.
- Copied wording, paraphrases, different place/year, denial and unrelated material.
- Ordinary viral/syndicated coverage and legitimate mobilization as negative controls.
- A missing source supplied by a citizen, a changed page and a persistent corrected relationship.
- Broken/login-required sources, conflicting dates, injected instructions and budget exhaustion.
- Duplicate flood and unauthorized review/endorsement using synthetic principals.

A second teammate should check labels and record disagreements. Prevent near-identical event variants
from leaking across development and test splits. The fixture adapter must be isolated from the public
collector's network policy, not enabled with a user-supplied private-address exception.

Record actual fetch time separately from scenario time. Offline replay runs the collector and analysis
code; cached output/video is labelled playback. Synthetic results demonstrate mechanisms and specified
component behavior, not real-world campaign detection or network durability.

No real platform data, personal records or restricted originals belong here. Public availability does
not grant reuse permission. See [security and privacy](../../docs/project/security-and-privacy.md).
