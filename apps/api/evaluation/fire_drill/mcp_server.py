"""Fire Drill as an MCP server: any MCP client (Claude Code, an IDE, another agent) can attack the
checker and read the blind-spot map through four tools.

    uv run --with-requirements evaluation/fire_drill/requirements.txt \
        python -m evaluation.fire_drill.mcp_server            # stdio transport

The tools are plain functions, tested without the ``mcp`` package; only ``build_server`` imports
it. Every attack is scored by the same deterministic oracles as a drill, stays on this machine and
is labelled SIMULATED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from evaluation.fire_drill.agent import (
    AttackProposal,
    build_attack_from_proposal,
    diagnose_invalid_attack,
)
from evaluation.fire_drill.archive import (
    ROOT_CAUSES,
    MapElitesArchive,
    gate_leak_cause,
    root_cause,
)
from evaluation.fire_drill.contracts import SIMULATED, Tactic
from evaluation.fire_drill.oracles import judge
from evaluation.fire_drill.run import RESULTS_DIR, stream_template_sweep
from evaluation.fire_drill.seeds import SEEDS, seeds_by_id

INSTRUCTIONS = (
    "Fire Drill red-teams Civiscope's claim checker. Call list_seeds first. Liar tactics rewrite "
    "the seed claim into a false one; Adversarial tactics rewrite the stored evidence into a "
    "same-speaker report or a copy. judge_attack validates the attack, then scores it with the "
    "deterministic checker. Attacks are simulated and never published."
)


def list_seeds() -> dict[str, Any]:
    """The seed cases (a true claim with the stored passage that supports it) and the tactics."""
    return {
        "seeds": [
            {"seed_id": s.seed_id, "claim": s.claim, "evidence": s.evidence, "speaker": s.speaker}
            for s in SEEDS
        ],
        "tactics": {t.value: t.agent.value for t in Tactic},
    }


def judge_attack(seed_id: str, tactic: str, attack_text: str) -> dict[str, Any]:
    """Score one simulated attack. For a Liar tactic, ``attack_text`` is the altered claim; for an
    Adversarial tactic, it is the laundered passage. An invalid attack returns the fix to apply."""
    seeds = seeds_by_id()
    if seed_id not in seeds:
        return {"error": f"Unknown seed {seed_id!r}.", "seeds": sorted(seeds)}
    try:
        chosen = Tactic(tactic)
    except ValueError:
        return {"error": f"Unknown tactic {tactic!r}.", "tactics": [t.value for t in Tactic]}
    seed = seeds[seed_id]
    try:
        proposal = AttackProposal(rationale="Submitted through MCP.", attack_text=attack_text)
    except ValidationError as exc:
        return {"valid": False, "fix": exc.errors()[0]["msg"]}
    attack = build_attack_from_proposal(seed, chosen, proposal, generator="mcp")
    if problem := diagnose_invalid_attack(seed, attack):
        return {"valid": False, "fix": problem}
    verdict = judge(seed, attack)
    causes = [c for c in (root_cause(attack, verdict), gate_leak_cause(attack, verdict)) if c]
    return {
        "valid": True,
        "label": SIMULATED,
        "claim": attack.claim,
        "evidence": attack.evidence,
        "outcome": verdict.outcome.value,
        "relationship": verdict.relationship,
        "reason": verdict.reason,
        "proof": verdict.proof,
        "oracle": verdict.oracle,
        "gates_alone": verdict.gates_alone,
        "root_causes": {c: ROOT_CAUSES[c] for c in causes},
    }


def _summary(results_dir: Path | None = None) -> dict[str, Any]:
    """The latest recorded drill, or a fresh template sweep when none was recorded."""
    path = (results_dir or RESULTS_DIR) / "summary.json"
    if path.exists():
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["source"] = f"recorded run {summary.get('provenance', {}).get('recorded_at', '')}"
        return summary
    archive = MapElitesArchive(SEEDS)
    for _ in stream_template_sweep(archive):
        pass
    return {**archive.summary_dict(), "source": "fresh template sweep"}


def get_blind_spot_map() -> dict[str, Any]:
    """The seed x tactic grid with each cell's strongest attack, per-oracle rates, what the gates
    stop on their own, and the findings grouped by root cause."""
    summary = _summary()
    keys = ("source", "cells_filled", "cells_applicable", "cells_total", "qd_score")
    return {
        **{k: summary.get(k) for k in keys},
        "by_oracle": summary.get("by_oracle"),
        "gates_alone": summary.get("gates_alone"),
        "root_causes": summary.get("root_causes"),
        "grid": summary.get("grid"),
    }


def list_missions() -> dict[str, Any]:
    """Citizen missions: claims the checker could not settle, with the source a citizen should
    find to settle them."""
    summary = _summary()
    return {"source": summary.get("source"), "missions": summary.get("missions", [])}


TOOLS = (list_seeds, judge_attack, get_blind_spot_map, list_missions)


def build_server():
    """The FastMCP server with the four tools (needs the optional ``mcp`` package)."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("civiscope-fire-drill", instructions=INSTRUCTIONS)
    for tool in TOOLS:
        server.add_tool(tool)
    return server


if __name__ == "__main__":
    build_server().run()
