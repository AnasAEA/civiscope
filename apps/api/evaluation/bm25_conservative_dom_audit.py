"""Audit conservative_dom filtering with BM25 across train_9: denial preservation & spans.

Compares production SeedAnchoredBM25(passage_filter='none') vs
SeedAnchoredBM25(passage_filter='conservative_dom') across all 9 training families
without modifying defaults or touching reserved held-out data (ville_a excluded).
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    InferredRelationship,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.retrieval import chunk_artifacts, keep_passage_conservative_dom

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data/synthetic"


def assert_not_holdout(value: str | Path) -> None:
    if "ville_a" in str(value).casefold():
        raise RuntimeError(f"Refusing to access reserved holdout: {value}")


def _load_train_docs() -> tuple[list[str], list[dict]]:
    family_ids = sorted(
        p.stem.removeprefix("dataset_")
        for p in DATA_DIR.glob("dataset_*.json")
        if "ville_a" not in p.name and "demo_dev" not in p.name
    )
    collected_at = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    records: list[dict] = []
    for fid in family_ids:
        assert_not_holdout(fid)
        manifest = json.loads((DATA_DIR / f"dataset_{fid}.json").read_text(encoding="utf-8"))
        assert manifest.get("split") == "train"
        policy = SourcePolicyRef(policy_id=f"eval-{fid}", version="1")
        for entry in manifest["documents"]:
            html_path = REPO_ROOT / entry["fixture_path"]
            assert_not_holdout(html_path)
            raw_html = html_path.read_bytes()
            url = entry["fictional_source_url"]
            role = entry["intended_evidence_role"]
            ex = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
            art_id = artifact_id_for(url)
            t_dig = text_digest(ex.text)
            ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
            c_dig = sha256_digest(raw_html)
            art = ArtifactVersion(
                artifact_id=art_id,
                version_id=ver_id,
                source_url=url,
                provenance=ProvenanceRef(
                    run_id=f"audit-{fid}",
                    requested_url=url,
                    collected_at=collected_at,
                    connector=ConnectorKind.FIXTURE,
                    source_policy=policy,
                    discovery_method=(
                        DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED
                    ),
                ),
                title=ex.title,
                language=ex.language,
                text=ex.text,
                passages=tuple(
                    Passage(passage_id=f"p{i:04d}", start=s, end=e)
                    for i, (s, e) in enumerate(ex.passages)
                ),
                extraction=EXTRACTION_METHOD,
                content_digest=c_dig,
                text_digest=t_dig,
                declared_published_at=ex.declared_published_at,
            )
            struct = ArtifactPassageStructure(
                version_id=ver_id,
                content_digest=c_dig,
                meta_version=PASSAGE_STRUCTURE_META_VERSION,
                passages=ex.passage_meta,
            )
            records.append(
                {
                    "family_id": fid,
                    "role": role,
                    "fixture_path": entry["fixture_path"],
                    "artifact": art,
                    "structure": struct,
                }
            )
    return family_ids, records


def _ranked(
    provider: SeedAnchoredBM25,
    docs: list[dict],
) -> list[InferredRelationship]:
    arts = tuple(d["artifact"] for d in docs)
    structs = tuple(d["structure"] for d in docs)
    rels = [
        r
        for r in provider.related(arts, passage_structure=structs)
        if isinstance(r, InferredRelationship)
    ]
    rels.sort(key=lambda r: (-r.score, r.target_version_id))
    return rels


def run_audit() -> dict:
    family_ids, records = _load_train_docs()
    bm_none = SeedAnchoredBM25(passage_filter="none")
    bm_dom = SeedAnchoredBM25(passage_filter="conservative_dom")

    dropped_ranges: dict[tuple[str, int, int], str] = {}
    role_passage_counts: dict[str, dict[str, int]] = {}
    denial_dropped_passages: list[dict] = []

    for rec in records:
        art: ArtifactVersion = rec["artifact"]
        st: ArtifactPassageStructure = rec["structure"]
        kept_pids = {
            c.passage_id
            for c in chunk_artifacts(
                (art,), passage_filter="conservative_dom", passage_structure=(st,)
            )
        }
        bucket = role_passage_counts.setdefault(
            rec["role"], {"docs": 0, "total_passages": 0, "kept_passages": 0, "dropped_passages": 0}
        )
        bucket["docs"] += 1
        bucket["total_passages"] += len(art.passages)
        bucket["kept_passages"] += len(kept_pids)
        bucket["dropped_passages"] += len(art.passages) - len(kept_pids)

        for p, meta in zip(art.passages, st.passages, strict=True):
            raw_text = art.text[p.start : p.end]
            kept = keep_passage_conservative_dom(raw_text, meta)
            assert kept == (p.passage_id in kept_pids)
            if not kept:
                dropped_ranges[(art.version_id, p.start, p.end)] = rec["fixture_path"]
                if "denial" in rec["role"]:
                    denial_dropped_passages.append(
                        {
                            "family": rec["family_id"],
                            "fixture_path": rec["fixture_path"],
                            "passage_id": p.passage_id,
                            "block_tag": meta.block_tag,
                            "in_header": meta.in_header,
                            "in_chrome_container": meta.in_chrome_container,
                            "css_chrome_match": meta.css_chrome_match,
                            "link_density": round(meta.link_density, 3),
                            "text": raw_text,
                        }
                    )

    by_vid = {d["artifact"].version_id: d for d in records}

    def _span_in_dropped(vid: str, start: int, end: int) -> bool:
        return any(
            d_vid == vid and not (end <= d_s or start >= d_e)
            for (d_vid, d_s, d_e) in dropped_ranges
        )

    def _audit_scope(
        rels_by_fam: dict[str, tuple[list[InferredRelationship], list[InferredRelationship]]],
    ) -> dict:
        per_family: dict[str, dict] = {}
        none_boiler = 0
        none_total = 0
        dom_boiler = 0
        dom_total = 0
        none_examples: list[dict] = []
        lost_relations: list[dict] = []

        for fid, (rn, rd) in rels_by_fam.items():
            den_doc = next(d for d in records if d["family_id"] == fid and "denial" in d["role"])
            den_vid = den_doc["artifact"].version_id

            def _den_info(
                rels: list[InferredRelationship], target_vid: str = den_vid
            ) -> dict | None:
                for idx, rel in enumerate(rels, 1):
                    if rel.target_version_id == target_vid:
                        target_spans = [
                            sp
                            for sp in rel.supporting_spans
                            if sp.artifact_version_id == target_vid
                        ]
                        first_quote = target_spans[0].quote if target_spans else ""
                        in_boiler = any(
                            _span_in_dropped(sp.artifact_version_id, sp.start, sp.end)
                            for sp in target_spans
                        )
                        return {
                            "rank": idx,
                            "score": round(rel.score, 4),
                            "cited_quote": first_quote,
                            "cited_dropped_boilerplate": in_boiler,
                        }
                return None

            per_family[fid] = {
                "denial_fixture": den_doc["fixture_path"],
                "bm25_none": _den_info(rn),
                "bm25_conservative_dom": _den_info(rd),
            }

            none_targets = {r.target_version_id: r for r in rn}
            dom_targets = {r.target_version_id: r for r in rd}
            for vid, rel in none_targets.items():
                if vid not in dom_targets:
                    t_rec = by_vid[vid]
                    t_spans = [
                        sp.quote for sp in rel.supporting_spans if sp.artifact_version_id == vid
                    ]
                    lost_relations.append(
                        {
                            "query_family": fid,
                            "target_family": t_rec["family_id"],
                            "target_role": t_rec["role"],
                            "target_fixture": t_rec["fixture_path"],
                            "bm25_none_score": round(rel.score, 4),
                            "bm25_none_target_spans": t_spans,
                        }
                    )

            for rel in rn:
                none_total += 1
                t_spans = [
                    sp
                    for sp in rel.supporting_spans
                    if sp.artifact_version_id == rel.target_version_id
                ]
                if any(
                    _span_in_dropped(sp.artifact_version_id, sp.start, sp.end) for sp in t_spans
                ):
                    none_boiler += 1
                    t_rec = by_vid[rel.target_version_id]
                    if len(none_examples) < 15:
                        none_examples.append(
                            {
                                "query_family": fid,
                                "target_fixture": t_rec["fixture_path"],
                                "target_role": t_rec["role"],
                                "quote": t_spans[0].quote,
                            }
                        )
            for rel in rd:
                dom_total += 1
                t_spans = [
                    sp
                    for sp in rel.supporting_spans
                    if sp.artifact_version_id == rel.target_version_id
                ]
                if any(
                    _span_in_dropped(sp.artifact_version_id, sp.start, sp.end) for sp in t_spans
                ):
                    dom_boiler += 1

        return {
            "bm25_none_target_spans_in_boilerplate": f"{none_boiler}/{none_total}",
            "bm25_conservative_dom_target_spans_in_boilerplate": f"{dom_boiler}/{dom_total}",
            "sample_bm25_none_boilerplate_spans": none_examples,
            "dropped_relationships_count": len(lost_relations),
            "dropped_relationships_sample": lost_relations[:20],
            "denial_per_family": per_family,
        }

    in_family_pairs: dict[str, tuple[list[InferredRelationship], list[InferredRelationship]]] = {}
    all_corpus_pairs: dict[str, tuple[list[InferredRelationship], list[InferredRelationship]]] = {}
    for fid in family_ids:
        fam_docs = [d for d in records if d["family_id"] == fid]
        seed = next(d for d in fam_docs if d["role"] == "seed")
        fam_ordered = [seed, *(d for d in fam_docs if d is not seed)]
        in_family_pairs[fid] = (_ranked(bm_none, fam_ordered), _ranked(bm_dom, fam_ordered))

        all_ordered = [seed, *(d for d in records if d is not seed)]
        all_corpus_pairs[fid] = (_ranked(bm_none, all_ordered), _ranked(bm_dom, all_ordered))

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "holdout_verified_untouched": "ville_a",
        "role_passage_counts": role_passage_counts,
        "denial_dropped_passages_count": len(denial_dropped_passages),
        "denial_dropped_passages": denial_dropped_passages,
        "in_family_audit": _audit_scope(in_family_pairs),
        "all_72_audit": _audit_scope(all_corpus_pairs),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT
        / "docs/evaluation/results/linux-amd64-e5-cpu-2026-11-26/bm25_conservative_dom_audit.json",
    )
    args = parser.parse_args()
    out_path = args.output if args.output.is_absolute() else REPO_ROOT / args.output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report = run_audit()
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    print(
        "In-family audit:",
        report["in_family_audit"]["bm25_none_target_spans_in_boilerplate"],
        "->",
        report["in_family_audit"]["bm25_conservative_dom_target_spans_in_boilerplate"],
    )
    print(
        "All-72 audit:",
        report["all_72_audit"]["bm25_none_target_spans_in_boilerplate"],
        "->",
        report["all_72_audit"]["bm25_conservative_dom_target_spans_in_boilerplate"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
