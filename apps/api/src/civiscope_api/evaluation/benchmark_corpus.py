"""20-family synthetic multilingual benchmark generator and Stage-1 pool freezer (#47)."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any

from civiscope_api.contracts.common import sha256_digest
from civiscope_api.corpus_check import check_family
from civiscope_api.evaluation.corpus import (
    BENCHMARK_FILTER_MODES,
    load_families,
    zero_embedding_backend,
)
from civiscope_api.evaluation.pooling import (
    FamilyPairPool,
    build_pools_for_scope,
    save_frozen_pools,
    verify_cloud_api_preflight_budget,
)
from civiscope_api.retrieval import (
    E5_SMALL_MODEL_ID,
    E5_SMALL_REVISION,
    EmbeddingBackend,
    PassageFilterMode,
    load_sentence_transformer_backend,
)
from civiscope_api.settings import REPO_ROOT

BENCHMARK_CORPUS_REVISION = "2026-11-25-rerank-eval-v1"
BENCHMARK_DATA_DIR = REPO_ROOT / "data" / "synthetic_rerank_eval_2026_v1"
BENCHMARK_SPECS_PATH = Path(__file__).with_name("benchmark_specs.json")

_ROLE_SCHEDULE: tuple[tuple[str, str, str], ...] = (
    ("doc_01_seed", "seed", "2026-11-10T08:00:00Z"),
    ("doc_02_synd", "syndication", "2026-11-10T09:15:00Z"),
    ("doc_03_fr_para", "same_language_paraphrase", "2026-11-10T10:30:00Z"),
    ("doc_04_en_para", "multilingual_paraphrase", "2026-11-10T11:45:00Z"),
    ("doc_05_denial", "denial", "2026-11-10T14:00:00Z"),
    ("doc_06_quote_denial", "quote_only_denial", "2026-11-10T15:30:00Z"),
    ("doc_07_dispute", "mechanism_or_quantity_dispute", "2026-11-10T16:45:00Z"),
    ("doc_08_old_year", "temporal_conflict", "2019-11-10T08:00:00Z"),
    ("doc_09_en_diff", "multilingual_different_place", "2026-11-10T17:15:00Z"),
    ("doc_10_unrel", "broken_login_wall", "2026-11-10T18:00:00Z"),
)

_GROUND_TRUTH_RELATIONS: tuple[dict[str, str], ...] = (
    {"source_item": "doc_01_seed", "target_item": "doc_02_synd", "label": "shared_text"},
    {"source_item": "doc_01_seed", "target_item": "doc_03_fr_para", "label": "same_assertion"},
    {"source_item": "doc_01_seed", "target_item": "doc_04_en_para", "label": "same_assertion"},
    {"source_item": "doc_01_seed", "target_item": "doc_05_denial", "label": "opposing_stance"},
    {
        "source_item": "doc_01_seed",
        "target_item": "doc_06_quote_denial",
        "label": "opposing_stance",
    },
    {"source_item": "doc_01_seed", "target_item": "doc_07_dispute", "label": "topical_similarity"},
    {"source_item": "doc_01_seed", "target_item": "doc_08_old_year", "label": "temporal_conflict"},
    {"source_item": "doc_01_seed", "target_item": "doc_09_en_diff", "label": "topical_similarity"},
)


@dataclass(frozen=True, slots=True)
class FamilySpec:
    """Deterministic specification for one 10-document synthetic evaluation event family."""

    family_id: str
    host_prefix: str
    seed_headline: str
    seed_p1: str
    seed_p2: str
    seed_p3: str
    fr_para_headline: str
    fr_para_p1: str
    fr_para_p2: str
    en_para_headline: str
    en_para_p1: str
    en_para_p2: str
    denial_headline: str
    denial_p1: str
    denial_p2: str
    quote_denial_refutation: str
    dispute_headline: str
    dispute_p1: str
    dispute_p2: str
    old_year_p1: str
    en_diff_place_headline: str
    en_diff_place_p1: str
    en_diff_place_p2: str
    unrelated_p1: str


def _load_family_specs() -> tuple[FamilySpec, ...]:
    raw_list = json.loads(BENCHMARK_SPECS_PATH.read_text(encoding="utf-8"))
    return tuple(FamilySpec(**item) for item in raw_list)


BENCHMARK_FAMILY_SPECS: tuple[FamilySpec, ...] = _load_family_specs()


def _deterministic_hex8(seed_key: str) -> str:
    return hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8]


def _render_html_document(
    *,
    lang: str,
    title: str,
    published_iso: str,
    feed_url: str | None,
    root_tag: str,
    chrome_lines_top: Sequence[str],
    headline: str,
    paragraphs: Sequence[str],
    links: Sequence[tuple[str, str]],
) -> bytes:
    """Render an HTML fixture with the synthetic notice outside ``<main>``/``<article>``."""
    feed_tag = (
        f'\n  <link rel="alternate" type="application/rss+xml" href="{feed_url}">'
        if feed_url
        else ""
    )
    top_html = "\n    ".join(f"<p>{line}</p>" for line in chrome_lines_top)
    body_html = "\n    ".join(f"<p>{p}</p>" for p in paragraphs)
    if links:
        link_items = "\n      ".join(
            f'<li><a href="{url}">{anchor}</a></li>' for url, anchor in links
        )
        links_block = (
            f"\n    <p>Sources liées au dossier :</p>\n    <ul>\n      {link_items}\n    </ul>"
        )
    else:
        links_block = ""

    doc = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="synthetic" content="true">
  <meta property="article:published_time" content="{published_iso}">{feed_tag}
  <title>{title}</title>
</head>
<body>
  <header class="synthetic-notice">
    <p>CONTENU SYNTHÉTIQUE — FICTION D'ÉVALUATION CIVISCOPE (#47)</p>
  </header>
  <{root_tag}>
    {top_html}
    <h1>{headline}</h1>
    {body_html}{links_block}
  </{root_tag}>
</body>
</html>
"""
    return doc.encode("utf-8")


