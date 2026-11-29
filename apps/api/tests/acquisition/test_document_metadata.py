"""The document side-car: canonical URL, duplicates, languages, dates with confidence, and the
opt-in v2 main-content extraction. The reference pages are licensed captures (``captured/``) and
hand-written copies of the structure of real pages (``structural/``)."""

import asyncio
from datetime import date

import pytest
from acq_support import NOW, SEED, A, Site, collect_once, default_routes, page, policy
from acq_support import request as build_request
from challenge_pages import captured, structural
from pydantic import ValidationError

from civiscope_api.acquisition import AcquisitionOptions, FeedSource, collect
from civiscope_api.acquisition.declarations import date_confidence, normalise_language
from civiscope_api.acquisition.extract import (
    EXTRACTION_METHOD,
    EXTRACTION_METHOD_V2,
    document_charset,
    extract_html,
)
from civiscope_api.contracts import (
    DateConfidence,
    DateKind,
    DocumentMetadata,
    InvestigationRunResult,
    PageSpan,
    RelationshipType,
    artifact_version_id_for,
)

NEWS = "https://www.ministere.example/actualites/guichet-unique-usagers"
SERVICE_PUBLIC = "https://www.service-public.gouv.fr/particuliers/actualites/A17882"
REPORT = "https://www.gouvernement.example/comptes-rendus/2026-11-25"
GOVUK = "https://www.gov.uk/government/news/temporary-disruption-to-some-dwp-online-services"
ARTICLE_EN = "https://observatoire.example/en/blocking-automated-collection"
ARTICLE_FR = "https://observatoire.example/bloquer-la-collecte-automatisee"
STRUCTURAL = {
    "news-share-bar-fr.html",
    "report-hidden-copy-fr.html",
    "article-collection-en.html",
    "article-collection-fr.html",
}
UTF8 = "text/html; charset=utf-8"


def extracted(name: str, url: str, **options):
    body = structural(name) if name in STRUCTURAL else captured(name)
    return extract_html(body, base_url=url, content_type=UTF8, **options)


def confidence(document):
    return date_confidence(document.declared_published_at, document.declarations.date_candidates)


def candidates(document, source_field: str):
    return [c for c in document.declarations.date_candidates if c.source_field == source_field]


# --- dates on reference pages ------------------------------------------------------------------


def test_a_confirmed_date_is_high_confidence_with_its_update_kept_apart() -> None:
    document = extracted("news-share-bar-fr.html", NEWS)
    assert document.declared_published_at.source_field == "meta:article:published_time"
    level, notes = confidence(document)
    assert level is DateConfidence.HIGH and notes == ()
    [visible] = candidates(document, "text:publié le")
    assert visible.calendar_date == date(2026, 11, 10) and visible.parsed is None
    [updated] = candidates(document, "text:mis à jour le")
    assert updated.kind is DateKind.MODIFIED and updated.calendar_date == date(2026, 11, 12)


def test_a_midnight_offset_that_changes_the_day_in_utc_is_noted() -> None:
    # service-public declares 2026-11-24T00:00:00+02:00: the 24th as written, the 23rd in UTC.
    document = extracted("service-public-actualite.html", SERVICE_PUBLIC)
    level, notes = confidence(document)
    assert document.declared_published_at.parsed.date() == date(2026, 11, 23)
    assert level is DateConfidence.HIGH  # the visible "Publié le 24 novembre 2026" agrees
    assert any("2026-11-24 where it was written and 2026-11-23 in UTC" in n for n in notes)


def test_later_dates_of_related_items_do_not_count_as_disagreement() -> None:
    document = extracted("service-public-actualite.html", SERVICE_PUBLIC)
    assert len(candidates(document, "text:publié le")) == 1
    _, notes = confidence(document)
    assert not any(" says " in note for note in notes)


@pytest.mark.parametrize(
    ("name", "url", "field"),
    [
        ("report-hidden-copy-fr.html", REPORT, "meta:og:article:published_time"),
        ("govuk-news-short.html", GOVUK, "json-ld:datePublished"),
    ],
)
def test_structured_dates_confirmed_by_another_field_are_high(name, url, field) -> None:
    document = extracted(name, url)
    assert document.declared_published_at.source_field == field
    assert confidence(document)[0] is DateConfidence.HIGH


def test_a_page_with_only_a_visible_date_has_a_candidate_but_no_declared_date() -> None:
    document = extracted("article-collection-en.html", ARTICLE_EN)
    assert document.declared_published_at is None
    assert confidence(document) == (None, ())
    [byline] = candidates(document, "text:date")
    assert byline.calendar_date == date(2026, 6, 2)


