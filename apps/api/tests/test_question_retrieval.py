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
