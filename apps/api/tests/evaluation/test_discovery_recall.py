"""The #39 harness: corpus loading, the pooled feed, labels, metrics and the selection rule.

Nothing here runs the collector on a training family; that only happens in the recorded runs.
"""

from email.utils import parsedate_to_datetime

import pytest
from lxml import etree

from civiscope_api.acquisition.feeds import parse_feed
from civiscope_api.evaluation import discovery_recall as dr

BOUE = "http://eco-lanceur.example/scandale_boue_bleue.html"
BOUE_SA = "http://global-eco.example/english_paraphrase.html"


@pytest.fixture(scope="module")
def families():
    return [dr.training_family(name) for name in dr.TRAINING_FAMILIES]


def test_held_out_family_is_refused_before_any_file_is_read(monkeypatch) -> None:
    def no_reading(*args, **kwargs):
        raise AssertionError("a held-out manifest was opened")

    monkeypatch.setattr(dr, "load_corpus", no_reading)
    for name in ("ville_a", "alpes_token", "demo_dev"):
        with pytest.raises(ValueError, match="not one of the training families"):
            dr.training_family(name)
        with pytest.raises(ValueError, match="not one of the training families"):
            dr.gold_labels(name)


def test_every_training_family_loads_with_one_seed_and_one_feed(families) -> None:
    assert [f.name for f in families] == list(dr.TRAINING_FAMILIES)
    assert families[1].seed_url == BOUE
    assert all(f.manifest.split == "train" for f in families)


def test_pooled_feed_lists_every_training_item_newest_first(families) -> None:
    boue = families[1]
    body = dr.pooled_feed(boue, families)
    entries = parse_feed(body, base_url=boue.feed_url)
    assert len(entries) == 64
    pages = {d.url for f in families for d in f.manifest.documents if d.role != "feed"}
    assert {e.url for e in entries} == pages
    assert not any("ville" in e.url for e in entries)
    dates = [
        parsedate_to_datetime(item.findtext("pubDate")).timestamp()
        for item in etree.fromstring(body).iter("item")
    ]
    assert dates == sorted(dates, reverse=True)


def test_family_feed_condition_is_the_checkpoint_policy(families) -> None:
    boue = families[1]
    setting = dr.build_setting(boue, "F", families)
    assert setting.policy == boue.manifest.policy
    assert len(setting.documents) == 9
    assert len(setting.feed_titles) == 8


def test_pooled_condition_permits_every_training_page_and_one_feed(families) -> None:
    boue = families[1]
    setting = dr.build_setting(boue, "P", families)
    pages = [d.url for f in families for d in f.manifest.documents if d.role != "feed"]
    assert all(setting.policy.permits(url) for url in pages)
    assert len(setting.documents) == 65  # 64 pages and the pooled feed
    assert setting.policy.discovery_endpoints == boue.manifest.policy.discovery_endpoints
    assert len(setting.feed_titles) == 64


def test_labels_come_from_the_gold_relations() -> None:
    labels, roles, provisional = dr.gold_labels("boue_bleue_toxique")
    assert not provisional
    assert labels[BOUE] == "seed"
    assert labels[BOUE_SA] == "SA"
    assert sorted(labels.values()).count("related") == 4
    assert labels["http://premium.eco-lanceur.example/source_cassee.html"] == "unlabelled"
    assert roles[BOUE_SA] == "multilingual_paraphrase"


def test_badge_rh_labels_are_provisional_and_role_derived() -> None:
    labels, _, provisional = dr.gold_labels("badge_rh")
    assert provisional
    sa = [url for url, label in labels.items() if label == "SA"]
    assert sa == ["http://global-hr-watch.example/english_badge_surveillance.html"]


def test_role_mapping_gives_the_gold_relations_in_every_labelled_family() -> None:
    for name in dr.TRAINING_FAMILIES:
        labels, roles, provisional = dr.gold_labels(name)
        if provisional:
            continue
        from_roles = {
            url: dr.RELATION_LABEL.get(dr.ROLE_RELATION.get(role), "unlabelled")
            for url, role in roles.items()
            if labels[url] != "seed"
        }
        assert from_roles == {url: label for url, label in labels.items() if label != "seed"}


