"""Audit probe: submit a synthetic report, time it to a terminal state, check every span.

Prints one JSON line per report. Never prints the private token; it is kept in the disposable
run directory only so a restored database can be checked with the same credential.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

SEEDS = {
    "town_a": "http://checkpoint.example/news/water-notice",
    "boue": "http://eco-lanceur.example/scandale_boue_bleue.html",
}
RUN = (
    Path(os.environ.get("AUDIT_DIR", Path(os.environ.get("TMPDIR", "/tmp")) / "civiscope-audit"))
    / "run"
)


def call(api, path, payload=None, token=None, method=None, timeout=5):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(api + path, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        try:
            body = json.load(error)
        except Exception:
            body = None
        return error.code, body


def submit(api, seed, key=None, note="Synthetic audit report."):
    payload = {
        "collection_id": "checkpoint-fixture",
        "submitted_url": SEEDS.get(seed, seed),
        "contributor": {"session_ref": "synthetic-audit-session", "note": note},
        "idempotency_key": key or f"audit-{uuid4()}",
    }
    return call(api, "/reports", payload), payload


def wait_terminal(api, receipt_id, token, deadline_s=120, interval=0.1):
    seen = []
    start = time.monotonic()
    while time.monotonic() - start < deadline_s:
        try:
            status, body = call(api, f"/receipts/{receipt_id}", token=token)
        except (URLError, ConnectionError, TimeoutError) as error:
            seen.append(f"unreachable:{type(error).__name__}")
            time.sleep(interval)
            continue
        state = body.get("status") if status == 200 and body else f"http_{status}"
        if not seen or seen[-1] != state:
            seen.append(state)
        if state in ("succeeded", "partial", "blocked", "failed"):
            return time.monotonic() - start, body, seen
        time.sleep(interval)
    return None, None, seen


def verify(api, receipt_id, token, body):
    """Every span must equal the text served for its version under this receipt's token."""
    out = {"spans": 0, "spans_ok": 0, "artifacts": 0, "relationships": {}}
    inv = body.get("investigation")
    machine = body.get("machine_version")
    if not inv or not machine:
        return out
    texts = {}
    for vid in machine["artifact_version_ids"]:
        status, art = call(api, f"/receipts/{receipt_id}/artifacts/{vid}", token=token)
        if status == 200:
            texts[vid] = art["text"]
            out["artifacts"] += 1
    for rel in inv["relationships"]:
        key = f"{rel['basis']}:{rel['relationship_type']}"
        out["relationships"][key] = out["relationships"].get(key, 0) + 1
        for span in rel["supporting_spans"]:
            out["spans"] += 1
            text = texts.get(span["artifact_version_id"])
            if text is not None and text[span["start"] : span["end"]] == span["quote"]:
                out["spans_ok"] += 1
    out["machine_version_id"] = inv["machine_version_id"]
    out["pages"] = len(machine["pages"])
    out["stop_reason"] = machine["stop_reason"]
    out["coverage_limitations"] = len(inv.get("coverage_limitations", []))
    out["analysis_limitations"] = len(inv.get("analysis_limitations", []))
    out["chronology"] = len(inv.get("chronology", []))
    return out


def save(entry):
    RUN.mkdir(exist_ok=True)
    path = RUN / "receipts.jsonl"
    with path.open("a") as stream:
        stream.write(json.dumps(entry) + "\n")
    path.chmod(0o600)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}")
    parser.add_argument("--seed", default="town_a")
    parser.add_argument("--label", default="")
    parser.add_argument("--no-wait", action="store_true")
    parser.add_argument("--deadline", type=float, default=120)
    args = parser.parse_args()

    t0 = time.monotonic()
    (status, accepted), payload = submit(args.api, args.seed)
    submit_s = time.monotonic() - t0
    if status != 202:
        print(json.dumps({"label": args.label, "submit_status": status}))
        sys.exit(1)
    rid, token = accepted["receipt_id"], accepted["private_token"]
    save({"label": args.label, "seed": args.seed, "receipt_id": rid, "token": token})
    result = {
        "label": args.label,
        "seed": args.seed,
        "receipt_id": rid,
        "submit_s": round(submit_s, 3),
    }
    if args.no_wait:
        print(json.dumps(result))
        return
    elapsed, body, seen = wait_terminal(args.api, rid, token, args.deadline)
    result.update({"terminal_s": round(elapsed, 3) if elapsed else None, "states": seen})
    if body:
        result["status"] = body["status"]
        result["failure_reason"] = body.get("failure_reason")
        result.update(verify(args.api, rid, token, body))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
