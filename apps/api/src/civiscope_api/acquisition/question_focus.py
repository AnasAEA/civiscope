"""Bounded question facets shared by collection and the offline question reader."""

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.contracts import ArtifactVersion

# Only these closed-vocabulary codes can cross into the collector. Names, dates and
# numbers in a provider query must come from the public seed.
CUES = {
    "winner": r"\b(?:won|wins?|winner|win|gagn\w*|remport\w*|laureat\w*|sacr\w*|palmares|"
    r"awards?)\b",
    "men": r"\b(?:men(?:'s)?|male|masculin\w*|hommes?)\b",
    "women": r"\b(?:women(?:'s)?|female|feminin\w*|femmes?)\b",
    "club": r"\bclubs?\b",
    "team": r"\b(?:teams?|equipes?)\b",
    "national": r"\b(?:national\w*|selection\w*)\b",
    "youth": r"\b(?:u[ -]?(?:17|18|19|20|21|23)|under[ -]?(?:17|18|19|20|21|23)|junior\w*)\b",
    "player": r"\b(?:players?|joueu\w*|interclub)\b",
    "coach": r"\b(?:coach\w*|entraineu\w*)\b",
    "referee": r"\b(?:referee\w*|arbitre\w*)\b",
    "goalkeeper": r"\b(?:goalkeeper\w*|gardien\w*)\b",
    "monthly": r"\b(?:month(?:ly|[ -]over[ -]month|[ -]on[ -]month)|m/m|mensuel\w*|"
    r"sur un mois|d'un mois a l'autre)\b",
    "annual": r"\b(?:year(?:ly|[ -]over[ -]year|[ -]on[ -]year)|annual\w*|y/y|annuel\w*|"
    r"sur (?:un an|12 mois)|d'une annee a l'autre)\b",
    "headline": r"\b(?:headline|overall|all[ -]items|cpi-u|globale?|d'ensemble)\b",
    "core": r"\b(?:core|hors (?:alimentation|energie)|sous-jacent\w*|excluding food and energy)\b",
    "adjusted": r"\b(?:seasonally adjusted|desaisonnalis\w*)\b",
    "unadjusted": r"\b(?:unadjusted|non desaisonnalis\w*|not seasonally adjusted)\b",
    "forecast": r"\b(?:forecast\w*|expectation\w*|previs\w*|estimation\w*)\b",
    "cpi": r"\b(?:cpi|ipc|consumer pric\w*|inflation|prix a la consommation)\b",
    "temperature": r"\b(?:temperatur\w*|warming|rechauffement)\b",
    "amount": r"\b(?:how (?:much|many)|de combien|combien|quel(?:le)? (?:taux|part))\b",
    "launch": r"\b(?:launch\w*|lift(?:ed)? off|decoll\w*|lanc\w*)\b",
    "reopen": r"\b(?:reopen\w*|rouver\w*|reouver\w*)\b",
    "time": r"\b(?:when|quand|quelle date)\b",
    "place": r"\b(?:where|d'ou|ou (?:a|est|se))\b",
}
_PATTERNS = {name: re.compile(pattern) for name, pattern in CUES.items()}
_FRENCH = re.compile(
    r"\b(?:est-ce|quel\w*|qui|quand|combien|prix|masculin|feminin|lors|a-t-\w+|aux|parmi|sur|mois|pourquoi|depuis|d'ou)\b"
)
EVENT = re.compile(r"\b[A-Z]{2,8}\s+(?:Awards?|Cup|Prize|Championships?)\b")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
MONTHS = (
    ("january", "janvier"),
    ("february", "fevrier"),
    ("march", "mars"),
    ("april", "avril"),
    ("may", "mai"),
    ("june", "juin"),
    ("july", "juillet"),
    ("august", "aout"),
    ("september", "septembre"),
    ("october", "octobre"),
    ("november", "novembre"),
    ("december", "decembre"),
)
_MONTH = re.compile(r"\b(?:" + "|".join(word for group in MONTHS for word in group) + r")\b")
_NAVIGATION = re.compile(
    r"^/(?:[^/]{2}/)?(?:tags?|author|auteur|topic|category|categorie|search|recherche|profile)(?:/|$)"
)


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).casefold().replace("’", "'")
    return "".join(char for char in text if not unicodedata.combining(char))


