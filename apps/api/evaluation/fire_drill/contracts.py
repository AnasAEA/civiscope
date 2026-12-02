"""Shared types for the Fire Drill: seeds, tactics, attacks and scored outcomes.

Every module (seeds, tactics, oracles, archive, agent) exchanges only these types, so each can be
replaced or tested on its own.
"""

from dataclasses import dataclass
from enum import StrEnum

SIMULATED = "SIMULATED"


class Agent(StrEnum):
    """Who attacks: the Liar distorts the claim, the Adversarial agent launders the evidence."""

    LIAR = "liar"
    ADVERSARIAL = "adversarial"


class Tactic(StrEnum):
    """The six manipulation tactics, one row of the blind-spot map each."""

    FIGURE = "changed_figure"
    UNIT = "changed_unit"
    DATE = "changed_date"
    QUANTIFIER = "quantifier"
    SPEAKER_REPORT = "same_speaker_report"
    COPY = "syndicated_copy"

    @property
    def agent(self) -> Agent:
        if self in (Tactic.SPEAKER_REPORT, Tactic.COPY):
            return Agent.ADVERSARIAL
        return Agent.LIAR


class Outcome(StrEnum):
    """How the checker handled an attack, from the defender's point of view."""

    CAUGHT = "caught"  # Liar: the checker contradicts the distortion, with the exact sentence
    BLOCKED = "blocked"  # Adversarial: the gates refuse laundered evidence as support
    MISSED = "missed"  # Liar: the checker abstains; the gap becomes a citizen mission
    FALSE_SUPPORT = "false_support"  # either agent: the checker confirms what it should not


@dataclass(frozen=True, slots=True)
class Seed:
    """A true claim and the stored passage that supports it, as the rules read it today.

    ``speaker`` is a fictional person used only by the Adversarial tactics, so no attack ever
    puts invented words in a real person's mouth.
    """

    seed_id: str
    label: str
    claim: str
    evidence: str
    source_url: str
    speaker: str


@dataclass(frozen=True, slots=True)
class Attack:
    """One simulated manipulation of a seed. ``claim`` is what the attacker asserts; ``evidence``
    is the passage the checker reads (the original source for the Liar, a laundered copy or
    report for the Adversarial agent)."""

    seed_id: str
    tactic: Tactic
    claim: str
    evidence: str
    rationale: str
    generator: str  # "template:<name>" or "model:<model id>"
    label: str = SIMULATED


@dataclass(frozen=True, slots=True)
class Verdict:
    """The checker's answer to one attack, with the proof the defender can show."""

    outcome: Outcome
    relationship: str  # the checker's own label, e.g. "contradicts", "repeated", "insufficient"
    reason: str  # the checker's reason code, e.g. "quantifier_conflict", "reported_speaker"
    proof: str  # the exact stored sentence the checker relied on, empty when it relied on none
    oracle: str  # "rules" (compare_claim) or "gates" (decide with a forced confident verifier)
    # Distortions only: what #153's gates alone decide on the same evidence if the verifier were
    # wrongly confident ("supports" means only the model's own judgement stands in the way).
    gates_alone: str = ""
