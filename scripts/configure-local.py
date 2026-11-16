"""Add private local checkpoint configuration to the ignored .env, without printing credentials."""

import os
import re
import secrets
from pathlib import Path

# Same forms python-dotenv reads: optional `export`, spaces around the name and the `=`.
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def assigned_keys(content: str) -> set[str]:
    return {match.group(1) for line in content.splitlines() if (match := ASSIGNMENT.match(line))}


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
