"""What content_only and near_copies would change, replayed on the nine train families.

Each family is collected by the fixture collector as in production. Its observed relationships
are then rebuilt from the same acquisitions with each option, and the run goes through BM25
analysis, assembly and the evidence-request rules again. Nothing else changes, so every
difference comes from the shared-text rule. ``ville_a`` is refused.

    uv run python evaluation/observed_text_replay.py --out observed-text-replay.json
"""

import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path

from civiscope_api.acquisition.collector import observed_relationships
from civiscope_api.checkpoint_corpus import (
    DATA_DIR,
    FixtureFamily,
    acquisition_request,
    collect_corpus,
    load_corpus,
)
from civiscope_api.contracts import RelationshipType
from civiscope_api.gaps import Publication, derive_requests
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import provider_for_mode, with_anchor

OPTIONS = {
    "current": {},
    "content_only": {"content_only": True},
    "near_copies": {"near_copies": True},
    "both": {"content_only": True, "near_copies": True},
}
INVESTIGATION = "0b5e7a3c-41a1-4e41-9e41-b00eb1e00041"


TRAIN_FAMILIES = (
    "alpes_token",
    "badge_rh",
    "boue_bleue_toxique",
    "ia_education",
    "maxiburger_insectes",
    "montre_pulsex",
    "pluie_oiseaux",
    "satellite_pathogene",
    "tgv_sismique",
)


def families() -> list[str]:
    """The nine train families, named explicitly: the data folder is never listed."""
    for name in TRAIN_FAMILIES:
        if "ville_a" in name:
            raise RuntimeError(f"Refusing to access reserved holdout: {name}")
    return list(TRAIN_FAMILIES)


def replay(family_id: str) -> dict:
    family = FixtureFamily(DATA_DIR / family_id, DATA_DIR / f"dataset_{family_id}.json")
    manifest = json.loads(family.manifest.read_text())
    roles = {d["fictional_source_url"]: d["intended_evidence_role"] for d in manifest["documents"]}
    request = acquisition_request(
        "job-replay", INVESTIGATION, load_corpus(family).seed_urls[0], family
    )
    run = asyncio.run(collect_corpus(request, "test", family=family))
    role = {a.version_id: roles.get(a.source_url, "?") for a in run.artifacts}
    seed = next(v for v, r in role.items() if r == "seed")
    artifacts = {a.version_id: a for a in run.artifacts}
    provider = with_anchor(provider_for_mode("bm25"), seed)
    out = {}
    for name, options in OPTIONS.items():
        relationships = observed_relationships(
            run.acquisitions, artifacts, passage_structure=run.passage_structure, **options
        )
        replayed = run.model_copy(update={"relationships": tuple(relationships)})
        version = assemble_investigation(replayed, analyze(replayed, provider))
        requests = derive_requests(
            Publication(version=version, run=replayed, included_runs=(replayed,))
        )
        shared = [r for r in relationships if r.relationship_type is RelationshipType.SHARED_TEXT]
        corroboration = next(
            q for q in requests.requests if q.kind.value == "insufficient_independent_corroboration"
        )
        connected = sorted(
            role[ref.artifact_version_id]
            for ref in corroboration.references
            if ref.role.value == "connected_page"
            and any(c.value == "shared_text" for c in ref.connections)
        )
        out[name] = {
            "shared_text_pairs": sorted(
                sorted((role[r.source_version_id], role[r.target_version_id])) for r in shared
            ),
            "connected_by_shared_text": connected,
            "requests": dict(Counter(q.kind.value for q in requests.requests)),
            "date_request_ids": sorted(
                q.request_id
                for q in requests.requests
                if q.kind.value == "conflicting_publication_date"
            ),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    rows = {name: replay(name) for name in families()}
    changes = {}
    for name in OPTIONS:
        if name == "current":
            continue
        changes[name] = {
            "families_with_different_shared_text": sum(
                r[name]["shared_text_pairs"] != r["current"]["shared_text_pairs"]
                for r in rows.values()
            ),
            "families_with_different_requests": sum(
                r[name]["requests"] != r["current"]["requests"] for r in rows.values()
            ),
            "families_with_different_date_request_ids": sum(
                r[name]["date_request_ids"] != r["current"]["date_request_ids"]
                for r in rows.values()
            ),
            "pages_newly_connected_by_shared_text": sorted(
                role
                for r in rows.values()
                for role in (
                    Counter(r[name]["connected_by_shared_text"])
                    - Counter(r["current"]["connected_by_shared_text"])
                ).elements()
            ),
            "pages_no_longer_connected": sorted(
                role
                for r in rows.values()
                for role in (
                    Counter(r["current"]["connected_by_shared_text"])
                    - Counter(r[name]["connected_by_shared_text"])
                ).elements()
            ),
        }
    result = {"families": len(rows), "changes_vs_current": changes, "per_family": rows}
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(changes, indent=1))


if __name__ == "__main__":
    main()
