import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gold_spec import SPEC

root = Path(__file__).resolve().parent.parent


def load(p):
    data = (root / p).read_bytes()
    return json.loads(data), hashlib.sha256(data).hexdigest()


def find(text, quote, occurrence=0):
    start = -1
    for _ in range(occurrence + 1):
        start = text.find(quote, start + 1)
        if start < 0:
            raise SystemExit(f"quote not found: {quote!r}")
    if occurrence == 0 and text.count(quote) > 1 and False:
        pass
    return start, start + len(quote)


out = {
    "protocol": "a4-public-investigations-1",
    "frozen_before_semantic_runs": True,
    "investigations": {},
}
for name, spec in SPEC.items():
    seed, seed_sha = load(f"captures/{name}.json")
    contribs = {c: load(f"captures/contrib/{c}.json") for c in spec["contributions"]}
    by_url = {a["source_url"]: a for a in seed["artifacts"]}
    for payload, _ in contribs.values():
        for a in payload["artifacts"]:
            by_url.setdefault(a["source_url"], a)
    seed_art = next(a for a in seed["artifacts"] if a["provenance"]["discovery_method"] == "seed")
    claims = []
    for quote, occ, label, evidence, note in spec["claims"]:
        s, e = find(seed_art["text"], quote, occ)
        ev = []
        for url, q in evidence:
            art = by_url[url]
            es, ee = find(art["text"], q)
            ev.append({"source_url": url, "start": es, "end": ee, "quote": q})
        claims.append(
            {"start": s, "end": e, "quote": quote, "label": label, "evidence": ev, "note": note}
        )
    out["investigations"][name] = {
        "domain": spec["domain"],
        "seed_url": seed_art["source_url"],
        "capture": {"file": f"captures/{name}.json", "sha256": seed_sha},
        "contributions": [
            {"file": f"captures/contrib/{c}.json", "sha256": sha}
            for c, (_, sha) in contribs.items()
        ],
        "default_label": spec["default_label"],
        "claims": claims,
    }
print(json.dumps(out, ensure_ascii=False, indent=1))
