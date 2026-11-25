"""Discovery recall experiment for #39, following docs/evaluation/discovery-recall-protocol.md.

Two steps, so the gold labels never reach the collector or the scorers:

    run    collect every configuration and write the raw records (no label is read)
    score  read the raw records and the labels, write the metrics and the selection

Only the eight training families can be loaded. ``ville_a`` is refused by name, before any of
its files is opened.

    cd apps/api
    uv run --locked --offline --with sentence-transformers==6.3.0 --with torch==2.15.0 \\
        --with transformers==5.23.0 python -m civiscope_api.evaluation.discovery_recall run \\
        --out ../../docs/evaluation/results/discovery-recall-2026-11-17
    uv run --locked python -m civiscope_api.evaluation.discovery_recall score --out <same dir>
"""

import argparse
import asyncio
import gzip
import hashlib
import importlib.metadata
import json
import math
import platform
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from lxml import etree

from civiscope_api.acquisition import FeedSource, collect, fixture_boundary
from civiscope_api.acquisition.collector import DiscoveryGate, ScorerFactory, lexical_scorer
from civiscope_api.acquisition.feeds import parse_feed
from civiscope_api.acquisition.rank import relevance, seed_vocabulary, url_words
from civiscope_api.acquisition.sources import Candidate
from civiscope_api.checkpoint_corpus import (
    BUDGET,
    DATA_DIR,
    MAX_DEPTH,
    CorpusManifest,
    FixtureFamily,
    load_corpus,
)
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactVersion,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    InvestigationRunResult,
    SourcePolicy,
)
from civiscope_api.settings import REPO_ROOT

TRAINING_FAMILIES = (
    "badge_rh",
    "boue_bleue_toxique",
    "ia_education",
    "maxiburger_insectes",
    "montre_pulsex",
    "pluie_oiseaux",
    "satellite_pathogene",
    "tgv_sismique",
)
HELD_OUT_FAMILIES = ("ville_a",)
PROVISIONAL_LABEL_FAMILIES = ("badge_rh",)
PROTOCOL = REPO_ROOT / "docs" / "evaluation" / "discovery-recall-protocol.md"
TRACKED_FOR_RUN = (PROTOCOL, REPO_ROOT / "apps" / "api" / "src")

CONDITIONS = ("F", "P")
BUDGETS = {"B6": 6, "B8": 8, "B12": 12}
PRIMARY_BUDGET = "B8"
VARIANTS = ("B0", "X1", "X2", "E1", "E2", "R", "U")
SELECTABLE = ("X1", "X2", "E1", "E2", "R")  # in the protocol's order of simplicity
E5_VARIANTS = ("E1", "E2", "R")
REPETITIONS = 3
RUN_ID = "eval39-{family}-{condition}-{budget}-{variant}-{hints}-r{repetition}"

RELATION_LABEL = {
    "same_assertion": "SA",
    "opposing_stance": "related",
    "shared_text": "related",
    "temporal_conflict": "related",
    "topical_similarity": "topical",
}
# Only for families without ground_truth_relations (badge_rh). Matches the relations of the
# seven labelled families exactly; score() checks that again on every run.
ROLE_RELATION = {
    "denial": "opposing_stance",
    "opposing_cause": "opposing_stance",
    "syndication": "shared_text",
    "temporal_conflict": "temporal_conflict",
    "multilingual_paraphrase": "same_assertion",
    "multilingual_different_place": "topical_similarity",
}


# --- corpus -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TrainingFamily:
    name: str
    fixture: FixtureFamily
    manifest: CorpusManifest

    @property
    def seed_url(self) -> str:
        return self.manifest.seed_urls[0]

    @property
    def feed_url(self) -> str:
        return self.manifest.feed_urls[0]

    def file_bytes(self, name: str) -> bytes:
        return (self.fixture.directory / name).read_bytes()


def training_family(name: str) -> TrainingFamily:
    if name in HELD_OUT_FAMILIES or name not in TRAINING_FAMILIES:
        raise ValueError(
            f"{name!r} is not one of the training families {TRAINING_FAMILIES}; held-out "
            "families are run once, after the training results are reviewed"
        )
    fixture = FixtureFamily(DATA_DIR / name, DATA_DIR / f"dataset_{name}.json")
    manifest = load_corpus(fixture)
    if manifest.split != "train" or len(manifest.seed_urls) != 1 or len(manifest.feed_urls) != 1:
        raise ValueError(
            f"{name}: expected split 'train' with one seed and one feed, got split "
            f"{manifest.split!r}, {len(manifest.seed_urls)} seed(s), "
            f"{len(manifest.feed_urls)} feed(s)"
        )
    return TrainingFamily(name, fixture, manifest)


