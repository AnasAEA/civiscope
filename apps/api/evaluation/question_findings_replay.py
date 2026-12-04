"""Collect a small bilingual public corpus and score question findings over saved originals."""

import argparse
import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from public_web_demo import acquire, analyze, reassemble
from public_web_live import encode

from civiscope_api.acquisition.question_focus import QueryFocus, fold

CAF = (
    "https://fr.hespress.com/498924-caf-awards-las-far-est-le-meilleur-club-feminin-de-lannee.html"
)
CPI = "https://abc7.com/story/consumer-prices-increased-04-october-higher-expected/20029965/"
CAF_EN = "wether the masculine team win"
CAF_FR = "L’AS FAR a-t-elle remporté le prix du club masculin aux CAF Awards 2026 ?"
CPI_EN = "How much did US headline CPI rise in October 2026 on a monthly basis?"

SEARCH = {"caf-en": (CAF, CAF_EN), "caf-fr": (CAF, CAF_FR), "cpi-en": (CPI, CPI_EN)}
PAGES = {
    "caf-fr-winner": "https://www.cafonline.com/fr/infos/caf-awards-2026-mamelodi-sundowns-le-retour-au-sommet-du-football-africain/",
    "caf-shortlist": "https://www.cafonline.com/fr/infos/le-senegal-le-maroc-le-cap-vert-et-les-champions-des-competitions-interclubs-africaines-en-tete-des-listes-finales-masculines-des-caf-awards-2026/",
    "cbs": "https://www.cbsnews.com/news/october-cpi-report-elevated-inflation/",
    "stockanalysis": "https://stockanalysis.com/news/us-cpi-rises-october-2026/",
    "wmo-en": "https://wmo.int/news/media-centre/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level",
    "wmo-fr": "https://wmo.int/fr/news/media-centre/lomm-confirme-que-2024-est-lannee-la-plus-chaude-jamais-enregistree-avec-une-temperature-superieure",
    "statcan-en": "https://www150.statcan.gc.ca/n1/daily-quotidien/251117/dq251117a-eng.htm",
    "statcan-fr": "https://www150.statcan.gc.ca/n1/daily-quotidien/251117/dq251117a-fra.htm",
    "hera-alt-en": "https://www.esa.int/media-advisories/news-media/media/media-advisories/n-57-2024-planetary-defence-mission-hera-heading-for-deflected-asteroid",
    "hera-alt-fr": "https://www.esa.int/fr/media-advisories/news-media/media/media-advisories/n-57-2024-la-mission-de-defense-planetaire-hera-est-en-route-vers-un-asteroide-devie",
    "unesco-fr": "https://whc.unesco.org/fr/soc/4748",
}


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    sources: tuple[str, ...]
    expected: str | None


CASES = [
    Case("caf-live-en", CAF_EN, ("caf-en",), "Mamelodi Sundowns"),
    Case("caf-live-fr", CAF_FR, ("caf-fr",), "Mamelodi Sundowns"),
    Case("caf-fr-evidence-en-question", CAF_EN, ("baseline", "caf-fr-winner"), "Mamelodi Sundowns"),
    Case("caf-fr-evidence-fr-question", CAF_FR, ("baseline", "caf-fr-winner"), "Mamelodi Sundowns"),
    Case("caf-shortlist-en", CAF_EN, ("baseline", "caf-shortlist"), None),
    Case("caf-shortlist-fr", CAF_FR, ("baseline", "caf-shortlist"), None),
    Case("caf-published", CAF_EN, ("baseline",), None),
    Case("cpi-live", CPI_EN, ("cpi-en",), "0.4%"),
    Case("cpi-fixed", CPI_EN, ("cpi-en", "cbs", "stockanalysis"), "0.4%"),
    Case(
        "caf-wrong-year",
        "What club won the men’s club award at the 2024 CAF Awards?",
        ("caf-en",),
        None,
    ),
    Case(
        "caf-wrong-category",
        "Qui a remporté le titre de club masculin junior aux CAF Awards 2026 ?",
        ("caf-fr",),
        None,
    ),
    Case(
        "cpi-wrong-market",
        "How much did UK headline CPI rise monthly in October 2026?",
        ("cpi-en", "cbs"),
        None,
    ),
    Case(
        "cpi-wrong-period",
        "How much did headline CPI rise year over year in October 2026?",
        ("cpi-en", "cbs"),
        None,
    ),
    Case(
        "cpi-forecast",
        "What was the forecast for headline CPI in October 2026 on a monthly basis?",
        ("cpi-en", "cbs"),
        None,
    ),
    Case("hera-wrong-entity", "Quand la sonde Solaris a-t-elle décollé ?", ("hera-alt-fr",), None),
    Case("unrelated", "Où la sonde Solaris a-t-elle décollé ?", ("baseline",), None),
]
for service, en, fr, sources in (
    (
        "temperature",
        "How far was 2024 global average temperature above the preindustrial average?",
        "De combien la température moyenne de 2024 dépassait-elle la moyenne préindustrielle ?",
        (("wmo-en", "1.55 °C"), ("wmo-fr", "1,55 °C")),
    ),
    (
        "inflation",
        "How much did Canada’s headline CPI rise year over year in October 2025?",
        "De combien l’IPC global du Canada a-t-il augmenté sur un an en octobre 2025 ?",
        (("statcan-en", "2.2%"), ("statcan-fr", "2,2 %")),
    ),
    (
        "launch",
        "Where and when did ESA’s Hera spacecraft launch?",
        "D’où et quand la sonde Hera a-t-elle décollé ?",
        (("hera-alt-en", "Cape Canaveral"), ("hera-alt-fr", "Cap Canaveral")),
    ),
    (
        "reopening",
        "When was Notre-Dame reopened to the public in December 2024?",
        "En décembre 2024, quand la cathédrale Notre-Dame a-t-elle été rouverte au public ?",
        (("unesco-fr", "7 et 8 décembre 2024"),),
    ),
):
    for language, question in (("en", en), ("fr", fr)):
        for source, answer in sources:
            CASES.append(Case(f"{service}-{language}-{source}", question, (source,), answer))


