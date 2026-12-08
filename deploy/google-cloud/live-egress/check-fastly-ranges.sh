#!/bin/bash
# Compares fastly-ipv4.txt with Fastly's published list. Run on a workstation before each enable
# and whenever the worker starts failing to connect. Exit 1 on any difference: update the file
# through a reviewed change, never on the VM.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
published=$(curl --fail --silent --show-error --max-time 20 https://api.fastly.com/public-ip-list |
  python3 -c 'import json, sys; print("\n".join(sorted(json.load(sys.stdin)["addresses"])))')
ours=$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$here/fastly-ipv4.txt" | grep -v '^$' | sort)
if [[ "$published" == "$ours" ]]; then
  echo "fastly-ipv4.txt matches the published list ($(wc -l <<<"$ours" | tr -d ' ') ranges)"
else
  echo "fastly-ipv4.txt differs from the published list (< published, > ours):" >&2
  diff <(echo "$published") <(echo "$ours") >&2 || true
  exit 1
fi
