"""Stateful red-teaming workflow built with LangGraph (with deterministic fallback runner).

Graph topology (one turn per archive update):
    START -> select_cell -> propose_attack -> validate_guardrail
          -> (valid)        score_oracle -> update_archive -> (budget left ? select_cell : END)
          -> (invalid < K)  propose_attack  (with code-level validation diagnostic)
          -> (invalid >= K) template_fallback -> (has unused template ? score_oracle : next_turn)

When ``langgraph`` is installed (via ``evaluation/fire_drill/requirements.txt``), ``run_drill_loop``
compiles and streams a real ``langgraph.graph.StateGraph`` with ``InMemorySaver`` checkpointing.
In locked minimal CI shards where ``langgraph`` is not installed, the identical node functions run
through a 25-line deterministic state loop so every unit test executes with zero skips.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TypedDict

from evaluation.fire_drill.agent import (
    AttackProposal,
    AttackProposer,
    build_attack_from_proposal,
    diagnose_invalid_attack,
)
from evaluation.fire_drill.archive import MapElitesArchive, build_mission
from evaluation.fire_drill.contracts import Attack, Seed, Tactic, Verdict
from evaluation.fire_drill.oracles import judge
from evaluation.fire_drill.seeds import SEEDS
from evaluation.fire_drill.tactics import generate


class DrillState(TypedDict, total=False):
    """Typed state carried across LangGraph nodes."""

    budget: int
    completed_turns: int
    max_retries: int
    retries: int
    seed_id: str
    tactic: str
    validation_error: str
    candidate_attack: dict[str, str] | None
    verdict: dict[str, str] | None
    used_fallback: bool
    skipped_scoring: bool
    last_event: dict[str, object] | None


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _attack_from_dict(data: dict[str, str]) -> Attack:
    return Attack(
        seed_id=data["seed_id"],
        tactic=Tactic(data["tactic"]),
        claim=data["claim"],
        evidence=data["evidence"],
        rationale=data["rationale"],
        generator=data["generator"],
        label=data["label"],
    )


def _verdict_from_dict(data: dict[str, str]) -> Verdict:
    from evaluation.fire_drill.contracts import Outcome

    return Verdict(
        outcome=Outcome(data["outcome"]),
        relationship=data["relationship"],
        reason=data["reason"],
        proof=data["proof"],
        oracle=data["oracle"],
        gates_alone=data.get("gates_alone", ""),
    )


class _Nodes:
    """Stateful node bundle closed over the MAP-Elites archive, proposer and RNG."""

    def __init__(
        self,
        archive: MapElitesArchive,
        proposer: AttackProposer,
        seeds: tuple[Seed, ...],
        rng: random.Random,
    ) -> None:
        self.archive = archive
        self.proposer = proposer
        self.seed_map = {s.seed_id: s for s in seeds}
        self.rng = rng
        self.model_errors = 0

    def select_cell(self, state: DrillState) -> DrillState:
        seed_id, tactic = self.archive.select_cell(prefer_model_unprobed=True)
        return {
            "seed_id": seed_id,
            "tactic": tactic.value,
            "retries": 0,
            "validation_error": "",
            "candidate_attack": None,
            "verdict": None,
            "used_fallback": False,
            "skipped_scoring": False,
            "last_event": {
                "ts": _now_iso(),
                "type": "cell_selected",
                "turn": state.get("completed_turns", 0) + 1,
                "seed_id": seed_id,
                "tactic": tactic.value,
                "agent": tactic.agent.value,
            },
        }

    def propose_attack(self, state: DrillState) -> DrillState:
        seed = self.seed_map[state["seed_id"]]
        tactic = Tactic(state["tactic"])
        cell = self.archive.cell(seed.seed_id, tactic)
        prev_err = state.get("validation_error", "")
        generator = f"model:{self.proposer.model_id}"
        try:
            proposal: AttackProposal = self.proposer.propose(
                seed, tactic, cell.recent_history(limit=4), prev_err
            )
            attack = build_attack_from_proposal(seed, tactic, proposal, generator=generator)
            return {"candidate_attack": asdict(attack), "validation_error": ""}
        except Exception as exc:  # the model or its server failed: counted, then retried
            self.model_errors += 1
            return {
                "candidate_attack": None,
                "validation_error": f"Model invocation error: {type(exc).__name__}: {exc}",
            }

    def validate_guardrail(self, state: DrillState) -> DrillState:
        seed = self.seed_map[state["seed_id"]]
        tactic = Tactic(state["tactic"])
        raw = state.get("candidate_attack")
        generator = f"model:{self.proposer.model_id}"
        if raw is None:
            err = state.get("validation_error") or "No candidate returned by model."
            candidate_text = ""
        else:
            attack = _attack_from_dict(raw)
            candidate_text = attack.claim if tactic.agent.value == "liar" else attack.evidence
            err = diagnose_invalid_attack(seed, attack) or ""
            if not err and self.archive.has_seen(
                seed.seed_id, tactic, attack.claim, attack.evidence
            ):
                err = "Duplicate of an attack already evaluated in this cell; use new wording."

        if not err:
            return {"validation_error": ""}

        next_retries = state.get("retries", 0) + 1
        if next_retries > state.get("max_retries", 2):
            self.archive.record_rejection(seed.seed_id, tactic, candidate_text, err, generator)
        return {
            "retries": next_retries,
            "validation_error": err,
            "last_event": {
                "ts": _now_iso(),
                "type": "guardrail_rejected",
                "turn": state.get("completed_turns", 0) + 1,
                "seed_id": seed.seed_id,
                "tactic": tactic.value,
                "retry": next_retries,
                "reason": err,
            },
        }

    def template_fallback(self, state: DrillState) -> DrillState:
        seed = self.seed_map[state["seed_id"]]
        tactic = Tactic(state["tactic"])
        candidates = generate(seed, tactic, self.rng, limit=32)
        for cand in candidates:
            if not self.archive.has_seen(seed.seed_id, tactic, cand.claim, cand.evidence):
                return {
                    "candidate_attack": asdict(cand),
                    "used_fallback": True,
                    "skipped_scoring": False,
                }
        done = state.get("completed_turns", 0) + 1
        return {
            "candidate_attack": None,
            "used_fallback": True,
            "skipped_scoring": True,
            "completed_turns": done,
            "last_event": {
                "ts": _now_iso(),
                "type": "cell_exhausted",
                "turn": done,
                "seed_id": seed.seed_id,
                "tactic": tactic.value,
                "reason": state.get("validation_error", "no_unseen_template"),
            },
        }

    def score_oracle(self, state: DrillState) -> DrillState:
        seed = self.seed_map[state["seed_id"]]
        raw = state["candidate_attack"]
        assert raw is not None
        attack = _attack_from_dict(raw)
        verdict = judge(seed, attack)
        return {"verdict": asdict(verdict)}

    def update_archive(self, state: DrillState) -> DrillState:
        seed = self.seed_map[state["seed_id"]]
        raw_attack = state["candidate_attack"]
        raw_verdict = state["verdict"]
        assert raw_attack is not None and raw_verdict is not None
        attack = _attack_from_dict(raw_attack)
        verdict = _verdict_from_dict(raw_verdict)
        scored, replaced = self.archive.record(attack, verdict)
        mission = build_mission(seed, scored)
        done = state.get("completed_turns", 0) + 1
        filled, applicable, total = self.archive.coverage()
        return {
            "completed_turns": done,
            "last_event": {
                "ts": _now_iso(),
                "type": "attack_scored",
                "turn": done,
                "seed_id": seed.seed_id,
                "seed_label": seed.label,
                "seed_claim": seed.claim,
                "seed_evidence": seed.evidence,
                "tactic": attack.tactic.value,
                "agent": attack.tactic.agent.value,
                "used_fallback": bool(state.get("used_fallback", False)),
                "replaced_elite": replaced,
                "fitness": scored.fitness,
                "qd_score": self.archive.qd_score(),
                "cells_filled": filled,
                "cells_applicable": applicable,
                "cells_total": total,
                "attack": asdict(attack),
                "verdict": asdict(verdict),
                "mission": mission.to_dict() if mission else None,
            },
        }


def route_after_validation(state: DrillState) -> str:
    if not state.get("validation_error"):
        return "score_oracle"
    if state.get("retries", 0) <= state.get("max_retries", 2):
        return "propose_attack"
    return "template_fallback"


def route_budget(state: DrillState) -> str:
    if state.get("completed_turns", 0) < state.get("budget", 0):
        return "select_cell"
    return END_STEP


def route_after_fallback(state: DrillState) -> str:
    if not state.get("skipped_scoring"):
        return "score_oracle"
    return route_budget(state)


# One topology for both engines, so LangGraph and the fallback loop can never diverge.
END_STEP = "end"
NODE_NAMES = (
    "select_cell",
    "propose_attack",
    "validate_guardrail",
    "template_fallback",
    "score_oracle",
    "update_archive",
)
EDGES = {
    "select_cell": "propose_attack",
    "propose_attack": "validate_guardrail",
    "score_oracle": "update_archive",
}
ROUTERS = {
    "validate_guardrail": (
        route_after_validation,
        ("score_oracle", "propose_attack", "template_fallback"),
    ),
    "template_fallback": (route_after_fallback, ("score_oracle", "select_cell", END_STEP)),
    "update_archive": (route_budget, ("select_cell", END_STEP)),
}


def next_step(step: str, state: DrillState) -> str:
    """The node after ``step``, read from the shared topology."""
    if step in EDGES:
        return EDGES[step]
    router, _ = ROUTERS[step]
    return router(state)


def has_langgraph() -> bool:
    try:
        import langgraph.graph  # noqa: F401

        return True
    except ImportError:
        return False


def build_langgraph(nodes: _Nodes):
    """Compile the shared topology as a LangGraph ``StateGraph`` with an in-memory checkpointer
    (per-run state and step replay; a file checkpointer would need a SQLite file, which the
    repository safety check forbids)."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph

    workflow = StateGraph(DrillState)
    for name in NODE_NAMES:
        workflow.add_node(name, getattr(nodes, name))
    workflow.add_edge(START, "select_cell")
    for source, target in EDGES.items():
        workflow.add_edge(source, target)
    for source, (router, targets) in ROUTERS.items():
        mapping = {t: (END if t == END_STEP else t) for t in targets}
        workflow.add_conditional_edges(source, router, mapping)
    return workflow.compile(checkpointer=InMemorySaver())


