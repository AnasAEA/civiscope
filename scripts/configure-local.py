"""Add private local checkpoint configuration to the ignored .env, without printing credentials."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
content = path.read_text()
defaults = {
    "CHECKPOINT_ENABLED": "true",
    "CHECKPOINT_ENVIRONMENT": "development",
    "RECEIPT_SIGNING_KEY": secrets.token_hex(32),
}
existing = {line.split("=", 1)[0] for line in content.splitlines() if "=" in line}
with path.open("a") as stream:
    for key, value in defaults.items():
        if key not in existing:
            stream.write(f"\n{key}={value}\n")
os.chmod(path, 0o600)
