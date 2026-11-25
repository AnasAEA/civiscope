"""Passage filtering modes for retrieval ranking (#40, #47).

Filtering changes only which passages are indexed for ranking; stored ``ArtifactVersion.text``,
``ArtifactVersion.passages``, and character offsets remain immutable.

Modes:
- ``"none"``: Default behavior; every non-whitespace passage is indexed.
- ``"min_chars_80"``: Naive length cutoff (< 80 chars dropped) used as an audit negative control.
- ``"structure_aware"`` / ``"structure_aware_pr80"``: Exact rule set registered in PR #80 (#40).
- ``"structure_aware_general"``: Domain-agnostic structural filter frozen for #47 before Vault 2
  authorship. Removes train-corpus story literals and the ``<= 45``-char ``short_label`` rule so
  short unpunctuated claim headlines are never dropped, while repeated mastheads across >= 4
  documents are caught by ``repeated_boilerplate``.
"""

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

_PR80_EXTRA_PAYWALL_EXACT = frozenset(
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

_PAYWALL_EXACT_PR80 = _GENERAL_PAYWALL_EXACT | _PR80_EXTRA_PAYWALL_EXACT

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

_GENERAL_DATE_PREFIX_RE = re.compile(
    r"^(?:"
    r"publi[ée]\s+le\b|published(?:\s+on)?\s*:?|date\s+(?:du\s+rapport|d['’]édition(?:\s+du\s+rapport)?)?\s*:|"
    r"observation\s+du\b|diffus[ée]\s+le\b|post[ée]\s+(?:le|par)\b|fait\s+le\b|"
    r"article\s+publi[ée]\s+le\b|d[ée]p[êe]che\s+du\b|commit\s+from\s*:|"
    r"article\s+syndiqu[ée]\s*\||flux\s+syndiqu[ée]\s*-|source\s*:\s*|"
    r"[ée]dition\s+du\b|mise\s+[àa]\s+jour\b|alerte\s+publi[ée]e\s+le\b|"
    r"le\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\b|"
    r"\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}\b|"
    r"(?:" + _MONTH_NAMES + r")\s+\d{1,2},\s+\d{4}\b|"
    r"[a-z0-9\s\-']+-\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}"
    r")",
    re.IGNORECASE,
)

_PR80_DATE_PREFIX_RE = re.compile(
    r"^(?:"
    r"publi[ée]\s+le\b|published(?:\s+on)?\s*:?|date\s+(?:du\s+rapport|d['’]édition(?:\s+du\s+rapport)?)?\s*:|"
    r"observation\s+du\b|diffus[ée]\s+le\b|post[ée]\s+(?:le|par)\b|fait\s+le\b|"
    r"article\s+publi[ée]\s+le\b|d[ée]p[êe]che\s+du\b|commit\s+from\s*:|"
    r"article\s+syndiqu[ée]\s*\||flux\s+syndiqu[ée]\s*-|source\s*:\s*|"
    r"[ée]dition\s+du\b|mise\s+[àa]\s+jour\b|alerte\s+publi[ée]e\s+le\b|"
    r"le\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\b|"
    r"\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}\b|"
    r"(?:" + _MONTH_NAMES + r")\s+\d{1,2},\s+\d{4}\b|"
    r"analyse\s+algorithmique\s*-|syndicalisme\s*-\s*\d|"
    r"[a-z0-9\s\-']+-\s+\d{1,2}\s+(?:" + _MONTH_NAMES + r")\s+\d{4}"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PassageFilterDecision:
    """Result of classifying a single passage under a filtering mode."""

    kept: bool
    reason: str | None = None


def _is_structural_noise_pr80(text: str, *, repeated_count: int) -> str | None:
    """PR #80 (#40) structural filter heuristic, retained for exact baseline comparison."""
    stripped = text.strip()
    if not stripped:
        return "empty"
    lowered = stripped.casefold()
    n = len(stripped)

    if lowered in _SYNTHETIC_BANNERS:
        return "synthetic_banner"
    if repeated_count >= 4 and n < 60:
        return "repeated_boilerplate"
    if lowered in _PAYWALL_EXACT_PR80 or lowered.startswith(_PR80_PAYWALL_PREFIXES):
        return "paywall_or_chrome"
    if lowered.startswith(_ARCHIVE_PREFIXES):
        return "archive_banner"
    if n < 120 and _PR80_DATE_PREFIX_RE.match(stripped):
        return "date_or_byline"
    if n < 100 and stripped.endswith(":"):
        return "section_header"
    if n < 120 and lowered.startswith(_PR80_NAV_OR_LINK_PREFIXES):
        return "navigation_or_link"
    if n <= 45 and not any(ch in stripped for ch in (".", "!", "?", ":", "%", "$", "€")):
        words = stripped.split()
        if len(words) <= 6 and not any(w.isdigit() for w in words):
            return "short_label"
    return None


def _is_structural_noise_general(text: str, *, repeated_count: int) -> str | None:
    """Domain-agnostic structural filter (#47): preserves short unpunctuated claim headlines."""
    stripped = text.strip()
    if not stripped:
        return "empty"
    lowered = stripped.casefold()
    n = len(stripped)

    if lowered in _SYNTHETIC_BANNERS:
        return "synthetic_banner"
    if repeated_count >= 4 and n < 60:
        return "repeated_boilerplate"
    if lowered in _GENERAL_PAYWALL_EXACT or lowered.startswith(_GENERAL_PAYWALL_PREFIXES):
        return "paywall_or_chrome"
    if lowered.startswith(_ARCHIVE_PREFIXES):
        return "archive_banner"
    if n < 120 and _GENERAL_DATE_PREFIX_RE.match(stripped):
        return "date_or_byline"
    if n < 100 and stripped.endswith(":"):
        return "section_header"
    if n < 120 and lowered.startswith(_GENERAL_NAV_OR_LINK_PREFIXES):
        return "navigation_or_link"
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
        reason = _is_structural_noise_pr80(stripped, repeated_count=repeated_count)
        return PassageFilterDecision(kept=reason is None, reason=reason)

    if mode == "structure_aware_general":
        reason = _is_structural_noise_general(stripped, repeated_count=repeated_count)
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
            unique_texts = {art.passage_text(p).strip() for p in art.passages}
            for t in unique_texts:
                if t:
                    counts[t] += 1

    kept_by_version: dict[str, frozenset[str]] = {}
    for art in artifacts:
        kept: list[str] = []
        for p in art.passages:
            raw = art.passage_text(p)
            decision = classify_passage(
                raw,
                repeated_count=counts.get(raw.strip(), 1),
                mode=mode,
            )
            if decision.kept:
                kept.append(p.passage_id)
        if not kept:
            kept = [p.passage_id for p in art.passages]
        kept_by_version[art.version_id] = frozenset(kept)
    return kept_by_version
