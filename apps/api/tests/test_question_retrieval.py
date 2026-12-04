from pathlib import Path
from time import monotonic

import numpy as np
import pytest
from test_public_web_runner import _html_page, _synthetic_capture

from civiscope_api.investigation import question_retrieval
from civiscope_api.investigation.question_retrieval import retrieve_question_passages

SEED = "https://daily.civiscope-demo.org/news/bridge"
OTHER = "https://records.civiscope-demo.org/council/bridge"
QUESTION = "Who approved the Riverton bridge budget in 2024?"


class EqualRanking:
    def embed(self, texts):
        return np.ones((len(texts), 2))


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_demo

    return public_web_demo


def run_with(monkeypatch, demo, pages):
    html = {url: _html_page(title, f"<p>{body}</p>") for url, (title, body) in pages.items()}
    seed_url = next(iter(pages))
    return demo.validate_capture(_synthetic_capture(monkeypatch, seed_url, html, "demo-retrieval"))


def test_no_encoder_means_retrieval_unavailable(monkeypatch, demo):
    run = run_with(monkeypatch, demo, {SEED: ("Bridge", "The council approved it in 2024.")})
    assert retrieve_question_passages(run, run.artifacts, QUESTION, None, monotonic() + 30) is None


def test_passed_deadline_means_retrieval_unavailable(monkeypatch, demo):
    run = run_with(monkeypatch, demo, {SEED: ("Bridge", "The council approved it in 2024.")})
    assert (
        retrieve_question_passages(run, run.artifacts, QUESTION, EqualRanking(), monotonic() - 1)
        is None
    )


def test_deadline_between_embedding_batches(monkeypatch, demo):
    body = "</p><p>".join(
        f"Paragraph {i} says the Riverton council met about the bridge budget in 2024."
        for i in range(3)
    )
    run = run_with(monkeypatch, demo, {SEED: ("Bridge budget", body)})
    assert len(question_retrieval.extract_windows(run.artifacts)) >= 3
    # The clock is past the deadline once the first batch is embedded.
    ticks = iter([0.0, 0.0] + [100.0] * 50)
    monkeypatch.setattr(question_retrieval, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(question_retrieval, "EMBED_BATCH", 1)
    calls = []

    class CountingRanking(EqualRanking):
        def embed(self, texts):
            calls.append(len(texts))
            return super().embed(texts)

    assert retrieve_question_passages(run, run.artifacts, QUESTION, CountingRanking(), 50.0) is None
    # Query plus one window, then it stops instead of embedding the rest.
    assert calls == [1, 1]


def test_spans_are_exact_and_only_from_the_given_artifacts(monkeypatch, demo):
    run = run_with(
        monkeypatch,
        demo,
        {
            SEED: ("Riverton bridge", "The council approved the Riverton bridge budget in 2024."),
            OTHER: ("Riverton bridge", "The mayor approved the Riverton bridge budget in 2024."),
        },
    )
    published = tuple(a for a in run.artifacts if a.source_url == SEED)
    spans = retrieve_question_passages(run, published, QUESTION, EqualRanking(), monotonic() + 30)
    assert spans
    allowed = {a.version_id: a for a in published}
    for span in spans:
        assert span.artifact_version_id in allowed
        assert allowed[span.artifact_version_id].text[span.start : span.end] == span.quote


def test_nothing_to_read_is_an_empty_result_not_unavailable(monkeypatch, demo):
    run = run_with(monkeypatch, demo, {SEED: ("Bridge", "The council approved it in 2024.")})
    assert retrieve_question_passages(run, (), QUESTION, EqualRanking(), monotonic() + 30) == ()


def test_extract_windows_merges_heading_winner_pair_and_preserves_exact_span(monkeypatch, demo):
    html = {
        SEED: _html_page(
            "Palmarès des NFA Awards 2027",
            "<h2>Meilleur club masculin</h2><p>Le gagnant : Northport Athletic (Irlande)</p>",
        )
    }
    run = demo.validate_capture(_synthetic_capture(monkeypatch, SEED, html, "demo-heading-pair"))
    art = run.artifacts[0]
    windows = question_retrieval.extract_windows(run.artifacts, run=run)
    merged = [w for w in windows if "Northport Athletic" in w.text and "Meilleur club" in w.text]
    assert len(merged) == 1
    span = art.span(merged[0].start, merged[0].end)
    assert art.text[span.start : span.end] == span.quote


def test_extract_windows_collapses_table_rows_with_column_headers(monkeypatch, demo):
    html = {
        SEED: _html_page(
            "IPC octobre 2025",
            "<h3>Glissements annuels</h3>"
            "<table><tr><th>Mois</th><th>IPC</th><th>ISJ</th><th>IPCH</th></tr>"
            "<tr><th>2025-10</th><td>0.9</td><td>1.2</td><td>0.84</td></tr></table>",
        )
    }
    run = demo.validate_capture(_synthetic_capture(monkeypatch, SEED, html, "demo-table-row"))
    art = run.artifacts[0]
    windows = question_retrieval.extract_windows(run.artifacts, run=run)
    rows = [w for w in windows if w.is_table_row]
    assert len(rows) == 1
    assert "2025-10" in rows[0].text and "0.84" in rows[0].text
    assert "IPCH" in rows[0].table_header
    span = art.span(rows[0].start, rows[0].end)
    assert art.text[span.start : span.end] == span.quote


def test_extract_windows_pairs_structured_div_value_cards(monkeypatch, demo):
    html = {
        SEED: _html_page(
            "Projet métro Lyon",
            "<div>Montant BEI envisagé (montant approximatif)</div>"
            "<div>Coût total (montant approximatif)</div>"
            "<div>EUR 397 million</div>"
            "<div>EUR 793 million</div>",
        )
    }
    run = demo.validate_capture(_synthetic_capture(monkeypatch, SEED, html, "demo-div-card"))
    art = run.artifacts[0]
    windows = question_retrieval.extract_windows(run.artifacts, run=run)
    cards = [w for w in windows if "397 million" in w.text and "793 million" in w.text]
    assert len(cards) == 1
    assert "Montant BEI" in cards[0].text
    span = art.span(cards[0].start, cards[0].end)
    assert art.text[span.start : span.end] == span.quote
