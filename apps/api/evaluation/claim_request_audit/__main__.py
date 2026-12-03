"""Run the development audit or preview one saved format-1 bundle."""

import argparse
import json
from collections import Counter
from pathlib import Path

from civiscope_api.contracts import InvestigationRunResult
from civiscope_api.contracts.examples import (
    SEED_URL,
    _fetched,
    example_artifact,
    example_run_result,
)
from civiscope_api.gaps.claims import extract_claims
from civiscope_api.gaps.contracts import RequestKind
from civiscope_api.gaps.demo_reassembly import publish_initial_version
from civiscope_api.review.requests import EvidenceRequestsResponse
from evaluation.claim_request_audit.experiment import REQUESTS, candidates, preview, rank
from evaluation.replay_claim_requests import load_bundle

_BASELINE_RECORDS = {
    "Find the source of this figure": "measurement",
    "Find records for the datasets in this claim": "measurement",
    "Find a primary record for this date": "event_record",
}


def development_run(text: str, language: str) -> InvestigationRunResult:
    seed = example_artifact(SEED_URL, text, title="Development example")
    seed = seed.model_copy(update={"language": language})
    return InvestigationRunResult.model_validate(
        {
            **example_run_result().model_dump(),
            "artifacts": (seed,),
            "acquisitions": (_fetched(seed, parent=None),),
            "discovery_trace": (),
            "relationships": (),
        }
    )


def _score(rows: list[dict], method: str) -> dict:
    counts = Counter()
    by_kind: dict[str, Counter] = {}
    disagreements = []
    for row in rows:
        gold_kind, gold_record = row["gold"]
        quote = row["quote"]
        found = row[method]
        exact = next((claim for claim in found if claim["quote"] == quote), None)
        if gold_kind is None:
            counts["negative_examples"] += 1
            counts["false_positive_examples"] += bool(found)
        else:
            counts["gold_claims"] += 1
            counts["missed_claims"] += exact is None
            counts["exact_claims"] += exact is not None
            correct_kind = exact is not None and exact["kind"] in (
                gold_kind,
                {
                    "legal": "interpretation",
                    "quantity": "scope",
                }.get(gold_kind),
            )
            counts["correct_claim_types"] += correct_kind
            counts["correct_record_types"] += exact is not None and exact["record"] == gold_record
            kinds = by_kind.setdefault(gold_kind, Counter())
            kinds["gold_claims"] += 1
            kinds["exact_claims"] += exact is not None
            kinds["correct_claim_types"] += correct_kind
            kinds["correct_record_types"] += exact is not None and exact["record"] == gold_record
        counts["off_label_spans"] += sum(gold_kind is None or c["quote"] != quote for c in found)
        if (gold_kind is None and found) or (
            gold_kind is not None and (exact is None or exact["record"] != gold_record)
        ):
            disagreements.append(row)
    return {
        "counts": dict(counts),
        "by_kind": by_kind,
        "false_positive_rate": counts["false_positive_examples"] / counts["negative_examples"],
        "missed_claim_rate": counts["missed_claims"] / counts["gold_claims"],
        "record_type_accuracy_on_exact_claims": (
            counts["correct_record_types"] / counts["exact_claims"]
            if counts["exact_claims"]
            else None
        ),
        "record_type_recall": counts["correct_record_types"] / counts["gold_claims"],
        "disagreements": disagreements,
    }


def development() -> dict:
    labels = json.loads(Path(__file__).with_name("development.json").read_text(encoding="utf-8"))
    by_language = {}
    for language, examples in labels.items():
        rows = []
        for gold_kind, gold_record, quote in examples:
            run = development_run(quote, language)
            (seed,) = run.artifacts
            publication = publish_initial_version(run)
            request_set = publication.evidence_requests
            assert request_set is not None
            original_kinds = {claim.span.quote: claim.kind for claim in extract_claims(seed, ())}
            baseline = []
            for request in request_set.requests:
                if request.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE:
                    baseline.append(
                        {
                            "quote": request.references[0].quote,
                            "kind": original_kinds[request.references[0].quote],
                            "record": _BASELINE_RECORDS[request.title],
                            "action": request.action,
                        }
                    )
            candidate = [
                {
                    "quote": item.span.quote,
                    "kind": item.kind,
                    "record": REQUESTS[item.kind].record_type,
                    "action": REQUESTS[item.kind].action(language),
                }
                for item in candidates(seed)
            ]
            rows.append(
                {
                    "quote": quote,
                    "gold": [gold_kind, gold_record],
                    "baseline": baseline,
                    "candidate": candidate,
                }
            )
        by_language[language] = rows
    result = {
        language: {method: _score(rows, method) for method in ("baseline", "candidate")}
        for language, rows in by_language.items()
    }
    all_rows = [row for rows in by_language.values() for row in rows]
    result["all"] = {method: _score(all_rows, method) for method in ("baseline", "candidate")}
    return result


def ranking_check() -> dict:
    cases = (
        (
            "en",
            "What was the outcome of the harbor appeal?",
            (
                "The port authority recorded 650 passengers on the ferry.",
                "The harbor's east entrance reopened on July 2, 2025.",
                "The station measured 42 millimeters of rain overnight.",
                "The appeal board rejected the harbor appeal on 8 July 2025.",
                "The residents' union said it supported the harbor appeal.",
                "The harbor court upheld the appeal on 20 July 2025.",
            ),
        ),
        (
            "fr",
            "Quelle a été l’issue de l’appel portuaire ?",
            (
                "La gare maritime a compté 650 passagers avant le départ.",
                "L’entrée portuaire a rouvert le 2 juillet 2025.",
                "La station a mesuré 42 millimètres de pluie dans la nuit.",
                "Le jury d’appel a rejeté le recours portuaire le 8 juillet 2025.",
                "Le syndicat a indiqué qu’il soutenait l’appel portuaire.",
                "Le tribunal a confirmé l’appel portuaire le 20 juillet 2025.",
            ),
        ),
    )
    result = {}
    for language, focus, quotes in cases:
        (seed,) = development_run("\n".join(quotes), language).artifacts
        # The two decisions govern the outcome. The union's reaction is background here.
        gold = {quotes[3], quotes[5]}
        result[language] = {
            key: {"relevant_at_3": sum(quote in gold for quote in found[:3]), "quotes": found[:3]}
            for key, found in (
                ("baseline", [item.span.quote for item in extract_claims(seed, ())]),
                ("no_focus", [item.span.quote for item in candidates(seed)]),
                ("with_focus", [item.span.quote for item in rank(candidates(seed), focus)]),
            )
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, help="saved public-web format-1 bundle")
    parser.add_argument("--focus", default="", help="optional local ranking text for the preview")
    args = parser.parse_args()
    if args.bundle:
        data, run, version = load_bundle(args.bundle)
        requests = EvidenceRequestsResponse.model_validate(data["evidence_requests"])
        output = preview(
            run, version, requests, version_record_id=data["version_record_id"], focus=args.focus
        )
    else:
        if args.focus:
            parser.error("--focus requires --bundle")
        output = {"development": development(), "ranking": ranking_check()}
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