def pooled_feed(target: TrainingFamily, families: Sequence[TrainingFamily]) -> bytes:
    """Every item of every training feed, newest pubDate first, ties by link URL."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    items: list[tuple[float, str, str]] = []
    for family in families:
        feed = next(d for d in family.manifest.documents if d.role == "feed")
        root = etree.fromstring(family.file_bytes(feed.file), parser=parser)
        for item in root.iter("item"):
            link = (item.findtext("link") or "").strip()
            published = item.findtext("pubDate")
            if not link or not published:
                raise ValueError(f"{family.name}: feed item without link or pubDate: {link!r}")
            text = etree.tostring(item, encoding="unicode", with_tail=False)
            items.append((parsedate_to_datetime(published).timestamp(), link, text))
    items.sort(key=lambda item: (-item[0], item[1]))
    origin = target.feed_url.rsplit("/", 1)[0]
    body = "\n".join(text for _, _, text in items)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        f"<title>Pooled training feed (synthetic, #39 distractor control)</title>"
        f"<link>{origin}/</link><description>Items of the eight training feeds.</description>\n"
        f"{body}\n</channel></rss>\n"
    ).encode()


@dataclass(frozen=True)
class Setting:
    """What one condition serves for one target family, and the policy it runs under."""

    target: TrainingFamily
    condition: str
    documents: dict[tuple[str, str], tuple[bytes, str]]
    robots: dict[str, str]
    policy: SourcePolicy
    feed_sha256: str
    feed_titles: dict[str, str]  # by item URL, for the title-only sensitivity run


def build_setting(
    target: TrainingFamily, condition: str, families: Sequence[TrainingFamily]
) -> Setting:
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition {condition!r}; expected one of {CONDITIONS}")
    served = [target] if condition == "F" else list(families)
    documents: dict[tuple[str, str], tuple[bytes, str]] = {}
    robots: dict[str, str] = {}
    for family in served:
        for doc in family.manifest.documents:
            if doc.role == "feed" and family is not target:
                continue  # in P only the target's feed URL answers, with the pooled feed
            parts = urlsplit(doc.url)
            documents[(parts.hostname, parts.path)] = (
                family.file_bytes(doc.file),
                doc.content_type,
            )
            robots[parts.hostname] = family.manifest.robots_txt
    if condition == "P":
        parts = urlsplit(target.feed_url)
        documents[(parts.hostname, parts.path)] = (
            pooled_feed(target, families),
            "application/rss+xml",
        )
    feed = documents[(urlsplit(target.feed_url).hostname, urlsplit(target.feed_url).path)][0]
    own = target.manifest.policy
    policy = (
        own
        if condition == "F"
        else SourcePolicy(
            policy_id=f"eval39-pooled-{target.name}",
            version="2026-11-17",
            description="All eight training families, for the #39 distractor control (synthetic).",
            reuse_purpose="synthetic_eval_only",
            allowed_origins=tuple(r for f in families for r in f.manifest.policy.allowed_origins),
            discovery_endpoints=own.discovery_endpoints,
            min_request_interval_seconds=0,
        )
    )
    titles = {e.url: e.title for e in parse_feed(feed, base_url=target.feed_url)}
    return Setting(target, condition, documents, robots, policy, sha256(feed), titles)


@asynccontextmanager
async def serve(setting: Setting, log: list[str]) -> AsyncIterator[int]:
    async def handle(request: web.Request) -> web.Response:
        host = request.host.rsplit(":", 1)[0]
        log.append(f"http://{host}{request.path}")
        if request.path == "/robots.txt" and host in setting.robots:
            return web.Response(text=setting.robots[host])
        document = setting.documents.get((host, request.path))
        if document is None:
            raise web.HTTPNotFound
        return web.Response(body=document[0], content_type=document[1])

    app = web.Application()
    app.router.add_get("/{path:.*}", handle)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


# --- scorers and variants -----------------------------------------------------------------------

Encode = Callable[[Sequence[str]], "object"]


def hint_text(candidate: Candidate, hints: str, titles: dict[str, str]) -> str:
    """What a scorer reads: the production string, or the title only (sensitivity run S1)."""
    if hints == "full":
        return f"{candidate.hint} {url_words(candidate.url)}"
    if candidate.method is DiscoveryMethod.HYPERLINK:
        return candidate.hint  # anchor text
    return titles.get(candidate.url, "")


def title_lexical_scorer(titles: dict[str, str]) -> ScorerFactory:
    def build(seed: ArtifactVersion):
        vocabulary = seed_vocabulary(seed.title, seed.text)
        return lambda candidate: relevance(vocabulary, hint_text(candidate, "title", titles))

    return build


def e5_scorer(encode: Encode, hints: str, titles: dict[str, str]) -> ScorerFactory:
    """Cosine between the seed and the candidate's hint. The cache lives for one run only."""

    def build(seed: ArtifactVersion):
        query = encode([f"query: {seed.title or ''}\n{seed.text}"])[0]
        cache: dict[str, float] = {}

        def score(candidate: Candidate) -> float:
            text = hint_text(candidate, hints, titles)
            if text not in cache:
                cache[text] = round(float(encode([f"query: {text}"])[0] @ query), 6)
            return cache[text]

        return score

    return build


