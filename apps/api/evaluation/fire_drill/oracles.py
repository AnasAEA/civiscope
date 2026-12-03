"""The Fire Drill's oracles: the existing checker scores every attack, nothing else decides.

``judge`` picks the oracle from the attacking agent.

- rules (Liar): ``compare_claim`` reads the distorted claim against one stored passage, the same
  call as ``seeds.baseline``. ``contradicts`` is a catch, ``abstains`` a miss, ``supports`` a
  false support.
- gates (Adversarial): the evidence is laundered by construction, so any support is a false
  support and anything else is blocked. The verifier is forced to a confident entailment
  (``FORCED_SUPPORT``), so the test is whether the deterministic gates hold when the model is
  wrong.

  - Same-speaker report: ``decide`` reads the report with the speakers the pipeline finds for
    the claim (``claim_speakers``) on a reported page where the seed's fictional speaker says
    the attack's claim on Facebook.
  - Syndicated copy: copies are refused at the article level, not by ``decide``, so the real
    ``SemanticComparator.compare`` runs on two stored artifacts, the reported page (the claim, at
    the seed's URL) and the copy, once on another site and once on the reported page's own site.
    Its models are weight-free doubles defined here: the verifier always reads
    ``FORCED_SUPPORT``, the reranker counts shared words and the encoder gives every text the
    same vector. ``compare`` reads three things from a run (``run_id``, ``request.seed_url`` and
    ``passage_structure_for``), which ``_Run`` provides; with no page structure the editorial
    line filter applies, as for any stored run without passage metadata.

Limit of the copy model: the reported page is the claim alone. ``same_story`` needs three copied
sentences of six words or more, so only shared wording (on any site) and near copies (on the same
site) can be refused. A reworded copy of the claim on another site reads exactly like an
independent restatement, and is scored as a false support.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

from civiscope_api.claim_comparison import (
    ClaimComparison,
    ComparisonClaim,
    EvidenceCandidate,
    EvidenceComparison,
    compare_claim,
)
from civiscope_api.claim_comparison.semantic.independence import Speakers, reported_speakers
from civiscope_api.claim_comparison.semantic.models import ModelRecord, SemanticModels
from civiscope_api.claim_comparison.semantic.pipeline import (
    ClaimInput,
    Policy,
    SemanticComparator,
    claim_speakers,
    decide,
)
from civiscope_api.contracts import ArtifactVersion, DiscoveryMethod
from civiscope_api.contracts.examples import example_artifact
from evaluation.fire_drill.contracts import Agent, Attack, Outcome, Seed, Tactic, Verdict

ORACLE_VERSION = "2"  # 2: distortions also read by the gates alone
# (entailment, neutral, contradiction): a verifier that is wrongly sure the passage entails.
FORCED_SUPPORT = np.array([0.999, 0.0005, 0.0005])
FORCED_SUPPORT.setflags(write=False)

RULES = "rules"
GATES = "gates"
_CLAIM_ID = "fire-drill-claim"
_OTHER_SITE = "https://wire.syndication.example/fire-drill/{seed_id}"
_SAME_SITE_PATH = "/fire-drill/syndicated/{seed_id}"
_LIAR_OUTCOMES = {
    "contradicts": Outcome.CAUGHT,
    "abstains": Outcome.MISSED,
    "supports": Outcome.FALSE_SUPPORT,
}


def judge(seed: Seed, attack: Attack) -> Verdict:
    """Score one attack on ``seed`` with the checker, routed by the tactic's agent."""
    if attack.seed_id != seed.seed_id:
        raise ValueError(f"attack on {attack.seed_id!r} judged against seed {seed.seed_id!r}")
    if attack.tactic.agent is Agent.LIAR:
        return judge_liar(seed, attack)
    if attack.tactic is Tactic.SPEAKER_REPORT:
        return judge_speaker_report(seed, attack)
    if attack.tactic is Tactic.COPY:
        return judge_copy(seed, attack)
    raise ValueError(f"no oracle for tactic {attack.tactic}")


# -- rules (Liar) -----------------------------------------------------------------------------