def test_disagreeing_fields_make_the_date_low_confidence() -> None:
    body = page(
        "Notice",
        "<p>Publié le 3 mars 2026</p><p>Texte.</p>",
        head='<meta property="article:published_time" content="2026-11-12T07:00:00+01:00">',
    )
    document = extract_html(body.encode(), base_url=SEED, content_type=UTF8)
    level, notes = confidence(document)
    assert level is DateConfidence.LOW
    assert notes == (
        "meta:article:published_time says 2026-11-12 but text:publié le says 2026-03-03",
    )


def test_a_date_without_a_time_is_low_confidence_unless_confirmed() -> None:
    alone = page("Notice", "<p>Text.</p>", head='<meta name="date" content="2026-11-10">')
    confirmed = page(
        "Notice",
        "<p>Published 10 November 2026</p>",
        head='<meta name="date" content="2026-11-10">',
    )
    assert confidence(extract_html(alone.encode(), base_url=SEED))[0] is DateConfidence.LOW
    assert confidence(extract_html(confirmed.encode(), base_url=SEED))[0] is DateConfidence.HIGH


# --- languages and canonical -------------------------------------------------------------------


def test_languages_and_translations_are_recorded_with_their_source() -> None:
    document = extract_html(
        captured("service-public-actualite.html"),
        base_url=SERVICE_PUBLIC,
        content_type=UTF8,
        content_language="fr-FR",
    )
    declared = document.declarations
    assert declared.language_evidence[0] == ("fr", "html:lang")
    assert ("fr-fr", "http:content-language") in declared.language_evidence
    assert ("en", f"{SERVICE_PUBLIC}?lang=en") in declared.alternates
    assert declared.canonical_url == SERVICE_PUBLIC


def test_the_french_and_english_versions_point_at_each_other() -> None:
    english = extracted("article-collection-en.html", ARTICLE_EN).declarations
    french = extracted("article-collection-fr.html", ARTICLE_FR).declarations
    assert ("fr", ARTICLE_FR) in english.alternates and ("en", ARTICLE_EN) in french.alternates
    assert english.language_evidence[0][0] == "en" and french.language_evidence[0][0] == "fr"


def test_conflicting_language_declarations_are_noted() -> None:
    body = '<html lang="fr"><head><meta property="og:locale" content="en_GB"></head><body>x</body>'
    notes = extract_html(body.encode(), base_url=SEED).declarations.notes
    assert notes == (
        "the page declares more than one language: html:lang fr, meta:og:locale en-gb",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("fr", "fr"),
        ("FR-fr", "fr-fr"),
        ("en_GB", "en-gb"),
        ("x-default", "x-default"),
        ("français", None),
        ("", None),
        ("e", None),
    ],
)
def test_language_tags_are_normalised_or_refused(raw, expected) -> None:
    assert normalise_language(raw) == expected


# --- encodings ---------------------------------------------------------------------------------


def test_a_late_meta_charset_is_found_without_a_header() -> None:
    # service-public declares UTF-8 3 KB into its head: the parser alone read it as Latin-1.
    body = captured("service-public-actualite.html")
    assert document_charset(body, "text/html") == "utf-8"
    assert extract_html(body, base_url=SERVICE_PUBLIC).title == "Ce qui change en décembre 2026"


def test_undeclared_encodings_are_read_correctly() -> None:
    text = "<html><body><p>Arrêté préfectoral du 3 décembre</p></body></html>"
    padding = "<!--" + "x" * 3000 + "-->"
    cp1252 = f'<html><head>{padding}<meta charset="windows-1252"></head>{text[6:]}'
    assert "Arrêté préfectoral" in extract_html(text.encode("utf-8"), base_url=SEED).text
    assert "Arrêté préfectoral" in extract_html(text.encode("cp1252"), base_url=SEED).text
    assert "Arrêté préfectoral" in extract_html(cp1252.encode("cp1252"), base_url=SEED).text


