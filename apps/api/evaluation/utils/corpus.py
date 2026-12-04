"""Corpus loading, exact DOM-to-passage profiling, and 20-family benchmark materialization."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime

from lxml import html as lxml_html

from civiscope_api.acquisition.extract import (
    _BLOCK,
    _DROP,
    _DROP_AT_PAGE_LEVEL,
    EXTRACTION_METHOD,
    ExtractedDocument,
    _content_root,
    _TextBuilder,
    extract_html,
)
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.corpus_check import check_family
from civiscope_api.retrieval import CandidateLabel

from .runtime import RuntimeEnv, assert_not_holdout

ROLE_TO_LABEL: dict[str, CandidateLabel] = {
    "syndication": CandidateLabel.SYNDICATION,
    "same_language_paraphrase": CandidateLabel.PARAPHRASE,
    "paraphrase": CandidateLabel.PARAPHRASE,
    "multilingual_paraphrase": CandidateLabel.CROSS_LANGUAGE,
    "cross_language": CandidateLabel.CROSS_LANGUAGE,
    "denial": CandidateLabel.DENIAL,
    "quote_only_denial": CandidateLabel.DENIAL,
    "opposing_cause": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "mechanism_or_quantity_dispute": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "temporal_conflict": CandidateLabel.OLD_YEAR_OR_PLACE,
    "multilingual_different_place": CandidateLabel.OLD_YEAR_OR_PLACE,
    "broken_login_wall": CandidateLabel.UNRELATED,
    "unrelated": CandidateLabel.UNRELATED,
}

BENCH_ROLE_SCHEDULE: tuple[tuple[str, str, str], ...] = (
    ("doc_01_seed", "seed", "2026-11-10T08:00:00Z"),
    ("doc_02_synd", "syndication", "2026-11-10T09:15:00Z"),
    ("doc_03_fr_para", "same_language_paraphrase", "2026-11-10T10:30:00Z"),
    ("doc_04_en_para", "multilingual_paraphrase", "2026-11-10T11:45:00Z"),
    ("doc_05_denial", "denial", "2026-11-10T14:00:00Z"),
    ("doc_06_quote_denial", "quote_only_denial", "2026-11-10T15:30:00Z"),
    ("doc_07_dispute", "mechanism_or_quantity_dispute", "2026-11-10T16:45:00Z"),
    ("doc_08_old_year", "temporal_conflict", "2019-11-10T08:00:00Z"),
    ("doc_09_en_diff", "multilingual_different_place", "2026-11-10T17:15:00Z"),
    ("doc_10_unrel", "broken_login_wall", "2026-11-10T18:00:00Z"),
)

BENCH_GT_RELATIONS: list[dict[str, str]] = [
    {"source_item": "doc_01_seed", "target_item": "doc_02_synd", "label": "shared_text"},
    {"source_item": "doc_01_seed", "target_item": "doc_03_fr_para", "label": "same_assertion"},
    {"source_item": "doc_01_seed", "target_item": "doc_04_en_para", "label": "same_assertion"},
    {"source_item": "doc_01_seed", "target_item": "doc_05_denial", "label": "opposing_stance"},
    {
        "source_item": "doc_01_seed",
        "target_item": "doc_06_quote_denial",
        "label": "opposing_stance",
    },
    {"source_item": "doc_01_seed", "target_item": "doc_07_dispute", "label": "topical_similarity"},
    {"source_item": "doc_01_seed", "target_item": "doc_08_old_year", "label": "temporal_conflict"},
    {"source_item": "doc_01_seed", "target_item": "doc_09_en_diff", "label": "topical_similarity"},
]


@dataclass(frozen=True)
class PassageDOMProfile:
    """Structural DOM & repetition metadata paired 1-to-1 with an immutable Civiscope passage."""

    passage_id: str
    index: int
    start: int
    end: int
    text: str
    block_tag: str
    ancestor_tags: tuple[str, ...]
    css_tokens: frozenset[str]
    link_density: float
    repeated_count: int


@dataclass(frozen=True)
class LoadedDocument:
    """A single synthetic HTML document with immutable ArtifactVersion and extraction output."""

    family_id: str
    item_id: str
    role: str
    label: CandidateLabel | None
    artifact: ArtifactVersion
    extracted: ExtractedDocument
    raw_html: bytes


@dataclass(frozen=True)
class LoadedFamily:
    """A seed claim article paired with all candidate articles in its event family."""

    family_id: str
    seed: LoadedDocument
    candidates: tuple[LoadedDocument, ...]

    @property
    def documents(self) -> tuple[LoadedDocument, ...]:
        return (self.seed, *self.candidates)


@dataclass(frozen=True)
class BenchmarkCorpus:
    """A complete corpus split (e.g., ``train_9`` or ``bench_20``) with verified DOM profiles."""

    name: str
    families: tuple[LoadedFamily, ...]
    dom_profiles: dict[str, tuple[PassageDOMProfile, ...]]

    @property
    def documents(self) -> list[LoadedDocument]:
        return [d for f in self.families for d in f.documents]

    @property
    def total_passages(self) -> int:
        return sum(len(self.dom_profiles[d.artifact.version_id]) for d in self.documents)

    def kept_passages(
        self,
        doc: LoadedDocument,
        kept_by_vid: dict[str, frozenset[str]],
    ) -> list[PassageDOMProfile]:
        allowed = kept_by_vid[doc.artifact.version_id]
        return [p for p in self.dom_profiles[doc.artifact.version_id] if p.passage_id in allowed]


def _split_css_tokens(attr_val: str | None) -> list[str]:
    if not attr_val:
        return []
    return [tok for tok in re.split(r"[^a-z0-9]+", attr_val.lower()) if tok]


def _trace_dom_blocks(
    raw_html: bytes,
) -> list[tuple[str, str, tuple[str, ...], frozenset[str]]]:
    """Mirror ``extract_html`` via ``_TextBuilder`` so passage boundaries match 100%."""
    doc = lxml_html.document_fromstring(raw_html)
    root, page_level = _content_root(doc)

    builder = _TextBuilder()
    ctx_per_passage: list[tuple[str, tuple[str, ...], frozenset[str]]] = []
    cur_ctx: tuple[str, tuple[str, ...], frozenset[str]] | None = None

    def flush() -> None:
        nonlocal cur_ctx
        prev_count = len(builder.passages)
        builder.end_paragraph()
        if len(builder.passages) > prev_count and cur_ctx is not None:
            ctx_per_passage.append(cur_ctx)
        cur_ctx = None

    def add_piece(piece: str, ancestors: list[lxml_html.HtmlElement]) -> None:
        nonlocal cur_ctx
        was_none = builder._paragraph_start is None
        builder.add(piece)
        if was_none and builder._paragraph_start is not None:
            tags = tuple(a.tag for a in ancestors if isinstance(a.tag, str))
            block_tag = next(
                (t for t in reversed(tags) if t in _BLOCK), tags[-1] if tags else "body"
            )
            tokens: set[str] = set()
            for anc in ancestors:
                tokens.update(_split_css_tokens(anc.get("class")))
                tokens.update(_split_css_tokens(anc.get("id")))
                tokens.update(_split_css_tokens(anc.get("role")))
            cur_ctx = (block_tag, tags, frozenset(tokens))

    stack: list[tuple[lxml_html.HtmlElement, bool, list[lxml_html.HtmlElement]]] = [
        (root, False, [root])
    ]
    while stack:
        node, leaving, path = stack.pop()
        tag = node.tag if isinstance(node.tag, str) else ""
        if leaving:
            if tag in _BLOCK:
                flush()
            if node.tail and node is not root:
                add_piece(node.tail, path[:-1] or [root])
            continue
        if not tag or tag in _DROP or (page_level and tag in _DROP_AT_PAGE_LEVEL):
            if node.tail and node is not root:
                add_piece(node.tail, path[:-1] or [root])
            continue
        if tag in _BLOCK:
            flush()
        stack.append((node, True, path))
        if node.text:
            add_piece(node.text, path)
        for child in reversed(node):
            stack.append((child, False, [*path, child]))
    flush()

    full_text = builder.text()
    return [
        (full_text[s:e], b_tag, anc_tags, css_toks)
        for (s, e), (b_tag, anc_tags, css_toks) in zip(
            builder.passages, ctx_per_passage, strict=True
        )
    ]


def build_dom_profiles(docs: list[LoadedDocument]) -> dict[str, tuple[PassageDOMProfile, ...]]:
    """Compute DOM tag, CSS token, link-density and cross-document repetition features."""
    text_doc_freq: Counter[str] = Counter()
    for d in docs:
        for t in {d.artifact.passage_text(p).strip() for p in d.artifact.passages}:
            if t:
                text_doc_freq[t] += 1

    profiles_by_vid: dict[str, tuple[PassageDOMProfile, ...]] = {}
    for d in docs:
        traced = _trace_dom_blocks(d.raw_html)
        if len(traced) != len(d.artifact.passages):
            raise AssertionError(f"DOM trace count mismatch on {d.family_id}/{d.item_id}")

        doc_profiles: list[PassageDOMProfile] = []
        for idx, (passage, (traced_txt, b_tag, anc_tags, css_toks)) in enumerate(
            zip(d.artifact.passages, traced, strict=True)
        ):
            p_txt = d.artifact.passage_text(passage)
            if p_txt != traced_txt:
                raise AssertionError(
                    f"DOM trace text mismatch on {d.family_id}/{d.item_id}:{passage.passage_id}"
                )

            p_len = max(1, passage.end - passage.start)
            linked_chars = sum(
                max(0, min(passage.end, lnk.end) - max(passage.start, lnk.start))
                for lnk in d.extracted.links
                if lnk.start is not None and lnk.end is not None
            )
            doc_profiles.append(
                PassageDOMProfile(
                    passage_id=passage.passage_id,
                    index=idx,
                    start=passage.start,
                    end=passage.end,
                    text=p_txt,
                    block_tag=b_tag,
                    ancestor_tags=anc_tags,
                    css_tokens=css_toks,
                    link_density=round(min(1.0, linked_chars / p_len), 4),
                    repeated_count=text_doc_freq.get(p_txt.strip(), 1),
                )
            )
        profiles_by_vid[d.artifact.version_id] = tuple(doc_profiles)
    return profiles_by_vid


def _build_artifact(
    *,
    raw_html: bytes,
    url: str,
    run_id: str,
    role: str,
    policy: SourcePolicyRef,
    collected_at: datetime,
) -> tuple[ArtifactVersion, ExtractedDocument]:
    ex = extract_html(raw_html, base_url=url)
    art_id = artifact_id_for(url)
    t_dig = text_digest(ex.text)
    ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
    art = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        provenance=ProvenanceRef(
            run_id=run_id,
            requested_url=url,
            collected_at=collected_at,
            connector=ConnectorKind.FIXTURE,
            source_policy=policy,
            discovery_method=DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED,
        ),
        title=ex.title,
        language=ex.language,
        text=ex.text,
        passages=tuple(
            Passage(passage_id=f"p_{i}", start=s, end=e) for i, (s, e) in enumerate(ex.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=sha256_digest(raw_html),
        text_digest=t_dig,
        declared_published_at=ex.declared_published_at,
    )
    return art, ex


def load_training_corpus(env: RuntimeEnv) -> BenchmarkCorpus:
    """Load the 9 synthetic training families (72 HTML docs), strictly refusing ``ville_a``."""
    family_ids = sorted(
        p.stem.removeprefix("dataset_")
        for p in env.data_dir.glob("dataset_*.json")
        if "ville_a" not in p.name and "demo_dev" not in p.name
    )
    families: list[LoadedFamily] = []
    all_docs: list[LoadedDocument] = []
    collected_at = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)

    for fam_id in family_ids:
        assert_not_holdout(fam_id)
        manifest = json.loads((env.data_dir / f"dataset_{fam_id}.json").read_text(encoding="utf-8"))
        if manifest.get("split") != "train":
            raise ValueError(f"Refusing non-train manifest: {fam_id}")
        policy = SourcePolicyRef(policy_id=f"eval-{fam_id}", version="1")

        seed_doc: LoadedDocument | None = None
        cand_docs: list[LoadedDocument] = []
        for entry in manifest["documents"]:
            html_path = env.repo_root / entry["fixture_path"]
            assert_not_holdout(html_path)
            raw_html = html_path.read_bytes()
            role = str(entry["intended_evidence_role"])
            art, ex = _build_artifact(
                raw_html=raw_html,
                url=str(entry["fictional_source_url"]),
                run_id=f"train-{fam_id}",
                role=role,
                policy=policy,
                collected_at=collected_at,
            )
            ld = LoadedDocument(
                family_id=fam_id,
                item_id=str(entry["item_id"]),
                role=role,
                label=None if role == "seed" else ROLE_TO_LABEL[role],
                artifact=art,
                extracted=ex,
                raw_html=raw_html,
            )
            all_docs.append(ld)
            if role == "seed":
                seed_doc = ld
            else:
                cand_docs.append(ld)
        assert seed_doc is not None
        families.append(LoadedFamily(family_id=fam_id, seed=seed_doc, candidates=tuple(cand_docs)))

    return BenchmarkCorpus(
        name="train_9", families=tuple(families), dom_profiles=build_dom_profiles(all_docs)
    )


def _render_bench_html(
    *,
    lang: str,
    title: str,
    published_iso: str,
    feed_url: str | None,
    root_tag: str,
    chrome_lines: tuple[str, ...],
    headline: str,
    paragraphs: tuple[str, ...],
    links: list[tuple[str, str]],
) -> bytes:
    feed_tag = (
        f'\n  <link rel="alternate" type="application/rss+xml" href="{feed_url}">'
        if feed_url
        else ""
    )
    top_html = "\n    ".join(f'<p class="meta-info">{line}</p>' for line in chrome_lines)
    body_html = "\n    ".join(f"<p>{p}</p>" for p in paragraphs)
    links_block = ""
    if links:
        li_str = "\n      ".join(f'<li><a href="{u}">{a}</a></li>' for u, a in links)
        links_block = (
            '\n    <div class="link-cluster">\n'
            "      <h3>Sources liées au dossier :</h3>\n"
            f"      <ul>\n      {li_str}\n      </ul>\n"
            "    </div>"
        )
    html_str = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="synthetic" content="true">
  <meta property="article:published_time" content="{published_iso}">{feed_tag}
  <title>{title}</title>
</head>
<body>
  <header class="synthetic-notice">
    <p>CONTENU SYNTHÉTIQUE — FICTION D'ÉVALUATION CIVISCOPE (#47)</p>
  </header>
  <{root_tag}>
    {top_html}
    <h1>{headline}</h1>
    {body_html}{links_block}
  </{root_tag}>
</body>
</html>
"""
    return html_str.encode("utf-8")