def gate_for(
    variant: str, hints: str, titles: dict[str, str], encode: Encode | None
) -> DiscoveryGate | None:
    """None means: pass no gate at all, so B0 is the unchanged production path."""
    if variant == "B0" and hints == "full":
        return None
    lexical = lexical_scorer if hints == "full" else title_lexical_scorer(titles)
    e5 = None
    if variant in E5_VARIANTS:
        if encode is None:
            raise RuntimeError(f"variant {variant} needs the e5 encoder, which is not loaded")
        e5 = e5_scorer(encode, hints, titles)
    gates = {
        "B0": lambda: DiscoveryGate(scorer=lexical),
        "X1": lambda: DiscoveryGate(scorer=lexical, explore=1),
        "X2": lambda: DiscoveryGate(scorer=lexical, explore=2),
        "E1": lambda: DiscoveryGate(scorer=lexical, explore=1, explore_scorer=e5),
        "E2": lambda: DiscoveryGate(scorer=lexical, explore=2, explore_scorer=e5),
        "R": lambda: DiscoveryGate(min_relevance=-2.0, scorer=e5),  # cosine is never under -1
        "U": lambda: DiscoveryGate(min_relevance=0.0, scorer=lexical),
    }
    if variant not in gates:
        raise ValueError(f"unknown variant {variant!r}; expected one of {VARIANTS}")
    return gates[variant]()


def load_encoder() -> tuple[Encode, dict]:
    from sentence_transformers import SentenceTransformer

    from civiscope_api.retrieval import E5_SMALL_MODEL_ID, E5_SMALL_REVISION

    started = time.perf_counter()
    model = SentenceTransformer(
        E5_SMALL_MODEL_ID, revision=E5_SMALL_REVISION, local_files_only=True, device="cpu"
    )

    def encode(texts: Sequence[str]):
        return model.encode(
            list(texts), convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        )

    loaded = time.perf_counter() - started
    encode(["query: warm-up"])  # the first call is slow; keep it out of every run
    return encode, {
        "model_id": E5_SMALL_MODEL_ID,
        "revision": E5_SMALL_REVISION,
        "device": "cpu",
        "max_seq_length": model.max_seq_length,
        "load_seconds": round(loaded, 3),
        "warm_up_seconds": round(time.perf_counter() - started - loaded, 3),
    }


# --- one run ------------------------------------------------------------------------------------


def request_for(setting: Setting, budget: str, run_id: str) -> AcquisitionRequest:
    return AcquisitionRequest(
        run_id=run_id,
        investigation_id=run_id,
        seed_url=setting.target.seed_url,
        source_policy=setting.policy.ref,
        max_depth=MAX_DEPTH,
        budget=BUDGET.model_copy(update={"max_page_fetches": BUDGETS[budget]}),
    )


async def collect_one(
    setting: Setting, port: int, request: AcquisitionRequest, gate: DiscoveryGate | None
) -> tuple[InvestigationRunResult, float]:
    boundary = fixture_boundary(
        {rule.host: f"127.0.0.1:{port}" for rule in setting.policy.allowed_origins},
        environment="test",
    )
    options = {} if gate is None else {"gate": gate}
    started = time.perf_counter()
    result = await collect(
        request,
        sources={setting.policy.policy_id: FeedSource(setting.policy)},
        boundary=boundary,
        **options,
    )
    return result, time.perf_counter() - started


def raw_record(
    config: dict, result: InvestigationRunResult, wall: float, requested: list[str]
) -> dict:
    return {
        "config": config,
        "run_id": result.request.run_id,
        "started_at": result.started_at.isoformat(),
        "status": result.status.value,
        "stop_reason": result.stop_reason.value,
        "budget_used": result.budget.model_dump(),
        "wall_seconds": round(wall, 4),
        "acquisitions": [
            {
                "url": a.requested_url,
                "final_url": a.final_url,
                "method": a.discovery_method.value,
                "depth": a.depth,
                "fetch": a.fetch_status.value,
                "extraction": a.extraction_status.value if a.extraction_status else None,
                "body_bytes": a.response.body_bytes if a.response else None,
            }
            for a in result.acquisitions
        ],
        "trace": [
            [e.url, e.method.value, e.depth, e.decision.value, e.relevance_score]
            for e in result.discovery_trace
        ],
        "limitations": [limitation.code.value for limitation in result.coverage_limitations],
        "requested": requested,
    }


