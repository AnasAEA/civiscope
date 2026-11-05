#!/usr/bin/env bash
# Checks the tools `make setup` and `make dev` rely on. Installs nothing.
set -euo pipefail

missing=0

require() {
  local tool="$1" hint="$2"
  if command -v "$tool" >/dev/null 2>&1; then
    echo "ok       $tool"
  else
    echo "missing  $tool ($hint)" >&2
    missing=1
  fi
}

require uv "https://docs.astral.sh/uv/getting-started/installation/"
require node "Node.js 22, see .nvmrc"
require corepack "included with Node.js 22; otherwise: npm install --global corepack"
require docker "Docker Desktop or Docker Engine with the compose plugin"
require curl "needed by make smoke"

if command -v node >/dev/null 2>&1; then
  node_major="$(node --version | sed -E 's/^v([0-9]+).*/\1/')"
  if [ "$node_major" -lt 22 ]; then
    echo "too old  node $(node --version), Node.js 22 or newer is required" >&2
    missing=1
  fi
fi

if command -v docker >/dev/null 2>&1 && ! docker compose version >/dev/null 2>&1; then
  echo "missing  docker compose plugin" >&2
  missing=1
fi

if [ "$missing" -ne 0 ]; then
  echo "Install the missing tools, then run make setup again." >&2
  exit 1
fi
