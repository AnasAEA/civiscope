"""Issue an invitation using the live web secret on standard input."""

import argparse
import hashlib
import hmac
import re
import secrets
import sys
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--actor", default=None, help="Reuse a participant ID when reissuing a code")
parser.add_argument("--hours", type=int, default=24)
args = parser.parse_args()
actor = args.actor or secrets.token_hex(16)
key = sys.stdin.readline().strip()
if (
    not re.fullmatch(r"[a-f0-9]{64}", key)
    or not re.fullmatch(r"[a-f0-9]{32}", actor)
    or not 1 <= args.hours <= 96
):
    parser.error("expected a 32-byte hex key, a 32-digit hex actor and a validity of 1–96 hours")
expiry = int(time.time()) + args.hours * 3600
subject = f"{actor}.{expiry}"
signature = hmac.new(
    bytes.fromhex(key), f"civiscope-live:invite:{subject}".encode(), hashlib.sha256
).hexdigest()
print(f"{subject}.{signature}")