def retrieval_record(result: InvestigationRunResult, encode: Encode | None) -> dict:
    """Seed-anchored suggestions over what was acquired, as ranked URL lists. No labels here."""
    from civiscope_api.investigation.retrieval import SeedAnchoredBM25
    from civiscope_api.retrieval import MultilingualEncoderRetriever

    artifacts = list(result.artifacts)
    url_of = {a.version_id: a.source_url for a in artifacts}
    seed = next(a for a in artifacts if a.provenance.discovery_method is DiscoveryMethod.SEED)
    rankers: dict[str, Callable[[], Sequence]] = {
        "bm25": lambda: SeedAnchoredBM25().related(artifacts)
    }
    if encode is not None:
        retriever = MultilingualEncoderRetriever(backend=encode, allow_lexical_fallback=False)
        rankers["e5"] = lambda: retriever.related(artifacts, seed_version_id=seed.version_id)
    record = {"pool": [a.source_url for a in artifacts if a.version_id != seed.version_id]}
    for name, rank in rankers.items():
        started = time.perf_counter()
        suggestions = sorted(rank(), key=lambda r: -r.score)
        record[name] = {
            "seconds": round(time.perf_counter() - started, 4),
            "ranked": [[url_of[r.target_version_id], r.score] for r in suggestions],
        }
    return record


async def probe_candidates(setting: Setting, port: int, encode: Encode | None) -> list[dict]:
    """Score every depth-1 candidate with every scorer, for the record. Not a measured run.

    One page fetch (the seed) and no threshold: the collector scores every seed link and feed
    item once, and we keep the full candidates to score them again outside the collector.
    """
    seen: list[Candidate] = []

    def recording(seed: ArtifactVersion):
        lexical = lexical_scorer(seed)

        def score(candidate: Candidate) -> float:
            seen.append(candidate)
            return lexical(candidate)

        return score

    request = request_for(setting, PRIMARY_BUDGET, f"probe-{setting.condition}")
    request = request.model_copy(
        update={"budget": request.budget.model_copy(update={"max_page_fetches": 1})}
    )
    result, _ = await collect_one(
        setting, port, request, DiscoveryGate(min_relevance=-2.0, scorer=recording)
    )
    seed = result.artifacts[0]
    titles = setting.feed_titles
    scorers = {
        "lexical": lexical_scorer(seed),
        "lexical_title": title_lexical_scorer(titles)(seed),
    }
    if encode is not None:
        scorers["e5"] = e5_scorer(encode, "full", titles)(seed)
        scorers["e5_title"] = e5_scorer(encode, "title", titles)(seed)
    return [
        {
            "url": c.url,
            "method": c.method.value,
            "hint": c.hint,
            **{name: score(c) for name, score in scorers.items()},
        }
        for c in {c.url: c for c in seen}.values()
    ]


# --- the run step -------------------------------------------------------------------------------


def configurations() -> list[dict]:
    configs = [
        {"condition": c, "budget": b, "variant": v, "hints": "full"}
        for c in CONDITIONS
        for b in BUDGETS
        for v in VARIANTS
    ]
    configs += [
        {"condition": "P", "budget": "B8", "variant": v, "hints": "title"} for v in VARIANTS
    ]
    return configs


async def run_all(
    families: Sequence[TrainingFamily], encode: Encode | None, out: Path, repetitions: int
) -> None:
    configs = configurations()
    if encode is None:
        configs = [c for c in configs if c["variant"] not in E5_VARIANTS]
    feed_hashes: dict[str, str] = {}
    with (
        gzip.open(out / "runs.jsonl.gz", "wt") as runs,
        open(out / "candidates.jsonl", "w") as candidates,
        open(out / "retrieval.jsonl", "w") as retrieval,
    ):
        for repetition in range(1, repetitions + 1):
            for family in families:
                for condition in CONDITIONS:
                    setting = build_setting(family, condition, families)
                    feed_hashes[f"{family.name}/{condition}"] = setting.feed_sha256
                    log: list[str] = []
                    async with serve(setting, log) as port:
                        if repetition == 1:
                            for row in await probe_candidates(setting, port, encode):
                                key = {"family": family.name, "condition": condition}
                                candidates.write(json.dumps({**key, **row}) + "\n")
                        for config in (c for c in configs if c["condition"] == condition):
                            config = {**config, "family": family.name, "repetition": repetition}
                            run_id = RUN_ID.format(**config)
                            gate = gate_for(
                                config["variant"], config["hints"], setting.feed_titles, encode
                            )
                            log.clear()
                            result, wall = await collect_one(
                                setting, port, request_for(setting, config["budget"], run_id), gate
                            )
                            runs.write(json.dumps(raw_record(config, result, wall, list(log))))
                            runs.write("\n")
                            primary = config["budget"] == PRIMARY_BUDGET
                            if repetition == 1 and primary and config["hints"] == "full":
                                row = {"config": config, **retrieval_record(result, encode)}
                                retrieval.write(json.dumps(row) + "\n")
                print(f"repetition {repetition}: {family.name} done", file=sys.stderr)
    environment = json.loads((out / "environment.json").read_text())
    environment["pooled_feed_sha256"] = feed_hashes
    environment["finished_at"] = datetime.now(UTC).isoformat()
    (out / "environment.json").write_text(json.dumps(environment, indent=2) + "\n")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def environment_record(families: Sequence[TrainingFamily], model: dict | None) -> dict:
    packages = ["aiohttp", "lxml", "numpy", "bm25s", "sentence-transformers", "torch"]
    packages += ["transformers"]
    versions = {}
    for name in packages:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    cpu = platform.processor()
    if sys.platform == "darwin":
        cpu = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True
        ).stdout.strip()
    files = {}
    for family in families:
        files[str(family.fixture.manifest.relative_to(REPO_ROOT))] = sha256(
            family.fixture.manifest.read_bytes()
        )
        for doc in family.manifest.documents:
            path = family.fixture.directory / doc.file
            files[str(path.relative_to(REPO_ROOT))] = sha256(path.read_bytes())
    return {
        "started_at": datetime.now(UTC).isoformat(),
        "code_commit": git("rev-parse", "HEAD"),
        "protocol_commit": git("log", "-1", "--format=%H", "--", str(PROTOCOL)),
        "uncommitted_changes": git("status", "--porcelain", "--", *map(str, TRACKED_FOR_RUN)),
        "corpus_tree": git("rev-parse", "HEAD:data/synthetic"),
        "corpus_files": files,
        "uv_lock": sha256((REPO_ROOT / "apps" / "api" / "uv.lock").read_bytes()),
        "python": sys.version,
        "packages": versions,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu,
        "model": model,
        "families": [family.name for family in families],
        "budgets": {
            name: BUDGET.model_copy(update={"max_page_fetches": pages}).model_dump()
            for name, pages in BUDGETS.items()
        },
        "max_depth": MAX_DEPTH,
        "repetitions": None,
    }


