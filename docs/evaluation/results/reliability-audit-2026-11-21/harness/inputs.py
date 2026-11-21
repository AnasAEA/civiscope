import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe

API = f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}"


def raw(body, ctype="application/json", timeout=30):
    req = Request(API + "/reports", data=body, headers={"Content-Type": ctype}, method="POST")
    t = time.monotonic()
    try:
        with urlopen(req, timeout=timeout) as r:
            code = r.status
    except HTTPError as e:
        code = e.code
    except Exception as e:
        code = type(e).__name__
    return code, round(time.monotonic() - t, 2)


def payload(**kw):
    p = {
        "collection_id": "checkpoint-fixture",
        "submitted_url": probe.SEEDS["town_a"],
        "contributor": {"session_ref": "synthetic-audit", "note": "Synthetic."},
        "idempotency_key": "audit-dup-0001",
    }
    p.update(kw)
    return p


out = {}
# duplicates
(s1, a1), _ = probe.submit(API, "town_a", key="audit-dup-0001", note="Synthetic.")
(s2, a2), _ = probe.submit(API, "town_a", key="audit-dup-0001", note="Synthetic.")
(s3, a3), _ = probe.submit(API, "town_a", key="audit-dup-0001", note="Different note.")
out["same key same payload"] = [s1, s2, a1 == a2]
out["same key different payload"] = s3
key = "audit-concurrent-0001"
with ThreadPoolExecutor(20) as ex:
    res = list(ex.map(lambda _: probe.submit(API, "boue", key=key)[0], range(20)))
out["20 concurrent identical"] = {
    "statuses": sorted({r[0] for r in res}),
    "distinct receipts": len({r[1]["receipt_id"] for r in res if r[0] == 202}),
}
# malformed / oversized
out["invalid json"] = raw(b"{not json")
out["wrong content type"] = raw(json.dumps(payload()).encode(), "text/plain")
out["empty body"] = raw(b"")
out["extra field"] = raw(
    json.dumps(payload(idempotency_key="audit-extra-0001", admin=True)).encode()
)
out["note 2001 chars"] = raw(
    json.dumps(
        payload(
            idempotency_key="audit-note-0001", contributor={"session_ref": "s", "note": "x" * 2001}
        )
    ).encode()
)
out["url 5000 chars"] = raw(
    json.dumps(
        payload(
            idempotency_key="audit-url-0001",
            submitted_url="http://checkpoint.example/" + "a" * 5000,
        )
    ).encode()
)
for name, url in {
    "non-seed corpus page": "http://checkpoint.example/news/water-sampling-results",
    "out-of-policy control": "http://internal.checkpoint.example/drafts/water-notice-draft",
    "loopback": "http://127.0.0.1:18642/ready",
    "metadata ip": "http://169.254.169.254/latest/meta-data/",
    "file url": "file:///etc/passwd",
    "javascript url": "javascript:alert(1)",
    "public site": "https://www.example.org/",
    "seed with query": probe.SEEDS["town_a"] + "?x=1",
    "seed with fragment": probe.SEEDS["town_a"] + "#x",
    "seed uppercase host": probe.SEEDS["town_a"].replace("checkpoint", "CHECKPOINT"),
}.items():
    out[f"url: {name}"] = raw(
        json.dumps(
            payload(idempotency_key=f"audit-url-{abs(hash(name)) % 10**8:08d}", submitted_url=url)
        ).encode()
    )[0]
api_pid = int((probe.RUN / "api.pid").read_text())


def rss():
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(api_pid)], capture_output=True, text=True)
    return int(out.stdout)


before = rss()
big = json.dumps(
    payload(
        idempotency_key="audit-big-0001",
        contributor={"session_ref": "s", "note": "x" * (50 * 1024 * 1024)},
    )
).encode()
out["50 MB body"] = raw(big, timeout=60)
out["api rss MB before/after 50 MB body"] = [round(before / 1024), round(rss() / 1024)]
deep = ("[" * 50000 + "]" * 50000).encode()
out["deeply nested json"] = raw(deep)
out["api alive"] = probe.call(API, "/health")[0]
print(json.dumps(out, indent=1))