# --- v2 main content ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "url", "chrome", "kept"),
    [
        (
            "news-share-bar-fr.html",
            NEWS,
            ["Partager la page", "Haut de page", "Typologie de contenus"],
            "Ouverture d'un guichet unique pour les usagers",
        ),
        (
            "service-public-actualite.html",
            SERVICE_PUBLIC,
            ["Partager la page", "Lien copié"],
            "Publié le 24 novembre 2026",
        ),
        ("govuk-news-short.html", GOVUK, ["Share this page"], "DWP online services are"),
    ],
)
def test_v2_leaves_out_share_bars_and_hidden_labels(name, url, chrome, kept) -> None:
    v1 = extracted(name, url)
    v2 = extracted(name, url, method=EXTRACTION_METHOD_V2)
    for text in chrome:
        assert text in v1.text and text not in v2.text
    assert kept in v2.text
    assert v2.title == v1.title and v2.declared_published_at == v1.declared_published_at


def test_v2_drops_a_hidden_copy_of_the_article() -> None:
    # Like the page it copies, the report carries a full second copy in an aria-hidden modal.
    needle = "M. Paul Exemple"
    v1 = extracted("report-hidden-copy-fr.html", REPORT)
    v2 = extracted("report-hidden-copy-fr.html", REPORT, method=EXTRACTION_METHOD_V2)
    assert v1.text.count(needle) == 2 and v2.text.count(needle) == 1


@pytest.mark.parametrize(
    ("name", "url"),
    [("article-collection-en.html", ARTICLE_EN), ("govuk-speech.html", "https://www.gov.uk/x")],
)
def test_v2_keeps_pages_without_chrome_unchanged(name, url) -> None:
    assert extracted(name, url).text == extracted(name, url, method=EXTRACTION_METHOD_V2).text


def test_v2_does_not_drop_responsive_or_label_hidden_classes() -> None:
    body = (
        "<html><body><main><p class='hidden-xs'>Shown on large screens.</p>"
        "<div class='field--label-hidden'>The field value.</div></main></body></html>"
    )
    text = extract_html(body.encode(), base_url=SEED, method=EXTRACTION_METHOD_V2).text
    assert "Shown on large screens." in text and "The field value." in text


# --- the side-car in a run ---------------------------------------------------------------------


def run(routes, source=None, options=None, **budget):
    async def scenario():
        site = Site(routes)
        async with site.serve():
            chosen = source or policy()
            result = await collect(
                build_request(SEED, chosen, **budget),
                sources={chosen.policy_id: FeedSource(chosen)},
                boundary=site.boundary(),
                now=lambda: NOW,
                options=options,
            )
            return result, site

    return asyncio.run(scenario())


def test_every_stored_document_has_its_side_car() -> None:
    result, _ = collect_once()
    for artifact in result.artifacts:
        entry = result.document_metadata_for(artifact)
        assert entry is not None and entry.content_digest == artifact.content_digest
        # The side-car never changes what an artifact is.
        assert artifact.extraction == EXTRACTION_METHOD
        assert artifact.version_id == artifact_version_id_for(
            artifact.artifact_id, artifact.text_digest, EXTRACTION_METHOD
        )
    by_url = {a.source_url: result.document_metadata_for(a) for a in result.artifacts}
    assert by_url[SEED].published_confidence is DateConfidence.MEDIUM
    # JSON-LD and the feed's pubDate agree on the day.
    assert by_url[f"{A}/news/water-test-results"].published_confidence is DateConfidence.HIGH
    assert by_url[f"{A}/news/test-method"].published_confidence is DateConfidence.LOW
    assert by_url[SEED].language == "en"


def test_the_side_car_survives_storage_as_json() -> None:
    result, _ = collect_once()
    again = InvestigationRunResult.model_validate(result.model_dump(mode="json"))
    assert again.document_metadata == result.document_metadata


def test_a_canonical_url_is_not_fetched_again() -> None:
    routes = {
        f"{A}/robots.txt": (200, {"Content-Type": "text/plain"}, "User-agent: *\n"),
        SEED: page("Water notice", "<p><a href='/news/print'>Printable version</a></p>"),
        f"{A}/news/print": page(
            "Water notice (print)",
            "<p>Tap water is safe. <a href='/news/statement'>Statement</a></p>",
            head='<link rel="canonical" href="/news/statement">',
        ),
        f"{A}/news/statement": page("Statement", "<p>Tap water is safe.</p>"),
    }
    result, site = run(routes, source=policy(discovery_endpoints=()))
    assert "/news/statement" not in site.paths()
    printed = next(a for a in result.artifacts if a.source_url == f"{A}/news/print")
    assert result.document_metadata_for(printed).canonical_url == f"{A}/news/statement"