def run_step(out: Path, *, allow_dirty: bool, without_e5: bool, repetitions: int) -> None:
    dirty = git("status", "--porcelain", "--", *map(str, TRACKED_FOR_RUN))
    if dirty and not allow_dirty:
        raise SystemExit(
            "the protocol or the code has uncommitted changes; commit them first "
            f"(or pass --allow-dirty for a trial that is not reported):\n{dirty}"
        )
    out.mkdir(parents=True, exist_ok=True)
    families = [training_family(name) for name in TRAINING_FAMILIES]
    encode, model = (None, None) if without_e5 else load_encoder()
    environment = environment_record(families, model)
    environment["repetitions"] = repetitions
    (out / "environment.json").write_text(json.dumps(environment, indent=2) + "\n")
    asyncio.run(run_all(families, encode, out, repetitions))


# --- the score step -----------------------------------------------------------------------------


def gold_labels(name: str) -> tuple[dict[str, str], dict[str, str], bool]:
    """Label and role by URL for one training family, and whether the labels are provisional."""
    family = training_family(name)  # refuses anything that is not a training family
    raw = json.loads(family.fixture.manifest.read_text())
    url_of = {doc["item_id"]: doc["fictional_source_url"] for doc in raw["documents"]}
    roles = {doc["fictional_source_url"]: doc["intended_evidence_role"] for doc in raw["documents"]}
    seed = family.seed_url
    relations = raw.get("ground_truth_relations")
    provisional = not relations
    if provisional:
        relation_of = {url: ROLE_RELATION.get(role) for url, role in roles.items()}
    else:
        relation_of = {
            url_of[r["source_item"]]: r["label"]
            for r in relations
            if url_of[r["target_item"]] == seed
        }
    labels = {}
    for url in roles:
        if url == seed:
            labels[url] = "seed"
        elif relation_of.get(url) in RELATION_LABEL:
            labels[url] = RELATION_LABEL[relation_of[url]]
        else:
            labels[url] = "unlabelled"
    return labels, roles, provisional


def acquired_urls(record: dict) -> set[str]:
    return {
        a["url"]
        for a in record["acquisitions"]
        if a["fetch"] == FetchStatus.FETCHED.value
        and a["extraction"] == ExtractionStatus.EXTRACTED.value
    }


def run_metrics(record: dict, labels: dict[str, dict[str, str]], roles: dict[str, str]) -> dict:
    """Acquisition counts for one run. ``labels`` maps family to URL to label."""
    family = record["config"]["family"]
    own = labels[family]
    counts = defaultdict(int)
    for url in acquired_urls(record):
        if url in own:
            counts[own[url]] += 1
        elif any(url in other for other in labels.values()):
            counts["off-event"] += 1
            if roles[url].startswith("multilingual_"):
                counts["off-event-english"] += 1
        else:
            counts["unknown"] += 1
    decisions = {}
    for url, label in own.items():
        if label in ("SA", "related", "topical", "unlabelled"):
            # An enqueued page cut by the page budget gets a second, later event: report the last.
            events = [e for e in record["trace"] if e[0] == url]
            event = events[-1] if events else None
            decisions[url] = {
                "label": label,
                "decision": event[3] if event else "not_discovered",
                "events": [e[3] for e in events],
                "method": event[1] if event else None,
                "score": event[4] if event else None,
                "acquired": url in acquired_urls(record),
            }
    budget = record["budget_used"]
    return {
        "sa": counts["SA"],
        "related": counts["related"],
        "topical": counts["topical"],
        "unlabelled": counts["unlabelled"],
        "off_event": counts["off-event"],
        "off_event_english": counts["off-event-english"],
        "unknown": counts["unknown"],
        "pages": budget["page_fetch_attempts"],
        "discovery_requests": budget["discovery_requests"],
        "robots_requests": budget["robots_requests"],
        "http_requests": budget["http_requests"],
        "bytes": budget["bytes_received"],
        "elapsed_seconds": budget["elapsed_seconds"],
        "wall_seconds": record["wall_seconds"],
        "stop_reason": record["stop_reason"],
        "budget_skipped": sum(1 for e in record["trace"] if e[3] == "skipped_budget"),
        "gold_pages": decisions,
    }


