"""Freeze balanced pairs from the official SciFact train and dev files."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

_LABELS = {"SUPPORT": "supports", "CONTRADICT": "contradicts"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def freeze(root: Path, count: int) -> dict:
    corpus = {row["doc_id"]: row for row in read_rows(root / "corpus.jsonl")}
    manifest = {}
    for split in ("train", "dev"):
        groups = defaultdict(list)
        for row in read_rows(root / f"claims_{split}.jsonl"):
            for doc_id in sorted(set(row["cited_doc_ids"]) | {int(v) for v in row["evidence"]}):
                abstract = corpus[doc_id]["abstract"]
                rationales = row["evidence"].get(str(doc_id), [])
                if rationales:
                    label = _LABELS[rationales[0]["label"]]
                    sentences = min((item["sentences"] for item in rationales), key=len)
                    start, end = min(sentences), max(sentences) + 1
                else:
                    label, start, end = "insufficient", 0, len(abstract)
                passage = " ".join(abstract[start:end])
                if not 30 <= len(passage) <= 1900 or len(row["claim"]) > 600:
                    continue
                groups[label].append(
                    {
                        "id": f"{row['id']}:{doc_id}",
                        "claim": row["claim"],
                        "passage": passage,
                        "sentences": [start, end],
                        "gold": label,
                    }
                )
        pairs = []
        for label in sorted(groups):
            ranked = sorted(
                groups[label], key=lambda row: hashlib.sha256(row["id"].encode()).hexdigest()
            )
            pairs.extend(ranked[:count])
        manifest[split] = pairs
    manifest["source_sha256"] = {
        file: digest(root / file)
        for file in ("corpus.jsonl", "claims_train.jsonl", "claims_dev.jsonl")
    }
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(freeze(args.data_directory, count=30), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