def _render_rss_feed(
    *,
    feed_url: str,
    family_id: str,
    items: Sequence[tuple[str, str, str, str]],
) -> bytes:
    """Render an RSS 2.0 feed with RFC 2822 pubDate matching each item's ISO timestamp."""
    xml_items = []
    for item_id, url, title, iso_date in items:
        dt = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
        pub_rfc2822 = format_datetime(dt)
        xml_items.append(
            f"""    <item>
      <guid isPermaLink="false">{item_id}</guid>
      <title>{title}</title>
      <link>{url}</link>
      <pubDate>{pub_rfc2822}</pubDate>
      <description>Synthetic evaluation feed item {item_id}</description>
    </item>"""
        )
    joined = "\n".join(xml_items)
    rss = f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>Flux synthétique {family_id}</title>
    <link>{feed_url}</link>
    <description>Synthetic RSS feed for evaluation family {family_id}</description>
{joined}
  </channel>
</rss>
"""
    return rss.encode("utf-8")


def _build_family_payloads(
    spec: FamilySpec,
    urls: Mapping[str, str],
    feed_url: str,
) -> dict[str, tuple[bytes, list[str], str]]:
    seed_links = [
        (urls["doc_05_denial"], "Voir le communiqué officiel"),
        (urls["doc_07_dispute"], "Lire la contre-expertise technique"),
    ]
    return {
        "doc_01_seed": (
            _render_html_document(
                lang="fr",
                title=spec.seed_headline,
                published_iso="2026-11-10T08:00:00Z",
                feed_url=feed_url,
                root_tag="main",
                chrome_lines_top=(
                    "Publié le 10 novembre 2026 à 08h00 par la cellule d'enquête",
                    "- Accueil",
                ),
                headline=spec.seed_headline,
                paragraphs=(spec.seed_p1, spec.seed_p2, spec.seed_p3),
                links=seed_links,
            ),
            [u for u, _a in seed_links],
            spec.seed_headline,
        ),
        "doc_02_synd": (
            _render_html_document(
                lang="fr",
                title=spec.seed_headline,
                published_iso="2026-11-10T09:15:00Z",
                feed_url=None,
                root_tag="article",
                chrome_lines_top=(
                    "Flux syndiqué - Dépêche du 10 novembre 2026 à 09h15",
                    "Dans cette édition",
                ),
                headline=spec.seed_headline,
                paragraphs=(spec.seed_p1, spec.seed_p2, spec.seed_p3),
                links=[(urls["doc_01_seed"], "Source originale du dossier")],
            ),
            [urls["doc_01_seed"]],
            spec.seed_headline,
        ),
        "doc_03_fr_para": (
            _render_html_document(
                lang="fr",
                title=spec.fr_para_headline,
                published_iso="2026-11-10T10:30:00Z",
                feed_url=None,
                root_tag="main",
                chrome_lines_top=("Article publié le 10 novembre 2026 à 10h30",),
                headline=spec.fr_para_headline,
                paragraphs=(spec.fr_para_p1, spec.fr_para_p2),
                links=[(urls["doc_04_en_para"], "International perspective:")],
            ),
            [urls["doc_04_en_para"]],
            spec.fr_para_headline,
        ),
        "doc_04_en_para": (
            _render_html_document(
                lang="en",
                title=spec.en_para_headline,
                published_iso="2026-11-10T11:45:00Z",
                feed_url=None,
                root_tag="article",
                chrome_lines_top=("Published: November 10, 2026 - 11:45 AM UTC",),
                headline=spec.en_para_headline,
                paragraphs=(spec.en_para_p1, spec.en_para_p2),
                links=[(urls["doc_09_en_diff"], "Related read:")],
            ),
            [urls["doc_09_en_diff"]],
            spec.en_para_headline,
        ),
        "doc_05_denial": (
            _render_html_document(
                lang="fr",
                title=spec.denial_headline,
                published_iso="2026-11-10T14:00:00Z",
                feed_url=None,
                root_tag="main",
                chrome_lines_top=("Diffusé le 10 novembre 2026 à 14h00",),
                headline=spec.denial_headline,
                paragraphs=(spec.denial_p1, spec.denial_p2),
                links=[(urls["doc_06_quote_denial"], "Voir la mise au point complémentaire")],
            ),
            [urls["doc_06_quote_denial"]],
            spec.denial_headline,
        ),
        "doc_06_quote_denial": (
            _render_html_document(
                lang="fr",
                title="Mise au point officielle",
                published_iso="2026-11-10T15:30:00Z",
                feed_url=None,
                root_tag="article",
                chrome_lines_top=("Mise à jour le 10 novembre 2026 à 15h30",),
                headline="Mise au point officielle",
                paragraphs=(
                    f"Rappel de la rumeur diffusée ce matin : « {spec.seed_p1} »",
                    spec.quote_denial_refutation,
                ),
                links=[],
            ),
            [],
            "Mise au point officielle",
        ),
        "doc_07_dispute": (
            _render_html_document(
                lang="fr",
                title=spec.dispute_headline,
                published_iso="2026-11-10T16:45:00Z",
                feed_url=None,
                root_tag="main",
                chrome_lines_top=("Observation du 10 novembre 2026 à 16h45",),
                headline=spec.dispute_headline,
                paragraphs=(spec.dispute_p1, spec.dispute_p2),
                links=[],
            ),
            [],
            spec.dispute_headline,
        ),
        "doc_08_old_year": (
            _render_html_document(
                lang="fr",
                title=spec.seed_headline,
                published_iso="2019-11-10T08:00:00Z",
                feed_url=None,
                root_tag="article",
                chrome_lines_top=(
                    "MODE ARCHIVE WEB - PAGE CAPTURÉE LE 10 NOVEMBRE 2019",
                    "Publié le 10 novembre 2019 à 08h00",
                ),
                headline=spec.seed_headline,
                paragraphs=(spec.old_year_p1, spec.seed_p2),
                links=[],
            ),
            [],
            spec.seed_headline,
        ),
        "doc_09_en_diff": (
            _render_html_document(
                lang="en",
                title=spec.en_diff_place_headline,
                published_iso="2026-11-10T17:15:00Z",
                feed_url=None,
                root_tag="article",
                chrome_lines_top=("Published on November 10, 2026 at 17:15 UTC",),
                headline=spec.en_diff_place_headline,
                paragraphs=(spec.en_diff_place_p1, spec.en_diff_place_p2),
                links=[],
            ),
            [],
            spec.en_diff_place_headline,
        ),
        "doc_10_unrel": (
            _render_html_document(
                lang="fr",
                title="Espace abonné et agenda local",
                published_iso="2026-11-10T18:00:00Z",
                feed_url=None,
                root_tag="main",
                chrome_lines_top=(
                    "Accès Réservé",
                    "Connectez-vous pour consulter les archives.",
                    "Publié le 10 novembre 2026 à 18h00",
                ),
                headline="Agenda associatif du week-end",
                paragraphs=(spec.unrelated_p1,),
                links=[],
            ),
            [],
            "Agenda associatif du week-end",
        ),
    }


def materialize_benchmark_family(spec: FamilySpec, *, data_dir: Path = BENCHMARK_DATA_DIR) -> Path:
    """Materialize one 10-document synthetic evaluation family and return its manifest path."""
    if len(spec.seed_headline) > 45:
        raise ValueError(
            f"Seed headline too long ({len(spec.seed_headline)} > 45): {spec.family_id}"
        )
    if len(spec.quote_denial_refutation) >= 80:
        raise ValueError(f"Quote denial refutation >= 80 chars: {spec.family_id}")

    fam_dir = data_dir / spec.family_id
    fam_dir.mkdir(parents=True, exist_ok=True)

    filenames: dict[str, str] = {}
    urls: dict[str, str] = {}
    for item_id, role, _iso in _ROLE_SCHEDULE:
        h8 = _deterministic_hex8(f"{spec.family_id}:{item_id}:{role}")
        fname = f"synthetic_{h8}.html"
        filenames[item_id] = fname
        host = (
            f"{spec.host_prefix}.example"
            if item_id in ("doc_01_seed", "doc_08_old_year", "doc_10_unrel")
            else f"{spec.host_prefix}-{h8[:4]}.example"
        )
        urls[item_id] = f"http://{host}/{fname}"

    feed_url = f"http://{spec.host_prefix}.example/feed.xml"
    doc_payloads = _build_family_payloads(spec, urls, feed_url)

    manifest_docs: list[dict[str, Any]] = []
    rss_entries: list[tuple[str, str, str, str]] = []
    for item_id, role, iso_date in _ROLE_SCHEDULE:
        html_bytes, expected_links, title = doc_payloads[item_id]
        fname = filenames[item_id]
        (fam_dir / fname).write_bytes(html_bytes)
        rel_path = f"data/synthetic_rerank_eval_2026_v1/{spec.family_id}/{fname}"
        doc_entry: dict[str, Any] = {
            "item_id": item_id,
            "fictional_source_url": urls[item_id],
            "fixture_path": rel_path,
            "declared_publication_date": iso_date,
            "scenario_availability_time": "2026-11-10T20:00:00Z",
            "intended_evidence_role": role,
            "expected_explicit_links": expected_links,
            "reuse_permission": "synthetic_eval_only",
            "sha256": sha256_digest(html_bytes),
        }
        if role == "broken_login_wall":
            doc_entry["fixture_http_status"] = 401
        manifest_docs.append(doc_entry)
        rss_entries.append((item_id, urls[item_id], title, iso_date))

    feed_bytes = _render_rss_feed(feed_url=feed_url, family_id=spec.family_id, items=rss_entries)
    (fam_dir / "feed.xml").write_bytes(feed_bytes)

    manifest_obj = {
        "family_id": spec.family_id,
        "split": "test",
        "synthetic": True,
        "corpus_revision": BENCHMARK_CORPUS_REVISION,
        "replay_mode": "static_snapshot",
        "author": "Salah",
        "second_annotator_review_status": "pending_independent_check_ilias_anas",
        "feed_sha256": sha256_digest(feed_bytes),
        "documents": manifest_docs,
        "ground_truth_relations": list(_GROUND_TRUTH_RELATIONS),
    }
    manifest_path = data_dir / f"dataset_{spec.family_id}.json"
    manifest_path.write_text(json.dumps(manifest_obj, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def materialize_and_check_benchmark_corpus(
    *, data_dir: Path = BENCHMARK_DATA_DIR
) -> dict[str, Any]:
    """Materialize all 20 synthetic evaluation families and verify with ``corpus_check``."""
    data_dir.mkdir(parents=True, exist_ok=True)
    manifest_hashes: dict[str, str] = {}
    problems_found: list[str] = []

    for spec in BENCHMARK_FAMILY_SPECS:
        m_path = materialize_benchmark_family(spec, data_dir=data_dir)
        manifest_hashes[spec.family_id] = sha256_digest(m_path.read_bytes())
        for problem in check_family(m_path, data_dir=data_dir):
            problems_found.append(str(problem))

    if problems_found:
        raise ValueError(f"Benchmark corpus_check reported problems: {problems_found}")

    try:
        rel_dir = str(data_dir.relative_to(REPO_ROOT))
    except ValueError:
        rel_dir = str(data_dir)

    return {
        "corpus_revision": BENCHMARK_CORPUS_REVISION,
        "data_dir": rel_dir,
        "family_count": len(BENCHMARK_FAMILY_SPECS),
        "total_documents": len(BENCHMARK_FAMILY_SPECS) * 10,
        "corpus_check_problems": 0,
        "manifest_sha256": manifest_hashes,
    }


def freeze_benchmark_pools(
    *,
    out_jsonl: Path,
    out_manifest: Path,
    data_dir: Path = BENCHMARK_DATA_DIR,
    modes: Sequence[PassageFilterMode] = BENCHMARK_FILTER_MODES,
    with_neural: bool = True,
    local_files_only: bool = True,
) -> dict[str, Any]:
    """Materialize the 20-family benchmark, build cached Stage-1 pools, and lock SHA-256."""
    corpus_meta = materialize_and_check_benchmark_corpus(data_dir=data_dir)
    loaded = load_families(
        [s.family_id for s in BENCHMARK_FAMILY_SPECS],
        data_dir=data_dir,
        allowed_splits=("test",),
    )
    cases = tuple(f.case for f in loaded)
    roles_by_family: Mapping[str, Mapping[str, str]] = {f.family_id: f.roles for f in loaded}

    e5_backend: EmbeddingBackend = (
        load_sentence_transformer_backend(local_files_only=local_files_only)
        if with_neural
        else zero_embedding_backend
    )

    all_pools: list[FamilyPairPool] = []
    pool_summaries: list[dict[str, Any]] = []

    for scope in ("in_family", "pooled"):
        for mode in modes:
            mode_pools = build_pools_for_scope(
                cases,
                roles_by_family,
                scope=scope,
                filter_mode=mode,
                e5_backend=e5_backend,
            )
            all_pools.extend(mode_pools)
            pool_summaries.append(
                {
                    "scope": scope,
                    "filter_mode": mode,
                    "families": len(mode_pools),
                    "mean_seed_passages": round(
                        sum(p.seed_passage_count for p in mode_pools) / len(mode_pools), 2
                    ),
                    "mean_gold_semantic_survival_at_10": round(
                        sum(p.gold_semantic_survival_at_n[10] for p in mode_pools)
                        / len(mode_pools),
                        4,
                    ),
                    "mean_gold_semantic_survival_at_20": round(
                        sum(p.gold_semantic_survival_at_n[20] for p in mode_pools)
                        / len(mode_pools),
                        4,
                    ),
                    "mean_gold_semantic_survival_at_30": round(
                        sum(p.gold_semantic_survival_at_n[30] for p in mode_pools)
                        / len(mode_pools),
                        4,
                    ),
                    "mean_gold_all_survival_at_20": round(
                        sum(p.gold_all_survival_at_n[20] for p in mode_pools) / len(mode_pools),
                        4,
                    ),
                }
            )

    preflight = verify_cloud_api_preflight_budget(all_pools)
    pools_sha256 = save_frozen_pools(all_pools, out_jsonl)

    try:
        rel_jsonl = str(out_jsonl.relative_to(REPO_ROOT))
    except ValueError:
        rel_jsonl = str(out_jsonl)

    manifest_summary = {
        "protocol": "docs/evaluation/gpu-reranker-protocol.md",
        "benchmark_corpus": corpus_meta,
        "e5_stage1_model": {"id": E5_SMALL_MODEL_ID, "revision": E5_SMALL_REVISION},
        "with_neural": with_neural,
        "candidate_pools_jsonl_path": rel_jsonl,
        "candidate_pools_sha256": pools_sha256,
        "total_frozen_pools": len(all_pools),
        "pool_summaries": pool_summaries,
        "cloud_api_preflight": preflight,
    }
    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.write_text(json.dumps(manifest_summary, indent=2) + "\n", encoding="utf-8")
    return manifest_summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Materialize the 20-family synthetic benchmark and freeze Stage-1 pools (#47)."
    )
    parser.add_argument(
        "--out-jsonl",
        type=Path,
        default=REPO_ROOT
        / "docs/evaluation/results/reranker-pilot-2026-11-25/benchmark_candidate_pools_top30.jsonl",
    )
    parser.add_argument(
        "--out-manifest",
        type=Path,
        default=REPO_ROOT
        / "docs/evaluation/results/reranker-pilot-2026-11-25/benchmark-freeze-manifest.json",
    )
    parser.add_argument(
        "--without-neural",
        action="store_true",
        help="Use zero vectors instead of E5-small (for fast unit tests without ML dependencies)",
    )
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="Allow downloading pinned Hugging Face weights on Colab or clean hosts",
    )
    args = parser.parse_args(argv)
    freeze_benchmark_pools(
        out_jsonl=args.out_jsonl,
        out_manifest=args.out_manifest,
        with_neural=not args.without_neural,
        local_files_only=not args.allow_download,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
