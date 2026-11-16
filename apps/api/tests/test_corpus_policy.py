"""Corpus manifests cannot widen the source policy or reach files outside their directory."""

import asyncio
import json
from uuid import uuid4

import pytest

from civiscope_api.checkpoint_corpus import (
    FixtureFamily,
    acquisition_request,
    collect_corpus,
    load_corpus,
)

SEED = "http://ville-a.example/original.html"
ARTICLE = "http://ville-a.example/article.html"
CONTROL = "http://ville-a.example/internal/draft.html"


def page(title: str, body: str) -> str:
    return (
        f'<!DOCTYPE html><html lang="fr"><head><meta name="publication_date" '
        f'content="2026-11-14T19:00:00Z"><title>{title}</title></head><body><main>'
        f"<p>{body}</p></main></body></html>"
    )


def document(item_id: str, url: str, file: str, role: str) -> dict:
    return {
        "item_id": item_id,
        "fictional_source_url": url,
        "fixture_path": f"data/synthetic/ville_a/{file}",
        "declared_publication_date": "2026-11-14T19:00:00Z",
        "intended_evidence_role": role,
        "expected_explicit_links": [],
        "reuse_permission": "synthetic_eval_only",
    }


@pytest.fixture
def family(tmp_path):
    """A seed and an article on one host, plus an excluded draft on that same host."""
    directory = tmp_path / "ville_a"
    directory.mkdir()
    (directory / "original.html").write_text(
        page(
            "Coupure Ville A",
            f'Synthetic blackout notice in Ville A. <a href="{ARTICLE}">article</a> '
            f'and the <a href="{CONTROL}">internal draft</a>.',
        )
    )
    (directory / "article.html").write_text(page("Article", "Synthetic blackout article."))
    (directory / "draft.html").write_text(page("Draft", "Synthetic internal blackout draft."))
    manifest = {
        "family_id": "ville_a",
        "split": "development",
        "synthetic": True,
        "documents": [
            document("doc_01", SEED, "original.html", "seed"),
            document("doc_02", ARTICLE, "article.html", "denial"),
            document("doc_03", CONTROL, "draft.html", "out-of-policy-control"),
        ],
    }
    return directory, manifest


def write(directory, manifest) -> None:
    (directory / "dataset_initial.json").write_text(json.dumps(manifest))


def test_an_excluded_control_on_an_allowed_host_stays_unreachable(family):
    directory, manifest = family
    write(directory, manifest)
    loaded = load_corpus(FixtureFamily.in_directory(directory))
    policy = loaded.policy
    assert policy.permits(SEED) and policy.permits(ARTICLE)
    assert not policy.permits(CONTROL)
    assert not policy.permits("http://ville-a.example/")
    assert not policy.permits("http://ville-a.example/anything-else.html")

    requested: list[str] = []
    request = acquisition_request(
        str(uuid4()), str(uuid4()), SEED, FixtureFamily.in_directory(directory)
    )
    result = asyncio.run(
        collect_corpus(request, "test", requested, FixtureFamily.in_directory(directory))
    )
    assert {a.source_url for a in result.artifacts} == {SEED, ARTICLE}
    assert CONTROL not in requested
    skipped = [e for e in result.discovery_trace if e.url == CONTROL]
    assert [e.decision for e in skipped] == ["skipped_out_of_policy"]


def test_a_manifest_whose_origins_permit_a_control_is_rejected(family):
    directory, manifest = family
    manifest["allowed_origins"] = [{"scheme": "http", "host": "ville-a.example"}]
    write(directory, manifest)
    with pytest.raises(ValueError, match="out-of-policy control doc_03 is permitted"):
        load_corpus(FixtureFamily.in_directory(directory))


def test_a_url_listed_twice_is_rejected(family):
    directory, manifest = family
    manifest["documents"].append(document("doc_04", ARTICLE, "article.html", "syndication"))
    write(directory, manifest)
    with pytest.raises(ValueError, match="URL listed more than once"):
        load_corpus(FixtureFamily.in_directory(directory))


def test_a_document_without_a_url_is_rejected(family):
    directory, manifest = family
    del manifest["documents"][1]["fictional_source_url"]
    write(directory, manifest)
    with pytest.raises(ValueError, match="must specify id/item_id, url and file"):
        load_corpus(FixtureFamily.in_directory(directory))


@pytest.mark.parametrize(
    "fixture_path",
    [
        "../../../etc/passwd",
        "/etc/passwd",
        "data/synthetic/ville_a/../../secret.html",
        "data/synthetic/other_family/article.html",
        "data\\\\synthetic\\\\ville_a\\\\article.html",
    ],
)
def test_fixture_paths_cannot_leave_the_family_directory(family, fixture_path):
    directory, manifest = family
    manifest["documents"][1]["fixture_path"] = fixture_path
    write(directory, manifest)
    with pytest.raises(ValueError, match="fixture path|escapes|not found"):
        load_corpus(FixtureFamily.in_directory(directory))


def test_a_symlink_out_of_the_family_directory_is_refused(family, tmp_path):
    directory, manifest = family
    outside = tmp_path / "outside.html"
    outside.write_text(page("Outside", "Not part of the corpus."))
    (directory / "article.html").unlink()
    (directory / "article.html").symlink_to(outside)
    write(directory, manifest)
    with pytest.raises(ValueError, match="escapes"):
        load_corpus(FixtureFamily.in_directory(directory))


@pytest.mark.parametrize(
    "control_url",
    [
        "https://ville-a.example/article.html",  # scheme differs, same served address
        "http://ville-a.example:8080/article.html",  # port differs
        "http://VILLE-A.example/article.html",  # host case differs
        "http://ville-a.example/%61rticle.html",  # escaped path decodes to the article
    ],
)
def test_a_control_cannot_share_the_served_address_of_an_allowed_page(family, control_url):
    directory, manifest = family
    manifest["documents"][2]["fictional_source_url"] = control_url
    write(directory, manifest)
    with pytest.raises(ValueError, match="plain http://host/path URL|same address"):
        load_corpus(FixtureFamily.in_directory(directory))
