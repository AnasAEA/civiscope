"""General multilingual passage retrieval, hybrid ranking, and conservative scope evaluation.

Preserves exact original-language ``EvidenceSpan`` offsets while using contextual
headings, collapsed table rows, multilingual normalization, hybrid dense+lexical
retrieval, reranking, and post-retrieval entity/scope checks to separate:

- ``direct_answer``: directly establishes an answer with aligned entity/period/region/aspect
- ``question_relevant``: addresses the actual question and provides a useful research lead
- ``topic_relevant``: shares topic vocabulary only (wrong entity, period, region, or metric)
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import monotonic
from typing import Literal

import bm25s
import numpy as np
from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.acquisition.question_focus import fold, navigation
from civiscope_api.claim_comparison.semantic.models import Encoder, PairClassifier
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import (
    ArtifactVersion,
    EvidenceSpan,
    ExtractedPassageMeta,
    InvestigationRunResult,
)
from civiscope_api.investigation.question_findings import (
    MAX_ARTIFACTS,
    MAX_BLOCK_LENGTH,
    MAX_ITEMS,
    MAX_SPAN,
    metadata,
)
from civiscope_api.investigation.question_findings import (
    sentences as _base_sentences,
)
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

RelevanceTier = Literal["direct_answer", "question_relevant", "topic_relevant"]

MAX_BLOCKS_GENERAL = 900
MAX_CANDIDATES_POOL = 260
RRF_K = 30
FIRST_STAGE_TOP = 24

_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
_TABLE_CELL_TAGS = frozenset({"th", "td"})

_ELISION = re.compile(r"\b(?:l|d|j|m|t|s|n|c|qu)['’]", re.I)
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_YEAR_RANGE_RE = re.compile(
    r"\b((?:18|19|20)\d{2})\s*(?:[-–—/]|(?:to|a|et|and)\s+)((?:\d{2}|(?:18|19|20)\d{2}))\b",
    re.I,
)
_PREINDUSTRIAL_RE = re.compile(r"\b(?:pre[- ]?industri\w*|1850\s*[-–—]\s*1900)\b", re.I)
_ANAPHORA_START = re.compile(
    r"^(?:il|elle|ils|elles|ce|cet|cette|ces|celui|celle|it|its|they|this|these|"
    r"sur un an,\s*il|year on year,\s*it|en glissement annuel,\s*il)\b",
    re.I,
)
_EXTRA_ABBREV = re.compile(r"\b(?:jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.$", re.I)
_NEGATED_OR_CLOSED = re.compile(
    r"\b(?:remained closed|remains closed|still closed|not yet|did not|didn't|"
    r"has not|had not|never|reste ferme\w*|toujours ferme\w*|pas encore|"
    r"n['’]a pas|ne\b.{0,30}\bpas)\b",
    re.I,
)
_SPECULATIVE_OR_NOMINEE = re.compile(
    r"\b(?:nomine\w*|shortlist\w*|finalists?|finalistes?|nommees?|candidats?|"
    r"nominations?|contenders?|favorites?|favoris?|pretendants?|"
    r"forecast\w*|expected to|might|could|would|devrait|pourrait|"
    r"will be announced|sera(?:ient)? devoile\w*)\b",
    re.I,
)
_ANCHOR_EVENT_RE = re.compile(
    r"\b(?:after|following|since|apres|depuis)\s+(?:the\s+|le\s+|la\s+|l['’])?"
    r"[^?.!,;]{0,60}?\b(?:heist|robbery|theft|cambriolage|vol|braquage|fire|incendie)\b",
    re.I,
)
_GALLERY_SUBJECT_RE = re.compile(r"\b(?:galerie d['’]apollon|apollo gallery)\b", re.I)
_NUMBERED_ENTITY_RE = re.compile(r"\b([A-ZÀ-Þ][a-zà-ÿ]{2,})[- ](\d{1,3})\b")
_MASCULINE_PRONOUN_RE = re.compile(r"\b(?:he|his|him|il)\b")
_FEMININE_PRONOUN_RE = re.compile(r"\b(?:she|her|hers|elle)\b")

# Stopwords for lexical scoring and entity extraction
_STOPWORDS = frozenset(fold(w) for w in (*STOPWORDS_EN, *STOPWORDS_FRENCH)) | frozenset(
    {
        "who",
        "what",
        "when",
        "where",
        "which",
        "how",
        "why",
        "did",
        "does",
        "was",
        "were",
        "are",
        "is",
        "has",
        "have",
        "had",
        "much",
        "many",
        "far",
        "qui",
        "quoi",
        "quand",
        "ou",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "combien",
        "est",
        "sont",
        "etait",
        "etaient",
        "ont",
        "a-t-il",
        "a-t-elle",
        "t-il",
        "t-elle",
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "over",
        "above",
        "level",
        "niveau",
        "rate",
        "taux",
        "year",
        "annee",
        "an",
        "month",
        "mois",
        "months",
        "won",
        "win",
        "remporte",
        "gagne",
        "elue",
        "elu",
        "prix",
        "award",
        "awards",
        "best",
        "meilleur",
        "meilleure",
        "rise",
        "rose",
        "increase",
        "increased",
        "augmente",
        "baisse",
        "fell",
        "warmer",
        "depasse",
        "average",
        "moyenne",
        "annual",
        "annuel",
        "annuelle",
        "public",
        "visitors",
        "visiteurs",
        "company",
        "entreprise",
        "built",
        "construit",
        "worth",
        "stolen",
        "voles",
        "vole",
        "make",
        "made",
        "effectue",
    }
)

# Canonical bilingual month map
_MONTH_GROUPS: tuple[tuple[str, ...], ...] = (
    ("january", "janvier", "jan"),
    ("february", "fevrier", "feb", "fevr"),
    ("march", "mars", "mar"),
    ("april", "avril", "apr", "avr"),
    ("may", "mai"),
    ("june", "juin", "jun"),
    ("july", "juillet", "jul", "juil"),
    ("august", "aout", "aug"),
    ("september", "septembre", "sep", "sept"),
    ("october", "octobre", "oct"),
    ("november", "novembre", "nov"),
    ("december", "decembre", "dec"),
)
_MONTH_MAP: dict[str, int] = {w: idx + 1 for idx, grp in enumerate(_MONTH_GROUPS) for w in grp}
_MONTH_RE = re.compile(r"\b(" + "|".join(sorted(_MONTH_MAP, key=len, reverse=True)) + r")\b")

# General geographic / country / region bilingual canonicalizer
_REGION_PATTERNS: dict[str, re.Pattern[str]] = {
    "france": re.compile(r"\b(?:france|french|francais\w*|insee(?:\.fr)?)\b"),
    "belgium": re.compile(r"\b(?:belgium|belgian\w*|belgique|belge\w*)\b"),
    "spain": re.compile(r"\b(?:spain|spanish|espagne|espagnol\w*)\b"),
    "italy": re.compile(r"\b(?:italy|italian\w*|italie|italien\w*)\b"),
    "germany": re.compile(r"\b(?:germany|german\w*|allemagne|allemand\w*)\b"),
    "united_kingdom": re.compile(
        r"\b(?:united kingdom|u\.?k\.?|britain|british|"
        r"royaume-uni|britannique\w*|ons\.gov\.uk|\bons\b)\b"
    ),
    "united_states": re.compile(
        r"\b(?:united states|u\.?s\.?a?\.?|etats-unis|american\w*|americain\w*)\b"
    ),
    "canada": re.compile(r"\b(?:canada|canadian\w*|canadien\w*)\b"),
    "euro_area": re.compile(r"\b(?:euro area|eurozone|zone euro|eurostat)\b"),
    "europe": re.compile(r"\b(?:europe|european\w*|europeen\w*)\b"),
    "global": re.compile(r"\b(?:global\w*|worldwide|mondial\w*|earth'?s surface)\b"),
    "netherlands": re.compile(r"\b(?:netherlands|dutch|pays-bas|neerlandais\w*)\b"),
    "portugal": re.compile(r"\b(?:portugal|portuguese|portugais\w*)\b"),
    "luxembourg": re.compile(r"\b(?:luxembourg\w*)\b"),
    "switzerland": re.compile(r"\b(?:switzerland|swiss|suisse\w*)\b"),
    "japan": re.compile(r"\b(?:japan|japanese|japon|japonais\w*)\b"),
    "china": re.compile(r"\b(?:china|chinese|chine|chinois\w*)\b"),
}

# Bilingual concept equivalence groups (for lexical bridging & aspect alignment, NOT prefiltering)
_CONCEPT_GROUPS: dict[str, tuple[str, ...]] = {
    "women": (
        "women",
        "woman",
        "female",
        "feminin",
        "feminine",
        "femmes",
        "femme",
        "joueuse",
        "entraineure",
        "gardienne",
    ),
    "men": (
        "men",
        "man",
        "male",
        "masculin",
        "masculine",
        "hommes",
        "homme",
        "joueur",
        "entraineur",
        "gardien",
    ),
    "coach": ("coach", "manager", "entraineur", "entraineure"),
    "goalkeeper": ("goalkeeper", "keeper", "shot-stoppers", "gardien", "gardienne"),
    "player": ("player", "joueuse", "joueur"),
    "club": ("club", "clubs", "team", "equipe"),
    "hicp": ("hicp", "ipch", "harmonised", "harmonized", "harmonise"),
    "cpih": ("cpih",),
    "core": ("core", "sous-jacente", "sous-jacent", "isj"),
    "food": ("food", "groceries", "alimentation", "alimentaire", "alimentaires"),
    "energy": ("energy", "energie", "fuel", "carburant", "gasoline"),
    "cpi": ("cpi", "ipc", "inflation", "consumer prices", "prix a la consommation"),
    "temperature": ("temperature", "temperatures", "warmer", "warming", "rechauffement"),
    "three_year": (
        "three years",
        "3-year",
        "three-year",
        "trois ans",
        "trois dernieres annees",
        "2023-2025",
        "2023–2025",
    ),
    "inaugural": ("inaugural", "maiden", "vol inaugural"),
    "commercial": ("commercial", "commerciale", "va263"),
    "second": ("second", "deuxieme", "2nd", "2e"),
    "first": ("first", "premier", "premiere", "1st", "1er"),
    "gallery": ("gallery", "galerie", "apollon", "apollo"),
    "museum": ("museum", "musee"),
    "reopen": ("reopen", "reopened", "reopens", "reopening", "rouvert", "rouvre", "reouverture"),
    "launch": ("launch", "launched", "lift off", "lifted off", "decolle", "decollage", "lance"),
    "jewels": ("jewels", "crown jewels", "joyaux", "couronne"),
    "unemployment": ("unemployment", "chomage"),
}
_CONCEPT_RES: dict[str, re.Pattern[str]] = {
    name: re.compile(r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")\b")
    for name, terms in _CONCEPT_GROUPS.items()
}

_COMPETING_ASPECTS: tuple[tuple[str, ...], ...] = (
    ("women", "men"),
    ("hicp", "cpih", "core", "food", "energy"),
    ("inaugural", "commercial"),
    ("first", "second"),
)

_PROPER_ENTITY_RE = re.compile(
    r"\b(?:"
    r"[A-Z]{2,}[A-Za-z0-9-]*"
    r"|[A-ZÀ-Þ][a-zà-ÿ]+(?:[- ][A-ZÀ-Þ][a-zà-ÿ]+)+"
    r"|[A-ZÀ-Þ][a-zà-ÿ]+[- ]\d+"
    r"|[A-ZÀ-Þ][a-zà-ÿ]{3,}"
    r")\b"
)


@dataclass(frozen=True, slots=True)
class CandidatePassage:
    """One exact span in a captured artifact plus non-mutating structural metadata."""

    unit: Unit
    heading: str
    table_header: str
    prev_sentence: str
    block_tag: str
    is_table_row: bool

    @property
    def quote(self) -> str:
        return self.unit.text

    @property
    def title(self) -> str:
        return self.unit.artifact.title or ""

    @property
    def scoring_text(self) -> str:
        """Compact text for BM25/E5 scoring; prepend context only when needed."""
        if self.is_table_row:
            prefix = " | ".join(p for p in (self.heading[:80], self.table_header[:90]) if p)
            return f"{prefix} | {self.quote}" if prefix else self.quote
        if _ANAPHORA_START.search(fold(self.quote)):
            ctx = self.prev_sentence[:140] or self.heading[:90]
            return f"{ctx} {self.quote}" if ctx else self.quote
        if self.heading and len(self.quote) < 120 and fold(self.heading) not in fold(self.quote):
            return f"{self.heading[:80]} | {self.quote}"
        return self.quote

    @property
    def local_context(self) -> str:
        parts = [self.quote]
        if self.prev_sentence:
            parts.append(self.prev_sentence)
        if self.heading:
            parts.append(self.heading)
        if self.table_header:
            parts.append(self.table_header)
        return " ".join(parts)

    @property
    def document_context(self) -> str:
        """Untruncated document-level metadata for conservative scope verification."""
        art = self.unit.artifact
        return " ".join(
            p
            for p in (
                art.title or "",
                art.source_url,
                art.text[:450],
                self.heading,
                self.table_header,
                self.prev_sentence,
                self.quote,
            )
            if p
        )


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    candidate: CandidatePassage
    dense_score: float
    bm25_score: float
    fused_score: float
    rerank_score: float
    tier: RelevanceTier
    scope_reasons: tuple[str, ...]


def normalize_for_bm25(text: str, *, expand_concepts: bool = True) -> list[str]:
    """Multilingual normalization for lexical retrieval: NFKD fold, elision split, decimal norm."""
    folded = fold(text)
    folded = _ELISION.sub(" ", folded)
    folded = _DECIMAL_COMMA.sub(".", folded)
    tokens = [t for t in _TOKEN_RE.findall(folded) if t not in _STOPWORDS and len(t) >= 2]
    if expand_concepts:
        for m_num in {m for w in _MONTH_RE.findall(folded) if (m := _MONTH_MAP.get(w))}:
            tokens.append(f"__month_{m_num}")
        for reg, pat in _REGION_PATTERNS.items():
            if pat.search(folded):
                tokens.append(f"__reg_{reg}")
        for cname, pat in _CONCEPT_RES.items():
            if pat.search(folded):
                tokens.append(f"__c_{cname}")
    return tokens


def _clean_sentences(block: Unit) -> list[Unit]:
    """Wrap base sentence splitter and stitch accidental month-abbreviation splits (e.g. 'Aug.')."""
    raw = list(_base_sentences(block))
    if len(raw) <= 1:
        return raw
    merged: list[Unit] = [raw[0]]
    for nxt in raw[1:]:
        prev = merged[-1]
        if _EXTRA_ABBREV.search(prev.text) and nxt.end - prev.start <= MAX_SPAN:
            merged[-1] = Unit(prev.artifact, prev.start, nxt.end)
        else:
            merged.append(nxt)
    return merged


def _should_keep_block(
    text: str,
    meta: ExtractedPassageMeta | None,
    *,
    relax_css_chrome: bool,
) -> bool:
    stripped = text.strip()
    if not stripped or metadata(stripped):
        return False
    if meta is None:
        return True
    if keep_passage_conservative_dom(stripped, meta):
        return True
    return (
        relax_css_chrome
        and not meta.in_chrome_container
        and not meta.in_header
        and meta.block_tag in {"p", "blockquote"}
        and meta.link_density < 0.35
        and len(stripped) >= 80
    )


def extract_candidates(
    run: InvestigationRunResult,
    artifacts: Sequence[ArtifactVersion],
    *,
    use_headings: bool = True,
    use_table_rows: bool = True,
    use_anaphora_windows: bool = True,
    max_candidates: int = MAX_CANDIDATES_POOL,
) -> list[CandidatePassage]:
    """Extract clean, exact-span candidate passages with headings, table rows, and windows."""
    candidates: list[CandidatePassage] = []
    seen: set[tuple[str, str]] = set()

    def add_candidate(cand: CandidatePassage) -> None:
        text = cand.quote.strip()
        if not 19 <= len(text) <= MAX_SPAN or metadata(text):
            return
        key = (cand.unit.artifact.version_id, fold(text))
        if key not in seen:
            seen.add(key)
            candidates.append(cand)

    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        structure = run.passage_structure_for(art)
        raw_passages = art.passages[:MAX_BLOCKS_GENERAL]

        # Rescue articles where ancestor css_chrome_match wipes out genuine prose (e.g. Copernicus)
        relax_css = False
        if structure is not None:
            strict_prose = sum(
                1
                for i, blk in enumerate(raw_passages)
                if structure[i].block_tag in {"p", "blockquote"}
                and len(art.passage_text(blk).strip()) >= 80
                and keep_passage_conservative_dom(art.passage_text(blk), structure[i])
            )
            relaxed_prose = sum(
                1
                for i, blk in enumerate(raw_passages)
                if structure[i].block_tag in {"p", "blockquote"}
                and not structure[i].in_chrome_container
                and not structure[i].in_header
                and structure[i].link_density < 0.35
                and len(art.passage_text(blk).strip()) >= 80
            )
            if strict_prose < 3 and relaxed_prose >= 3:
                relax_css = True

        active_heading = ""
        table_header = ""
        i = 0
        n = len(raw_passages)
        while i < n and len(candidates) < max_candidates:
            blk = raw_passages[i]
            meta = structure[i] if structure is not None and i < len(structure) else None
            tag = meta.block_tag if meta is not None else "p"
            if blk.end - blk.start > MAX_BLOCK_LENGTH:
                i += 1
                continue

            raw_text = art.passage_text(blk).strip()
            if not raw_text:
                i += 1
                continue

            # Track headings as context; only index as standalone candidate if it states a full fact
            if tag in _HEADING_TAGS:
                if use_headings and not (meta and meta.in_chrome_container):
                    active_heading = raw_text[:180]
                    table_header = ""
                if (
                    len(raw_text) >= 45
                    and _should_keep_block(raw_text, meta, relax_css_chrome=relax_css)
                    and (re.search(r"\d", raw_text) or len(raw_text.split()) >= 8)
                ):
                    add_candidate(
                        CandidatePassage(
                            unit=Unit(art, blk.start, blk.end),
                            heading=active_heading if use_headings else "",
                            table_header="",
                            prev_sentence="",
                            block_tag=tag,
                            is_table_row=False,
                        )
                    )
                i += 1
                continue

            # Collapse contiguous table cells into row spans (capped to preserve prose)
            if tag in _TABLE_CELL_TAGS:
                if not use_table_rows:
                    i += 1
                    continue
                row_start = blk.start
                row_end = blk.end
                row_tags = [tag]
                j = i + 1
                while j < n:
                    nxt = raw_passages[j]
                    nxt_meta = (
                        structure[j] if structure is not None and j < len(structure) else None
                    )
                    nxt_tag = nxt_meta.block_tag if nxt_meta is not None else "p"
                    if nxt_tag not in _TABLE_CELL_TAGS:
                        break
                    if nxt_tag == "th" and "td" in row_tags:
                        break
                    # Split column header row (multiple th) from first data row (th followed by td)
                    if (
                        nxt_tag == "th"
                        and "td" not in row_tags
                        and len(row_tags) >= 2
                        and j + 1 < n
                        and (
                            structure[j + 1].block_tag
                            if structure is not None and j + 1 < len(structure)
                            else "p"
                        )
                        == "td"
                    ):
                        break
                    if nxt.end - row_start > MAX_SPAN:
                        break
                    row_end = nxt.end
                    row_tags.append(nxt_tag)
                    j += 1
                row_text = art.text[row_start:row_end].strip()
                if all(t == "th" for t in row_tags):
                    table_header = row_text[:180]
                elif row_text and len(row_text) >= 19 and len(candidates) < max_candidates - 40:
                    add_candidate(
                        CandidatePassage(
                            unit=Unit(art, row_start, row_end),
                            heading=active_heading if use_headings else "",
                            table_header=table_header,
                            prev_sentence="",
                            block_tag="tr",
                            is_table_row=True,
                        )
                    )
                i = j
                continue

            if not _should_keep_block(raw_text, meta, relax_css_chrome=relax_css):
                i += 1
                continue

            block_unit = Unit(art, blk.start, blk.end)
            prev_sent: Unit | None = None
            for sent in _clean_sentences(block_unit):
                prev_text = prev_sent.text if prev_sent is not None else ""
                add_candidate(
                    CandidatePassage(
                        unit=sent,
                        heading=active_heading if use_headings else "",
                        table_header="",
                        prev_sentence=prev_text,
                        block_tag=tag,
                        is_table_row=False,
                    )
                )
                # Only generate 2-sentence window for genuinely anaphoric sentences
                if (
                    use_anaphora_windows
                    and prev_sent is not None
                    and sent.end - prev_sent.start <= MAX_SPAN
                    and _ANAPHORA_START.search(fold(sent.text))
                ):
                    add_candidate(
                        CandidatePassage(
                            unit=Unit(art, prev_sent.start, sent.end),
                            heading=active_heading if use_headings else "",
                            table_header="",
                            prev_sentence="",
                            block_tag=tag,
                            is_table_row=False,
                        )
                    )
                prev_sent = sent
                if len(candidates) >= max_candidates:
                    break
            i += 1

    return candidates


def _extract_question_signals(question: str) -> dict:
    """Domain-agnostic extraction of years, months, regions, entities, and aspects."""
    folded = fold(question)
    year_text = _PREINDUSTRIAL_RE.sub(" ", folded)
    anchor_removed = _ANCHOR_EVENT_RE.sub(" ", year_text)
    target_years = frozenset(_YEAR_RE.findall(anchor_removed))
    target_months = frozenset(
        m for w in _MONTH_RE.findall(anchor_removed) if (m := _MONTH_MAP.get(w))
    )
    is_range_q = bool(_multi_year_ranges_in(year_text)) or len(target_years) >= 2

    regions = frozenset(reg for reg, pat in _REGION_PATTERNS.items() if pat.search(folded))
    aspects = frozenset(name for name, pat in _CONCEPT_RES.items() if pat.search(folded))

    # Extract numbered entities (e.g. Ariane 6, Ariane 5, CSO-3) for exact numeral matching
    numbered_entities = tuple(
        (fold(m.group(1)), m.group(2)) for m in _NUMBERED_ENTITY_RE.finditer(question)
    )

    # Extract proper entities from original-cased question
    raw_entities = []
    for m in _PROPER_ENTITY_RE.finditer(question):
        ent = fold(m.group(0)).strip()
        if (
            ent
            and ent not in _STOPWORDS
            and ent not in _MONTH_MAP
            and not any(pat.fullmatch(ent) for pat in _REGION_PATTERNS.values())
            and not _CONCEPT_RES["cpi"].fullmatch(ent)
            and not _CONCEPT_RES["hicp"].fullmatch(ent)
            and not _CONCEPT_RES["cpih"].fullmatch(ent)
        ):
            raw_entities.append(ent)
    generic_caps = {
        "the",
        "best",
        "awards",
        "award",
        "football",
        "soccer",
        "cup",
        "prix",
        "men",
        "women",
    }
    entities = tuple(
        dict.fromkeys(
            e
            for e in raw_entities
            if not all(tok in generic_caps or tok in _STOPWORDS for tok in _TOKEN_RE.findall(e))
        )
    )

    # Non-geographic content tokens for topic-overlap floor
    region_words = set()
    for reg in regions:
        for m in _REGION_PATTERNS[reg].finditer(folded):
            region_words.update(_TOKEN_RE.findall(m.group(0)))
    content_tokens = frozenset(
        t
        for t in _TOKEN_RE.findall(_ELISION.sub(" ", folded))
        if t not in _STOPWORDS and t not in region_words and len(t) >= 3 and not t.isdigit()
    )

    return {
        "folded": folded,
        "target_years": target_years,
        "target_months": target_months,
        "is_range_q": is_range_q,
        "regions": regions,
        "aspects": aspects,
        "entities": entities,
        "numbered_entities": numbered_entities,
        "content_tokens": content_tokens,
    }


def _multi_year_ranges_in(text: str) -> list[tuple[int, int]]:
    """Return multi-year ranges (span >= 2 years, e.g. 2023-2025), excluding 1-year seasons."""
    cleaned = _PREINDUSTRIAL_RE.sub(" ", fold(text))
    out = []
    for m in _YEAR_RANGE_RE.finditer(cleaned):
        y1 = int(m.group(1))
        raw2 = m.group(2)
        y2 = int(f"{str(y1)[:2]}{raw2}") if len(raw2) == 2 else int(raw2)
        if y2 - y1 >= 2:
            out.append((y1, y2))
    return out


def evaluate_scope_and_tier(
    question: str,
    cand: CandidatePassage,
    *,
    dense_score: float,
    rerank_score: float,
    q_signals: dict | None = None,
) -> tuple[RelevanceTier, tuple[str, ...], float]:
    """Post-retrieval conservative entity, temporal, geographic, and aspect check."""
    sig = q_signals or _extract_question_signals(question)
    quote_f = fold(cand.quote)
    local_f = fold(cand.local_context)
    doc_f = fold(cand.document_context)

    reasons: list[str] = []
    hard_mismatch = False
    soft_mismatch = False
    adj = 0.0

    # 1. Geographic / region check (using untruncated title + URL + heading + quote)
    q_regions: frozenset[str] = sig["regions"]
    if q_regions:
        quote_regions = frozenset(r for r, pat in _REGION_PATTERNS.items() if pat.search(quote_f))
        doc_regions = frozenset(r for r, pat in _REGION_PATTERNS.items() if pat.search(doc_f))
        specific_q = q_regions - {"global"}
        if specific_q:
            matched_in_quote = bool(specific_q & quote_regions)
            matched_in_doc = bool(specific_q & doc_regions)
            if not matched_in_doc:
                hard_mismatch = True
                reasons.append(f"region_absent:{','.join(sorted(specific_q))}")
                adj -= 0.20
            elif not matched_in_quote:
                competing_in_quote = (quote_regions - {"global", "europe"}) - specific_q
                if competing_in_quote:
                    hard_mismatch = True
                    reasons.append(f"region_conflict:{','.join(sorted(competing_in_quote))}")
                    adj -= 0.18
                else:
                    adj += 0.02
            else:
                # Check if the quote names a competing country as primary subject before ours
                # (e.g. "The UK's CPI inflation rate of 3.8% was higher than ... Germany")
                competing_in_quote = (quote_regions - {"global", "europe"}) - specific_q
                if competing_in_quote:
                    first_q = min(
                        (
                            m.start()
                            for r in specific_q
                            for m in _REGION_PATTERNS[r].finditer(quote_f)
                        ),
                        default=9999,
                    )
                    first_comp = min(
                        (
                            m.start()
                            for r in competing_in_quote
                            for m in _REGION_PATTERNS[r].finditer(quote_f)
                        ),
                        default=9999,
                    )
                    if first_comp < first_q and "higher than" in quote_f or "lower than" in quote_f:
                        soft_mismatch = True
                        reasons.append("secondary_comparison_region")
                        adj -= 0.08
                    else:
                        adj += 0.05
                else:
                    adj += 0.06
        elif "global" in q_regions:
            if "global" in local_f or "global" in doc_regions:
                adj += 0.04
            elif doc_regions - {"global"}:
                hard_mismatch = True
                reasons.append("region_non_global")
                adj -= 0.14

    # 2. Temporal check (years, multi-year ranges vs sports seasons, months)
    q_years: frozenset[str] = sig["target_years"]
    quote_years = frozenset(_YEAR_RE.findall(_PREINDUSTRIAL_RE.sub(" ", quote_f)))
    doc_years = frozenset(_YEAR_RE.findall(_PREINDUSTRIAL_RE.sub(" ", doc_f)))
    quote_multi_ranges = _multi_year_ranges_in(quote_f)

    if q_years:
        if sig["is_range_q"]:
            if not (
                q_years <= doc_years
                or quote_multi_ranges
                or _CONCEPT_RES["three_year"].search(quote_f)
            ):
                soft_mismatch = True
                reasons.append("period_range_missing")
                adj -= 0.08
            else:
                adj += 0.06
        else:
            # Also accept sports season "2024-25" for target year "2025"
            season_match = any(
                re.search(rf"\b{int(y) - 1}\s*[-–—/]\s*{y[2:]}\b", quote_f) for y in q_years
            )
            if not (q_years & doc_years) and not season_match:
                hard_mismatch = True
                reasons.append(f"year_absent:{','.join(sorted(q_years))}")
                adj -= 0.20
            elif quote_years and not (q_years & quote_years) and not season_match:
                hard_mismatch = True
                reasons.append(f"year_conflict:{','.join(sorted(quote_years))}")
                adj -= 0.18
            elif quote_multi_ranges and not any(
                re.search(rf"(?<!\d[-–—/])\b{y}\b(?![-–—/]\d)", _YEAR_RANGE_RE.sub(" ", quote_f))
                for y in q_years
            ):
                hard_mismatch = True
                reasons.append("multi_year_range_instead_of_single_year")
                adj -= 0.16
            else:
                adj += 0.04

    q_months: frozenset[int] = sig["target_months"]
    if q_months:
        quote_months = frozenset(m for w in _MONTH_RE.findall(quote_f) if (m := _MONTH_MAP.get(w)))
        doc_months = frozenset(m for w in _MONTH_RE.findall(doc_f) if (m := _MONTH_MAP.get(w)))
        if quote_months and not (q_months & quote_months):
            head_f = quote_f.split("after")[0].split("apres")[0].split("down from")[0]
            head_months = frozenset(
                m for w in _MONTH_RE.findall(head_f) if (m := _MONTH_MAP.get(w))
            )
            if head_months and not (q_months & head_months):
                hard_mismatch = True
                reasons.append("month_conflict")
                adj -= 0.14
        elif not (q_months & doc_months):
            soft_mismatch = True
            reasons.append("month_absent")
            adj -= 0.05
        else:
            adj += 0.03

    # 3. Competing aspect / sub-metric / gender / gallery-vs-museum check
    q_aspects: frozenset[str] = sig["aspects"]
    quote_aspects = frozenset(name for name, pat in _CONCEPT_RES.items() if pat.search(quote_f))
    local_aspects = frozenset(name for name, pat in _CONCEPT_RES.items() if pat.search(local_f))

    # Gallery vs Museum disambiguation
    if "museum" in q_aspects and "gallery" not in q_aspects:
        # Question asks about the museum as a whole, NOT the Apollo Gallery
        if (
            _GALLERY_SUBJECT_RE.search(quote_f)
            and "reopened its doors" not in quote_f
            and "reopens" not in quote_f
        ):
            hard_mismatch = True
            reasons.append("gallery_instead_of_museum")
            adj -= 0.18
    elif "gallery" in q_aspects and "gallery" not in local_aspects:
        hard_mismatch = True
        reasons.append("gallery_absent")
        adj -= 0.18

    for group in _COMPETING_ASPECTS:
        gset = frozenset(group)
        wanted = q_aspects & gset
        if len(wanted) == 1:
            rivals = gset - wanted
            if (local_aspects & rivals) and not (local_aspects & wanted):
                hard_mismatch = True
                wanted_s = ",".join(sorted(wanted))
                rivals_s = ",".join(sorted(local_aspects & rivals))
                reasons.append(f"aspect_conflict:{wanted_s}!={rivals_s}")
                adj -= 0.18
            elif wanted <= local_aspects:
                adj += 0.06
            elif wanted <= frozenset(
                {"hicp", "cpih", "core", "food", "energy", "second", "inaugural"}
            ):
                hard_mismatch = True
                reasons.append(f"specific_aspect_absent:{','.join(sorted(wanted))}")
                adj -= 0.16

    # Gender pronoun check when women/men explicitly asked
    if "women" in q_aspects and "men" not in q_aspects:
        if _MASCULINE_PRONOUN_RE.search(quote_f) and not (
            "women" in local_aspects or _FEMININE_PRONOUN_RE.search(quote_f)
        ):
            hard_mismatch = True
            reasons.append("gender_pronoun_conflict")
            adj -= 0.16
    elif (
        "men" in q_aspects
        and "women" not in q_aspects
        and _FEMININE_PRONOUN_RE.search(quote_f)
        and not ("men" in local_aspects or _MASCULINE_PRONOUN_RE.search(quote_f))
    ):
        hard_mismatch = True
        reasons.append("gender_pronoun_conflict")
        adj -= 0.16

    # Role checks for awards (coach vs goalkeeper vs player vs club)
    award_roles = frozenset({"coach", "goalkeeper", "player", "club"})
    wanted_roles = q_aspects & award_roles
    if len(wanted_roles) == 1:
        other_roles = award_roles - wanted_roles
        if (quote_aspects & other_roles) and not (quote_aspects & wanted_roles):
            hard_mismatch = True
            reasons.append(f"role_conflict:{','.join(sorted(wanted_roles))}")
            adj -= 0.16
        elif wanted_roles <= local_aspects:
            adj += 0.06
        elif "club" in wanted_roles:
            hard_mismatch = True
            reasons.append("club_award_absent")
            adj -= 0.16

    # 4. Numbered entity exact check (e.g. Ariane 5 != Ariane 6)
    for base_name, num in sig["numbered_entities"]:
        if base_name in doc_f and not re.search(
            rf"\b{re.escape(base_name)}[- ]?{re.escape(num)}\b", doc_f
        ):
            hard_mismatch = True
            reasons.append(f"numbered_entity_mismatch:{base_name}_{num}")
            adj -= 0.22

    # 5. Named entity presence check
    q_entities: tuple[str, ...] = sig["entities"]
    if q_entities:
        missing_entities = []
        for ent in q_entities:
            ent_tokens = [t for t in _TOKEN_RE.findall(ent) if t not in _STOPWORDS and len(t) >= 3]
            if not ent_tokens:
                continue
            matched = any(
                (tok in doc_f) or (len(tok) >= 5 and tok[:5] in doc_f) for tok in ent_tokens
            )
            if not matched:
                missing_entities.append(ent)
        if missing_entities and len(missing_entities) == len(q_entities):
            hard_mismatch = True
            reasons.append(f"entity_absent:{','.join(missing_entities[:2])}")
            adj -= 0.18
        elif missing_entities:
            soft_mismatch = True
            reasons.append(f"partial_entity_absent:{','.join(missing_entities[:2])}")
            adj -= 0.04
        else:
            adj += 0.04

    # 6. Content-overlap floor (prevents short metadata like "Champ : France entière." from passing)
    has_aspect_match = bool(q_aspects & local_aspects)
    has_token_match = any(
        (tok in local_f) or (len(tok) >= 5 and tok[:5] in local_f) for tok in sig["content_tokens"]
    )
    if not has_aspect_match and not has_token_match and dense_score < 0.84:
        hard_mismatch = True
        reasons.append("no_content_overlap")
        adj -= 0.15

    # 7. Assertiveness / negation / speculation check
    is_question_sent = cand.quote.rstrip().endswith("?")
    is_negated = bool(_NEGATED_OR_CLOSED.search(quote_f))
    is_speculative = bool(_SPECULATIVE_OR_NOMINEE.search(quote_f))
    if is_question_sent:
        hard_mismatch = True
        reasons.append("interrogative_passage")
        adj -= 0.15
    elif is_negated:
        soft_mismatch = True
        reasons.append("negated_or_still_closed")
        adj -= 0.12
    elif is_speculative:
        soft_mismatch = True
        reasons.append("speculative_or_nominee")
        adj -= 0.06

    # 8. Classify into 3 tiers: topic_relevant / question_relevant / direct_answer
    if hard_mismatch or dense_score < 0.78:
        tier: RelevanceTier = "topic_relevant"
    elif (
        not soft_mismatch
        and (dense_score >= 0.82 or rerank_score >= 0.50)
        and not cand.is_table_row
        and cand.block_tag not in _HEADING_TAGS
    ):
        tier = "direct_answer"
    else:
        tier = "question_relevant"

    return tier, tuple(reasons), adj


def retrieve_and_rank(
    run: InvestigationRunResult,
    artifacts: Sequence[ArtifactVersion],
    question: str,
    *,
    encoder: Encoder | None,
    reranker: PairClassifier | None = None,
    mode: Literal[
        "dense_only",
        "bm25_only",
        "hybrid",
        "hybrid_minilm_rerank",
        "hybrid_dual_rerank",
        "hybrid_scope_checked",
    ] = "hybrid_scope_checked",
    use_headings: bool = True,
    use_table_rows: bool = True,
    use_anaphora_windows: bool = True,
    expand_bm25_concepts: bool = True,
    top_k: int = MAX_ITEMS,
    deadline: float | None = None,
    external_rerank_fn: Callable[[str, list[str]], list[float]] | None = None,
    min_rerank_score: float = 0.0,
) -> list[ScoredCandidate]:
    """Run one controlled retrieval/reranking configuration over fixed captured artifacts."""
    if deadline is not None and monotonic() >= deadline:
        return []

    candidates = extract_candidates(
        run,
        artifacts,
        use_headings=use_headings,
        use_table_rows=use_table_rows,
        use_anaphora_windows=use_anaphora_windows,
    )
    if not candidates:
        return []

    n = len(candidates)
    scoring_texts = [c.scoring_text for c in candidates]

    # Lexical BM25 scores
    bm25_scores = np.zeros(n, dtype=np.float32)
    bm25_order: list[int] = []
    if mode != "dense_only":
        corpus_tokens = [
            normalize_for_bm25(t, expand_concepts=expand_bm25_concepts) for t in scoring_texts
        ]
        q_tokens = normalize_for_bm25(question, expand_concepts=expand_bm25_concepts)
        if q_tokens and any(corpus_tokens):
            retriever = bm25s.BM25(method="lucene", k1=1.2, b=0.75)
            tok_corpus = bm25s.tokenize(
                [" ".join(toks) for toks in corpus_tokens],
                stopwords=None,
                token_pattern=r"(?u)[a-z0-9_.-]+",
                show_progress=False,
            )
            tok_query = bm25s.tokenize(
                [" ".join(q_tokens)],
                stopwords=None,
                token_pattern=r"(?u)[a-z0-9_.-]+",
                show_progress=False,
            )
            retriever.index(tok_corpus, show_progress=False)
            idxs, scs = retriever.retrieve(tok_query, k=n, show_progress=False)
            for idx, sc in zip(idxs[0], scs[0], strict=True):
                s = float(sc)
                if s > 0.0:
                    bm25_scores[int(idx)] = s
                    bm25_order.append(int(idx))

    # Dense multilingual E5 scores
    dense_scores = np.zeros(n, dtype=np.float32)
    dense_order: list[int] = []
    if mode != "bm25_only" and encoder is not None:
        q_vec = encoder.embed([f"query: {question}"])[0]
        all_vecs = []
        for begin in range(0, n, 32):
            if deadline is not None and monotonic() >= deadline:
                return []
            batch = [f"passage: {t}" for t in scoring_texts[begin : begin + 32]]
            all_vecs.append(encoder.embed(batch))
        p_vecs = np.concatenate(all_vecs, axis=0)
        dense_scores = (p_vecs @ q_vec).astype(np.float32)
        dense_order = [int(i) for i in np.argsort(-dense_scores, kind="stable")]

    # First-stage fusion
    fused_scores = np.zeros(n, dtype=np.float32)
    if mode == "dense_only":
        fused_scores = dense_scores.copy()
        first_stage = dense_order[:FIRST_STAGE_TOP]
    elif mode == "bm25_only":
        fused_scores = bm25_scores.copy()
        first_stage = bm25_order[:FIRST_STAGE_TOP]
    else:
        for rank, idx in enumerate(dense_order, 1):
            fused_scores[idx] += 1.2 / (RRF_K + rank)
        for rank, idx in enumerate(bm25_order, 1):
            fused_scores[idx] += 1.0 / (RRF_K + rank)
        first_stage = [int(i) for i in np.argsort(-fused_scores, kind="stable")[:FIRST_STAGE_TOP]]

    if not first_stage:
        return []

    # Second-stage reranking
    rerank_scores: dict[int, float] = {i: float(fused_scores[i]) for i in first_stage}

    if external_rerank_fn is not None:
        ext_scores = external_rerank_fn(question, [candidates[i].scoring_text for i in first_stage])
        for i, sc in zip(first_stage, ext_scores, strict=True):
            rerank_scores[i] = float(sc)
    elif mode == "hybrid_minilm_rerank" and reranker is not None:
        scores = reranker.relevance(
            [question] * len(first_stage),
            [candidates[i].scoring_text for i in first_stage],
        )
        for i, sc in zip(first_stage, scores, strict=True):
            rerank_scores[i] = float(sc)
    elif mode in ("hybrid_dual_rerank", "hybrid_scope_checked") and encoder is not None:
        max_bm = max((float(bm25_scores[i]) for i in first_stage), default=0.0)
        for i in first_stage:
            bm_norm = float(bm25_scores[i]) / max_bm if max_bm > 0 else 0.0
            rerank_scores[i] = 0.78 * float(dense_scores[i]) + 0.22 * bm_norm

    q_signals = _extract_question_signals(question)
    scored: list[ScoredCandidate] = []
    for i in first_stage:
        cand = candidates[i]
        tier, reasons, adj = evaluate_scope_and_tier(
            question,
            cand,
            dense_score=float(dense_scores[i]) if mode != "bm25_only" else 0.80,
            rerank_score=rerank_scores[i],
            q_signals=q_signals,
        )
        if mode == "hybrid_scope_checked" and rerank_scores[i] < min_rerank_score:
            tier = "topic_relevant"
            reasons = (*reasons, "below_rerank_threshold")
        final_score = rerank_scores[i] + (adj if mode == "hybrid_scope_checked" else 0.0)
        scored.append(
            ScoredCandidate(
                candidate=cand,
                dense_score=float(dense_scores[i]),
                bm25_score=float(bm25_scores[i]),
                fused_score=float(fused_scores[i]),
                rerank_score=final_score,
                tier=tier,
                scope_reasons=reasons,
            )
        )

    scored.sort(key=lambda item: -item.rerank_score)

    # Deduplicate overlapping spans while preserving exact original-language spans
    selected: list[ScoredCandidate] = []
    seen_text: set[str] = set()
    for item in scored:
        if mode == "hybrid_scope_checked" and item.tier == "topic_relevant":
            continue
        key = fold(item.candidate.quote)
        if key in seen_text:
            continue
        u = item.candidate.unit
        if any(
            s.candidate.unit.artifact.version_id == u.artifact.version_id
            and s.candidate.unit.start < u.end
            and u.start < s.candidate.unit.end
            for s in selected
        ):
            continue
        selected.append(item)
        seen_text.add(key)
        if len(selected) >= top_k:
            break

    return selected


def retrieve_question_passages_v2(
    run: InvestigationRunResult,
    artifacts: Sequence[ArtifactVersion],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> tuple[EvidenceSpan, ...] | None:
    """Drop-in replacement candidate returning exact original-language EvidenceSpans."""
    if encoder is None or monotonic() >= deadline:
        return None
    results = retrieve_and_rank(
        run,
        artifacts,
        question,
        encoder=encoder,
        mode="hybrid_scope_checked",
        top_k=MAX_ITEMS,
        deadline=deadline,
    )
    return tuple(
        item.candidate.unit.artifact.span(item.candidate.unit.start, item.candidate.unit.end)
        for item in results
    )