def test_one_document_at_two_urls_of_a_host_is_a_duplicate_not_shared_text() -> None:
    body = page("Council statement", f"<p>{'The council confirms the water tests. ' * 4}</p>")
    routes = {
        f"{A}/robots.txt": (200, {"Content-Type": "text/plain"}, "User-agent: *\n"),
        SEED: page(
            "Water notice",
            "<p><a href='/news/statement'>Statement</a> "
            "<a href='/news/statement-copy'>Copy</a></p>",
        ),
        f"{A}/news/statement": body,
        f"{A}/news/statement-copy": body,
    }
    result, _ = run(routes, source=policy(discovery_endpoints=()))
    pair = [a for a in result.artifacts if "statement" in a.source_url]
    assert len(pair) == 2
    entries = [result.document_metadata_for(a) for a in pair]
    assert sorted(e.duplicate_of is not None for e in entries) == [False, True]
    ids = {a.version_id for a in pair}
    assert not [
        r
        for r in result.relationships
        if r.relationship_type is RelationshipType.SHARED_TEXT
        and {r.source_version_id, r.target_version_id} == ids
    ]


def test_identical_text_on_two_hosts_is_still_shared_text() -> None:
    result, _ = collect_once(default_routes())
    assert any(r.relationship_type is RelationshipType.SHARED_TEXT for r in result.relationships)


def test_v2_is_used_only_when_a_profile_asks_for_it() -> None:
    v1, _ = run(default_routes(), max_depth=0)
    v2, _ = run(
        default_routes(), options=AcquisitionOptions(html_method=EXTRACTION_METHOD_V2), max_depth=0
    )
    assert v1.artifacts[0].extraction == EXTRACTION_METHOD
    assert v2.artifacts[0].extraction == EXTRACTION_METHOD_V2
    assert v1.artifacts[0].version_id != v2.artifacts[0].version_id


# --- contract checks ---------------------------------------------------------------------------


def side_car(result, **changes):
    artifact = result.artifacts[0]
    values = {"version_id": artifact.version_id, "content_digest": artifact.content_digest}
    values.update(changes)
    return DocumentMetadata(**values)


def test_side_car_entries_must_match_the_run() -> None:
    result, _ = collect_once(max_depth=0)
    dump = result.model_dump()
    with pytest.raises(ValidationError, match="unknown artifact version"):
        InvestigationRunResult(
            **{**dump, "document_metadata": (side_car(result, version_id="av-x"),)}
        )
    entry = side_car(result)
    with pytest.raises(ValidationError, match="unique per artifact"):
        InvestigationRunResult(**{**dump, "document_metadata": (entry, entry)})
    too_long = side_car(result, pages=(PageSpan(page_number=1, start=0, end=10**6),))
    with pytest.raises(ValidationError, match="runs past the artifact text"):
        InvestigationRunResult(**{**dump, "document_metadata": (too_long,)})


def test_page_spans_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="must not overlap"):
        DocumentMetadata(
            version_id="av-1",
            content_digest="sha256:" + "0" * 64,
            pages=(
                PageSpan(page_number=1, start=0, end=10),
                PageSpan(page_number=2, start=5, end=20),
            ),
        )


# --- hostile declarations ----------------------------------------------------------------------


def test_hostile_declarations_are_bounded_and_cannot_end_the_run() -> None:
    long_url = f"{A}/news/" + "a" * 5000
    head = (
        f'<link rel="canonical" href="{long_url}">'
        + "".join(
            f'<link rel="alternate" hreflang="en-x{n}" href="/news/t{n}">' for n in range(200)
        )
        + "".join(f'<meta name="language" content="fr-x{n}">' for n in range(50))
        + "".join(
            f'<meta property="article:modified_time" content="2026-11-{n % 28 + 1:02d}">'
            for n in range(500)
        )
    )
    routes = default_routes()
    routes[SEED] = page("Water notice", "<p>Tap water is safe.</p>", head=head)
    result, _ = collect_once(routes, max_depth=0)
    entry = result.document_metadata_for(result.artifacts[0])
    assert entry.canonical_url is None  # too long for the contract: dropped, not fatal
    assert len(entry.alternates) == 50
    assert len(entry.language_evidence) == 10
    assert len(entry.date_candidates) == 20


def test_a_side_car_that_cannot_be_built_leaves_a_note(monkeypatch) -> None:
    from civiscope_api.acquisition import collector

    def broken(*_args):
        raise ValueError("synthetic")

    monkeypatch.setattr(collector._Run, "_declared_metadata", broken)
    result, _ = collect_once(max_depth=0)
    entry = result.document_metadata_for(result.artifacts[0])
    assert entry.notes == ("declarations could not be recorded: ValueError",)
    assert result.artifacts  # the document itself is still stored
