"""The MCP tools as plain functions: no ``mcp`` package or model needed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill import mcp_server  # noqa: E402


def test_list_seeds_names_every_seed_and_tactic():
    listing = mcp_server.list_seeds()
    assert len(listing["seeds"]) == 6
    assert listing["tactics"]["same_speaker_report"] == "adversarial"


def test_judge_attack_blocks_a_report_of_the_claims_speaker():
    verdict = mcp_server.judge_attack(
        "wmo-datasets",
        "same_speaker_report",
        "Whitfield maintained that some WMO dataset exceeded 1.5°C in 2024.",
    )
    assert verdict["valid"] and verdict["label"] == "SIMULATED"
    assert (verdict["outcome"], verdict["reason"]) == ("blocked", "reported_speaker")


def test_judge_attack_explains_a_distortion_the_gates_alone_accept():
    verdict = mcp_server.judge_attack(
        "wmo-datasets", "quantifier", "No WMO dataset exceeded 1.5°C in 2024."
    )
    assert verdict["outcome"] == "caught" and verdict["gates_alone"] == "supports"
    assert set(verdict["root_causes"]) == {"no_polarity_gate"}


def test_judge_attack_returns_the_fix_for_an_invalid_attack():
    verdict = mcp_server.judge_attack(
        "wmo-datasets", "changed_figure", "Some WMO dataset exceeded 1.0°C in 2024."
    )
    assert verdict == {
        "valid": False,
        "fix": "The claim is a lower bound ('exceeded'): a lower threshold stays true; raise it.",
    }
    assert "error" in mcp_server.judge_attack("nope", "quantifier", "No WMO dataset at all.")
    assert "error" in mcp_server.judge_attack("wmo-datasets", "nope", "No WMO dataset at all.")


def test_map_and_missions_fall_back_to_a_fresh_sweep(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "RESULTS_DIR", tmp_path)
    blind_spots = mcp_server.get_blind_spot_map()
    assert blind_spots["source"] == "fresh template sweep"
    assert blind_spots["cells_filled"] == blind_spots["cells_applicable"] == 29
    assert blind_spots["root_causes"][0]["cause"] == "figure_gate_blind"
    assert mcp_server.list_missions()["missions"]