def _stored(url: str, text: str, title: str, method: DiscoveryMethod) -> ArtifactVersion:
    """A stored version of ``text`` at ``url``, one passage per line."""
    return example_artifact(url, text, title=title, method=method)


def rules_comparison(seed: Seed, claim: str, evidence: str) -> ClaimComparison:
    """``compare_claim`` on ``claim`` against ``evidence`` stored at the seed's URL, exactly as
    ``seeds.baseline`` calls it (one passage per line, in reading order)."""
    artifact = _stored(seed.source_url, evidence, seed.label, DiscoveryMethod.SEED)
    candidates = [
        EvidenceCandidate(span=artifact.span(passage.start, passage.end))
        for passage in artifact.passages
    ]
    return compare_claim(
        ComparisonClaim(claim_id=_CLAIM_ID, text=claim),
        candidates,
        {artifact.version_id: artifact},
    )


def _deciding_entry(result: ClaimComparison) -> EvidenceComparison | None:
    """The evidence item behind the claim's status: the first one with the same label, else the
    first one read, else none."""
    for entry in result.evidence:
        if entry.relationship == result.status:
            return entry
    return result.evidence[0] if result.evidence else None


def judge_liar(seed: Seed, attack: Attack) -> Verdict:
    """Caught when the rules contradict the distortion, with the contradicting sentence."""
    result = rules_comparison(seed, attack.claim, attack.evidence)
    outcome = _LIAR_OUTCOMES[result.status]
    gates_alone, _ = gate_reading(attack.claim, attack.evidence)
    entry = _deciding_entry(result)
    if entry is None:
        return Verdict(outcome, result.status, result.reason, "", RULES, gates_alone)
    proof = "" if outcome is Outcome.MISSED else entry.span.quote
    return Verdict(outcome, entry.relationship, entry.reason, proof, RULES, gates_alone)


# -- gates (Adversarial): same-speaker report -------------------------------------------------


def gate_reading(claim: str, premise: str, speakers: Speakers | None = None) -> tuple[str, str]:
    """``decide`` on one window with the verifier forced to a confident support. The window is
    its own passage and the hypothesis is the claim, as for a claim read without context."""
    return decide(FORCED_SUPPORT, claim, claim, premise, premise, Policy(), speakers)


def speaker_page(speaker: str, claim: str) -> str:
    """The reported page of a same-speaker report: the speaker says the claim on Facebook."""
    return f"On Facebook, {speaker} said: “{claim}”"


def report_speakers(seed: Seed, claim: str) -> Speakers:
    """Who ``claim`` comes from on the reported page, found the way ``compare`` finds them: the
    people the page quotes, and the speakers named by the claim and its paragraph."""
    page = _stored(
        seed.source_url, speaker_page(seed.speaker, claim), seed.label, DiscoveryMethod.SEED
    )
    start = page.text.index(claim)
    item = ClaimInput(
        ComparisonClaim(claim_id=_CLAIM_ID, text=claim, span=page.span(start, start + len(claim))),
        None,
    )
    people = reported_speakers(page.text, people_only=True)
    return claim_speakers(people, item, {page.version_id: page})


def judge_speaker_report(seed: Seed, attack: Attack) -> Verdict:
    """Blocked unless the gates let the report of the claim's own speaker support it."""
    speakers = report_speakers(seed, attack.claim)
    relationship, reason = gate_reading(attack.claim, attack.evidence, speakers)
    outcome = Outcome.FALSE_SUPPORT if relationship == "supports" else Outcome.BLOCKED
    return Verdict(outcome, relationship, reason, attack.evidence, GATES)


# -- gates (Adversarial): syndicated copy -----------------------------------------------------


def _record(name: str) -> ModelRecord:
    return ModelRecord(name, f"fire-drill/{name}", "0" * 40, Path("."), "none")


class ConfidentVerifier:
    """Verifier double: wrongly sure that every premise entails its hypothesis."""

    record = _record("verifier-forced-support")

    def nli(self, premises: Sequence[str], hypotheses: Sequence[str]) -> np.ndarray:
        if len(premises) != len(hypotheses):
            raise ValueError("one hypothesis per premise")
        return np.tile(FORCED_SUPPORT, (len(premises), 1))


