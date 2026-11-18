"""Tests for P@5, Recall@5, nDCG@5, negative controls and telemetry."""

from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    BM25Baseline,
    CandidateLabel,
    EventFamilyCase,
    evaluate_benchmark,
)


def _library_family() -> EventFamilyCase:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
    )
    syndication = example_artifact(
        "https://town-a.example/news/syndication",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Syndication",
    )
    denial = example_artifact(
        "https://town-a.example/news/denial",
        "La mairie ne fermera pas toutes les bibliotheques en janvier",
        title="Denial",
    )
    old_year = example_artifact(
        "https://town-a.example/news/2019",
        "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux",
        title="Old year",
    )
    other_claim = example_artifact(
        "https://town-a.example/news/concert",
        "La mairie annonce un concert au jardin municipal",
        title="Same topic other claim",
    )
    paraphrase = example_artifact(
        "https://town-a.example/news/paraphrase",
        "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee",
        title="Paraphrase",
    )
    cross_lang = example_artifact(
        "https://town-a.example/news/english",
        "The city council will close all public libraries in January",
        title="Cross-language",
    )
    candidates = (syndication, denial, old_year, other_claim, paraphrase, cross_lang)
    return EventFamilyCase(
        family_id="fam-library-closure",
        seed=seed,
        candidates=candidates,
        labels={
            syndication.version_id: CandidateLabel.SYNDICATION,
            denial.version_id: CandidateLabel.DENIAL,
            old_year.version_id: CandidateLabel.OLD_YEAR_OR_PLACE,
            other_claim.version_id: CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
            paraphrase.version_id: CandidateLabel.PARAPHRASE,
            cross_lang.version_id: CandidateLabel.CROSS_LANGUAGE,
        },
    )


def _no_match_family() -> EventFamilyCase:
    seed = example_artifact(
        "https://town-a.example/news/water-seed",
        "Une coupure d'eau potable affecte le quartier nord ce matin",
        title="Water seed",
    )
    unrelated = example_artifact(
        "https://town-a.example/news/sports",
        "Results of the regional basketball tournament held on Sunday",
        title="Unrelated EN",
    )
    return EventFamilyCase(
        family_id="fam-no-match-control",
        seed=seed,
        candidates=(unrelated,),
        labels={unrelated.version_id: CandidateLabel.UNRELATED},
    )


def test_bm25_benchmark_measures_metrics_controls_and_hardware_telemetry() -> None:
    report = evaluate_benchmark(
        BM25Baseline(k1=1.2, b=0.75),
        (_library_family(), _no_match_family()),
        k=5,
    )

    assert report.method.name == "bm25s-lucene"
    assert report.k == 5
    assert report.corpus_digest.startswith("sha256:")
    assert report.peak_memory_mib > 0.0
    assert report.latency_p50_ms > 0.0
    assert report.latency_p95_ms >= report.latency_p50_ms
    assert "python" in report.machine and "cpu_count" in report.machine

    lib_eval, nomatch_eval = report.families
    # Out of 3 true positives (syndication, paraphrase, cross-language),
    # lexical BM25 misses the English cross-language match completely (0 token overlap)
    # and ranks denial + old_year + other_claim as false links in top-5:
    assert lib_eval.total_positives == 3
    assert lib_eval.hits_at_k == 2
    assert lib_eval.recall_at_k == round(2 / 3, 4)
    false_labels = {label for _, label, _ in lib_eval.false_links_at_k}
    assert CandidateLabel.DENIAL in false_labels
    assert CandidateLabel.OLD_YEAR_OR_PLACE in false_labels

    # No-match control has 0 positives and 0 false links when vocabulary is disjoint:
    assert nomatch_eval.total_positives == 0
    assert nomatch_eval.false_links_at_k == ()
    assert nomatch_eval.recall_at_k == 1.0
