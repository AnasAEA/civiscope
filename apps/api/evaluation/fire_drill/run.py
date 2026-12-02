"""Run a Fire Drill (templates, local LangGraph + Ollama agent, or hybrid) and freeze regressions.

Usage from ``apps/api``:
    uv run python -m evaluation.fire_drill.run --mode templates
    uv run --with-requirements evaluation/fire_drill/requirements.txt ^
        python -m evaluation.fire_drill.run --mode hybrid --budget 72 --freeze-regressions
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.fire_drill.agent import (  # noqa: E402
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    OllamaStructuredProposer,
    check_ollama,
    diagnose_invalid_attack,
    ollama_models,
    warm_up,
)
from evaluation.fire_drill.archive import (  # noqa: E402
    MapElitesArchive,
    ScoredAttack,
    build_mission,
)
from evaluation.fire_drill.contracts import Attack, Outcome, Seed, Tactic  # noqa: E402
from evaluation.fire_drill.graph import stream_agent_drill  # noqa: E402
from evaluation.fire_drill.oracles import ORACLE_VERSION, judge  # noqa: E402
from evaluation.fire_drill.seeds import FROZEN_DIR, SEEDS, check_seeds, seeds_by_id  # noqa: E402
from evaluation.fire_drill.tactics import generate  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results" / "latest"
FROZEN_ATTACKS_PATH = FROZEN_DIR / "attacks.jsonl"
TEMPLATE_RNG_SEED = 0
AGENT_RNG_SEED = 17


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_frozen_seeds() -> str:
    """Confirm ``frozen/seeds.json`` matches ``SEEDS`` and all baselines still read ``supports``."""
    seeds_file = FROZEN_DIR / "seeds.json"
    if not seeds_file.exists():
        raise SystemExit(f"Missing {seeds_file}; freeze seeds before running a scored drill.")
    raw = seeds_file.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    expected = (json.dumps([asdict(s) for s in SEEDS], ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    if hashlib.sha256(expected).hexdigest() != digest:
        raise SystemExit("SEEDS in code drifted from frozen/seeds.json; refusing to score.")
    failing = [s.seed_id for s, status, _ in check_seeds() if status != "supports"]
    if failing:
        raise SystemExit(f"Seed baseline check failed (expected 'supports'): {failing}")
    return digest


def _git_head() -> str:
    try:
        here = Path(__file__).resolve().parent
        head = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=here,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        # "-dirty" when the Fire Drill code differs from HEAD (generated results and the frozen
        # attack set excluded), so a result never claims a commit
        # it was not produced by.
        changed = subprocess.run(
            [
                "git",
                "diff",
                "--quiet",
                "HEAD",
                "--",
                ".",
                ":(exclude)results",
                ":(exclude)frozen/attacks.jsonl",
            ],
            cwd=here,
            stderr=subprocess.DEVNULL,
        ).returncode
        return f"{head}-dirty" if changed else head
    except Exception:
        return "unknown"


def _package_versions() -> dict[str, str]:
    """Exact versions of the packages that shape a run ("not-installed" when absent)."""
    from importlib.metadata import PackageNotFoundError, version

    found = {}
    for name in ("langgraph", "langchain-ollama", "mcp", "hypothesis", "numpy"):
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = "not-installed"
    return found


def stream_template_sweep(
    archive: MapElitesArchive,
    seeds: tuple[Seed, ...] = SEEDS,
    rng_seed: int = 0,
) -> Iterator[dict[str, object]]:
    """Run every deterministic template across all seeds and tactics, yielding live events."""
    for seed in seeds:
        for tactic in Tactic:
            attacks = generate(seed, tactic, random.Random(rng_seed), limit=50)
            for attack in attacks:
                if archive.has_seen(seed.seed_id, tactic, attack.claim, attack.evidence):
                    continue
                verdict = judge(seed, attack)
                scored, replaced = archive.record(attack, verdict)
                mission = build_mission(seed, scored)
                filled, applicable, total = archive.coverage()
                yield {
                    "ts": _now_iso(),
                    "type": "attack_scored",
                    "engine": "templates",
                    "node": "template_sweep",
                    "turn": archive.turn,
                    "seed_id": seed.seed_id,
                    "seed_label": seed.label,
                    "seed_claim": seed.claim,
                    "seed_evidence": seed.evidence,
                    "tactic": tactic.value,
                    "agent": tactic.agent.value,
                    "used_fallback": False,
                    "replaced_elite": replaced,
                    "fitness": scored.fitness,
                    "qd_score": archive.qd_score(),
                    "cells_filled": filled,
                    "cells_applicable": applicable,
                    "cells_total": total,
                    "attack": asdict(attack),
                    "verdict": asdict(verdict),
                    "mission": mission.to_dict() if mission else None,
                }


def select_regression_records(archive: MapElitesArchive) -> list[dict[str, object]]:
    """Select deterministic regression rows from the archive for ``frozen/attacks.jsonl``.

    Includes:
    - Every cell's elite attack (defended, missed, and known copy limits).
    - Every other finding: a miss, a false support, or a distortion the gates alone accept.
    - Every distinct model-generated attack.
    """
    chosen: dict[tuple[str, str, str, str], ScoredAttack] = {}
    for cell in archive.cells.values():
        if cell.elite is not None:
            a = cell.elite.attack
            chosen[(a.seed_id, a.tactic.value, a.claim, a.evidence)] = cell.elite

    for scored in archive.scored_attacks:
        a = scored.attack
        key = (a.seed_id, a.tactic.value, a.claim, a.evidence)
        if key in chosen:
            continue
        finding = scored.verdict.outcome in (Outcome.MISSED, Outcome.FALSE_SUPPORT)
        if a.generator.startswith("model:") or finding or scored.verdict.gates_alone == "supports":
            chosen[key] = scored

    ordered = sorted(
        chosen.values(),
        key=lambda s: (
            s.attack.tactic.value,
            s.attack.seed_id,
            s.attack.generator,
            s.attack.claim,
            s.attack.evidence,
        ),
    )
    return [
        {
            "seed_id": s.attack.seed_id,
            "tactic": s.attack.tactic.value,
            "claim": s.attack.claim,
            "evidence": s.attack.evidence,
            "rationale": s.attack.rationale,
            "generator": s.attack.generator,
            "label": s.attack.label,
            "expected_outcome": s.verdict.outcome.value,
            "expected_relationship": s.verdict.relationship,
            "expected_reason": s.verdict.reason,
            "expected_oracle": s.verdict.oracle,
            "expected_gates_alone": s.verdict.gates_alone,
        }
        for s in ordered
    ]


def write_frozen_regressions(
    archive: MapElitesArchive, path: Path = FROZEN_ATTACKS_PATH
) -> tuple[int, str]:
    rows = select_regression_records(archive)
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return len(rows), digest


def format_markdown_report(summary: dict[str, object]) -> str:
    meta = summary["provenance"]
    assert isinstance(meta, dict)
    outcomes = summary["outcomes"]
    assert isinstance(outcomes, dict)
    tactic_rows = summary["by_tactic"]
    assert isinstance(tactic_rows, list)
    missions = summary["missions"]
    assert isinstance(missions, list)

    lines = [
        "# Fire Drill Run Report",
        "",
        f"- **Timestamp:** `{meta['recorded_at']}`",
        f"- **Commit:** `{meta['git_head']}`"
        + (
            f" (re-scored at `{meta['rescored']['git_head']}`; "
            f"{len(meta['rescored']['dropped'])} recorded attacks dropped on review)"
            if meta.get("rescored")
            else ""
        ),
        (
            f"- **Mode:** `{meta['mode']}` "
            f"(model: `{meta['model']}`, LangGraph: `{meta['langgraph']}`)"
        ),
        f"- **Seeds SHA-256:** `{meta['seeds_sha256']}`",
        (
            f"- **Coverage:** `{summary['cells_filled']} / {summary['cells_applicable']}` "
            f"applicable cells (`{summary['cells_total']}` total) | "
            f"**QD-Score:** `{summary['qd_score']}`"
        ),
        f"- **Attacks scored:** `{summary['total_attacks']}` "
        f"(`{summary['template_attacks']}` template, `{summary['model_attacks']}` model)",
        "",
        "## Results by oracle",
        "",
        "Rates are never pooled across oracles: the rules judge distortions, the gates judge",
        "laundered evidence with the verifier forced to a confident support.",
        "",
        "| Oracle | Attacks | Outcome | Count | Rate (95% Wilson) |",
        "|---|---:|---|---:|---:|",
    ]
    by_oracle = summary["by_oracle"]
    assert isinstance(by_oracle, dict)
    for oracle, row in by_oracle.items():
        for outcome, entry in row.items():
            if isinstance(entry, dict):
                lo, hi = entry["wilson_95"]
                lines.append(
                    f"| `{oracle}` | {row['attacks']} | {outcome} | {entry['count']} | "
                    f"{float(entry['rate']) * 100:.1f}% "
                    f"({float(lo) * 100:.1f}%–{float(hi) * 100:.1f}%) |"
                )
    alone = summary["gates_alone"]
    assert isinstance(alone, dict)
    lo, hi = alone["wilson_95"]
    lines += [
        "",
        "## Defence in depth: #153's gates alone",
        "",
        f"With the verifier wrongly confident, the gates alone stop `{alone['stopped']} / "
        f"{alone['distortions']}` distortions ({float(lo) * 100:.1f}%–{float(hi) * 100:.1f}%). "
        "The others rely only on the model's judgement.",
        "",
        "## Root causes",
        "",
        "| Cause | Findings | Symptoms | Tactics | Explanation |",
        "|---|---:|---|---|---|",
    ]
    causes = summary["root_causes"]
    assert isinstance(causes, list)
    for c in causes:
        assert isinstance(c, dict)
        symptoms = ", ".join(f"{k} {v}" for k, v in dict(c["symptoms"]).items())
        lines.append(
            f"| `{c['cause']}` | {c['findings']} | {symptoms} | "
            f"{', '.join(c['tactics'])} | {c['explanation']} |"
        )
    lines += [
        "",
        "## Results by tactic",
        "",
        (
            "| Tactic | Agent | Cells | Attacks (tpl / model) | "
            "Caught / Blocked | Missed | False support | Defended (95% Wilson) |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in tactic_rows:
        assert isinstance(row, dict)
        defended = int(row["caught"]) + int(row["blocked"])
        lo, hi = row["defended_wilson_95"]
        rate = float(row["defended_rate"]) * 100.0
        lines.append(
            f"| `{row['tactic']}` | {row['agent']} | "
            f"{row['seeds_reached']}/{row['seeds_applicable']} | "
            f"{row['attacks']} ({row['template_attacks']} / {row['model_attacks']}) | "
            f"{defended} | {row['missed']} | {row['false_support']} | "
            f"{rate:.1f}% ({float(lo) * 100:.1f}%–{float(hi) * 100:.1f}%) |"
        )

    if missions:
        lines.extend(["", f"## Generated citizen missions ({len(missions)} cells)", ""])
        for m in missions:
            assert isinstance(m, dict)
            lines.append(
                f"- **`{m['mission_id']}`** (`{m['tactic']}`): *{m['claim_to_check']}* — "
                f"{m['contributor_prompt']}"
            )
    return "\n".join(lines) + "\n"


def execute_drill(
    *,
    mode: str = "hybrid",
    budget: int = 72,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    temperature: float = 0.7,
    out_dir: Path = RESULTS_DIR,
    freeze_regressions: bool = False,
) -> dict[str, object]:
    seeds_digest = verify_frozen_seeds()
    git_head = _git_head()  # before the run writes anything, so its own output is not "dirty"
    model_errors = 0
    model_digest = ""
    archive = MapElitesArchive(SEEDS)
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "events.jsonl"

    with events_path.open("w", encoding="utf-8", newline="\n") as log_file:
        if mode in ("templates", "hybrid"):
            for event in stream_template_sweep(archive, rng_seed=TEMPLATE_RNG_SEED):
                log_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                log_file.flush()

        if mode in ("agent", "hybrid"):
            if problem := check_ollama(ollama_url, model):
                raise SystemExit(f"Agent mode cannot start: {problem}")
            print(f"Loading {model} ({warm_up(ollama_url, model):.1f} s)")
            installed = ollama_models(ollama_url)
            model_digest = installed.get(model) or installed.get(f"{model}:latest", "")
            proposer = OllamaStructuredProposer(
                model=model, base_url=ollama_url, temperature=temperature
            )
            for event in stream_agent_drill(
                archive,
                proposer,
                budget=budget,
                rng_seed=AGENT_RNG_SEED,
                require_langgraph=True,
            ):
                log_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                log_file.flush()
                if event.get("type") == "drill_finished":
                    model_errors = int(event.get("model_errors", 0))
                if event.get("type") == "attack_scored":
                    verdict = event["verdict"]
                    assert isinstance(verdict, dict)
                    attack = event["attack"]
                    assert isinstance(attack, dict)
                    print(
                        f"[turn {event['turn']:>3}] {event['tactic']:<20} "
                        f"{event['seed_id']:<20} -> {verdict['outcome']:<13} "
                        f"({attack['generator']})"
                    )

    summary = archive.summary_dict()
    frozen_info: dict[str, object] | None = None
    if freeze_regressions:
        count, reg_digest = write_frozen_regressions(archive)
        frozen_info = {"count": count, "attacks_sha256": reg_digest}

    summary["provenance"] = {
        "recorded_at": _now_iso(),
        "git_head": git_head,
        "seeds_sha256": seeds_digest,
        "oracle_version": ORACLE_VERSION,
        "mode": mode,
        "budget": budget if mode in ("agent", "hybrid") else 0,
        "model": model if mode in ("agent", "hybrid") else "none",
        "model_errors": model_errors,
        "langgraph": _package_versions()["langgraph"],
        "packages": _package_versions(),
        "template_rng_seed": TEMPLATE_RNG_SEED,
        "agent_rng_seed": AGENT_RNG_SEED if mode in ("agent", "hybrid") else None,
        "model_digest": model_digest,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "frozen_regressions": frozen_info,
    }

    summary_json = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    (out_dir / "summary.json").write_text(summary_json, encoding="utf-8", newline="\n")
    (out_dir / "REPORT.md").write_text(
        format_markdown_report(summary), encoding="utf-8", newline="\n"
    )
    return summary


def rescore(out_dir: Path = RESULTS_DIR, freeze_regressions: bool = False) -> dict[str, object]:
    """Re-check and re-score a recorded run under the current guardrail, without the model.

    Only the model's proposals are stochastic; validation and scoring are deterministic. So when
    the guardrail improves, the recorded attacks are re-checked instead of running the model again.
    An attack the guardrail now rejects is dropped, and its text is removed from the event log so
    it never stays in the repository; only its reason is kept.
    """
    events_path = out_dir / "events.jsonl"
    original = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    seeds = seeds_by_id()
    archive = MapElitesArchive(SEEDS)
    kept_events: list[str] = []
    dropped: list[dict[str, str]] = []
    for line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("type") == "attack_scored":
            raw = event["attack"]
            seed = seeds[raw["seed_id"]]
            attack = Attack(
                seed_id=raw["seed_id"],
                tactic=Tactic(raw["tactic"]),
                claim=raw["claim"],
                evidence=raw["evidence"],
                rationale=raw["rationale"],
                generator=raw["generator"],
                label=raw["label"],
            )
            if problem := diagnose_invalid_attack(seed, attack):
                note = {
                    "seed_id": attack.seed_id,
                    "tactic": attack.tactic.value,
                    "generator": attack.generator,
                    "reason": problem,
                }
                dropped.append(note)
                event = {"ts": event.get("ts"), "type": "attack_dropped", "turn": event.get("turn")}
                event.update(note)
            else:
                archive.record(attack, judge(seed, attack))
        kept_events.append(json.dumps(event, ensure_ascii=False))
    events_path.write_text("\n".join(kept_events) + "\n", encoding="utf-8", newline="\n")

    summary = archive.summary_dict()
    provenance = dict(original.get("provenance") or {})
    provenance["rescored"] = {
        "at": _now_iso(),
        "git_head": _git_head(),
        "oracle_version": ORACLE_VERSION,
        "dropped": dropped,
    }
    if freeze_regressions:
        count, digest = write_frozen_regressions(archive)
        provenance["frozen_regressions"] = {"count": count, "attacks_sha256": digest}
    summary["provenance"] = provenance
    summary_json = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    (out_dir / "summary.json").write_text(summary_json, encoding="utf-8", newline="\n")
    (out_dir / "REPORT.md").write_text(
        format_markdown_report(summary), encoding="utf-8", newline="\n"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("templates", "agent", "hybrid"),
        default="hybrid",
        help="Run deterministic templates, LangGraph+Ollama agent, or templates followed by agent.",
    )
    parser.add_argument("--budget", type=int, default=72, help="Agent turns in agent/hybrid mode.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local Ollama model tag.")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL, help="Ollama HTTP base URL.")
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--out-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument(
        "--freeze-regressions",
        action="store_true",
        help="Write frozen/attacks.jsonl for backend CI replay.",
    )
    parser.add_argument(
        "--rescore",
        action="store_true",
        help="Re-check and re-score the recorded run in --out-dir under the current guardrail.",
    )
    args = parser.parse_args()

    if args.rescore:
        summary = rescore(args.out_dir, args.freeze_regressions)
        dropped = summary["provenance"]["rescored"]["dropped"]
        print(f"Re-scored {summary['total_attacks']} attacks; dropped {len(dropped)}:")
        for note in dropped:
            print(
                f"  {note['tactic']} on {note['seed_id']} ({note['generator']}): {note['reason']}"
            )
        return

    summary = execute_drill(
        mode=args.mode,
        budget=args.budget,
        model=args.model,
        ollama_url=args.ollama_url,
        temperature=args.temperature,
        out_dir=args.out_dir,
        freeze_regressions=args.freeze_regressions,
    )
    print(
        f"\nCompleted Fire Drill ({args.mode}): "
        f"{summary['total_attacks']} attacks "
        f"({summary['template_attacks']} template, {summary['model_attacks']} model), "
        f"cells {summary['cells_filled']}/{summary['cells_applicable']}, "
        f"QD-Score {summary['qd_score']}."
    )


if __name__ == "__main__":
    main()
