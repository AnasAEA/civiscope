"""Put finished public live investigations back in the public index.

A job created public on a gateway revision with the index, but finished by an older revision
without it, keeps its visibility and versions and never shows up in the directory. This runs
LiveJobs.reindex for the given job IDs with an operator's gcloud credentials. It prints the
entry each job would get and writes nothing unless --apply is given.

    uv run python evaluation/public_web_reindex.py --project PROJECT --bucket BUCKET JOB_ID...
"""

import argparse
import asyncio
import json
import subprocess
from time import time

import aiohttp
from fastapi import HTTPException
from public_web_cloud import FirestoreStore, GcsStore
from public_web_live import PUBLIC_INDEX, LiveJobs


class OperatorTokens:
    """Access tokens from the operator's gcloud login instead of the metadata server."""

    def __init__(self) -> None:
        self._access: tuple[str, float] | None = None

    async def access_token(self) -> str:
        if self._access and time() < self._access[1]:
            return self._access[0]
        token = subprocess.run(
            ["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True
        ).stdout.strip()
        self._access = (token, time() + 300)
        return token


async def main(project: str, bucket: str, job_ids: list[str], apply: bool) -> int:
    failed = 0
    async with aiohttp.ClientSession(trust_env=False) as session:
        tokens = OperatorTokens()
        metadata = FirestoreStore(session, tokens, project)
        live = LiveJobs(
            GcsStore(session, tokens, bucket), None, None, 0, 0, metadata=metadata, slots=1
        )
        for job_id in job_ids:
            raw, _ = await metadata.read(PUBLIC_INDEX)
            indexed = job_id in (json.loads(raw).get("investigations") or {}) if raw else False
            try:
                entry = await live.reindex(job_id, apply=apply)
            except HTTPException as error:
                print(f"{job_id}: refused ({error.detail})")
                failed += 1
                continue
            action = "indexed" if apply else "would index"
            print(f"{job_id}: {action} (listed before: {indexed})")
            print(json.dumps(entry, indent=2, sort_keys=True))
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project", required=True, help="the live project, for Firestore")
    parser.add_argument("--bucket", required=True, help="the live state bucket (LIVE_BUCKET)")
    parser.add_argument("--apply", action="store_true", help="write the entries")
    parser.add_argument("job_ids", nargs="+")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.project, args.bucket, args.job_ids, args.apply)))
