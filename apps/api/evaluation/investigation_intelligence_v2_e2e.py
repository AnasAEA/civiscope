"""Does the V2 assessor make the evidence requests more useful? End to end, train families only.

Each family is collected by the real collector from its fixture server, analysed by a provider,
assembled into a machine version and turned into evidence requests by the unchanged rules
(evidence-request-1). Only the database is left out, as in tests/gaps/conftest.py.

    PYTHONPATH=. uv run --offline --with torch --with sentence-transformers --with transformers \
        python evaluation/investigation_intelligence_v2_e2e.py --out results.json
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from civiscope_api.assessment.assessor import COPY_LIMITATION, ClaimEvidenceAssessor, StanceOptions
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

INVESTIGATION = "0b5e7a3c-41a1-4e41-9e41-b00eb1e00041"
SUPPORT = {"syndication", "multilingual_paraphrase"}
ELIGIBLE = {"multilingual_paraphrase"}  # says the same thing, does not repeat the text
CONTRADICT = {"denial", "opposing_cause"}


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


def evaluate(family_id: str, providers: dict) -> dict:
    family = FixtureFamily(DATA_DIR / family_id, DATA_DIR / f"dataset_{family_id}.json")
    raw = json.loads(family.manifest.read_text())
    role_by_url = {d["fictional_source_url"]: d["intended_evidence_role"] for d in raw["documents"]}
    seed = load_corpus(family).seed_urls[0]
    request = acquisition_request("job-v2", INVESTIGATION, seed, family)
    run = asyncio.run(collect_corpus(request, "test", family=family))
    role = {a.version_id: role_by_url.get(a.source_url, "?") for a in run.artifacts}
    collected = Counter(role.values())
    seed_vid = next(v for v, r in role.items() if r == "seed")
    by_vid = {a.version_id: a for a in run.artifacts}
    out = {"collected": dict(collected)}
    for name, provider in providers.items():
        t0 = time.perf_counter()
        analysis = analyze(run, with_anchor(provider, seed_vid))
        elapsed = time.perf_counter() - t0
        version = assemble_investigation(run, analysis)
        requests = derive_requests(Publication(version=version, run=run, included_runs=(run,)))
        kinds = Counter(r.kind.value for r in requests.requests)
        corroboration = next(
            r for r in requests.requests if r.kind.value == "insufficient_independent_corroboration"
        )
        candidates = [
            role[c.artifact_version_id]
            for c in corroboration.candidate.items
            if c.artifact_version_id in role
        ]
        typed = Counter()
        opposing, same = [], []
        spans = invalid = copy_same = 0
        for rel in version.relationships:
            typed[rel.relationship_type.value] += 1
            for span in rel.supporting_spans:
                spans += 1
                invalid += not by_vid[span.artifact_version_id].supports(span)
            if COPY_LIMITATION in getattr(rel, "limitations", ()):
                copy_same += 1
            other = (
                rel.target_version_id
                if rel.source_version_id == seed_vid
                else rel.source_version_id
            )
            if rel.relationship_type is RelationshipType.OPPOSING_STANCE:
                opposing.append(role.get(other, "?"))
            if rel.relationship_type is RelationshipType.SAME_ASSERTION:
                same.append(role.get(other, "?"))
        reachable_eligible = sum(n for r, n in collected.items() if r in ELIGIBLE)
        reachable_contra = sum(n for r, n in collected.items() if r in CONTRADICT)
        signatures = [
            (r.kind.value, tuple(sorted(ref.artifact_version_id for ref in r.references)))
            for r in requests.requests
        ]
        out[name] = {
            "analysis_s": round(elapsed, 3),
            "method": f"{analysis.method.name} {analysis.method.version}",
            "relationship_types": dict(typed),
            "requests": dict(kinds),
            "duplicate_requests": len(signatures) - len(set(signatures)),
            "cited_spans": spans,
            "invalid_spans": invalid,
            "copies_flagged": copy_same,
            "corroboration_candidates": candidates,
            "candidate_hits": sum(1 for c in candidates if c in ELIGIBLE),
            "false_corroboration_candidates": sum(1 for c in candidates if c not in ELIGIBLE),
            "eligible_collected": reachable_eligible,
            "same_assertion_roles": same,
            "opposing_roles": opposing,
            "contradictions_surfaced": sum(1 for r in opposing if r in CONTRADICT),
            "contradictions_collected": reachable_contra,
            "false_opposing": sum(1 for r in opposing if r not in CONTRADICT),
            "false_same_assertion": sum(1 for r in same if r not in SUPPORT),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--quantization", default="fp32", choices=("fp32", "int8"))
    args = parser.parse_args()
    # S6 is the pre-registered stance design. S7 (relevance gate) and S9 (gates on both
    # directions, relevance on support only) were chosen after looking at results.
    s6 = ClaimEvidenceAssessor(
        options=StanceOptions(), quantization=args.quantization, stance="research"
    )
    s7 = ClaimEvidenceAssessor(
        options=StanceOptions(relevance_gate=0.5),
        quantization=args.quantization,
        stance="research",
    )
    s9 = ClaimEvidenceAssessor(
        options=StanceOptions(
            relevance_gate=0.5, relevance_gate_scope="support", gate_contradictions=True
        ),
        quantization=args.quantization,
        stance="research",
    )
    t0 = time.perf_counter()
    s6.prepare()
    prepare_s = time.perf_counter() - t0
    providers = {
        "B0_bm25_none": provider_for_mode("bm25"),
        "V2_S6_no_gate": s6,
        "V2_S7_relevance_gate": s7,
        "V2_S9_gates_both_relevance_on_support": s9,
    }
    rows = {name: evaluate(name, providers) for name in families()}
    totals = {}
    for arm in providers:
        keys = [k for k, v in next(iter(rows.values()))[arm].items() if isinstance(v, int)]
        totals[arm] = {k: sum(r[arm][k] for r in rows.values()) for k in keys}
        totals[arm]["analysis_s_median"] = sorted(r[arm]["analysis_s"] for r in rows.values())[
            len(rows) // 2
        ]
    result = {"prepare_s": round(prepare_s, 2), "totals": totals, "per_family": rows}
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(totals, indent=1))


if __name__ == "__main__":
    main()