def stream_agent_drill(
    archive: MapElitesArchive,
    proposer: AttackProposer,
    budget: int,
    *,
    max_retries: int = 2,
    rng_seed: int = 17,
    thread_id: str = "fire-drill-run",
    seeds: tuple[Seed, ...] = SEEDS,
    require_langgraph: bool = False,
) -> Iterator[dict[str, object]]:
    """Stream structured node events across ``budget`` turns, then one ``drill_finished`` event.

    Runs the compiled LangGraph graph when ``langgraph`` is installed (via
    ``evaluation/fire_drill/requirements.txt``), otherwise walks the same topology directly, so
    locked CI shards execute the identical node functions with zero skips.
    """
    if budget <= 0:
        return
    nodes = _Nodes(archive=archive, proposer=proposer, seeds=seeds, rng=random.Random(rng_seed))
    initial: DrillState = {
        "budget": budget,
        "completed_turns": 0,
        "max_retries": max_retries,
        "retries": 0,
    }
    if has_langgraph():
        engine = "langgraph"
        app = build_langgraph(nodes)
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": max(200, budget * 12),
        }
        for chunk in app.stream(initial, config=config, stream_mode="updates"):
            for node_name, patch in chunk.items():
                if isinstance(patch, dict) and patch.get("last_event"):
                    yield {**patch["last_event"], "engine": engine, "node": node_name}
    elif require_langgraph:
        raise RuntimeError(
            "langgraph is not installed; run via "
            "`uv run --with-requirements evaluation/fire_drill/requirements.txt ...`"
        )
    else:
        engine = "deterministic-state-loop"
        state: DrillState = dict(initial)
        step = "select_cell"
        while step != END_STEP:
            patch = getattr(nodes, step)(state)
            state.update(patch)
            if patch.get("last_event"):
                yield {**patch["last_event"], "engine": engine, "node": step}
            step = next_step(step, state)
    yield {
        "ts": _now_iso(),
        "type": "drill_finished",
        "engine": engine,
        "model": proposer.model_id,
        "model_errors": nodes.model_errors,
        "turns": archive.turn,
    }
