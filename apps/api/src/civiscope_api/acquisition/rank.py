"""Deterministic candidate ranking by vocabulary shared with the seed.

A ranking aid for spending a small fetch budget. The score is not a finding and is never shown as
agreement or relatedness between documents.
"""

import re
from collections import Counter
from urllib.parse import unquote, urlsplit

_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_STOPWORD_TEXT = """
    the and for that with this from have has had are was were will been not but its their they
    you your our about into over under than then them there here which what when where who whom
    how why also more most some such only other new news said says can may one two would could
    should after before between during
    les des une que qui dans pour par sur avec est sont ont été pas plus cette ces aux leur leurs
    nous vous ils elles mais donc comme tout tous être avoir fait aussi entre depuis selon
    http https www html htm php index page
"""
_STOPWORDS = frozenset(_STOPWORD_TEXT.split())
SEED_TERM_LIMIT = 60
MIN_DISCOVERY_RELEVANCE = 0.2


def terms(text: str) -> list[str]:
    return [w for w in (m.casefold() for m in _WORD.findall(text)) if w not in _STOPWORDS]


def seed_vocabulary(title: str | None, text: str) -> frozenset[str]:
    """Title terms plus the most frequent body terms of the seed."""
    frequent = Counter(terms(text)).most_common(SEED_TERM_LIMIT)
    return frozenset(terms(title or "")) | frozenset(term for term, _ in frequent)


def url_words(url: str) -> str:
    path = unquote(urlsplit(url).path)
    return re.sub(r"[-_/.+]+", " ", path)


def relevance(vocabulary: frozenset[str], hint: str) -> float:
    """Share of the hint's distinct terms that also occur in the seed vocabulary, in [0, 1]."""
    hint_terms = set(terms(hint))
    if not hint_terms:
        return 0.0
    return round(len(hint_terms & vocabulary) / len(hint_terms), 4)
