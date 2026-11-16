"""make setup keeps an existing receipt signing key, whatever .env syntax it was written in."""

import importlib.util
from pathlib import Path

import pytest

from civiscope_api.settings import Settings

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "configure-local.py"
spec = importlib.util.spec_from_file_location("configure_local", SCRIPT)
configure_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure_local)

KEY = "a" * 64
BASE = "DATABASE_URL=postgresql://civiscope:placeholder@127.0.0.1:55432/civiscope\n"


@pytest.fixture(autouse=True)
def no_exported_settings(monkeypatch):
    # Real environment variables win over .env, so a sourced .env would hide what the file holds.
    for key in ("RECEIPT_SIGNING_KEY", "CHECKPOINT_ENABLED", "CHECKPOINT_ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)


def setup_twice(path: Path) -> str:
    configure_local.configure(path)
    configure_local.configure(path)
    return path.read_text()


def test_export_syntax_and_spaces_keep_the_signing_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        BASE + f"export RECEIPT_SIGNING_KEY={KEY}\n  CHECKPOINT_ENABLED = true\n"
        "export   CHECKPOINT_ENVIRONMENT=development"  # no trailing newline
    )
    content = setup_twice(env)
    assert content.count("RECEIPT_SIGNING_KEY") == 1
    assert content.count("CHECKPOINT_ENABLED") == 1
    assert content.count("CHECKPOINT_ENVIRONMENT") == 1
    assert Settings(_env_file=env).receipt_signing_key.get_secret_value() == KEY


def test_repeated_setup_from_the_example_creates_one_key_and_keeps_it(tmp_path):
    env = tmp_path / ".env"
    example = Path(__file__).resolve().parents[3] / ".env.example"
    env.write_text(example.read_text())
    configure_local.configure(env)
    first = Settings(_env_file=env).receipt_signing_key.get_secret_value()
    content = setup_twice(env)
    assert content.count("RECEIPT_SIGNING_KEY=") == 1
    assert Settings(_env_file=env).receipt_signing_key.get_secret_value() == first
    assert env.stat().st_mode & 0o777 == 0o600


def test_a_commented_out_key_is_not_an_assignment():
    content = "# RECEIPT_SIGNING_KEY=old\n#export CHECKPOINT_ENABLED=true\n"
    assert configure_local.assigned_keys(content) == set()
    assert set(configure_local.missing_settings(content)) == {
        "CHECKPOINT_ENABLED",
        "CHECKPOINT_ENVIRONMENT",
        "RECEIPT_SIGNING_KEY",
    }


def test_a_lowercase_key_is_kept_because_settings_ignore_case(tmp_path):
    env = tmp_path / ".env"
    env.write_text(BASE + f"receipt_signing_key={KEY}\n")
    content = setup_twice(env)
    assert "RECEIPT_SIGNING_KEY" not in content
    assert Settings(_env_file=env).receipt_signing_key.get_secret_value() == KEY


def test_an_assignment_inside_a_quoted_value_does_not_count(tmp_path):
    env = tmp_path / ".env"
    env.write_text(BASE + 'NOTES="first line\nRECEIPT_SIGNING_KEY=not-a-setting\nlast line"\n')
    content = setup_twice(env)
    assert content.count("RECEIPT_SIGNING_KEY") == 2  # the quoted text, plus one real key
    key = Settings(_env_file=env).receipt_signing_key.get_secret_value()
    assert key != "not-a-setting" and len(key) == 64
