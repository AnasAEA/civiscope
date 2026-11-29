"""Opt-in timing benchmark for conservative_dom extraction on adversarial nested markup.

Not part of the required suite (``testpaths`` is ``tests``), because relative timings depend on
the machine and its load (#112). The required suite checks the same scaling by counting work
(``tests/retrieval/test_conservative_dom_integration.py``). Run this one on a quiet machine:

    uv run pytest evaluation/test_conservative_dom_scaling_benchmark.py -s
"""

import gc
import time

from civiscope_api.acquisition.extract import extract_html

REPEATS = 5


def _nested_container_html(*, depth: int, num_passages: int, classes_per_div: int = 200) -> bytes:
    # Same markup as the required test in tests/retrieval.
    huge_class = " ".join(f"cls-{i}" for i in range(classes_per_div))
    open_divs = f'<div class="{huge_class}">' * depth
    close_divs = "</div>" * depth
    paragraphs = "".join(
        f"<p>Passage {i:05d}: regional inspectors verified the bridge report.</p>"
        for i in range(num_passages)
    )
    return (
        f"<html><body><article>{open_divs}{paragraphs}{close_divs}</article></body></html>"
    ).encode()


def _best_cpu_ms(depth: int, num_passages: int) -> float:
    raw = _nested_container_html(depth=depth, num_passages=num_passages)
    best = float("inf")
    for _ in range(REPEATS):
        gc.collect()
        started = time.thread_time()
        doc = extract_html(raw, base_url="https://example.org/nested", content_type="text/html")
        best = min(best, (time.thread_time() - started) * 1000.0)
    assert len(doc.passage_meta) == len(doc.passages) == num_passages
    return best


def test_nested_container_timings_scale_linearly():
    extract_html(_nested_container_html(depth=5, num_passages=20), base_url="https://example.org/w")
    shallow = _best_cpu_ms(depth=5, num_passages=2000)
    deep_small = _best_cpu_ms(depth=50, num_passages=400)
    deep_full = _best_cpu_ms(depth=50, num_passages=2000)
    print(f"best CPU ms: shallow {shallow:.1f}, deep_small {deep_small:.1f}, deep {deep_full:.1f}")
    # 10x more class-heavy ancestors must not multiply the per-passage cost by anything like 10.
    assert deep_full < shallow * 3.0
    # 5x more passages at depth 50 must cost roughly 5x, not 25x.
    assert deep_full < deep_small * 8.0
