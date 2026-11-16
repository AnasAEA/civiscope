"""Add private local checkpoint configuration to the ignored .env, without printing credentials."""

import io
import os
import secrets
from pathlib import Path

from dotenv import dotenv_values


def assigned_keys(content: str) -> set[str]:
    """Keys as the API settings will read them: same parser, and names are case-insensitive.

    Parsing (not a line regex) matters for `export KEY=`, spaces around `=` and quoted values
    that span lines, where a line that looks like an assignment is really part of a value.
    """
    values = dotenv_values(stream=io.StringIO(content))
    return {key.upper() for key, value in values.items() if value is not None}


def missing_settings(content: str) -> dict[str, str]:
    """Defaults for the keys .env does not set yet. An existing signing key is never replaced."""
    defaults = {
        "CHECKPOINT_ENABLED": "true",
        "CHECKPOINT_ENVIRONMENT": "development",
        "RECEIPT_SIGNING_KEY": secrets.token_hex(32),
    }
    existing = assigned_keys(content)
    return {key: value for key, value in defaults.items() if key not in existing}


def configure(path: Path) -> None:
    content = path.read_text()
    missing = missing_settings(content)
    if missing:
        with path.open("a") as stream:
            for key, value in missing.items():
                stream.write(f"\n{key}={value}\n")
    os.chmod(path, 0o600)


if __name__ == "__main__":
    configure(Path(__file__).resolve().parents[1] / ".env")