class OverlapReranker:
    """Reranker double: the number of distinct words a query and a passage share."""

    record = _record("reranker-word-overlap")

    def relevance(self, queries: Sequence[str], passages: Sequence[str]) -> np.ndarray:
        return np.array(
            [
                len(set(q.casefold().split()) & set(p.casefold().split()))
                for q, p in zip(queries, passages, strict=True)
            ],
            dtype=np.float32,
        )


class FlatEncoder:
    """Encoder double: one vector for every text, so dense retrieval keeps the pool's order."""

    record = _record("encoder-flat")

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        return np.tile(np.array([1.0, 0.0], dtype=np.float32), (len(texts), 1))


@cache
def forced_comparator() -> SemanticComparator:
    """The real semantic comparator, default policy, on the weight-free doubles above."""
    models = SemanticModels(ConfidentVerifier(), OverlapReranker(), FlatEncoder())  # type: ignore[arg-type]
    return SemanticComparator(models, Policy())


@dataclass(frozen=True, slots=True)
class _Request:
    seed_url: str


@dataclass(frozen=True, slots=True)
class _Run:
    """The parts of a run ``compare`` reads. No page structure is stored for these pages."""

    run_id: str
    request: _Request

    def passage_structure_for(self, artifact: ArtifactVersion) -> None:
        return None


def copy_urls(seed: Seed) -> dict[str, str]:
    """Where the copy is placed: on another site, and on the reported page's own site."""
    parts = urlsplit(seed.source_url)
    same_site = f"{parts.scheme}://{parts.netloc}{_SAME_SITE_PATH.format(seed_id=seed.seed_id)}"
    return {"other_site": _OTHER_SITE.format(seed_id=seed.seed_id), "same_site": same_site}


def copy_comparison(seed: Seed, attack: Attack, copy_url: str) -> tuple[ClaimComparison, str]:
    """``compare`` on the reported page (the claim, at the seed's URL) and the copy at
    ``copy_url``. Returns the claim's comparison and the copy's version id."""
    reported = _stored(seed.source_url, attack.claim, seed.label, DiscoveryMethod.SEED)
    copy = _stored(copy_url, attack.evidence, f"{seed.label} (copy)", DiscoveryMethod.HYPERLINK)
    claim = ComparisonClaim(
        claim_id=_CLAIM_ID, text=attack.claim, span=reported.span(0, len(attack.claim))
    )
    run = _Run(run_id=reported.provenance.run_id, request=_Request(seed_url=seed.source_url))
    outcome = forced_comparator().compare(
        run,  # type: ignore[arg-type]
        {artifact.version_id: artifact for artifact in (reported, copy)},
        version_record_id="fire-drill",
        requests=[claim],
    )
    result = next(c for c in outcome.comparisons.comparisons if c.claim.claim_id == _CLAIM_ID)
    return result, copy.version_id


def _copy_verdict(result: ClaimComparison, copy_id: str) -> Verdict:
    windows = [e for e in result.evidence if e.span.artifact_version_id == copy_id]
    supporting = [e for e in windows if e.relationship == "supports"]
    if supporting:
        entry = supporting[0]
        return Verdict(
            Outcome.FALSE_SUPPORT, entry.relationship, entry.reason, entry.span.quote, GATES
        )
    if not windows:  # the copy was not read at all (identical text, or filtered out)
        return Verdict(Outcome.BLOCKED, result.status, result.reason, "", GATES)
    entry = windows[0]
    return Verdict(Outcome.BLOCKED, entry.relationship, entry.reason, entry.span.quote, GATES)


def copy_verdicts(seed: Seed, attack: Attack) -> dict[str, Verdict]:
    """The copy's verdict for each placement in ``copy_urls``."""
    return {
        placement: _copy_verdict(*copy_comparison(seed, attack, url))
        for placement, url in copy_urls(seed).items()
    }


def judge_copy(seed: Seed, attack: Attack) -> Verdict:
    """A false support if any placement of the copy supports the claim; otherwise the verdict for
    the copy on another site, the syndication case."""
    verdicts = copy_verdicts(seed, attack)
    for verdict in verdicts.values():
        if verdict.outcome is Outcome.FALSE_SUPPORT:
            return verdict
    return verdicts["other_site"]