def capture_path(root: Path, name: str) -> Path:
    return root / f"{name}-capture.json"


async def collect(root: Path) -> None:
    slots = asyncio.Semaphore(3)

    async def get(name: str, url: str, question: str | None = None):
        async with slots:
            capture = await acquire(
                url,
                investigation_id=f"audit-{name}",
                optimized=True,
                single_page=question is None,
                search_provider="tavily" if question else None,
                search_allowance=2 if question else None,
                question_focus=QueryFocus.from_question(question) if question else None,
            )
            capture_path(root, name).write_bytes(encode(capture))

    await asyncio.gather(
        *(get(name, *args) for name, args in SEARCH.items()),
        *(get(name, url) for name, url in PAGES.items()),
    )


def score(root: Path, case: Case) -> dict:
    sources = [json.loads(capture_path(root, name).read_bytes()) for name in case.sources]
    for capture in sources:
        capture["request"]["investigation_id"] = f"audit-{case.name}"
    question = {"question": case.question, "question_ref": "a" * 32}
    started = perf_counter()
    if len(sources) == 1:
        output = analyze({"capture": sources[0], "question_context": question}, [])
    else:
        output = reassemble({"runs": sources, "question_context": question})
    elapsed = round(perf_counter() - started, 3)
    bundle = json.loads(encode(output))
    result = bundle["question_findings"]
    artifacts = {a["version_id"]: a for a in bundle["run_result"]["artifacts"]}
    answers = [p for p in result["passages"] if p["role"] == "answer"]
    for passage in result["passages"]:
        span = passage["span"]
        assert (
            artifacts[span["artifact_version_id"]]["text"][span["start"] : span["end"]]
            == span["quote"]
        )

    def matches_expected(passage):
        return bool(case.expected and fold(case.expected) in fold(passage["span"]["quote"]))

    relevant = [matches_expected(passage) for passage in answers]
    leads = result["passages"]
    (root / f"{case.name}-bundle.json").write_bytes(encode(bundle))
    return {
        "name": case.name,
        "status": result["status"],
        "expected_direct": case.expected is not None,
        "first_answer_relevant": bool(relevant and relevant[0]),
        "first_passage_matches_expected": bool(leads and matches_expected(leads[0])),
        "any_passage_matches_expected": any(matches_expected(passage) for passage in leads),
        "passage_count": len(leads),
        "incorrect_decisive": result["status"] in {"sufficient", "conflicting"}
        and (not relevant or not all(relevant)),
        "actionable_requests": len(result["actionable_request_ids"]),
        "analysis_seconds": elapsed,
        "top_source": artifacts[leads[0]["span"]["artifact_version_id"]]["source_url"]
        if leads
        else None,
        "collection_seconds": sources[0]["budget"]["elapsed_seconds"],
        "queries": sources[0]["budget"]["discovery_requests"],
        "fetches": sources[0]["budget"]["page_fetch_attempts"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory for originals, bundles and scores")
    parser.add_argument("--baseline", type=Path, help="published CAF bundle or its capture")
    parser.add_argument(
        "--collect", action="store_true", help="make the bounded public web and Tavily calls"
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.baseline:
        supplied = json.loads(args.baseline.read_bytes())
        capture_path(args.output, "baseline").write_bytes(
            encode(supplied.get("run_result", supplied))
        )
    if args.collect:
        asyncio.run(collect(args.output))
    cases = [
        case
        for case in CASES
        if "baseline" not in case.sources or capture_path(args.output, "baseline").exists()
    ]
    scores = [score(args.output, case) for case in cases]
    report = json.dumps(scores, ensure_ascii=False, indent=2)
    (args.output / "scores.json").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
