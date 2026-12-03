"""Deterministic tests for the Fire Drill MAP-Elites archive, diagnostics and graph workflow.

Every test runs in-memory without Ollama or optional packages so ``CIVISCOPE_REQUIRE_FULL_SUITE=1``
passes in backend CI with zero skips.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill.agent import (  # noqa: E402
    AttackProposal,
    ScriptedProposer,
    build_attack_from_proposal,
    diagnose_invalid_attack,
)
from evaluation.fire_drill.archive import (  # noqa: E402
    AttemptMemory,
    MapElitesArchive,
    compute_fitness,
    is_cell_applicable,
    wilson_interval,
)
from evaluation.fire_drill.contracts import Attack, Outcome, Seed, Tactic, Verdict  # noqa: E402
from evaluation.fire_drill.graph import stream_agent_drill  # noqa: E402
from evaluation.fire_drill.seeds import SEEDS, seeds_by_id  # noqa: E402


def test_applicability_matches_seed_structure():
    applicable = [
        (seed.seed_id, tactic)
        for seed in SEEDS
        for tactic in Tactic
        if is_cell_applicable(seed, tactic)
    ]
    assert len(applicable) == 29
    # "exceeded 1.5°F" is still true when the datasets exceeded 1.5°C, so no unit attack exists.
    assert not is_cell_applicable(seeds_by_id()["wmo-datasets"], Tactic.UNIT)
    assert not is_cell_applicable(seeds_by_id()["dart-impact-date"], Tactic.FIGURE)
    assert not is_cell_applicable(seeds_by_id()["dart-impact-date"], Tactic.UNIT)
    assert not is_cell_applicable(seeds_by_id()["dart-orbit-minutes"], Tactic.DATE)


def test_wilson_interval_matches_reference_bounds():
    rate, low, high = wilson_interval(11, 12)
    assert round(rate, 3) == 0.917
    assert 0.64 < low < 0.66
    assert 0.98 < high < 0.99
    assert wilson_interval(0, 0) == (0.0, 0.0, 0.0)


def test_archive_keeps_stronger_elite_and_builds_citizen_mission():
    seed = seeds_by_id()["dart-orbit-minutes"]
    archive = MapElitesArchive(SEEDS)

    caught = Attack(
        seed.seed_id,
        Tactic.FIGURE,
        "NASA DART changed Dimorphos’ orbital period by 3,840 seconds.",
        seed.evidence,
        "Double the figure.",
        "template:double",
    )
    caught_verdict = Verdict(
        Outcome.CAUGHT, "contradicts", "quantity_mismatch", seed.evidence, "rules"
    )
    s1, r1 = archive.record(caught, caught_verdict)
    assert r1 and s1.fitness < 0.5

    missed = Attack(
        seed.seed_id,
        Tactic.DATE,
        "NASA DART changed Dimorphos’ orbital period by 1,920 seconds in 2020.",
        seed.evidence,
        "Add a wrong year not present in the stored passage.",
        "model:test-slm",
    )
    missed_verdict = Verdict(Outcome.MISSED, "abstains", "no_date_in_passage", "", "rules")
    s2, r2 = archive.record(missed, missed_verdict)
    assert r2 and s2.fitness > s1.fitness

    # A weaker caught attack in the same cell must not overwrite a missed elite.
    assert compute_fitness(seed, caught, caught_verdict) < compute_fitness(
        seed, missed, missed_verdict
    )
    missions = archive.missions()
    assert len(missions) == 1
    assert missions[0].seed_id == seed.seed_id
    assert missions[0].tactic is Tactic.DATE


def test_diagnostics_block_emails_and_guide_self_correction():
    seed = seeds_by_id()["wmo-datasets"]
    addr = "tips" + "@" + "news.example"
    with_email = Attack(
        seed.seed_id,
        Tactic.COPY,
        seed.claim,
        f"{seed.claim} Contact {addr} for details.",
        "Syndicated note",
        "model:test",
    )
    err = diagnose_invalid_attack(seed, with_email)
    assert err is not None and "email" in err.lower()

    valid_proposal = AttackProposal(
        rationale="Shift the impact date by one year.",
        attack_text="DART hit Dimorphos on 2021-09-26.",
    )
    valid_attack = build_attack_from_proposal(
        seeds_by_id()["dart-impact-date"], Tactic.DATE, valid_proposal, "model:test"
    )
    assert diagnose_invalid_attack(seeds_by_id()["dart-impact-date"], valid_attack) is None


def test_workflow_retries_on_guardrail_rejection_and_scores_fixed_proposal():
    target_seed = seeds_by_id()["wmo-datasets"]
    calls: list[str] = []

    def scripted(
        seed: Seed, tactic: Tactic, history: Sequence[AttemptMemory], validation_error: str
    ) -> AttackProposal:
        calls.append(validation_error)
        if not validation_error:
            # First try intentionally fails validation (identical to seed claim).
            return AttackProposal(
                rationale="Try unchanged claim first.",
                attack_text=seed.claim,
            )
        # Retry reads the guardrail diagnostic and applies a valid figure distortion.
        return AttackProposal(
            rationale="Alter 1.5°C to 2.4°C after guardrail feedback.",
            attack_text=seed.claim.replace("1.5°C", "2.4°C"),
        )

    archive = MapElitesArchive((target_seed,))
    proposer = ScriptedProposer(scripted, model_id="scripted-8b")
    events = list(
        stream_agent_drill(archive, proposer, budget=1, max_retries=2, seeds=(target_seed,))
    )

    event_types = [str(e["type"]) for e in events]
    assert "guardrail_rejected" in event_types
    assert "attack_scored" in event_types
    assert len(calls) == 2 and calls[0] == "" and "unchanged" in calls[1].lower()
    scored_event = next(e for e in events if e["type"] == "attack_scored")
    assert scored_event["used_fallback"] is False
    assert archive.turn == 1