def wilson(successes: int, total: int, z: float = 1.959964) -> tuple[float, float]:
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3))


def sign_test(gains: int, losses: int) -> float:
    """Exact two-sided sign test on the discordant families."""
    n = gains + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(gains, losses) + 1)) / 2**n
    return round(min(1.0, 2 * tail), 4)


def select(totals: dict[tuple[str, str], dict], time_stopped: set[str]) -> dict:
    """The protocol's selection rule. ``totals`` maps (condition, variant) to labelled totals."""
    base = {c: totals[(c, "B0")] for c in CONDITIONS}
    eligible, reasons = [], {}
    for variant in SELECTABLE:
        if (CONDITIONS[0], variant) not in totals:
            reasons[variant] = "not run"
            continue
        mine = {c: totals[(c, variant)] for c in CONDITIONS}
        sa_ok = all(mine[c]["sa"] >= base[c]["sa"] for c in CONDITIONS)
        sa_gain = any(mine[c]["sa"] > base[c]["sa"] for c in CONDITIONS)
        related_ok = all(mine[c]["related"] >= base[c]["related"] for c in CONDITIONS)
        failed = []
        if not (sa_ok and sa_gain):
            failed.append("rule 1 (SA)")
        if not related_ok:
            failed.append("rule 2 (related)")
        if variant in time_stopped:
            failed.append("rule 3 (time budget)")
        reasons[variant] = "eligible" if not failed else "fails " + ", ".join(failed)
        if not failed:
            eligible.append(variant)

    def key(variant: str):
        p, f = totals[("P", variant)], totals[("F", variant)]
        return (
            -p["sa"],
            -f["sa"],
            p["off_event"],
            p["http_requests"] + f["http_requests"],
            SELECTABLE.index(variant),
        )

    chosen = min(eligible, key=key) if eligible else None
    return {"selected": chosen, "eligible": eligible, "reasons": reasons}


def worst_repetition(records: list[dict]) -> dict:
    return min(records, key=lambda r: (r["metrics"]["sa"], r["metrics"]["related"]))


def fingerprint(record: dict) -> tuple:
    return (
        tuple(sorted(acquired_urls(record))),
        tuple(tuple(e[:4]) for e in record["trace"]),
        tuple(round(e[4], 4) if e[4] is not None else None for e in record["trace"]),
    )


