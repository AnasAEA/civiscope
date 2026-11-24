"""The rules never read the held-out family, directly or through the corpus registry."""

from pathlib import Path

import conftest
from conftest import journey_inputs

from civiscope_api import checkpoint_corpus
from civiscope_api.gaps import derive_requests

GAPS = Path(checkpoint_corpus.__file__).parent / "gaps"
HELD_OUT = "ville_a"


def test_no_held_out_file_is_opened_while_collecting_and_deriving():
    checkpoint_corpus.load_corpus.cache_clear()
    checkpoint_corpus.registered_families.cache_clear()
    conftest.OPENED = []
    try:
        for publication in journey_inputs():
            derive_requests(publication)
        opened = list(conftest.OPENED)
    finally:
        conftest.OPENED = None
    assert any("boue_bleue_toxique" in path for path in opened)  # the hook does record
    assert not [path for path in opened if HELD_OUT in path]


def test_the_rules_do_not_name_any_corpus():
    for path in GAPS.glob("*.py"):
        text = path.read_text()
        assert HELD_OUT not in text and "data/synthetic" not in text, path.name


def test_the_registry_the_tests_use_has_no_held_out_family():
    families = checkpoint_corpus.registered_families()
    assert all(HELD_OUT not in str(family.manifest) for family in families)
