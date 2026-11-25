"""Passage filtering modes for retrieval ranking (#40, #47).

Filtering changes only which passages are indexed for ranking; stored ``ArtifactVersion.text``,
``ArtifactVersion.passages``, and character offsets remain immutable.

Modes:
- ``"none"``: Default behavior; every non-whitespace passage is indexed.
- ``"min_chars_80"``: Naive length cutoff (< 80 chars dropped) used as an audit negative control.
- ``"structure_aware"`` / ``"structure_aware_pr80"``: Exact rule set registered in PR #80 (#40).
- ``"structure_aware_general"``: Domain-agnostic structural filter frozen for #47. Removes
  train-corpus story literals and the ``<= 45``-char ``short_label`` rule so short unpunctuated
  claim headlines are preserved, while repeated mastheads across >= 4 documents are caught by
  ``repeated_boilerplate``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from civiscope_api.contracts import ArtifactVersion

PassageFilterMode = Literal[
    "none",
    "min_chars_80",
    "structure_aware",
    "structure_aware_pr80",
    "structure_aware_general",
]
MIN_CHARS_AUDIT = 80

_SYNTHETIC_BANNERS = frozenset(
    {
        "contenu synthétique",
        "contenu synthetique",
        "synthetic content",
    }
)

_ARCHIVE_PREFIXES = (
    "mode archive web",
    "⚠️ mode archive web",
    ">>> archive restaurée",
    "archive restaurée",
    "document archivé",
    "archivé le ",
    "cached version:",
)

_GENERAL_PAYWALL_EXACT = frozenset(
    {
        "accès réservé",
        "article réservé",
        "article réservé aux abonnés",
        "abonnement requis",
        "metrics",
        "navigation",
        "dans cette édition",
        "à lire aussi",
        "ressources et documents",
        "ressources et réactions",
    }
)

_PR80_PAYWALL_EXACT = _GENERAL_PAYWALL_EXACT | frozenset(
    {
        "authentification niveau 4 requise",
        "accès défense requis",
        "accès chercheur requis",
        "dépôt sécurisé",
        "action en justice",
        "fuite de données massive",
        "république",
    }
)

_GENERAL_PAYWALL_PREFIXES = (
    "connectez-vous pour ",
    "abonnez-vous pour ",
    "veuillez insérer votre carte",
    "format : ",
    "source : ",
)

_PR80_PAYWALL_PREFIXES = (
    *_GENERAL_PAYWALL_PREFIXES,
    "top secret - niveau",
    "tree: /",
)

_GENERAL_NAV_OR_LINK_PREFIXES = (
    "- ",
    "↪",
    "▶",
    "🔗",
    "➡️",
    ">>> ",
    "[+] ",
    "[lien ",
    "[preuve ",
    "1. ",
    "2. ",
    "3. ",
    "lire ",
    "voir ",
    "read ",
    "see also:",
    "related read:",
    "international perspective:",
    "contrast with ",
    "explore ",
    "follow ",
    "fichiers analysés :",
    "taux de biais :",
    "statut :",
)

_PR80_NAV_OR_LINK_PREFIXES = (
    *_GENERAL_NAV_OR_LINK_PREFIXES,
    "> la ",
    "la théorie du ",
    "la réponse officielle ",
    "le communiqué de ",
    "enquête sur ",
    "communiqué officiel du fabricant",
    "réponse du ministère",
    "réaction syndicale",
    "l'article ",
    "ce document est cité dans le cadre du",
    "ce mémo fait suite à",
    "le gouvernement a tenté de faire fermer ce dépôt",
    "fichier",
)

_MONTH_NAMES = (
    "janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|septembre|octobre|novembre|"
    "décembre|decembre|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|january|february|march|"
    "april|june|july|august|september|october|november|december"
)

_BASE_DATE_PREFIX_ALTS = (
    r"publi[ée]\s+le\b",
    r"published(?:\s+on)?\s*:?",
    r"date\s+(?:du\s+rapport|d['’]édition(?:\s+du\s+rapport)?)?\s*:",
    r"observation\s+du\b",
    r"diffus[ée]\s+le\b",
    r"post[ée]\s+(?:le|par)\b",
    r"fait\s+le\b",
    r"article\s+publi[ée]\s+le\b",
    r"d[ée]p[êe]che\s+du\b",
    r"commit\s+from\s*:",
    r"article\s+syndiqu[ée]\s*\|",
    r"flux\s+syndiqu[ée]\s*-",
    r"source\s*:\s*",
    r"[ée]dition\s+du\b",
    r"mise\s+[àa]\s+jour\b",
    r"alerte\s+publi[ée]e\s+le\b",
    r"le\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\b",
    r"\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}\b",
    r"(?:" + _MONTH_NAMES + r")\s+\d{1,2},\s+\d{4}\b",
)

_TRAILING_DATE_ALT = r"[a-z0-9\s\-']+-\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}"

_GENERAL_DATE_PREFIX_RE = re.compile(
    r"^(?:" + "|".join((*_BASE_DATE_PREFIX_ALTS, _TRAILING_DATE_ALT)) + r")",
    re.IGNORECASE,
)

_PR80_DATE_PREFIX_RE = re.compile(
    r"^(?:"
    + "|".join(
        (
            *_BASE_DATE_PREFIX_ALTS,
            r"analyse\s+algorithmique\s*-",
            r"syndicalisme\s*-\s*\d",
            _TRAILING_DATE_ALT,
        )
    )
    + r")",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PassageFilterDecision:
    """Result of classifying a single passage under a filtering mode."""

    kept: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class _StructuralRuleSet:
    """Parameterised structural noise rules shared across PR #80 and general filter modes."""

    paywall_exact: frozenset[str]
    paywall_prefixes: tuple[str, ...]
    nav_or_link_prefixes: tuple[str, ...]
    date_prefix_re: re.Pattern[str]
    drop_short_unpunctuated_labels: bool


