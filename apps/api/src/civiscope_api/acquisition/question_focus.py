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
    "women": r"\b(?:women(?:'s)?|female|feminin\w*|femmes?|gardienne|entraineure|joueuse)\b",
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
    r"sur (?:un an|12 mois)|12 months|d'une annee a l'autre)\b",
    "headline": r"\b(?:headline|overall|all[ -]items|cpi-u|globale?|d'ensemble)\b",
    "core": r"\b(?:core|hors (?:alimentation|energie)|sous-jacent\w*|excluding food and energy)\b",
    "adjusted": r"\b(?:seasonally adjusted|desaisonnalis\w*)\b",
    "unadjusted": r"\b(?:unadjusted|non desaisonnalis\w*|not seasonally adjusted)\b",
    "forecast": r"\b(?:forecast\w*|expectation\w*|previs\w*|estimation\w*)\b",
    "cpi": r"\b(?:cpi|ipc|consumer pric\w*|inflation|prix a la consommation)\b",
    "hicp": r"\b(?:hicp|ipch|harmonis\w*)\b",
    "cpih": r"\bcpih\b",
    "unemployment": r"\b(?:unemployment|jobless|chomage|sans-emploi)\b",
    "gdp": r"\b(?:gdp|pib|gross domestic product|produit interieur brut)\b",
    "food": r"\b(?:food|grocer\w*|alimenta\w*)\b",
    "energy": r"\b(?:energy|energie|fuel|gasoline|carburant|electricity|electricite)\b",
    "temperature": r"\b(?:temperatur\w*|warming|rechauffement)\b",
    "emissions": r"\b(?:emission\w*|greenhouse|co2|carbon|carbone|gaz a effet de serre)\b",
    "ruling": r"\b(?:ruling|verdict|decision|judgment|sentence|appeal|arbitra\w*|court|"
    r"tribunal|recours|litige)\b",
    "election": r"\b(?:election\w*|vote|voting|ballot|scrutin|referendum)\b",
    "health": r"\b(?:vaccine\w*|vaccin\w*|outbreak|epidem\w*|hospital\w*|health|sante)\b",
    "amount": r"\b(?:how (?:much|many|far)|de combien|combien|"
    r"quel(?:le)? (?:taux|part|objectif))\b",
    "launch": r"\b(?:launch\w*|lift(?:ed)? off|decoll\w*|lanc\w*|vol (?:commercial|inaugural))\b",
    "reopen": r"\b(?:reopen\w*|rouver\w*|reouver\w*)\b",
    "time": r"\b(?:when|quand|quelle date)\b",
    "place": r"\b(?:where|d'ou|ou (?:a|est|se))\b",
}
REGIONS = {
    "australia": r"\b(?:australia\w*|australie\w*)\b",
    "belgium": r"\b(?:belgium|belgian\w*|belgique|belge\w*)\b",
    "brazil": r"\b(?:brazil\w*|bresil\w*)\b",
    "bulgaria": r"\b(?:bulgaria\w*|bulgarie\w*)\b",
    "canada": r"\bcanad(?:a|ian\w*|ien\w*)\b",
    "china": r"\b(?:china|chinese|chine|chinois\w*)\b",
    "egypt": r"\b(?:egypt\w*|egypte|egyptien\w*)\b",
    "euro_area": r"\b(?:euro area|eurozone|zone euro)\b",
    "european_union": r"\b(?:european union|union europeenne)\b",
    "france": r"\b(?:france|french|francais\w*)\b",
    "germany": r"\b(?:germany|german\w*|allemagne|allemand\w*)\b",
    "india": r"\b(?:india\w*|inde|indien\w*)\b",
    "italy": r"\b(?:italy|italian\w*|italie|italien\w*)\b",
    "japan": r"\b(?:japan\w*|japon\w*)\b",
    "morocco": r"\b(?:morocc\w*|maroc\w*)\b",
    "netherlands": r"\b(?:netherlands|dutch|pays-bas|neerlandais\w*)\b",
    "poland": r"\b(?:poland|polish|pologne|polonais\w*)\b",
    "portugal": r"\b(?:portugal|portug\w*)\b",
    "spain": r"\b(?:spain|spanish|espagne|espagnol\w*)\b",
    "switzerland": r"\b(?:switzerland|swiss|suisse\w*)\b",
    "turkey": r"\b(?:turkey|turkish|turkiye|turquie|turc\w*)\b",
    "united_kingdom": r"\b(?:united kingdom|british|royaume-uni|britannique\w*)\b",
    "united_states": r"\b(?:united states|etats-unis|american\w*|americain\w*)\b",
}
REGION_CODES = frozenset(f"region:{name}" for name in REGIONS)
V1_CUES = frozenset(
    {
        "winner",
        "men",
        "women",
        "club",
        "team",
        "national",
        "youth",
        "player",
        "coach",
        "referee",
        "goalkeeper",
        "monthly",
        "annual",
        "headline",
        "core",
        "adjusted",
        "unadjusted",
        "forecast",
        "cpi",
        "temperature",
        "amount",
        "launch",
        "reopen",
        "time",
        "place",
    }
)
ALLOWED_CODES = frozenset(CUES.keys()) | REGION_CODES
EU_MEMBER_REGIONS = frozenset(
    {
        "belgium",
        "bulgaria",
        "france",
        "germany",
        "italy",
        "netherlands",
        "poland",
        "portugal",
        "spain",
    }
)
SUPRANATIONAL_EU_REGIONS = frozenset({"euro_area", "european_union"})
_CCTLD_REGIONS = {
    ".au": "australia",
    ".be": "belgium",
    ".bg": "bulgaria",
    ".br": "brazil",
    ".ca": "canada",
    ".ch": "switzerland",
    ".cn": "china",
    ".de": "germany",
    ".eg": "egypt",
    ".es": "spain",
    ".fr": "france",
    ".in": "india",
    ".it": "italy",
    ".jp": "japan",
    ".ma": "morocco",
    ".nl": "netherlands",
    ".pl": "poland",
    ".pt": "portugal",
    ".tr": "turkey",
    ".uk": "united_kingdom",
}
_PATTERNS = {name: re.compile(pattern) for name, pattern in CUES.items()}
_REGION_PATTERNS = {name: re.compile(pattern) for name, pattern in REGIONS.items()}
_FRENCH = re.compile(
    r"\b(?:est-ce|quel\w*|qui|quand|combien|prix|masculin\w*|feminin\w*|lors|a-t-\w+|aux|parmi|"
    r"sur|mois|pourquoi|depuis|d'ou|meilleur\w*|taux|chomage|objectif|decision|emissions?)\b"
)
_ENGLISH = re.compile(
    r"\b(?:who|what|how|where|when|did|does|which|whether|wether|was|were|are|is)\b"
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
_NAV_SEGMENTS = frozenset(
    {
        "tag",
        "tags",
        "author",
        "authors",
        "auteur",
        "auteurs",
        "journaliste",
        "contributor",
        "staff",
        "writer",
        "category",
        "categories",
        "categorie",
        "rubrique",
        "rubriques",
        "etiquette",
        "etiquettes",
        "search",
        "recherche",
        "profile",
        "profiles",
        "archive",
        "archives",
        "login",
        "signin",
        "register",
        "subscribe",
        "abonnement",
        "newsletter",
        "feed",
        "rss",
        "sitemap",
        "privacy",
        "terms",
        "cookies",
        "mentions-legales",
        "videos",
        "podcasts",
    }
)
_TOPIC_SEGMENTS = frozenset(
    {"topic", "topics", "sujet", "sujets", "theme", "themes", "dossier", "dossiers"}
)
_ARTICLE_SEGMENTS = frozenset(
    {
        "article",
        "articles",
        "story",
        "stories",
        "document",
        "documents",
        "press-release",
        "press-releases",
    }
)
_PAGE_NUMBER = re.compile(r"^page/\d+$")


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


def market(text: str, *, url: str | None = None) -> frozenset[str]:
    value = fold(text)
    found = {region for region, pattern in _REGION_PATTERNS.items() if pattern.search(value)}
    if re.search(r"\b(?:US|USA|U[.]S[.]?)\b", text):
        found.add("united_states")
    if re.search(r"\b(?:UK|U[.]K[.]?)\b", text):
        found.add("united_kingdom")
    if re.search(r"\b(?:EU|UE)\b", text):
        found.add("european_union")
    if url:
        host = (urlsplit(url).hostname or "").lower()
        for suffix, region in _CCTLD_REGIONS.items():
            if host.endswith(suffix):
                found.add(region)
                break
    return frozenset(found)


def regions_conflict(wanted_regions: frozenset[str], found_regions: frozenset[str]) -> bool:
    """True when found_regions names another country/bloc without matching wanted_regions."""
    if not wanted_regions or not found_regions or (found_regions & wanted_regions):
        return False
    # EU/Euro Area comparisons inside a member-state release are context, not a wrong country.
    return not (wanted_regions <= EU_MEMBER_REGIONS and found_regions <= SUPRANATIONAL_EU_REGIONS)


def navigation(url: str) -> bool:
    parsed = urlsplit(url)
    path = parsed.path
    if path in ("", "/"):
        return True
    segments = [seg.lower() for seg in path.split("/") if seg]
    if not segments:
        return True
    if _PAGE_NUMBER.search("/".join(segments[-2:])):
        return True
    for idx, seg in enumerate(segments):
        later = set(segments[idx + 1 :])
        if seg in _NAV_SEGMENTS and not (later & _ARTICLE_SEGMENTS):
            return True
        if seg in _TOPIC_SEGMENTS and not (later & _ARTICLE_SEGMENTS):
            return True
    return False


@dataclass(frozen=True, slots=True)
class QueryFocus:
    language: str
    cues: frozenset[str]

    @classmethod
    def from_question(cls, question: str) -> "QueryFocus":
        normalized = fold(question)
        fr_hits = len(_FRENCH.findall(normalized))
        en_hits = len(_ENGLISH.findall(normalized))
        language = "fr" if fr_hits > en_hits else "en"
        region_cues = frozenset(f"region:{r}" for r in market(question))
        return cls(language, facets(question) | region_cues)

    @classmethod
    def from_argument(cls, value: str) -> "QueryFocus":
        version, language, *cues = value.split(",")
        if language not in {"en", "fr"}:
            raise ValueError("invalid question focus")
        cue_set = set(cues)
        if version == "1":
            if cue_set - V1_CUES:
                raise ValueError("invalid question focus")
        elif version == "2":
            if cue_set - ALLOWED_CODES:
                raise ValueError("invalid question focus")
        else:
            raise ValueError("invalid question focus")
        return cls(language, frozenset(cues))

    def argument(self, *, max_version: int = 2) -> str:
        if max_version < 1:
            raise ValueError("max_version must be >= 1")
        if max_version == 1 or self.cues <= V1_CUES:
            emitted = sorted(self.cues & V1_CUES)
            return ",".join(("1", self.language, *emitted))
        return ",".join(("2", self.language, *sorted(self.cues)))

    def regions(self) -> frozenset[str]:
        return frozenset(
            code.removeprefix("region:") for code in self.cues if code.startswith("region:")
        )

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
        for topic in ("cpi", "temperature", "unemployment", "emissions", "ruling"):
            if "amount" in cues and topic in facets(title):
                cues.add(topic)
        return QueryFocus(self.language, frozenset(cues))

    def search_score(self, text: str, *, url: str | None = None) -> int:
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
            "hicp",
            "cpih",
            "unemployment",
            "gdp",
            "food",
            "energy",
            "temperature",
            "emissions",
            "ruling",
            "election",
            "health",
            "monthly",
            "annual",
            "headline",
            "core",
            "launch",
            "reopen",
        }
        score = len(axes & detected)
        for opposites in (
            {"men", "women"},
            {"core", "headline"},
            {"monthly", "annual"},
            {"unemployment", "cpi"},
        ):
            wanted = axes & opposites
            if len(wanted) == 1 and detected & (opposites - wanted) and not detected & wanted:
                score -= 2
        if "winner" in self.cues:
            score += int("winner" in detected)
            if re.search(r"\b(?:shortlist\w*|nominees?|nommes?|finalistes?)\b", fold(text)):
                score -= 2
        if "forecast" not in self.cues and "forecast" in detected and "cpi" in self.cues:
            score -= 2
        wanted_regions = self.regions()
        if wanted_regions:
            found_regions = market(text, url=url)
            if found_regions & wanted_regions:
                score += 2
            elif regions_conflict(wanted_regions, found_regions):
                score -= 3
        return score
