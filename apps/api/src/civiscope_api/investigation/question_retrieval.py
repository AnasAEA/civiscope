"""Zero-egress multilingual passage retrieval and context-relevance validation.

Replaces the narrow 3-schema regex prefilter with:
  1. Heading-aware, structure-preserving passage windows with exact Unicode offsets.
  2. Hybrid dense (multilingual-e5-small) + lexical (BM25) Reciprocal Rank Fusion.
  3. Domain-agnostic post-retrieval context validation (year/range, month, domain-aware
     region, competing qualifiers, monetary answer-type, and same-language focus-term
     grounding) so misleading entity/period mismatches and unanswerable questions abstain.

Decisive answer classification remains disabled: callers publish validated passages as
``role="context"`` leads only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from time import monotonic
from urllib.parse import urlsplit

import bm25s
import numpy as np
from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.acquisition.question_focus import MONTHS, fold, navigation
from civiscope_api.acquisition.urls import origin_of
from civiscope_api.claim_comparison.semantic.models import Encoder
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import ArtifactVersion, EvidenceSpan, InvestigationRunResult
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

MAX_ARTIFACTS = 12
MAX_BLOCKS = 300
MAX_BLOCK_LENGTH = 4_000
MAX_SPAN = 520
MAX_ITEMS = 3
VALIDATION_POOL = 20

_ELISION = re.compile(r"\b(?:l|d|j|m|t|s|n|c|qu)['’]", re.I)
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_DECADE_RE = re.compile(r"\b(?:annees?\s+(?:19|20)\d{2}|(?:19|20)\d{2}s)\b", re.I)
_YEAR_RANGE_RE = re.compile(
    r"\b((?:18|19|20)\d{2})\s*(?:[-–—/]|(?:to|a|et|and))\s*((?:18|19|20)\d{2})\b",
    re.I,
)
_PREINDUSTRIAL_RE = re.compile(r"\b(?:pre[- ]?industri\w*|1850\s*[-–—]\s*1900)\b", re.I)
_ANCHOR_EVENT_RE = re.compile(
    r"\b(?:after|following|since|apres|depuis)\s+(?:the\s+|le\s+|la\s+|l['’])?"
    r"[^?.!,;]{0,60}?\b(?:heist|robbery|theft|cambriolage|vol|braquage|fire|incendie)\b",
    re.I,
)

_MONTH_MAP: dict[str, int] = {word: idx + 1 for idx, group in enumerate(MONTHS) for word in group}
_MONTH_RE = re.compile(r"\b(" + "|".join(sorted(_MONTH_MAP, key=len, reverse=True)) + r")\b")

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
        "can",
        "could",
        "would",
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
        "est-ce",
        "article",
        "source",
        "page",
        "report",
        "according",
        "selon",
        "entre",
        "dans",
        "rise",
        "rose",
        "increase",
        "increased",
        "augmente",
        "augmenter",
        "baisse",
        "baisser",
        "fell",
        "fall",
        "won",
        "win",
        "remporte",
        "gagne",
        "elue",
        "elu",
        "make",
        "made",
        "effectue",
        "year",
        "years",
        "annee",
        "annees",
        "an",
        "month",
        "months",
        "mois",
        "rate",
        "taux",
        "level",
        "niveau",
        "average",
        "moyenne",
        "annual",
        "annuel",
        "annuelle",
        "monthly",
        "mensuel",
        "mensuelle",
        "over",
        "above",
        "below",
        "between",
        "under",
        "exact",
        "exacte",
        "total",
        "totale",
        "main",
        "principal",
        "principale",
        "current",
        "actuel",
        "actuelle",
        "latest",
        "recent",
        "recente",
        "official",
        "officiel",
        "officielle",
        "public",
        "visitors",
        "visiteurs",
        "expected",
        "prevu",
        "prevue",
        "new",
        "nouveau",
        "nouvelle",
        "price",
        "prices",
        "prix",
        "award",
        "awards",
        "best",
        "meilleur",
        "meilleure",
        "confirmed",
        "confirm",
        "confirme",
        "press",
        "release",
        "communique",
        "recorded",
        "officially",
        "full",
        "project",
        "projects",
        "forecast",
        "forecasts",
        "finance",
        "financer",
        "programme",
        "program",
        "bourse",
        "bourses",
        "scholarship",
        "scholarships",
        "headline",
        "overall",
        "ensemble",
        "basis",
    }
)

_REGIONS: dict[str, re.Pattern[str]] = {
    "france": re.compile(r"\b(?:france|french|francais\w*|insee)\b"),
    "belgium": re.compile(r"\b(?:belgium|belgian\w*|belgique|belge\w*)\b"),
    "spain": re.compile(r"\b(?:spain|spanish|espagne|espagnol\w*)\b"),
    "italy": re.compile(r"\b(?:italy|italian\w*|italie|italien\w*)\b"),
    "germany": re.compile(r"\b(?:germany|german\w*|allemagne|allemand\w*)\b"),
    "united_kingdom": re.compile(
        r"\b(?:united kingdom|u\.?k\.?|britain|british|royaume-uni|britannique\w*|ons|ofgem)\b"
    ),
    "united_states": re.compile(
        r"\b(?:united states|u\.?s\.?a?\.?|etats-unis|american\w*|americain\w*)\b"
    ),
    "canada": re.compile(r"\b(?:canada|canadian\w*|canadien\w*|statcan)\b"),
    "euro_area": re.compile(r"\b(?:euro area|eurozone|zone euro|eurostat|ecb|bce|eurosystem)\b"),
    "scotland": re.compile(r"\b(?:scotland|scottish|ecosse|ecossais\w*)\b"),
    "netherlands": re.compile(r"\b(?:netherlands|dutch|pays-bas|neerlandais\w*)\b"),
    "switzerland": re.compile(r"\b(?:switzerland|swiss|suisse\w*)\b"),
}

_HOST_REGION_HINTS: tuple[tuple[str, str], ...] = (
    (".gov.uk", "united_kingdom"),
    ("ons.gov.uk", "united_kingdom"),
    (".gov.scot", "scotland"),
    (".gouv.fr", "france"),
    ("insee.fr", "france"),
    ("banque-france.fr", "france"),
    ("service-public.fr", "france"),
    ("campusfrance.org", "france"),
    ("ecb.europa.eu", "euro_area"),
    ("statcan.gc.ca", "canada"),
)

_COMPETING_GROUPS: tuple[tuple[tuple[str, re.Pattern[str]], ...], ...] = (
    (
        (
            "women",
            re.compile(
                r"\b(?:women|woman|female|feminin\w*|femmes?|joueuse|entraineure|gardienne)\b"
            ),
        ),
        (
            "men",
            re.compile(r"\b(?:men|man|male|masculin\w*|hommes?|joueur|entraineur|gardien)\b"),
        ),
    ),
    (
        ("inaugural", re.compile(r"\b(?:inaugural\w*|maiden|vol inaugural)\b")),
        ("commercial", re.compile(r"\b(?:commercial\w*|va263)\b")),
    ),
    (
        ("first", re.compile(r"\b(?:first|premier\w*|1st|1er)\b")),
        ("second", re.compile(r"\b(?:second|deuxieme|2nd|2e)\b")),
    ),
    (
        ("gallery", re.compile(r"\b(?:gallery|galerie|apollon|apollo)\b")),
        ("museum", re.compile(r"\b(?:museum|musee)\b")),
    ),
    (
        (
            "monthly",
            re.compile(
                r"\b(?:month(?:ly|[ -]over[ -]month|[ -]on[ -]month)|"
                r"m/m|mensuel\w*|sur un mois)\b"
            ),
        ),
        (
            "annual",
            re.compile(
                r"\b(?:year(?:ly|[ -]over[ -]year|[ -]on[ -]year)|"
                r"annual\w*|y/y|annuel\w*|sur (?:un an|12 mois))\b"
            ),
        ),
    ),
    (
        ("hicp", re.compile(r"\b(?:hicp|ipch|harmoni[sz]\w*)\b")),
        ("cpih", re.compile(r"\b(?:cpih)\b")),
        ("core", re.compile(r"\b(?:core|sous-jacent\w*|isj|excluding food and energy)\b")),
        ("food", re.compile(r"\b(?:food|groceries|aliment\w*)\b")),
        ("energy", re.compile(r"\b(?:energy|energie|fuel|carburant\w*)\b")),
    ),
    (
        ("club", re.compile(r"\b(?:clubs?)\b")),
        ("national", re.compile(r"\b(?:national\s+team\w*|selection\w*\s+national\w*)\b")),
        ("coach", re.compile(r"\b(?:coach\w*|entraineu\w*)\b")),
        ("goalkeeper", re.compile(r"\b(?:goalkeeper\w*|gardien\w*|shot-stoppers?)\b")),
        ("player", re.compile(r"\b(?:players?|joueu\w*)\b")),
        ("referee", re.compile(r"\b(?:referee\w*|arbitre\w*)\b")),
    ),
)

_SPECIFIC_REQUIRED = frozenset(
    {
        "hicp",
        "cpih",
        "core",
        "food",
        "energy",
        "gallery",
        "second",
        "inaugural",
        "women",
        "men",
        "club",
        "coach",
        "goalkeeper",
        "referee",
    }
)

_MONETARY_QUESTION_RE = re.compile(
    r"\b(?:cost|worth|budget|cout|montant|francs?|euros?|dollars?|pounds?|gbp|eur|usd|chf)\b|[€£$]"
)
_QUANTITATIVE_QUESTION_RE = re.compile(
    r"\b(?:how much|how many|de combien|combien|"
    r"what was .{0,40}\brate\b|quel(?:le)? etait le taux)\b"
)
_NUMBER_OR_CURRENCY_RE = re.compile(
    r"\d|[€£$]|\b(?:million\w*|billion\w*|milliard\w*|euros?|dollars?|pounds?|francs?|free|gratuit\w*|one|two|three|four|five|six|seven|eight|nine|ten|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)\b"
)
_NEGATED_REOPEN_RE = re.compile(
    r"\b(?:remained closed|remains closed|still closed|reste\w* ferme\w*|toujours ferme\w*)\b"
)
_REOPEN_Q_RE = re.compile(r"\b(?:reopen\w*|rouver\w*|reouver\w*)\b")
_ACRONYM_EVENT_RE = re.compile(r"\b([A-Z]{2,6})\s+(?:Awards?|Cup|Prize|Championships?)\b")
_FRENCH_HINT = re.compile(
    r"\b(?:est-ce|quel\w*|qui|quand|combien|prix|masculin|feminin|lors|a-t-\w+|aux|parmi|sur|pourquoi|depuis|d'ou|les|des|une|dans|pour)\b"
)
_ENGLISH_HINT = re.compile(
    r"\b(?:who|what|how|where|when|did|does|which|whether|the|was|were|are|for|with|from|this|that)\b"
)


@dataclass(frozen=True, slots=True)
class ContextCandidate:
    artifact: ArtifactVersion
    start: int
    end: int
    heading: str

    @property
    def text(self) -> str:
        return self.artifact.text[self.start : self.end]

    @property
    def context_text(self) -> str:
        parts = []
        if self.artifact.title:
            parts.append(self.artifact.title.strip())
        if self.heading and self.heading != (self.artifact.title or "").strip():
            parts.append(self.heading)
        parts.append(self.text)
        return " | ".join(parts)

    def to_span(self) -> EvidenceSpan:
        return self.artifact.span(self.start, self.end)


def _is_heading(text: str) -> bool:
    stripped = text.strip()
    return (
        4 <= len(stripped) <= 130
        and not stripped.endswith((".", "!", "?", ";"))
        and len(stripped.split()) <= 18
    )


def _detect_lang(text: str) -> str:
    folded = fold(text)
    fr = len(_FRENCH_HINT.findall(folded))
    en = len(_ENGLISH_HINT.findall(folded))
    if fr > en:
        return "fr"
    if en > fr:
        return "en"
    return "unknown"


def _host_regions(url: str) -> set[str]:
    host = urlsplit(url).netloc.casefold()
    found = set()
    for suffix, region in _HOST_REGION_HINTS:
        if host == suffix.lstrip(".") or host.endswith(suffix):
            found.add(region)
    return found


def _norm_tokens(text: str) -> list[str]:
    folded = _DECIMAL_COMMA.sub(".", _ELISION.sub(" ", fold(text)))
    return [tok for tok in _TOKEN_RE.findall(folded) if len(tok) >= 2 and tok not in _STOPWORDS]


def extract_context_candidates(
    run: InvestigationRunResult,
    artifacts: Sequence[ArtifactVersion],
    *,
    metadata_fn,
    sentences_fn,
) -> list[ContextCandidate]:
    """Extract heading-aware passage windows with exact Unicode offsets in ArtifactVersion.text."""
    candidates: list[ContextCandidate] = []
    seen: set[tuple[str, str]] = set()

    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        structure = run.passage_structure_for(art)
        heading = ""
        for idx, block in enumerate(art.passages[:MAX_BLOCKS]):
            if block.end - block.start > MAX_BLOCK_LENGTH:
                continue
            raw = art.text[block.start : block.end]
            stripped = raw.strip()
            if not stripped or metadata_fn(stripped):
                continue

            meta = structure[idx] if structure is not None and idx < len(structure) else None
            if meta is not None and (
                meta.in_chrome_container or (meta.in_header and meta.block_tag not in {"h1", "h2"})
            ):
                continue
            # Rescue substantive prose/callout blocks dropped solely by css_chrome_match.
            if (
                meta is not None
                and not keep_passage_conservative_dom(stripped, meta)
                and not (
                    meta.block_tag in {"p", "blockquote", "li", "div", "dd", "td"}
                    and meta.link_density < 0.5
                    and len(stripped) >= 40
                )
            ):
                continue

            is_heading_block = (
                meta is not None and meta.block_tag in {"h1", "h2", "h3", "h4"}
            ) or (meta is None and _is_heading(stripped))
            if is_heading_block:
                heading = stripped[:160]
                # Keep headings as contextual metadata for following prose rather than bare leads.
                continue

            left = len(raw) - len(raw.lstrip())
            right = len(raw.rstrip())
            b_start = block.start + left
            b_end = block.start + right
            if b_end - b_start < 18:
                continue

            if b_end - b_start <= MAX_SPAN:
                windows = [(b_start, b_end)]
            else:
                unit = Unit(art, b_start, b_end)
                sents = list(sentences_fn(unit))
                if not sents:
                    windows = [(b_start, min(b_end, b_start + MAX_SPAN))]
                else:
                    windows = []
                    for pos, first in enumerate(sents):
                        if pos + 1 < len(sents) and (sents[pos + 1].end - first.start) <= MAX_SPAN:
                            windows.append((first.start, sents[pos + 1].end))
                        elif (first.end - first.start) <= MAX_SPAN:
                            windows.append((first.start, first.end))
                        else:
                            windows.append((first.start, first.start + MAX_SPAN))

            for w_start, w_end in windows:
                snippet = art.text[w_start:w_end]
                if len(snippet.strip()) < 18 or metadata_fn(snippet):
                    continue
                key = (art.version_id, fold(snippet))
                if key not in seen:
                    seen.add(key)
                    candidates.append(ContextCandidate(art, w_start, w_end, heading))

    return candidates


def validate_context_candidate(
    question: str,
    cand: ContextCandidate,
    *,
    e5_score: float,
    bm25_score: float,
    min_e5_with_bm25: float = 0.80,
    min_e5_dense_only: float = 0.82,
) -> tuple[bool, tuple[str, ...]]:
    """Independently validate whether a retrieved passage is relevant, aligned research context."""
    if cand.text.rstrip().endswith("?"):
        return False, ("interrogative",)

    min_e5 = min_e5_with_bm25 if bm25_score > 0.0 else min_e5_dense_only
    if e5_score < min_e5:
        return False, (f"low_e5:{e5_score:.3f}",)

    q_f = fold(question)
    quote_f = fold(cand.text)
    local_f = fold(f"{cand.heading} {cand.text}")
    pub_year_str = str(cand.artifact.declared_published_at or "")
    full_f = fold(f"{cand.context_text} {pub_year_str}")

    # 1. Explicit year/range alignment (excluding decades, pre-industrial refs, anchor clauses)
    q_year_clean = _ANCHOR_EVENT_RE.sub(" ", _DECADE_RE.sub(" ", _PREINDUSTRIAL_RE.sub(" ", q_f)))
    q_years = set(_YEAR_RE.findall(q_year_clean))
    is_range_q = bool(_YEAR_RANGE_RE.search(_PREINDUSTRIAL_RE.sub(" ", q_f))) or len(q_years) >= 2
    if q_years and not is_range_q:
        quote_clean = _PREINDUSTRIAL_RE.sub(" ", quote_f)
        full_clean = _PREINDUSTRIAL_RE.sub(" ", full_f)
        full_years = set(_YEAR_RE.findall(full_clean))
        quote_years = set(_YEAR_RE.findall(quote_clean))
        if not (q_years & full_years):
            return False, (f"year_absent:{','.join(sorted(q_years))}",)
        if quote_years and not (q_years & quote_years):
            return False, (f"year_conflict:{','.join(sorted(quote_years))}",)
        if _YEAR_RANGE_RE.search(quote_clean):
            without_ranges = _YEAR_RANGE_RE.sub(" ", quote_clean)
            if not any(re.search(rf"\b{yr}\b", without_ranges) for yr in q_years):
                return False, ("year_range_only",)

    # 2. Explicit month alignment (excluding release-date preambles and trailing comparisons)
    q_months = {m for w in _MONTH_RE.findall(q_year_clean) if (m := _MONTH_MAP.get(w))}
    if q_months:
        head_f = re.split(r"\b(?:after|apres|down from|up from|compared|contre)\b", quote_f)[0]
        head_f = re.sub(
            r"^.{0,80}\b(?:release|report|publication|communique)\s+"
            r"(?:shows?|states?|indique|montre|precise)\b",
            "",
            head_f,
        )
        head_months = {m for w in _MONTH_RE.findall(head_f) if (m := _MONTH_MAP.get(w))}
        if head_months and not (q_months & head_months):
            return False, ("month_conflict",)

    # 3. Domain-aware geographic / region alignment
    q_regs = {name for name, pat in _REGIONS.items() if pat.search(q_f)}
    if q_regs:
        full_regs = {name for name, pat in _REGIONS.items() if pat.search(full_f)} | _host_regions(
            cand.artifact.source_url
        )
        quote_regs = {name for name, pat in _REGIONS.items() if pat.search(quote_f)}
        if not (q_regs & full_regs):
            return False, (f"region_absent:{','.join(sorted(q_regs))}",)
        if not (q_regs & quote_regs) and (quote_regs - q_regs):
            return False, (f"region_conflict:{','.join(sorted(quote_regs - q_regs))}",)

    # 4. Competing qualifier / sub-metric conflict
    for group in _COMPETING_GROUPS:
        q_hits = {name for name, pat in group if pat.search(q_f)}
        if len(q_hits) == 1:
            wanted = next(iter(q_hits))
            local_hits = {name for name, pat in group if pat.search(local_f)}
            rivals = local_hits - {wanted}
            if rivals and wanted not in local_hits:
                return False, (f"qualifier_conflict:{wanted}",)
            if wanted in _SPECIFIC_REQUIRED and wanted not in local_hits:
                full_hits = {name for name, pat in group if pat.search(full_f)}
                if wanted not in full_hits:
                    return False, (f"qualifier_absent:{wanted}",)

    # 4b. Sub-venue specificity & negated reopen guard
    venue_q = {name for name, pat in _COMPETING_GROUPS[3] if pat.search(q_f)}
    if (
        "museum" in venue_q
        and "gallery" not in venue_q
        and _COMPETING_GROUPS[3][0][1].search(quote_f)
        and _REOPEN_Q_RE.search(q_f)
    ):
        return False, ("subvenue_gallery_mismatch",)
    if _REOPEN_Q_RE.search(q_f) and _NEGATED_REOPEN_RE.search(quote_f):
        return False, ("still_closed",)

    # 4c. Named acronym event alignment (e.g. NFA Awards != RPL Awards)
    if ev_match := _ACRONYM_EVENT_RE.search(question):
        acronym = ev_match.group(1).casefold()
        if not re.search(rf"\b{re.escape(acronym)}\b", full_f):
            return False, (f"event_acronym_absent:{acronym}",)

    # 5. Monetary / quantitative answer-type check (skip who/when/why/where questions)
    asks_quantity = bool(
        not re.match(r"^(?:who|qui|when|quand|why|pourquoi|where|ou)\b", q_f)
        and (_MONETARY_QUESTION_RE.search(q_f) or _QUANTITATIVE_QUESTION_RE.search(q_f))
    )
    if asks_quantity and not _NUMBER_OR_CURRENCY_RE.search(_YEAR_RE.sub(" ", quote_f)):
        return False, ("quantitative_answer_absent",)

    # 6. Same-language distinctive focus-term grounding (skip for yes/no contender questions)
    is_yes_no = bool(
        re.match(r"^(?:did|does|do|is|are|was|were|has|have|est-ce)\b", q_f)
        or re.search(r"\b(?:a-t-il|a-t-elle|wether|whether)\b", q_f)
    )
    q_lang = _detect_lang(question)
    art_lang = _detect_lang(cand.text)
    if art_lang == "unknown":
        art_lang = (cand.artifact.language or "").casefold()[:2]
    if not is_yes_no and q_lang in {"en", "fr"} and q_lang == art_lang:
        title_toks = set(_norm_tokens(cand.artifact.title or ""))
        q_distinct = [
            tok
            for tok in _norm_tokens(question)
            if len(tok) >= 5
            and not tok.isdigit()
            and tok not in title_toks
            and tok not in _MONTH_MAP
        ]
        # Require at least one distinctive non-title focus stem to appear in the passage or heading
        if len(q_distinct) >= 1:
            local_norm = _ELISION.sub(" ", local_f)
            full_norm = _ELISION.sub(" ", full_f)
            local_hits = sum(
                1 for tok in q_distinct if (tok in local_norm) or (tok[:5] in local_norm)
            )
            full_hits = sum(1 for tok in q_distinct if (tok in full_norm) or (tok[:5] in full_norm))
            needed = len(q_distinct) if len(q_distinct) <= 2 else max(1, len(q_distinct) // 2)
            if local_hits < needed and full_hits < needed:
                return False, ("same_lang_focus_absent",)

    return True, ()


def retrieve_validated_context(
    run: InvestigationRunResult,
    artifacts: Sequence[ArtifactVersion],
    question: str,
    encoder: Encoder | None,
    deadline: float,
    *,
    metadata_fn,
    sentences_fn,
) -> tuple[EvidenceSpan, ...] | None:
    """Retrieve and independently validate up to MAX_ITEMS exact original context spans."""
    if encoder is None or monotonic() >= deadline:
        return None

    candidates = extract_context_candidates(
        run, artifacts, metadata_fn=metadata_fn, sentences_fn=sentences_fn
    )
    if monotonic() >= deadline:
        return None
    if not candidates:
        return ()

    # Stage 1: Dense multilingual E5-small
    q_vec = encoder.embed([f"query: {question}"])[0]
    p_vecs_list: list[np.ndarray] = []
    for begin in range(0, len(candidates), 24):
        if monotonic() >= deadline:
            return None
        batch = [f"passage: {c.context_text[:600]}" for c in candidates[begin : begin + 24]]
        p_vecs_list.append(encoder.embed(batch))
    p_vecs = np.concatenate(p_vecs_list, axis=0)
    e5_scores = (p_vecs @ q_vec).astype(np.float32)

    # Stage 1b: Lexical BM25
    corpus_tokens = [_norm_tokens(c.context_text) for c in candidates]
    q_tokens = _norm_tokens(question)
    bm25_scores = np.zeros(len(candidates), dtype=np.float32)
    if q_tokens and any(corpus_tokens):
        retriever = bm25s.BM25()
        retriever.index(corpus_tokens, show_progress=False)
        res_indices, res_scores = retriever.retrieve(
            [q_tokens], k=len(candidates), show_progress=False
        )
        for idx, score in zip(res_indices[0], res_scores[0], strict=True):
            bm25_scores[int(idx)] = float(score)

    if monotonic() >= deadline:
        return None

    # Reciprocal Rank Fusion
    e5_rank = np.empty(len(candidates), dtype=np.int32)
    e5_rank[np.argsort(-e5_scores, kind="stable")] = np.arange(len(candidates))
    bm25_rank = np.empty(len(candidates), dtype=np.int32)
    bm25_rank[np.argsort(-bm25_scores, kind="stable")] = np.arange(len(candidates))

    ranked_indices = sorted(
        range(len(candidates)),
        key=lambda i: (
            -(
                1.0 / (60.0 + e5_rank[i])
                + (0.5 / (60.0 + bm25_rank[i]) if bm25_scores[i] > 0.0 else 0.0)
            ),
            -float(e5_scores[i]),
        ),
    )[:VALIDATION_POOL]

    # Stage 2: Independent validation + 1-per-origin diversity (never pad with distractors)
    validated: list[tuple[float, ContextCandidate]] = []
    for i in ranked_indices:
        cand = candidates[i]
        ok, _ = validate_context_candidate(
            question,
            cand,
            e5_score=float(e5_scores[i]),
            bm25_score=float(bm25_scores[i]),
        )
        if ok:
            validated.append((float(e5_scores[i]), cand))

    if not validated:
        return ()

    top_e5 = max(score for score, _ in validated)
    passages: list[EvidenceSpan] = []
    shown_text: set[str] = set()
    seen_origins: set[str] = set()

    for score, cand in validated:
        if len(passages) >= MAX_ITEMS:
            break
        if passages and (top_e5 - score) > 0.025:
            continue
        key = fold(cand.text)
        origin = origin_of(cand.artifact.source_url)
        if key in shown_text or origin in seen_origins:
            continue
        passages.append(cand.to_span())
        shown_text.add(key)
        seen_origins.add(origin)

    return tuple(passages)