_QUESTION_WORD = re.compile(r"[^\W_]+(?:[-][^\W_]+)*")
_QUESTION_FILLER = frozenset(fold(word) for word in (*STOPWORDS_EN, *STOPWORDS_FRENCH)) | {
    "article",
    "answer",
    "authentic",
    "confirmer",
    "confirm",
    "evaluate",
    "false",
    "faux",
    "help",
    "indeed",
    "information",
    "investigate",
    "lie",
    "merci",
    "please",
    "question",
    "really",
    "repondre",
    "reponse",
    "svp",
    "true",
    "verifier",
    "verify",
    "vrai",
    "wether",
    "you",
    "a-t-elle",
    "a-t-il",
    "cet",
    "check",
    "did",
    "does",
    "peux-tu",
    "pouvez-vous",
    "pourquoi",
    "quel",
    "quelle",
    "quelles",
    "quels",
    "qui",
    "which",
    "who",
    "why",
}


def question_terms(text: str) -> frozenset[str]:
    return frozenset(_QUESTION_WORD.findall(fold(text))) - _QUESTION_FILLER


def meaningful_question(question: str) -> bool:
    terms = question_terms(question)
    return sum(len(term) >= 2 and any(char.isalpha() for char in term) for term in terms) >= 2


def facets(text: str) -> frozenset[str]:
    normalized = fold(text)
    found = {name for name, pattern in _PATTERNS.items() if pattern.search(normalized)}
    if "unadjusted" in found:
        found.discard("adjusted")
    return frozenset(found)


def months(text: str) -> frozenset[int]:
    return frozenset(
        number
        for word in _MONTH.findall(fold(text))
        for number, names in enumerate(MONTHS)
        if word in names
    )


def market(text: str) -> frozenset[str]:
    value = fold(text)
    regions = {
        "canada": r"\bcanad(?:a|ian\w*|ien\w*)\b",
        "france": r"\b(?:france|french|francais\w*)\b",
        "euro_area": r"\b(?:euro area|eurozone|zone euro)\b",
        "united_kingdom": r"\b(?:united kingdom|british|royaume-uni|britannique\w*)\b",
        "united_states": r"\b(?:united states|etats-unis|american\w*|americain\w*)\b",
    }
    found = {region for region, pattern in regions.items() if re.search(pattern, value)}
    if re.search(r"\b(?:US|USA|U[.]S[.]?)\b", text):
        found.add("united_states")
    if re.search(r"\b(?:UK|U[.]K[.]?)\b", text):
        found.add("united_kingdom")
    return frozenset(found)


def navigation(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.path in ("", "/") or bool(_NAVIGATION.search(parsed.path))


@dataclass(frozen=True, slots=True)
class QueryFocus:
    language: str
    cues: frozenset[str]

    @classmethod
    def from_question(cls, question: str) -> "QueryFocus":
        normalized = fold(question)
        language = (
            "fr"
            if _FRENCH.search(normalized)
            and not re.search(
                r"\b(?:who|what|how|where|when|did|does|which|whether|wether|the)\b", normalized
            )
            else "en"
        )
        return cls(language, facets(question))

    @classmethod
    def from_argument(cls, value: str) -> "QueryFocus":
        version, language, *cues = value.split(",")
        if version != "1" or language not in {"en", "fr"} or set(cues) - CUES.keys():
            raise ValueError("invalid question focus")
        return cls(language, frozenset(cues))

    def argument(self) -> str:
        return ",".join(("1", self.language, *sorted(self.cues)))

    def for_seed(self, seed: ArtifactVersion) -> "QueryFocus":
        cues = set(self.cues)
        title = seed.title or ""
        if (
            "winner" in cues
            and "club" in facets(title)
            and not cues
            & {
                "club",
                "national",
                "player",
                "coach",
                "referee",
                "goalkeeper",
            }
        ):
            cues.add("club")
        for topic in ("cpi", "temperature"):
            if "amount" in cues and topic in facets(title):
                cues.add(topic)
        return QueryFocus(self.language, frozenset(cues))

    def search_score(self, text: str) -> int:
        detected = facets(text)
        axes = self.cues & {
            "men",
            "women",
            "club",
            "national",
            "player",
            "coach",
            "referee",
            "goalkeeper",
            "cpi",
            "temperature",
            "monthly",
            "annual",
            "headline",
            "core",
            "launch",
            "reopen",
        }
        score = len(axes & detected)
        for opposites in ({"men", "women"}, {"core", "headline"}, {"monthly", "annual"}):
            wanted = axes & opposites
            if len(wanted) == 1 and detected & (opposites - wanted) and not detected & wanted:
                score -= 2
        if "winner" in self.cues:
            score += int("winner" in detected)
            if re.search(r"\b(?:shortlist\w*|nominees?|nomm[ée]s?|finalistes?)\b", fold(text)):
                score -= 1
        return score
