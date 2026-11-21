"""The corpus check reports precise problems, and evaluation labels never reach the collector."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from civiscope_api import checkpoint_corpus
from civiscope_api.checkpoint_corpus import (
    DATA_DIR,
    FixtureFamily,
    acquisition_request,
    collect_corpus,
    family_for_seed,
    load_corpus,
)
from civiscope_api.contracts import ExtractionStatus, FetchStatus
from civiscope_api.contracts.common import sha256_digest
from civiscope_api.corpus_check import check_family

SELECTED = "boue_bleue_toxique"
SELECTED_SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"


def errors(problems):
    return [p for p in problems if p.severity == "error"]


def test_the_selected_training_family_has_no_errors():
    manifest = DATA_DIR / f"dataset_{SELECTED}.json"
    assert json.loads(manifest.read_text())["split"] == "train"
    assert errors(check_family(manifest)) == []


def test_the_selected_family_is_served_from_its_seed_only():
    family = family_for_seed(SELECTED_SEED)
    assert family is not None and family.directory.name == SELECTED
    assert family_for_seed("http://eco-lanceur.example/feed.xml") is None
    assert family_for_seed("http://chem-industrie.example/dementi_officiel.html") is None


# --- a small family written to a temporary data directory -------------------------------------

PAGE = (
    '<!DOCTYPE html><html lang="fr"><head><meta name="synthetic" content="true">'
    '<meta property="article:published_time" content="{date}">'
    '<link rel="alternate" type="application/rss+xml" href="http://town.example/feed.xml">'
    "<title>{title}</title></head><body><main><p>{body}</p></main></body></html>"
)


def build(tmp_path: Path, mutate=None) -> Path:
    directory = tmp_path / "fam"
    directory.mkdir()
    (directory / "seed.html").write_text(
        PAGE.format(
            date="2026-11-14T19:00:00Z",
            title="Seed",
            body='Synthetic seed. <a href="http://other.example/linked.html">linked</a>',
        )
    )
    (directory / "linked.html").write_text(
        PAGE.format(date="2026-11-14T20:00:00Z", title="Linked", body="Synthetic linked page.")
    )
    (directory / "feed.xml").write_text(
        '<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'
        "<item><title>Linked</title><link>http://other.example/linked.html</link>"
        "<pubDate>Sat, 14 Nov 2026 20:00:00 +0000</pubDate><guid>doc_02</guid></item>"
        "</channel></rss>"
    )

    def document(item_id, url, file, date, role, links):
        return {
            "item_id": item_id,
            "fictional_source_url": url,
            "fixture_path": f"data/synthetic/fam/{file}",
            "declared_publication_date": date,
            "scenario_availability_time": date,
            "intended_evidence_role": role,
            "expected_explicit_links": links,
            "reuse_permission": "synthetic_eval_only",
        }

    manifest = {
        "family_id": "fam",
        "split": "train",
        "synthetic": True,
        "documents": [
            document(
                "doc_01",
                "http://town.example/seed.html",
                "seed.html",
                "2026-11-14T19:00:00Z",
                "seed",
                ["http://other.example/linked.html"],
            ),
            document(
                "doc_02",
                "http://other.example/linked.html",
                "linked.html",
                "2026-11-14T20:00:00Z",
                "denial",
                [],
            ),
        ],
        "ground_truth_relations": [
            {"source_item": "doc_02", "target_item": "doc_01", "label": "opposing_stance"}
        ],
    }
    if mutate:
        mutate(manifest, directory)
    path = tmp_path / "dataset_fam.json"
    path.write_text(json.dumps(manifest))
    return path


def problems_of(tmp_path, mutate=None):
    return [(p.document, p.field) for p in errors(check_family(build(tmp_path, mutate), tmp_path))]


def test_a_consistent_family_passes(tmp_path):
    assert check_family(build(tmp_path), tmp_path) == []


@pytest.mark.parametrize("file", ["linked.html", "feed.xml"])
def test_versioned_fixtures_require_and_verify_digests(tmp_path, file):
    path = build(tmp_path)
    family = FixtureFamily(tmp_path / "fam", path)
    manifest = json.loads(path.read_text())
    manifest["corpus_revision"] = "test-r1"
    for document in manifest["documents"]:
        fixture = family.directory / Path(document["fixture_path"]).name
        document["sha256"] = sha256_digest(fixture.read_bytes())
    manifest["feed_sha256"] = sha256_digest((family.directory / "feed.xml").read_bytes())
    owner, key = (
        (manifest, "feed_sha256")
        if file == "feed.xml"
        else (
            manifest["documents"][1],
            "sha256",
        )
    )
    digest = owner.pop(key)
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="needs a .* digest"):
        load_corpus(family)

    owner[key] = digest
    path.write_text(json.dumps(manifest))
    with (family.directory / file).open("a") as changed:
        changed.write("\n")
    with pytest.raises(ValueError, match=f"does not match its manifest digest: {file}"):
        load_corpus(family)


def test_fixture_loader_rejects_temporal_replay(tmp_path):
    def mutate(manifest, _directory):
        manifest["replay_mode"] = "as_of"

    family = FixtureFamily(tmp_path / "fam", build(tmp_path, mutate))
    with pytest.raises(ValueError, match="only support static_snapshot replay"):
        load_corpus(family)


def test_login_control_records_failure_and_no_evidence(tmp_path):
    def mutate(manifest, _directory):
        manifest["documents"][1]["fixture_http_status"] = 401

    family = FixtureFamily(tmp_path / "fam", build(tmp_path, mutate))
    seed = "http://town.example/seed.html"
    locked = "http://other.example/linked.html"
    request = acquisition_request("login-control", "fixture-test", seed, family)
    requested = []
    run = asyncio.run(collect_corpus(request, "test", requested, family))
    blocked = next(page for page in run.acquisitions if page.requested_url == locked)
    assert requested.count(locked) == 1
    assert blocked.fetch_status is FetchStatus.LOGIN_REQUIRED
    assert blocked.response.http_status == 401
    assert blocked.response.body_bytes == 0
    assert blocked.extraction_status is ExtractionStatus.NOT_ATTEMPTED
    assert blocked.artifact_version_id is None
    assert [artifact.source_url for artifact in run.artifacts] == [seed]


def test_an_empty_manifest_is_reported(tmp_path):
    path = tmp_path / "dataset_fam.json"
    path.write_text("")
    (tmp_path / "fam").mkdir()
    assert [(p.field, p.message) for p in check_family(path, tmp_path)] == [
        ("manifest", "dataset_fam.json is empty (0 bytes)")
    ]


def test_invalid_json_is_reported_with_its_position(tmp_path):
    path = tmp_path / "dataset_fam.json"
    path.write_text('{"family_id": "fam",\n  "split": }')
    (tmp_path / "fam").mkdir()
    assert "line 2" in check_family(path, tmp_path)[0].message


def test_a_missing_file_names_the_document_and_field(tmp_path):
    def mutate(manifest, directory):
        (directory / "linked.html").unlink()

    assert ("doc_02", "fixture_path") in problems_of(tmp_path, mutate)


def test_a_link_that_disagrees_with_the_discovery_graph_is_reported(tmp_path):
    def mutate(manifest, directory):
        manifest["documents"][0]["expected_explicit_links"] = ["http://other.example/missing.html"]

    found = problems_of(tmp_path, mutate)
    assert found.count(("doc_01", "expected_explicit_links")) == 2  # one missing, one unexpected


def test_a_feed_item_pointing_at_the_wrong_file_is_reported(tmp_path):
    def mutate(manifest, directory):
        feed = (directory / "feed.xml").read_text()
        (directory / "feed.xml").write_text(
            feed.replace("other.example/linked", "town.example/seed")
        )

    assert ("feed.xml", "guid") in problems_of(tmp_path, mutate)


def test_dates_that_do_not_parse_or_disagree_are_reported(tmp_path):
    def mutate(manifest, directory):
        manifest["documents"][0]["scenario_availability_time"] = "14/11/2026"
        manifest["documents"][1]["declared_publication_date"] = "2026-11-15T20:00:00Z"

    found = problems_of(tmp_path, mutate)
    assert ("doc_01", "scenario_availability_time") in found
    assert found.count(("doc_02", "declared_publication_date")) == 2  # page and feed disagree


def test_gold_labels_must_name_documents_of_the_family(tmp_path):
    def mutate(manifest, directory):
        manifest["ground_truth_relations"].append(
            {"source_item": "doc_09", "target_item": "doc_01", "label": "agrees"}
        )

    found = problems_of(tmp_path, mutate)
    assert ("ground_truth_relations[1]", "source_item") in found
    assert ("ground_truth_relations[1]", "label") in found


def test_a_non_reserved_domain_and_an_unknown_split_are_reported(tmp_path):
    def mutate(manifest, directory):
        manifest["split"] = "validation"
        manifest["documents"][1]["fictional_source_url"] = "http://real-news.com/linked.html"

    found = problems_of(tmp_path, mutate)
    assert ("-", "split") in found
    assert ("doc_02", "fictional_source_url") in found


# --- registry and label isolation -----------------------------------------------------------


def test_a_held_out_family_cannot_be_served(tmp_path, monkeypatch):
    def mutate(manifest, _directory):
        manifest["split"] = "held-out"

    held_out = FixtureFamily(tmp_path / "fam", build(tmp_path, mutate))
    assert load_corpus(held_out).split == "held-out"
    monkeypatch.setattr(
        checkpoint_corpus, "FIXTURE_FAMILIES", (checkpoint_corpus.INTERNAL_FAMILY, held_out)
    )
    checkpoint_corpus.registered_families.cache_clear()
    try:
        with pytest.raises(ValueError, match="held-out families are for scoring only"):
            checkpoint_corpus.registered_families()
        seed = "http://town.example/seed.html"
        request = acquisition_request("held-out", "fixture-test", seed, held_out)
        with pytest.raises(ValueError, match="held-out families are for scoring only"):
            asyncio.run(collect_corpus(request, "test", family=held_out))
    finally:
        monkeypatch.undo()
        checkpoint_corpus.registered_families.cache_clear()


def test_evaluation_labels_never_reach_the_collector():
    raw = json.loads((DATA_DIR / f"dataset_{SELECTED}.json").read_text())
    labels = {d["intended_evidence_role"] for d in raw["documents"]} - {"seed"}
    labels |= {r["label"] for r in raw["ground_truth_relations"]}
    family = family_for_seed(SELECTED_SEED)
    served = load_corpus(family)
    assert {d.role for d in served.documents} <= {"seed", "feed", "document"}

    request = acquisition_request(str(uuid4()), str(uuid4()), SELECTED_SEED)
    collector_inputs = request.model_dump_json() + served.policy.model_dump_json()
    for secret in ("ground_truth", "intended_evidence_role", *labels):
        assert secret not in collector_inputs

    # Nothing on the collection and retrieval path opens the evaluation manifests.
    package = Path(checkpoint_corpus.__file__).parent
    paths = [
        *package.joinpath("acquisition").glob("*.py"),
        *package.joinpath("investigation").glob("*.py"),
        *(package / "retrieval" / name for name in ("bm25.py", "chunking.py", "encoder.py")),
        package / "retrieval" / "verifier.py",
        package / "worker.py",
    ]
    for path in paths:
        source = path.read_text()
        assert "ground_truth" not in source and "dataset_" not in source, path.name


def test_scenario_time_is_not_collection_time():
    raw = json.loads((DATA_DIR / f"dataset_{SELECTED}.json").read_text())
    scenario = {d["scenario_availability_time"] for d in raw["documents"]}
    before = datetime.now(UTC)
    request = acquisition_request(str(uuid4()), str(uuid4()), SELECTED_SEED)
    run = asyncio.run(collect_corpus(request, "test"))
    for artifact in run.artifacts:
        collected = artifact.provenance.collected_at
        assert before <= collected <= datetime.now(UTC)
        assert collected.isoformat().replace("+00:00", "Z") not in scenario
    assert "scenario" not in load_corpus(family_for_seed(SELECTED_SEED)).model_dump_json()
