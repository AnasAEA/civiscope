"""Evaluate claim comparison against the archived WMO and NASA demo captures."""

import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import bm25s
import numpy as np
from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH
from claim_comparison_demo import DemoBundle

from civiscope_api.claim_comparison import ComparisonClaim, compare_claim
from civiscope_api.claim_comparison.rules import normalized
from civiscope_api.retrieval.bm25 import BM25Baseline, _tokenize

_WMO = "av_aec5e97a2496e0d8787be4d598bd74c7"
_WMO_COPY = "av_b3982721ef43d3cdebc77665a555677e"
_MET = "av_df2bbd86c450f69bac2eb7e20d9483bd"
_ERA5 = "av_720a4dcd99aacc910f4c88336ae92157"
_DART = "av_4313f04ac270c25acf31a6da6cf96f29"

_WMO_ALL = "Every WMO dataset exceeded 1.5°C in 2024."
_DART_32 = "DART changed Dimorphos’s orbital period by 32 minutes."


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    claim: str | None
    artifact: str
    passage: str
    expected: str
    # Only the repeat case uses a real reported claim instead of an authored control.
    claim_passage: str | None = None

    @property
    def selector(self) -> str:
        return f"{self.artifact}:{self.passage}"


WMO_CASES = (
    Case("wmo-all", _WMO_ALL, _WMO, "p0014", "contradicts"),
    Case(
        "wmo-not-all", "Not all six WMO datasets exceeded 1.5°C in 2024.", _WMO, "p0014", "supports"
    ),
    Case(
        "wmo-some-below",
        "Some WMO temperature datasets did not exceed 1.5°C in 2024.",
        _WMO,
        "p0014",
        "supports",
    ),
    Case(
        "wmo-none",
        "None of the six WMO datasets exceeded 1.5°C in 2024.",
        _WMO,
        "p0014",
        "insufficient",
    ),
    Case(
        "wmo-some-above",
        "Some WMO temperature datasets exceeded 1.5°C in 2024.",
        _WMO,
        "p0014",
        "insufficient",
    ),
    Case(
        "wmo-wrong-year", "Every WMO dataset exceeded 1.5°C in 2023.", _WMO, "p0014", "insufficient"
    ),
    Case(
        "wmo-wrong-group",
        "Every 5 WMO datasets exceeded 1.5°C in 2024.",
        _WMO,
        "p0014",
        "insufficient",
    ),
    Case(
        "wmo-different-threshold",
        "Every WMO dataset exceeded 1.3°C in 2024.",
        _WMO,
        "p0014",
        "insufficient",
    ),
    Case("wmo-met-office-only", _WMO_ALL, _MET, "p0006", "insufficient"),
    Case("wmo-era5-only", _WMO_ALL, _ERA5, "p0020", "insufficient"),
    Case("wmo-consolidated-estimate", _WMO_ALL, _WMO, "p0008", "insufficient"),
    Case("wmo-long-term", _WMO_ALL, _WMO, "p0013", "insufficient"),
    Case("wmo-repeated", None, _WMO_COPY, "p0018", "repeated", f"{_WMO}:p0014"),
)
DART_CASES = (
    Case(
        "dart-seconds",
        "DART changed Dimorphos’s orbital period by 32 seconds.",
        _DART,
        "p0009",
        "contradicts",
    ),
    Case("dart-minutes", _DART_32, _DART, "p0009", "supports"),
    Case(
        "dart-converted",
        "DART changed the orbital period of Dimorphos by 1920 seconds.",
        _DART,
        "p0009",
        "supports",
    ),
    Case(
        "dart-margin",
        "DART changed Dimorphos’s orbital period by 31 minutes.",
        _DART,
        "p0009",
        "insufficient",
    ),
    Case(
        "dart-exact",
        "DART changed Dimorphos’s orbital period by exactly 32 minutes.",
        _DART,
        "p0009",
        "insufficient",
    ),
    Case(
        "dart-negation",
        "DART did not change Dimorphos’s orbital period.",
        _DART,
        "p0009",
        "contradicts",
    ),
    Case(
        "dart-direction",
        "DART lengthened Dimorphos’s orbital period by 32 minutes.",
        _DART,
        "p0009",
        "contradicts",
    ),
    Case(
        "dart-wrong-body",
        "DART changed Didymos’s orbital period by 32 minutes.",
        _DART,
        "p0009",
        "insufficient",
    ),
    Case("dart-same-topic", _DART_32, _DART, "p0007", "insufficient"),
    Case(
        "dart-benchmark",
        "DART changed Dimorphos’s orbital period by 73 seconds.",
        _DART,
        "p0010",
        "insufficient",
    ),
    Case("dart-date", "DART hit Dimorphos on September 26.", _DART, "p0009", "supports"),
    Case("dart-wrong-day", "DART hit Dimorphos on September 27.", _DART, "p0009", "contradicts"),
    Case("dart-year-absent", "DART hit Dimorphos on 2022-09-26.", _DART, "p0009", "insufficient"),
    Case(
        "dart-publication-date",
        "DART hit Dimorphos on October 11, 2022.",
        _DART,
        "p0003",
        "insufficient",
    ),
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{4,}", normalized(text))) - set(STOPWORDS_EN + STOPWORDS_FRENCH)


def _lexical_ranks(passages: list[str], claims: list[str]):
    baseline = BM25Baseline()
    model = bm25s.BM25(method="lucene", k1=baseline.k1, b=baseline.b)
    model.index(_tokenize(passages), show_progress=False)
    queries = [
        " ".join(sorted(_terms(claim) | set(re.findall(r"\b\d+\b", claim)))) for claim in claims
    ]
    return model.retrieve(_tokenize(queries), k=len(passages), show_progress=False)


def _counts(rows: list[dict], method: str) -> dict:
    false_supports = [
        row for row in rows if row[method] == "supports" and row["gold"] != "supports"
    ]
    decisive = {"supports", "contradicts"}
    return {
        "cases": len(rows),
        "decisive": sum(row[method] in decisive for row in rows),
        "correct_decisive": sum(
            row[method] == row["gold"] and row[method] in decisive for row in rows
        ),
        "contradicts": sum(row[method] == "contradicts" for row in rows),
        "abstentions": sum(row[method] not in decisive for row in rows),
        "missed_decisive": sum(
            row["gold"] in decisive and row[method] not in decisive for row in rows
        ),
        "correct": sum(row[method] == row["gold"] for row in rows),
        "supports": sum(row[method] == "supports" for row in rows),
        "true_supports": sum(row[method] == row["gold"] == "supports" for row in rows),
        "false_supports": len(false_supports),
        "false_supports_by_gold": dict(Counter(row["gold"] for row in false_supports)),
        "false_support_case_ids": [row["id"] for row in false_supports],
        "non_support_cases": sum(row["gold"] != "supports" for row in rows),
    }


def _nli_label(entail: float, contradict: float) -> str:
    if contradict >= 0.6:
        return "contradicts"
    return "supports" if entail >= 0.5 else "insufficient"


def evaluate(root: Path, *, semantic: bool = False) -> dict:
    if semantic:
        import torch
        from huggingface_hub import try_to_load_from_cache

        from civiscope_api.retrieval.encoder import EncoderSpec, load_sentence_transformer_backend
        from civiscope_api.retrieval.verifier import XNLI_MODEL_ID, load_xnli_backend

        torch.set_num_threads(2)
        nli = load_xnli_backend(local_files_only=True)
        embed = load_sentence_transformer_backend(local_files_only=True)
        nli_revision = Path(try_to_load_from_cache(XNLI_MODEL_ID, "config.json")).parent.name
    rows = []
    rankings = []
    digests = {}
    elapsed = Counter()
    for name, cases in (("wmo", WMO_CASES), ("dart", DART_CASES)):
        path = root / f"{name}-analysis.json"
        digests[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        bundle = DemoBundle.load(path)
        selectors = list(dict.fromkeys(case.selector for case in cases))
        candidates = [bundle.passage(selector) for selector in selectors]
        passages = [candidate.span.quote for candidate in candidates]
        claims = [
            ComparisonClaim(claim_id=case.id, text=case.claim)
            if case.claim is not None
            else ComparisonClaim(
                claim_id=case.id,
                text=(span := bundle.passage(case.claim_passage).span).quote,
                span=span,
            )
            for case in cases
        ]
        start = perf_counter()
        indices, scores = _lexical_ranks(passages, [claim.text for claim in claims])
        elapsed["bm25"] += perf_counter() - start
        if semantic:
            start = perf_counter()
            vectors = embed(
                [f"query: {claim.text}" for claim in claims]
                + [f"passage: {text}" for text in passages]
            )
            e5_scores = vectors[: len(claims)] @ vectors[len(claims) :].T
            elapsed["e5"] += perf_counter() - start
        for i, (case, claim) in enumerate(zip(cases, claims, strict=True)):
            index = selectors.index(case.selector)
            candidate = candidates[index]
            quote = candidate.span.quote
            start = perf_counter()
            comparison = compare_claim(claim, [candidate], bundle.artifacts)
            elapsed["rules"] += perf_counter() - start
            rule = comparison.evidence[0]
            lexical = (
                scores[i, np.flatnonzero(indices[i] == index)[0]] > 0
                and len(_terms(claim.text) & _terms(quote)) >= 2
            )
            row = {
                "id": case.id,
                "passage": case.selector,
                "gold": case.expected,
                "rules": rule.relationship,
                "rule_reason": rule.reason,
                "bm25_proxy": "supports" if lexical else "insufficient",
            }
            if semantic:
                start = perf_counter()
                row["xnli"] = _nli_label(*nli(claim.text, quote))
                elapsed["xnli"] += perf_counter() - start
            rows.append(row)
            if case.expected in ("supports", "contradicts"):
                ranking = {"id": case.id, "bm25_top1_matches": int(indices[i, 0]) == index}
                if semantic:
                    ranking["e5_top1_matches"] = int(np.argmax(e5_scores[i])) == index
                rankings.append(ranking)
    methods = ["rules", "bm25_proxy", "xnli"] if semantic else ["rules", "bm25_proxy"]
    return {
        "bundle_sha256": digests,
        "model_revisions": {"e5": EncoderSpec().revision, "xnli": nli_revision} if semantic else {},
        "pair_metrics": {method: _counts(rows, method) for method in methods},
        "top1": {
            "cases": len(rankings),
            **{
                method: sum(row[f"{method}_top1_matches"] for row in rankings)
                for method in (["bm25", "e5"] if semantic else ["bm25"])
            },
        },
        "inference_seconds": {key: round(value, 4) for key, value in elapsed.items()},
        "cases": rows,
        "ranked_cases": rankings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle_directory", type=Path)
    parser.add_argument("--semantic", action="store_true", help="use cached E5 and XNLI models")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.bundle_directory, semantic=args.semantic), indent=2))


if __name__ == "__main__":
    main()