def test_b0_with_production_hints_passes_no_gate() -> None:
    assert dr.gate_for("B0", "full", {}, None) is None
    assert dr.gate_for("B0", "title", {}, None) is not None
    with pytest.raises(RuntimeError, match="needs the e5 encoder"):
        dr.gate_for("E1", "full", {}, None)


def record(family: str, acquired: list[str], trace: list[list]) -> dict:
    return {
        "config": {"family": family},
        "acquisitions": [
            {"url": url, "fetch": "fetched", "extraction": "extracted"} for url in acquired
        ],
        "trace": trace,
        "budget_used": {
            "page_fetch_attempts": len(acquired),
            "discovery_requests": 1,
            "robots_requests": 2,
            "http_requests": 3,
            "bytes_received": 10,
            "elapsed_seconds": 0.01,
        },
        "wall_seconds": 0.02,
        "stop_reason": "frontier_exhausted",
    }


def test_run_metrics_count_each_label_and_off_event_pages() -> None:
    labels, roles = {}, {}
    for name in ("boue_bleue_toxique", "tgv_sismique"):
        labels[name], family_roles, _ = dr.gold_labels(name)
        roles.update(family_roles)
    tgv_english = "http://european-transit.example/english_paraphrase.html"
    dementi = "http://chem-industrie.example/dementi_officiel.html"
    run = record(
        "boue_bleue_toxique",
        [BOUE, dementi, tgv_english],
        [
            [BOUE_SA, "feed", 1, "skipped_low_relevance", 0.15],
            [dementi, "hyperlink", 1, "enqueued", 0.2],
        ],
    )
    metrics = dr.run_metrics(run, labels, roles)
    assert (metrics["sa"], metrics["related"], metrics["off_event"]) == (0, 1, 1)
    assert metrics["off_event_english"] == 1
    assert metrics["gold_pages"][BOUE_SA]["decision"] == "skipped_low_relevance"
    copy = "http://info-region.example/copie_exacte.html"
    assert metrics["gold_pages"][copy]["decision"] == "not_discovered"


def totals(**sa_related_off) -> dict:
    """{"F_B0": (sa, related, off_event)} to the shape select() reads."""
    out = {}
    for key, (sa, related, off) in sa_related_off.items():
        condition, variant = key.split("_")
        out[(condition, variant)] = {
            "sa": sa,
            "related": related,
            "off_event": off,
            "http_requests": 100,
        }
    return out


def test_selection_needs_an_sa_gain_without_losing_related_pages() -> None:
    table = totals(
        F_B0=(1, 28, 0),
        P_B0=(1, 28, 0),
        F_X1=(7, 28, 0),
        P_X1=(3, 28, 2),
        F_E1=(7, 28, 0),
        P_E1=(6, 28, 1),
        F_R=(7, 27, 0),  # fetches the paraphrase but loses a related page
        P_R=(7, 28, 0),
    )
    result = dr.select(table, time_stopped=set())
    assert result["selected"] == "E1"
    assert result["reasons"]["R"] == "fails rule 2 (related)"
    assert result["reasons"]["X2"] == "not run"


def test_selection_ties_go_to_the_simpler_variant_and_none_keeps_the_baseline() -> None:
    table = totals(F_B0=(1, 28, 0), P_B0=(1, 28, 0), F_X1=(7, 28, 0), P_X1=(7, 28, 0))
    table.update(totals(F_E1=(7, 28, 0), P_E1=(7, 28, 0)))
    assert dr.select(table, time_stopped=set())["selected"] == "X1"
    assert dr.select(table, time_stopped={"X1", "E1"})["selected"] is None


def test_sign_test_and_wilson_interval() -> None:
    assert dr.sign_test(6, 0) == 0.0312
    assert dr.sign_test(0, 0) == 1.0
    assert dr.wilson(7, 7) == (0.646, 1.0)