_PR80_RULES = _StructuralRuleSet(
    paywall_exact=_PR80_PAYWALL_EXACT,
    paywall_prefixes=_PR80_PAYWALL_PREFIXES,
    nav_or_link_prefixes=_PR80_NAV_OR_LINK_PREFIXES,
    date_prefix_re=_PR80_DATE_PREFIX_RE,
    drop_short_unpunctuated_labels=True,
)

_GENERAL_RULES = _StructuralRuleSet(
    paywall_exact=_GENERAL_PAYWALL_EXACT,
    paywall_prefixes=_GENERAL_PAYWALL_PREFIXES,
    nav_or_link_prefixes=_GENERAL_NAV_OR_LINK_PREFIXES,
    date_prefix_re=_GENERAL_DATE_PREFIX_RE,
    drop_short_unpunctuated_labels=False,
)


def _match_structural_noise(
    text: str, *, repeated_count: int, rules: _StructuralRuleSet
) -> str | None:
    stripped = text.strip()
    if not stripped:
        return "empty"
    lowered = stripped.casefold()
    n = len(stripped)

    if lowered in _SYNTHETIC_BANNERS:
        return "synthetic_banner"
    if repeated_count >= 4 and n < 60:
        return "repeated_boilerplate"
    if lowered in rules.paywall_exact or lowered.startswith(rules.paywall_prefixes):
        return "paywall_or_chrome"
    if lowered.startswith(_ARCHIVE_PREFIXES):
        return "archive_banner"
    if n < 120 and rules.date_prefix_re.match(stripped):
        return "date_or_byline"
    if n < 100 and stripped.endswith(":"):
        return "section_header"
    if n < 120 and lowered.startswith(rules.nav_or_link_prefixes):
        return "navigation_or_link"
    if (
        rules.drop_short_unpunctuated_labels
        and n <= 45
        and not any(ch in stripped for ch in (".", "!", "?", ":", "%", "$", "€"))
    ):
        words = stripped.split()
        if len(words) <= 6 and not any(w.isdigit() for w in words):
            return "short_label"
    return None


def classify_passage(
    text: str,
    *,
    repeated_count: int = 1,
    mode: PassageFilterMode = "none",
) -> PassageFilterDecision:
    """Classify whether ``text`` is kept or dropped under ``mode``."""
    stripped = text.strip()
    if not stripped:
        return PassageFilterDecision(kept=False, reason="empty")

    if mode == "none":
        return PassageFilterDecision(kept=True, reason=None)

    if mode == "min_chars_80":
        if len(stripped) < MIN_CHARS_AUDIT:
            return PassageFilterDecision(kept=False, reason="below_min_chars_80")
        return PassageFilterDecision(kept=True, reason=None)

    if mode in ("structure_aware", "structure_aware_pr80"):
        reason = _match_structural_noise(stripped, repeated_count=repeated_count, rules=_PR80_RULES)
        return PassageFilterDecision(kept=reason is None, reason=reason)

    if mode == "structure_aware_general":
        reason = _match_structural_noise(
            stripped, repeated_count=repeated_count, rules=_GENERAL_RULES
        )
        return PassageFilterDecision(kept=reason is None, reason=reason)

    raise ValueError(f"Unknown passage filter mode: {mode!r}")


def filter_passages(
    artifacts: Sequence[ArtifactVersion],
    *,
    mode: PassageFilterMode = "none",
) -> dict[str, frozenset[str]]:
    """Return mapping ``version_id -> frozenset(kept_passage_ids)`` for ``artifacts``.

    If filtering would leave an artifact with zero passages, all of its non-empty passages
    are retained as a fallback guard so no document silently disappears.
    """
    counts: Counter[str] = Counter()
    if mode in ("structure_aware", "structure_aware_pr80", "structure_aware_general"):
        for art in artifacts:
            for txt in {art.passage_text(p).strip() for p in art.passages}:
                if txt:
                    counts[txt] += 1

    kept_by_version: dict[str, frozenset[str]] = {}
    for art in artifacts:
        kept = [
            p.passage_id
            for p in art.passages
            if classify_passage(
                raw := art.passage_text(p),
                repeated_count=counts.get(raw.strip(), 1),
                mode=mode,
            ).kept
        ]
        if not kept:
            kept = [p.passage_id for p in art.passages]
        kept_by_version[art.version_id] = frozenset(kept)
    return kept_by_version