def score_step(out: Path) -> dict:
    labels, roles, provisional = {}, {}, {}
    for name in TRAINING_FAMILIES:
        labels[name], family_roles, provisional[name] = gold_labels(name)
        roles.update(family_roles)
    labelled = [name for name in TRAINING_FAMILIES if not provisional[name]]

    groups: dict[tuple, list[dict]] = defaultdict(list)
    with gzip.open(out / "runs.jsonl.gz", "rt") as runs:
        for line in runs:
            record = json.loads(line)
            record["metrics"] = run_metrics(record, labels, roles)
            c = record["config"]
            key = (c["family"], c["condition"], c["budget"], c["variant"], c["hints"])
            groups[key].append(record)

    nondeterministic = []
    per_family: dict[tuple, dict] = {}
    for key, records in sorted(groups.items()):
        if len({fingerprint(r) for r in records}) > 1:
            nondeterministic.append("/".join(key))
        chosen = worst_repetition(records)
        walls = sorted(r["metrics"]["wall_seconds"] for r in records)
        elapsed = sorted(r["metrics"]["elapsed_seconds"] for r in records)
        per_family[key] = {
            **{k: v for k, v in chosen["metrics"].items() if k != "gold_pages"},
            "wall_seconds_median": walls[len(walls) // 2],
            "wall_seconds_max": walls[-1],
            "elapsed_seconds_median": elapsed[len(elapsed) // 2],
            "elapsed_seconds_max": elapsed[-1],
            "gold_pages": chosen["metrics"]["gold_pages"],
            "repetitions": len(records),
        }

    summed = (
        "sa",
        "related",
        "topical",
        "unlabelled",
        "off_event",
        "off_event_english",
        "unknown",
        "pages",
        "robots_requests",
        "http_requests",
        "bytes",
        "budget_skipped",
    )
    totals: dict[tuple, dict] = {}
    for (family, condition, budget, variant, hints), metrics in per_family.items():
        if family not in labelled:
            continue
        total = totals.setdefault((condition, budget, variant, hints), dict.fromkeys(summed, 0))
        for name in summed:
            total[name] += metrics[name]
        total.setdefault("families", 0)
        total["families"] += 1
        total.setdefault("time_stops", 0)
        total["time_stops"] += metrics["stop_reason"] == "time_budget_exhausted"
        total.setdefault("elapsed_seconds_median_sum", 0.0)
        total["elapsed_seconds_median_sum"] += metrics["elapsed_seconds_median"]

    paired = {}
    for condition, budget, variant, hints in totals:
        if variant == "B0":
            continue
        gains = losses = 0
        for family in labelled:
            mine = per_family.get((family, condition, budget, variant, hints))
            base = per_family.get((family, condition, budget, "B0", hints))
            if mine and base:
                gains += mine["sa"] > base["sa"]
                losses += mine["sa"] < base["sa"]
        paired[f"{condition}/{budget}/{variant}/{hints}"] = {
            "sa_gains": gains,
            "sa_losses": losses,
            "sign_test_p": sign_test(gains, losses),
        }

    primary = {
        (c, v): totals[(c, PRIMARY_BUDGET, v, "full")]
        for c in CONDITIONS
        for v in VARIANTS
        if (c, PRIMARY_BUDGET, v, "full") in totals
    }
    time_stopped = {v for (c, v), t in primary.items() if t["time_stops"]}
    selection = select(primary, time_stopped)

    audit = {}
    for family in TRAINING_FAMILIES:
        gold = per_family[(family, "F", PRIMARY_BUDGET, "B0", "full")]["gold_pages"]
        sa = next(page for page in gold.values() if page["label"] == "SA")
        audit[family] = {"decision": sa["decision"], "score": sa["score"]}
    skipped = sum(1 for row in audit.values() if row["decision"] == "skipped_low_relevance")

    summary = {
        "labelled_families": labelled,
        "provisional_label_families": [n for n in TRAINING_FAMILIES if provisional[n]],
        "nondeterministic_configurations": nondeterministic,
        "audit_claim": {
            "families_skipping_sa": skipped,
            "of": len(TRAINING_FAMILIES),
            "reproduced": skipped == 7,
            "per_family": audit,
        },
        "selection": selection,
        "totals": {
            "/".join(k): {**v, "sa_wilson95": wilson(v["sa"], v["families"])}
            for k, v in sorted(totals.items())
        },
        "paired_sa": paired,
        "retrieval": retrieval_metrics(out, labels),
        "per_family": {"/".join(k): v for k, v in sorted(per_family.items())},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    (out / "summary.md").write_text(tables(summary))
    return summary


def retrieval_metrics(out: Path, labels: dict[str, dict[str, str]]) -> list[dict]:
    """Where each retriever ranks the SA page in the acquired pool. Kept apart from acquisition."""
    rows = []
    for line in (out / "retrieval.jsonl").read_text().splitlines():
        row = json.loads(line)
        config = row["config"]
        own = labels[config["family"]]
        sa = next(url for url, label in own.items() if label == "SA")
        topical = next(url for url, label in own.items() if label == "topical")
        entry = {
            "family": config["family"],
            "condition": config["condition"],
            "variant": config["variant"],
            "pool": len(row["pool"]),
            "sa_acquired": sa in row["pool"],
            "topical_acquired": topical in row["pool"],
        }
        for name in ("bm25", "e5"):
            if name not in row:
                continue
            ranked = [url for url, _ in row[name]["ranked"]]
            entry[f"{name}_suggested"] = len(ranked)
            entry[f"{name}_sa_rank"] = ranked.index(sa) + 1 if sa in ranked else None
            entry[f"{name}_sa_above_topical"] = (
                None
                if not (entry["sa_acquired"] and entry["topical_acquired"])
                else sa in ranked
                and (topical not in ranked or ranked.index(sa) < ranked.index(topical))
            )
        rows.append(entry)
    return rows


def tables(summary: dict) -> str:
    """Markdown tables generated from summary.json, so no number in the report is retyped."""
    labelled = summary["labelled_families"]
    totals, per_family = summary["totals"], summary["per_family"]
    lines = ["# Discovery recall results (generated by `score`, do not edit)", ""]

    def table(header: list[str], rows: list[list]) -> None:
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "---|" * len(header))
        lines.extend("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows)
        lines.append("")

    audit = summary["audit_claim"]
    lines.append(
        f"## Audit claim: B0 skips SA in {audit['families_skipping_sa']} of {audit['of']} "
        f"families (F, B8). Reproduced as stated (7 of 8): {audit['reproduced']}"
    )
    lines.append("")
    table(
        ["family", "SA decision", "lexical score"],
        [[f, row["decision"], row["score"]] for f, row in audit["per_family"].items()],
    )

    def totals_rows(condition: str, budget: str, hints: str) -> list[list]:
        rows = []
        for variant in VARIANTS:
            t = totals.get(f"{condition}/{budget}/{variant}/{hints}")
            if t is None:
                continue
            low, high = t["sa_wilson95"]
            rows.append(
                [
                    variant,
                    f"{t['sa']}/{t['families']} [{low:.2f}, {high:.2f}]",
                    f"{t['related']}/{4 * t['families']}",
                    t["topical"],
                    t["unlabelled"],
                    f"{t['off_event']} ({t['off_event_english']})",
                    t["pages"],
                    t["http_requests"],
                    t["robots_requests"],
                    round(t["bytes"] / 1000, 1),
                    round(1000 * t["elapsed_seconds_median_sum"]),
                    t["budget_skipped"],
                ]
            )
        return rows

    header = [
        "variant",
        "SA [Wilson 95%]",
        "related",
        "topical",
        "unlabelled",
        "off-event (English)",
        "pages",
        "HTTP req",
        "robots req",
        "kB",
        "ms (sum of medians)",
        "budget-skipped",
    ]
    for hints, conditions, budgets in (
        ("full", CONDITIONS, (PRIMARY_BUDGET,)),
        ("full", CONDITIONS, ("B6", "B12")),
        ("title", ("P",), (PRIMARY_BUDGET,)),
    ):
        for condition in conditions:
            for budget in budgets:
                name = "S1 title-only, " if hints == "title" else ""
                lines.append(
                    f"## {name}{condition}, {budget}: totals over {len(labelled)} families"
                )
                lines.append("")
                table(header, totals_rows(condition, budget, hints))

    for condition in CONDITIONS:
        lines.append(f"## SA acquired per family ({condition}, {PRIMARY_BUDGET})")
        lines.append("")
        rows = []
        for family in TRAINING_FAMILIES:
            mark = "" if family in labelled else " (provisional labels)"
            row = [family + mark]
            for variant in VARIANTS:
                metrics = per_family.get(f"{family}/{condition}/{PRIMARY_BUDGET}/{variant}/full")
                row.append("-" if metrics is None else metrics["sa"])
            rows.append(row)
        table(["family", *VARIANTS], rows)

    lines.append(f"## Paired SA against B0 ({PRIMARY_BUDGET}, labelled families)")
    lines.append("")
    rows = []
    for key, row in sorted(summary["paired_sa"].items()):
        condition, budget, variant, hints = key.split("/")
        if budget == PRIMARY_BUDGET:
            name = f"{condition} {variant}" + (" (S1)" if hints == "title" else "")
            rows.append([name, row["sa_gains"], row["sa_losses"], row["sign_test_p"]])
    table(["condition, variant", "gains", "losses", "sign test p"], rows)

    lines.append("## Retrieval of SA on what was acquired (B8, separate from acquisition)")
    lines.append("")
    lines.append("Rank 1 is the top suggestion; `n/s` means acquired but not suggested.")
    lines.append("")
    rows = []
    for condition in CONDITIONS:
        for variant in VARIANTS:
            entries = [
                e
                for e in summary["retrieval"]
                if e["condition"] == condition and e["variant"] == variant
            ]
            if not entries:
                continue
            got = [e for e in entries if e["sa_acquired"] and e["family"] in labelled]

            def ranks(name: str, got=got) -> str:
                values = [e.get(f"{name}_sa_rank") for e in got]
                return ", ".join("n/s" if v is None else str(v) for v in values) or "-"

            def above(name: str, got=got) -> str:
                values = [e.get(f"{name}_sa_above_topical") for e in got]
                known = [v for v in values if v is not None]
                return f"{sum(known)}/{len(known)}" if known else "-"

            pools = ", ".join(str(e["pool"]) for e in got) or "-"
            rows.append(
                [
                    f"{condition} {variant}",
                    len(got),
                    pools,
                    ranks("bm25"),
                    above("bm25"),
                    ranks("e5"),
                    above("e5"),
                ]
            )
    table(
        [
            "run",
            "SA acquired",
            "pool sizes",
            "BM25 SA rank",
            "BM25 SA above topical",
            "e5 SA rank",
            "e5 SA above topical",
        ],
        rows,
    )

    selection = summary["selection"]
    lines.append(f"## Selection: {selection['selected'] or 'none (baseline kept)'}")
    lines.append("")
    table(["variant", "rule check"], [[v, r] for v, r in selection["reasons"].items()])
    nondeterministic = summary["nondeterministic_configurations"]
    lines.append(f"Configurations whose repetitions differed: {nondeterministic or 'none'}")
    lines.append("")
    return "\n".join(lines)


def main(argv: Iterable[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("step", choices=("run", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=REPETITIONS)
    parser.add_argument("--allow-dirty", action="store_true", help="trial runs only")
    parser.add_argument("--without-e5", action="store_true", help="skip E1, E2 and R")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.step == "run":
        run_step(
            args.out,
            allow_dirty=args.allow_dirty,
            without_e5=args.without_e5,
            repetitions=args.repetitions,
        )
    else:
        summary = score_step(args.out)
        print(json.dumps({k: summary[k] for k in ("audit_claim", "selection")}, indent=2))


if __name__ == "__main__":
    main()