def materialize_benchmark_corpus(env: RuntimeEnv) -> BenchmarkCorpus:
    """Generate, ``corpus_check``-verify and load the 20 bilingual benchmark families (200 docs)."""
    specs_path = env.eval_dir / "benchmark_20_families_specs.json"
    specs = json.loads(specs_path.read_text(encoding="utf-8"))
    env.generated_bench_dir.mkdir(parents=True, exist_ok=True)
    collected_at = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)

    families: list[LoadedFamily] = []
    all_docs: list[LoadedDocument] = []

    for spec in specs:
        fid = str(spec["family_id"])
        assert_not_holdout(fid)
        fdir = env.generated_bench_dir / fid
        fdir.mkdir(parents=True, exist_ok=True)
        host_p = str(spec["host_prefix"])
        feed_url = f"http://{host_p}.example/feed.xml"

        fnames, urls = {}, {}
        for item_id, role, _iso in BENCH_ROLE_SCHEDULE:
            h8 = hashlib.sha256(f"{fid}:{item_id}:{role}".encode()).hexdigest()[:8]
            fnames[item_id] = f"synthetic_{h8}.html"
            host = (
                f"{host_p}.example"
                if item_id in ("doc_01_seed", "doc_08_old_year", "doc_10_unrel")
                else f"{host_p}-{h8[:4]}.example"
            )
            urls[item_id] = f"http://{host}/{fnames[item_id]}"

        seed_links = [
            (urls["doc_05_denial"], "Voir le communiqué officiel"),
            (urls["doc_07_dispute"], "Lire la contre-expertise technique"),
        ]
        payloads = {
            "doc_01_seed": (
                _render_bench_html(
                    lang="fr",
                    title=spec["seed_headline"],
                    published_iso="2026-11-10T08:00:00Z",
                    feed_url=feed_url,
                    root_tag="main",
                    chrome_lines=(
                        "Publié le 10 novembre 2026 à 08h00 par la cellule d'enquête",
                        "- Accueil",
                    ),
                    headline=spec["seed_headline"],
                    paragraphs=(spec["seed_p1"], spec["seed_p2"], spec["seed_p3"]),
                    links=seed_links,
                ),
                [u for u, _ in seed_links],
                spec["seed_headline"],
            ),
            "doc_02_synd": (
                _render_bench_html(
                    lang="fr",
                    title=spec["seed_headline"],
                    published_iso="2026-11-10T09:15:00Z",
                    feed_url=None,
                    root_tag="article",
                    chrome_lines=(
                        "Flux syndiqué - Dépêche du 10 novembre 2026 à 09h15",
                        "Dans cette édition",
                    ),
                    headline=spec["seed_headline"],
                    paragraphs=(spec["seed_p1"], spec["seed_p2"], spec["seed_p3"]),
                    links=[(urls["doc_01_seed"], "Source originale du dossier")],
                ),
                [urls["doc_01_seed"]],
                spec["seed_headline"],
            ),
            "doc_03_fr_para": (
                _render_bench_html(
                    lang="fr",
                    title=spec["fr_para_headline"],
                    published_iso="2026-11-10T10:30:00Z",
                    feed_url=None,
                    root_tag="main",
                    chrome_lines=("Article publié le 10 novembre 2026 à 10h30",),
                    headline=spec["fr_para_headline"],
                    paragraphs=(spec["fr_para_p1"], spec["fr_para_p2"]),
                    links=[(urls["doc_04_en_para"], "International perspective:")],
                ),
                [urls["doc_04_en_para"]],
                spec["fr_para_headline"],
            ),
            "doc_04_en_para": (
                _render_bench_html(
                    lang="en",
                    title=spec["en_para_headline"],
                    published_iso="2026-11-10T11:45:00Z",
                    feed_url=None,
                    root_tag="article",
                    chrome_lines=("Published: November 10, 2026 - 11:45 AM UTC",),
                    headline=spec["en_para_headline"],
                    paragraphs=(spec["en_para_p1"], spec["en_para_p2"]),
                    links=[(urls["doc_09_en_diff"], "Related read:")],
                ),
                [urls["doc_09_en_diff"]],
                spec["en_para_headline"],
            ),
            "doc_05_denial": (
                _render_bench_html(
                    lang="fr",
                    title=spec["denial_headline"],
                    published_iso="2026-11-10T14:00:00Z",
                    feed_url=None,
                    root_tag="main",
                    chrome_lines=("Diffusé le 10 novembre 2026 à 14h00",),
                    headline=spec["denial_headline"],
                    paragraphs=(spec["denial_p1"], spec["denial_p2"]),
                    links=[(urls["doc_06_quote_denial"], "Voir la mise au point complémentaire")],
                ),
                [urls["doc_06_quote_denial"]],
                spec["denial_headline"],
            ),
            "doc_06_quote_denial": (
                _render_bench_html(
                    lang="fr",
                    title="Mise au point officielle",
                    published_iso="2026-11-10T15:30:00Z",
                    feed_url=None,
                    root_tag="article",
                    chrome_lines=("Mise à jour le 10 novembre 2026 à 15h30",),
                    headline="Mise au point officielle",
                    paragraphs=(
                        f"Rappel de la rumeur diffusée ce matin : « {spec['seed_p1']} »",
                        spec["quote_denial_refutation"],
                    ),
                    links=[],
                ),
                [],
                "Mise au point officielle",
            ),
            "doc_07_dispute": (
                _render_bench_html(
                    lang="fr",
                    title=spec["dispute_headline"],
                    published_iso="2026-11-10T16:45:00Z",
                    feed_url=None,
                    root_tag="main",
                    chrome_lines=("Observation du 10 novembre 2026 à 16h45",),
                    headline=spec["dispute_headline"],
                    paragraphs=(spec["dispute_p1"], spec["dispute_p2"]),
                    links=[],
                ),
                [],
                spec["dispute_headline"],
            ),
            "doc_08_old_year": (
                _render_bench_html(
                    lang="fr",
                    title=spec["seed_headline"],
                    published_iso="2019-11-10T08:00:00Z",
                    feed_url=None,
                    root_tag="article",
                    chrome_lines=(
                        "MODE ARCHIVE WEB - PAGE CAPTURÉE LE 10 NOVEMBRE 2019",
                        "Publié le 10 novembre 2019 à 08h00",
                    ),
                    headline=spec["seed_headline"],
                    paragraphs=(spec["old_year_p1"], spec["seed_p2"]),
                    links=[],
                ),
                [],
                spec["seed_headline"],
            ),
            "doc_09_en_diff": (
                _render_bench_html(
                    lang="en",
                    title=spec["en_diff_place_headline"],
                    published_iso="2026-11-10T17:15:00Z",
                    feed_url=None,
                    root_tag="article",
                    chrome_lines=("Published on November 10, 2026 at 17:15 UTC",),
                    headline=spec["en_diff_place_headline"],
                    paragraphs=(spec["en_diff_place_p1"], spec["en_diff_place_p2"]),
                    links=[],
                ),
                [],
                spec["en_diff_place_headline"],
            ),
            "doc_10_unrel": (
                _render_bench_html(
                    lang="fr",
                    title="Espace abonné et agenda local",
                    published_iso="2026-11-10T18:00:00Z",
                    feed_url=None,
                    root_tag="main",
                    chrome_lines=(
                        "Accès Réservé",
                        "Connectez-vous pour consulter les archives.",
                        "Publié le 10 novembre 2026 à 18h00",
                    ),
                    headline="Agenda associatif du week-end",
                    paragraphs=(spec["unrelated_p1"],),
                    links=[],
                ),
                [],
                "Agenda associatif du week-end",
            ),
        }

        manifest_docs, rss_items = [], []
        policy = SourcePolicyRef(policy_id=f"bench-{fid}", version="1")
        seed_ld: LoadedDocument | None = None
        cand_lds: list[LoadedDocument] = []

        for item_id, role, iso_date in BENCH_ROLE_SCHEDULE:
            html_bytes, exp_links, title = payloads[item_id]
            fname = fnames[item_id]
            (fdir / fname).write_bytes(html_bytes)
            manifest_docs.append(
                {
                    "item_id": item_id,
                    "fictional_source_url": urls[item_id],
                    "fixture_path": f"{fid}/{fname}",
                    "declared_publication_date": iso_date,
                    "scenario_availability_time": "2026-11-10T20:00:00Z",
                    "intended_evidence_role": role,
                    "expected_explicit_links": exp_links,
                    "reuse_permission": "synthetic_eval_only",
                    "sha256": sha256_digest(html_bytes),
                    **({"fixture_http_status": 401} if role == "broken_login_wall" else {}),
                }
            )
            pub_rfc = format_datetime(datetime.fromisoformat(iso_date.replace("Z", "+00:00")))
            rss_items.append(
                f'    <item><guid isPermaLink="false">{item_id}</guid><title>{title}</title>'
                f"<link>{urls[item_id]}</link><pubDate>{pub_rfc}</pubDate>"
                f"<description>Eval {item_id}</description></item>"
            )

            art, ex = _build_artifact(
                raw_html=html_bytes,
                url=urls[item_id],
                run_id=f"bench-{fid}",
                role=role,
                policy=policy,
                collected_at=collected_at,
            )
            ld = LoadedDocument(
                fid,
                item_id,
                role,
                None if role == "seed" else ROLE_TO_LABEL[role],
                art,
                ex,
                html_bytes,
            )
            all_docs.append(ld)
            if role == "seed":
                seed_ld = ld
            else:
                cand_lds.append(ld)

        feed_bytes = (
            f'<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0"><channel>'
            f"<title>Flux {fid}</title><link>{feed_url}</link>"
            f"<description>Synthetic {fid}</description>\n"
            + "\n".join(rss_items)
            + "\n</channel></rss>\n"
        ).encode("utf-8")
        (fdir / "feed.xml").write_bytes(feed_bytes)

        m_path = env.generated_bench_dir / f"dataset_{fid}.json"
        m_path.write_text(
            json.dumps(
                {
                    "family_id": fid,
                    "split": "test",
                    "synthetic": True,
                    "corpus_revision": "2026-11-25-rerank-eval-v1",
                    "replay_mode": "static_snapshot",
                    "feed_sha256": sha256_digest(feed_bytes),
                    "documents": manifest_docs,
                    "ground_truth_relations": BENCH_GT_RELATIONS,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        probs = check_family(m_path, data_dir=env.generated_bench_dir)
        assert not probs, f"corpus_check failed on {fid}: {probs}"
        assert seed_ld is not None
        families.append(LoadedFamily(fid, seed_ld, tuple(cand_lds)))

    return BenchmarkCorpus(
        name="bench_20", families=tuple(families), dom_profiles=build_dom_profiles(all_docs)
    )
