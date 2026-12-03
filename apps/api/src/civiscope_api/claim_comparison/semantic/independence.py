"""Is a passage independent evidence for a claim, or the same story told again?

Support has to come from something other than the people the reported page quotes and other than
a copy of the reported article. Two cases are not independent:

- reported speaker. When the claim, its context or its paragraph attributes the claim to someone
  ("Whitfield said: ...", "..., the Central Statistics Office said"), any passage that names them
  is left out of support, whatever the wording around the name: when the hypothesis carries its
  speaker, only a passage about that speaker can reach the support threshold, so a list of
  reporting verbs always leaks. People the reported page quotes about something else are only
  left out when a reporting verb is next to their name ("said Adam Gelb"). A page that repeats
  what the speaker said confirms the quote, not the content. A body the page only cites elsewhere
  (the ONS, the FBI) is a source, not the speaker of this claim, so "the ONS said ..." can still
  support. This is a conservative safeguard for one kind of dependence, not a general test of
  source independence;
- same story: the passage comes from a copy of the reported article on another site (wire
  syndication), or it is on the reported page's own site and nearly repeats the claim (a tag page
  or a headline list carrying the same story).

A page on the same site that says the thing in its own words (the GOV.UK guidance behind a GOV.UK
news item) stays independent, and so does a speaker's own publication: the FBI's release names
no one as "saying" its figures.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from civiscope_api.claim_comparison.semantic.text import words

_PLAIN_VERBS = (
    "said|says|say|told|tells|wrote|writes|tweeted|tweets|claimed|stated|argued|argues|insisted|"
    "insists|alleged|alleges|asserted|asserts|warned|warns|cautioned|cautions|quoted|announced|"
    "announces|declared|declares|explained|explains|revealed|reveals|admitted|admits|"
    "acknowledged|acknowledges|stressed|stresses|replied|replies|responded|responds"
)
# These also mean something else ("added 255,000 jobs", "posted a loss", "insurance claims",
# "Wisconsin confirms its 3rd death"), so they only count when what follows reads as reporting:
# "added that", "noted:", ", she added.".
_AMBIGUOUS_VERBS = (
    "added|adds|noted|notes|posted|posts|claims|states|confirmed|confirms|suggested|suggests|"
    "predicted|predicts"
)
_AMBIGUOUS = rf"(?:{_AMBIGUOUS_VERBS})\b(?=\s*(?:that\b|on\b|in\b|[,.:;\"“‘'—–]|$))"
_VERBS = rf"(?:{_PLAIN_VERBS})\b|{_AMBIGUOUS}"
_REPORTING = re.compile(rf"\b(?:{_VERBS})|\baccording to\b", re.I)
_NOUNS = r"(?:claim|claims|post|posts|tweet|tweets|statement|statements|remarks|comments|words)"
_TOKEN = r"[A-Z][\w’'.&-]*"
_NAME = rf"{_TOKEN}(?:\s+(?:(?:of|on|for|and|the|de|du|des|la|le|van|von)\s+)*{_TOKEN}){{0,7}}"
# "Yusuf said", "Adam Gelb, president of the council, told", "said Zia Yusuf", "according to the
# FBI", "— Zia Yusuf (@ZiaYusufUK)" (an embedded post) and "Yusuf's post".
_SPEAKER_PATTERNS = (
    re.compile(
        rf"(?<![\w’'])({_NAME})(?:,[^,.;]{{1,90}},)?\s+(?:has\s+|had\s+|have\s+)?(?:{_VERBS})"
    ),
    re.compile(
        r"\b(?:said|says|wrote|writes|tweeted|claimed|stated|added|argued|insisted|"
        rf"alleged|asserted|warned|noted|announced|explained|replied)\s+(?:by\s+)?(?:the\s+)?"
        rf"({_NAME})"
    ),
    re.compile(rf"\baccording to (?:the |a |an )?({_NAME})"),
    re.compile(rf"[—–]\s*({_NAME})\s*\(@\w+\)"),
    re.compile(rf"({_NAME})[’']s\s+(?:\w+\s+){{0,2}}{_NOUNS}\b"),
)
_SENTENCE_END = re.compile(r"(?<=[a-z0-9]{2})\.\s+")
_INSTITUTION_CONNECTORS = frozenset({"of", "on", "for", "and", "the"})
_CONNECTORS = _INSTITUTION_CONNECTORS | {"de", "du", "des", "la", "le", "van", "von"}
# Capitalized words that open sentences or titles and do not name anyone.
_GENERIC = frozenset(
    word.casefold()
    for word in (
        "The",
        "A",
        "An",
        "But",
        "And",
        "Or",
        "So",
        "Yet",
        "If",
        "As",
        "At",
        "In",
        "On",
        "Of",
        "For",
        "By",
        "To",
        "From",
        "With",
        "He",
        "She",
        "They",
        "We",
        "It",
        "I",
        "You",
        "This",
        "That",
        "These",
        "Those",
        "His",
        "Her",
        "Their",
        "Its",
        "Our",
        "Your",
        "There",
        "Here",
        "Who",
        "What",
        "When",
        "Where",
        "Why",
        "How",
        "Officials",
        "Experts",
        "Researchers",
        "Analysts",
        "Critics",
        "Data",
        "Figures",
        "Report",
        "Study",
        "Mr",
        "Mrs",
        "Ms",
        "Dr",
        "Prof",
        "Professor",
        "Sir",
        "Dame",
        "Lord",
        "Lady",
        "President",
        "Minister",
        "Secretary",
        "Chancellor",
        "Spokesperson",
        "Spokesman",
        "Spokeswoman",
        "Director",
        "Chief",
        "Executive",
        "Administrator",
        "Chair",
        "Chairman",
        "Chairwoman",
        "Commissioner",
        "Head",
        "Government",
        "Department",
        "Office",
        "Agency",
        "Bureau",
        "Council",
        "Statistics",
        "News",
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
        "Today",
        "Yesterday",
        "Last",
        "Earlier",
        "Later",
        "Read",
        "More",
        "Share",
        "Photo",
        "Picture",
        "Image",
        "Copyright",
    )
)
_INSTITUTION_WORDS = frozenset(
    {"agency", "bureau", "council", "department", "government", "news", "office", "statistics"}
)
_SPEAKER_OPENERS = (_GENERIC | _CONNECTORS) - _INSTITUTION_WORDS
# Country codes are written like acronyms but say nothing about who is speaking.
_PLACES = frozenset(["UK", "US", "USA", "EU", "UN", "GB", "NI"])
_TWO_LETTER_ACRONYM = re.compile(r"[A-Z]{2}")
# Recognized institutional abbreviations in reporting. An unfamiliar uppercase token can be a
# surname, so it follows the ordinary name rule.
_INSTITUTION_ACRONYMS = frozenset(
    {
        "CDC",
        "CSO",
        "ECDC",
        "FBI",
        "FDA",
        "ILO",
        "IMF",
        "NASA",
        "NATO",
        "NHS",
        "NOAA",
        "OBR",
        "OECD",
        "ONS",
        "UNESCO",
        "UNHCR",
        "UNICEF",
        "WHO",
    }
)
_NEAR = 70
_COPY_TRIGRAM_SHARE = 0.5
_COPY_CONTENT_SHARE = 0.8
_STORY_SHARE = 0.2
_STORY_MIN = 3
_STOP = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "at",
        "by",
        "with",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "that",
        "this",
        "these",
        "those",
        "it",
        "its",
        "their",
        "than",
        "then",
        "there",
        "which",
        "who",
        "what",
        "when",
        "where",
        "while",
        "into",
        "over",
        "under",
        "about",
        "after",
        "before",
        "during",
        "per",
        "said",
        "says",
        "say",
        "also",
        "has",
        "have",
        "had",
        "not",
        "no",
        "but",
    ]
)
_POSSESSIVE_NOUN = re.compile(rf"[’']s\s+(?:\w+\s+){{0,2}}{_NOUNS}\b", re.I)


def _keys(phrase: str) -> tuple[set[str], bool]:
    """Search keys for a speaker phrase, and whether it names an organization."""
    tokens = phrase.strip().rstrip(".,").split()
    # "On Monday the Government": drop openers and the connectors left after them.
    while (
        tokens
        and tokens[0] not in _INSTITUTION_ACRONYMS
        and tokens[0].casefold() in _SPEAKER_OPENERS
    ):
        tokens.pop(0)
    while tokens and tokens[-1].casefold() in _CONNECTORS:
        tokens.pop()
    if not tokens:
        return set(), False
    tokens[-1] = re.sub(r"[’']s$", "", tokens[-1].rstrip("’'"), flags=re.I)
    last = tokens[-1]
    keys = set(tokens) & _INSTITUTION_ACRONYMS
    # "Central Statistics Office", "Home Office": a body named without an acronym ends with an
    # institutional word, which a person's name does not.
    if keys or (
        len(tokens) > 1
        and (
            last.casefold() in _INSTITUTION_WORDS
            or any(t.casefold() in _INSTITUTION_CONNECTORS for t in tokens)
        )
    ):
        # An organization: "FBI", "NHS England", "Council on Criminal Justice". Its last word is
        # often a place or a common noun, so only the whole name and its acronyms count.
        if len(tokens) > 1:
            keys.add(" ".join(tokens))
        return keys, True
    # "BP", "GM", "the EC": two capitals are an abbreviation, too short to be read as a surname.
    if len(tokens) == 1 and _TWO_LETTER_ACRONYM.fullmatch(last) and last not in _PLACES:
        return {last}, True
    if (
        len(last) > 2
        and last.casefold() not in _GENERIC
        and last.replace(".", "").upper() not in (_PLACES | _INSTITUTION_ACRONYMS)
    ):
        keys.add(last)
    return keys, False


def reported_speakers(
    text: str, *, people_only: bool = False, whole_names: bool = False
) -> frozenset[str]:
    """Names the text quotes or reports, as they would appear in another page about it.

    With ``whole_names`` an organization named with several words is kept only under its full
    name ("NHS England", not "NHS"), so that naming it is specific enough to gate on."""
    found: set[str] = set()
    for index, pattern in enumerate(_SPEAKER_PATTERNS):
        for match in pattern.finditer(text):
            # A name can run over a sentence end ("... in June. Association of ..."): keep the
            # part next to the verb.
            parts = _SENTENCE_END.split(match.group(1))
            keys, organization = _keys(parts[0] if index in (1, 2) else parts[-1])
            if people_only and organization:
                continue
            if whole_names and organization and any(" " in key for key in keys):
                keys = {max(keys, key=len)}
            found |= keys
    return frozenset(found)


def name_mentions(key: str, passage: str) -> Iterable[re.Match[str]]:
    """Where ``passage`` names ``key`` as a whole token ("Whitfield's" and "Whitfield-led"
    count, "Whitfields" does not).

    A name is matched in any capitalisation that starts with a capital: "Whitfield",
    "WHITFIELD", "WhitField", "CENTRAL STATISTICS OFFICE". A lowercase start is read as words,
    not as the name, so "young" is not Young and "home office" is not the Home Office. A
    recognized institutional acronym or a two-letter abbreviation matches only in capitals,
    so "Who" is not the WHO and "Bp" is not BP."""
    acronym = key in _INSTITUTION_ACRONYMS or _TWO_LETTER_ACRONYM.fullmatch(key) is not None
    for match in re.finditer(rf"(?<![\w]){re.escape(key)}(?![\w])", passage, re.IGNORECASE):
        text = match.group(0)
        if text == key if acronym else text[0].isupper():
            yield match


def names_speaker(passage: str, keys: Iterable[str]) -> str | None:
    """The first of ``keys`` the passage names (see ``name_mentions``)."""
    for key in sorted(keys, key=len, reverse=True):
        if next(iter(name_mentions(key, passage)), None) is not None:
            return key
    return None


@dataclass(frozen=True)
class Speakers:
    """Who a claim comes from, in two groups that are treated differently.

    ``attributed``: named by the claim, its context or its paragraph as saying it (people by
    surname, organizations by the full name the text uses). Any passage that names one of them
    is not independent support, whatever the wording around the name. This is deliberately
    blunt: another person with the same surname is left out too.

    ``quoted``: the people the reported page quotes, and every key of the claim's own speakers
    (acronyms included). A passage is left out when it reports one of them with a reporting verb
    next to the name, so a page quoting someone about something else does not gate every
    passage that mentions them.
    """

    attributed: frozenset[str] = frozenset()
    quoted: frozenset[str] = frozenset()

    def reported_in(self, passage: str, hypothesis: str = "") -> str | None:
        attributed = self.attributed | reported_speakers(hypothesis, whole_names=True)
        quoted = self.quoted | reported_speakers(hypothesis)
        return names_speaker(passage, attributed) or attributed_speaker(passage, quoted)

    def as_json(self) -> dict:
        return {"attributed": sorted(self.attributed), "quoted": sorted(self.quoted)}

    @classmethod
    def from_json(cls, data: dict | list | None) -> "Speakers":
        if not data:
            return cls()
        if isinstance(data, list):  # traces written before the two groups were split
            return cls(quoted=frozenset(data))
        return cls(frozenset(data.get("attributed", ())), frozenset(data.get("quoted", ())))


def attributed_speaker(passage: str, speakers: Iterable[str]) -> str | None:
    """The speaker this passage reports as saying something, if it is one of ``speakers``."""
    for key in sorted(speakers, key=len, reverse=True):
        for match in name_mentions(key, passage):
            around = passage[max(0, match.start() - _NEAR) : match.end() + _NEAR]
            if _REPORTING.search(around) or _POSSESSIVE_NOUN.match(passage, match.end()):
                return key
    return None


def publisher(url: str) -> str:
    """The registrable part of a host: abc7.com, fullfact.org, bbc.co.uk, gov.uk."""
    host = (urlsplit(url).hostname or "").casefold().removeprefix("www.")
    labels = host.split(".")
    if (
        len(labels) >= 3
        and len(labels[-1]) == 2
        and labels[-2]
        in {
            "co",
            "com",
            "org",
            "gov",
            "ac",
            "net",
            "edu",
            "govt",
            "nhs",
            "police",
            "ltd",
            "plc",
            "sch",
        }
    ):
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _trigrams(tokens: list[str]) -> set[tuple[str, ...]]:
    return set(zip(tokens, tokens[1:], tokens[2:], strict=False))


def near_copy(claim: str, passage: str) -> bool:
    """Half of the claim's three-word sequences and 80% of its content words are in the passage."""
    claim_words = words(claim)
    grams = _trigrams(claim_words)
    if len(grams) < 3:
        return False
    passage_words = words(passage)
    share = len(grams & _trigrams(passage_words)) / len(grams)
    content = {w for w in claim_words if w not in _STOP and (len(w) > 3 or w.isdigit())}
    contained = len(content & set(passage_words)) / len(content) if content else 0.0
    return share >= _COPY_TRIGRAM_SHARE and contained >= _COPY_CONTENT_SHARE


def copied_sentences(sentences: list[str], text: str) -> int:
    """How many of the reported page's sentences appear, word for word, in ``text``."""
    tokens = words(text)
    joined = f" {' '.join(tokens)} "
    grams = _trigrams(tokens)
    copied = 0
    for sentence in sentences:
        own = words(sentence)
        if len(own) < 6:
            continue
        if f" {' '.join(own)} " in joined:
            copied += 1
            continue
        mine = _trigrams(own)
        if mine and len(mine & grams) / len(mine) >= 0.8:
            copied += 1
    return copied


def same_story(sentences: list[str], text: str) -> bool:
    """The text carries the reported article itself: at least a fifth of its sentences (and
    three or more) word for word, as a syndicated copy does."""
    usable = [s for s in sentences if len(words(s)) >= 6]
    if not usable:
        return False
    needed = max(_STORY_MIN, math.ceil(_STORY_SHARE * len(usable)))
    return copied_sentences(usable, text) >= needed
