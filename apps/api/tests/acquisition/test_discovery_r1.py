"""Focused tests for R1 question-conditioned web discovery and source selection."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from acq_support import page, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.question_focus import QueryFocus, navigation
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.web_search import (
    PublicSearchSource,
    question_queries,
)
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    FetchStatus,
    MethodRef,
    OriginRule,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
)
from civiscope_api.contracts.common import sha256_digest, text_digest


def _seed(url: str, title: str, text: str, *, language: str = "en") -> ArtifactVersion:
    method = MethodRef(name="html-test", version="1")
    aid = artifact_id_for(url)
    digest = text_digest(text)
    return ArtifactVersion(
        artifact_id=aid,
        version_id=artifact_version_id_for(aid, digest, method),
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-r1",
            requested_url=url,
            collected_at=datetime(2026, 12, 4, tzinfo=UTC),
            connector=ConnectorKind.PUBLIC,
            source_policy=SourcePolicyRef(policy_id="public-link-demo", version="2-search"),
            discovery_method=DiscoveryMethod.SEED,
        ),
        title=title,
        language=language,
        text=text,
        passages=(Passage(passage_id="p0000", start=0, end=len(text)),),
        extraction=method,
        content_digest=sha256_digest(text.encode()),
        text_digest=digest,
    )


def test_privacy_closed_vocabulary_never_forwards_raw_question_words():
    seed = _seed(
        "https://tradingeconomics.com/euro-area/inflation-cpi/news/498109",
        "Eurozone Inflation Eases to 2.1% in October 2025",
        "Annual inflation in the Euro Area eased to 2.1% in October 2025.",
        language="en",
    )
    raw_question = (
        "How much was Spain's annual inflation in October 2025? "
        "Private note: Alice Durand, 12 Rue Secret, +33612345678, ref-99482."
    )
    focus = QueryFocus.from_question(raw_question)
    arg = focus.argument()
    assert QueryFocus.from_argument(arg) == focus
    queries = question_queries(seed, focus)
    combined = " ".join((arg, *queries))
    for leaked in ("Alice", "Durand", "Secret", "33612345678", "99482"):
        assert leaked not in combined
    assert "Spain" in queries[0]
    assert "Espagne" in queries[1]
    with pytest.raises(ValueError, match="invalid question focus"):
        QueryFocus.from_argument("1,en,region:atlantis")
    with pytest.raises(ValueError, match="invalid question focus"):
        QueryFocus.from_argument("1,fr,AliceDurand")


def test_french_question_with_english_loanword_detects_french_and_feminine_role():
    question = (
        "Qui a remporté le prix de la meilleure gardienne aux The Best FIFA Football Awards 2025 ?"
    )
    focus = QueryFocus.from_question(question)
    assert focus.language == "fr"
    assert {"winner", "goalkeeper", "women"} <= focus.cues


def test_entity_anchors_preserve_named_subject_past_leading_filler():
    seed = _seed(
        "https://www.sortiraparis.com/actualites/a-paris/articles/349405-louvre",
        "9 mois après le cambriolage, le Musée du Louvre rouvre la galerie d'Apollon",
        "Neuf mois après le cambriolage d'octobre 2025 au Musée du Louvre.",
        language="fr",
    )
    focus = QueryFocus.from_question(
        "When did the Louvre museum reopen to visitors after the October 2025 heist?"
    )
    queries = question_queries(seed, focus)
    assert len(queries) == 2
    assert "Louvre" in queries[0]
    assert "réouverture" in queries[0]
    assert "Louvre" in queries[1]
    assert "reopening" in queries[1]


def test_new_domain_queries_cover_unemployment_food_and_emissions():
    insee = _seed(
        "https://www.lemonde.fr/economie/article/2025/11/14/conjoncture.html",
        "Économie française en 2025 : inflation modérée et tensions sur l'emploi",
        "En France, l'automne 2025 est marqué par des tensions sur le marché du travail.",
        language="fr",
    )
    unemp_queries = question_queries(
        insee,
        QueryFocus.from_question(
            "What was France's unemployment rate in the third quarter of 2025?"
        ),
    )
    assert any("chômage" in q and "France" in q for q in unemp_queries)
    assert any("unemployment" in q and "France" in q for q in unemp_queries)

    eu = _seed(
        "https://www.theguardian.com/environment/2025/05/10/eu-climate-targets-debate-2030",
        "EU member states debate 2030 greenhouse gas emissions reduction pathway",
        "European Union ministers reviewed the binding 2030 target.",
        language="en",
    )
    eu_queries = question_queries(
        eu,
        QueryFocus.from_question(
            "Quel est l'objectif officiel de réduction des émissions de l'UE pour 2030 ?"
        ),
    )
    assert any("2030" in q and "émissions" in q for q in eu_queries)
    assert any("2030" in q and "emissions" in q for q in eu_queries)


def test_navigation_filters_nested_tags_and_archives_but_keeps_articles():
    assert navigation("https://fr.hespress.com/tag/caf-awards")
    assert navigation("https://www.sortiraparis.com/articles/tag/ile-de-france")
    assert navigation("https://www.lemonde.fr/economie/rubrique/emploi")
    assert navigation("https://www.lemonde.fr/auteur/jean-dupont")
    assert navigation("https://www.bbc.com/news/topics/cmj34zmwm1zt")
    assert navigation("https://example.org/news/page/2")
    assert not navigation("https://www.europarl.europa.eu/topics/fr/article/eu-emissions-2030")
    assert not navigation("https://www.louvre.fr/en/press-releases/reopening-october-2025")


def test_cross_language_primary_and_blocked_primary_fallback(monkeypatch):
    seed_url = "https://www.thescore.com/news/3429151"
    fifa_1 = "https://www.fifa.com/en/the-best-fifa-football-awards/2025/articles/all-winners"
    fifa_2 = "https://www.fifa.com/fr/the-best-fifa-football-awards/2025/articles/laureats"
    bbc = "https://www.bbc.com/sport/football/articles/the-best-fifa-2025-women-goalkeeper-hampton"
    lequipe = "https://www.lequipe.fr/Football/Actualites/the-best-fifa-2025-hannah-hampton-gardienne/1529"
    wrong_gender = "https://www.espn.com/soccer/story/the-best-fifa-2025-donnarumma-mens-goalkeeper"
    wrong_year = "https://www.footballtransfers.com/en/2024/10/the-best-fifa-2024-women-goalkeeper"

    class StaticProvider:
        name = "static"
        endpoint = "https://search.example.test/v1"

        def origin_rule(self) -> OriginRule:
            return OriginRule(scheme="https", host="search.example.test", path_prefixes=("/v1",))

        async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
            return [
                Candidate(
                    fifa_1,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2025 women's goalkeeper winners Hannah Hampton",
                ),
                Candidate(
                    fifa_2,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2025 lauréats meilleure gardienne féminine Hannah Hampton",
                ),
                Candidate(
                    wrong_gender,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2025 men's goalkeeper winner Donnarumma",
                ),
                Candidate(
                    wrong_year,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2024 women's goalkeeper winner Alyssa Naeher",
                ),
                Candidate(
                    bbc,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2025: Hannah Hampton wins women's goalkeeper prize",
                ),
                Candidate(
                    lequipe,
                    DiscoveryMethod.SEARCH_INDEX,
                    self.endpoint,
                    "The Best FIFA 2025 : Hannah Hampton élue meilleure gardienne féminine",
                ),
            ]

    routes = {
        seed_url: page(
            "The Best FIFA Awards: Dembele, Bonmati collect top prizes",
            "<p>Top player prizes at The Best FIFA Football Awards 2025.</p>"
            '<p><a href="https://www.thescore.com/tag/fifa">FIFA tag</a></p>',
        ),
        bbc: page("BBC FIFA 2025", "<p>Hannah Hampton won women's goalkeeper 2025.</p>"),
        lequipe: page("L'Equipe FIFA 2025", "<p>Hannah Hampton meilleure gardienne 2025.</p>"),
    }

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path == "/robots.txt":
            if url.startswith("https://www.fifa.com/"):
                body = b"User-agent: *\nDisallow: /\n"
                return FetchOutcome(
                    FetchStatus.FETCHED,
                    url,
                    final_url=url,
                    http_status=200,
                    content_type="text/plain",
                    body=body,
                    requests_made=1,
                    bytes_received=len(body),
                )
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url].encode("utf-8")
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    focus = QueryFocus.from_question(
        "Qui a remporté le prix de la meilleure gardienne aux The Best FIFA Football Awards 2025 ?"
    )
    adapter = PublicSearchSource.for_seed_with_search(
        seed_url, (StaticProvider(),), max_queries=2, question_focus=focus
    )
    run = asyncio.run(
        collect(
            request(
                seed_url, adapter.policy, max_page_fetches=5, max_depth=2, max_discovery_requests=2
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    fetched = [a.source_url for a in run.artifacts]
    assert bbc in fetched
    assert lequipe in fetched
    assert wrong_gender not in fetched
    assert wrong_year not in fetched
    assert "https://www.thescore.com/tag/fifa" not in fetched


def test_disabled_question_focus_preserves_baseline_links_only(monkeypatch):
    seed_url = "https://fr.hespress.com/498924-caf-awards.html"
    tag_url = "https://fr.hespress.com/tag/caf-awards"
    routes = {
        seed_url: page(
            "CAF Awards AS FAR",
            f'<p>CAF Awards <a href="{tag_url}">CAF Awards</a></p>',
        ),
        tag_url: page("CAF Awards tag", "<p>Tag archive.</p>"),
    }

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path == "/robots.txt":
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url].encode("utf-8")
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    # Without question_focus, links-only path stays unchanged from baseline 4ac0b1f.
    adapter = PublicLinkSource.for_seed(seed_url)
    run = asyncio.run(
        collect(
            request(
                seed_url, adapter.policy, max_page_fetches=5, max_depth=1, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert [a.source_url for a in run.artifacts] == [seed_url, tag_url]


def test_mixed_version_wire_compatibility():
    # V1-only question emits version 1 (accepted by both old and new collectors).
    v1_focus = QueryFocus.from_question("Who won the men's club award?")
    v1_arg = v1_focus.argument()
    assert v1_arg.startswith("1,en,")
    assert QueryFocus.from_argument(v1_arg) == v1_focus

    # New region/domain cues emit version 2 by default so old collectors fail closed cleanly.
    v2_focus = QueryFocus.from_question("How much was Spain's annual inflation in October 2025?")
    v2_arg = v2_focus.argument()
    assert v2_arg.startswith("2,en,")
    assert "region:spain" in v2_arg
    assert QueryFocus.from_argument(v2_arg) == v2_focus

    # Explicit v1 downgrade drops v2-only codes so a gateway stays compatible with old collectors.
    downgraded = v2_focus.argument(max_version=1)
    assert downgraded.startswith("1,en,")
    assert "region:spain" not in downgraded
    assert QueryFocus.from_argument(downgraded).cues <= v2_focus.cues

    # New codes masquerading under version 1 must be rejected.
    with pytest.raises(ValueError, match="invalid question focus"):
        QueryFocus.from_argument("1,en,cpi,region:spain")
    with pytest.raises(ValueError, match="invalid question focus"):
        QueryFocus.from_argument("3,en,cpi")


def test_adversarial_geo_date_and_ambiguous_entities():
    seed = _seed(
        "https://tradingeconomics.com/euro-area/inflation-cpi/news/498109",
        "Eurozone Inflation Eases to 2.1% in October 2025",
        "Annual inflation in the Euro Area eased to 2.1% in October 2025.",
        language="en",
    )
    focus = QueryFocus.from_question("How much was Spain's annual inflation rate in October 2025?")
    from civiscope_api.acquisition.rank import seed_vocabulary

    class DummyProvider:
        name = "dummy"
        endpoint = "https://search.example.test/v1"

        def origin_rule(self) -> OriginRule:
            return OriginRule(scheme="https", host="search.example.test", path_prefixes=("/v1",))

        async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
            return []

    adapter = PublicSearchSource.for_seed_with_search(
        seed.source_url, (DummyProvider(),), max_queries=2, question_focus=focus
    )
    adapter.queries_executed.extend(
        ["october Spain CPI 2025 annual", "octobre Espagne IPC 2025 annuel"]
    )
    vocab = seed_vocabulary(seed.title, seed.text)

    # 1. Relevant ine.es source whose snippet omits "Spain" and mentions "Euro Area" in comparison.
    ine_omits_country = Candidate(
        "https://www.ine.es/en/prensa/ipc_2025_10_en.htm",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Annual CPI rose to 3.2% in October 2025, above the Euro Area average of 2.1%.",
    )
    # 2. Misleading snippet footer ("Copyright 2025") on a /2024/ URL.
    misleading_date = Candidate(
        "https://www.reuters.com/markets/europe/2024/10/spain-annual-cpi-2024/",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Spain annual CPI inflation stood at 1.8% in October 2024. Copyright 2025 Reuters.",
    )
    # 3. Relevant 2025 article mentioning 2024 only as prior-year comparison.
    valid_comparison = Candidate(
        "https://www.reuters.com/markets/europe/2025/11/spain-annual-cpi-october-2025/",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Spain annual CPI inflation reached 3.2% in October 2025, up from 1.8% in October 2024.",
    )
    # 4. Wrong country (Turkey) in snippet.
    wrong_country = Candidate(
        "https://ekonomi.isbank.com.tr/en/reports/inflation-report-october-2025",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Turkey annual CPI inflation report for October 2025.",
    )

    admitted = adapter.admit_search_candidates(
        [misleading_date, wrong_country, ine_omits_country, valid_comparison],
        vocab,
        {seed.source_url},
        seed,
    )
    admitted_urls = [url for url, _ in admitted]
    assert ine_omits_country.url in admitted_urls
    assert valid_comparison.url in admitted_urls
    assert misleading_date.url not in admitted_urls
    assert wrong_country.url not in admitted_urls

    # 5. Ambiguous acronym CAF: cafonline.com (football) must outrank caf.fr (French welfare).
    caf_seed = _seed(
        "https://fr.hespress.com/498924-caf-awards.html",
        "CAF Awards: l'AS FAR est le meilleur club féminin de l'année",
        "Lors des CAF Awards 2026, l'AS FAR a été sacrée meilleur club féminin.",
        language="fr",
    )
    caf_focus = QueryFocus.from_question("wether the masculine team win")
    caf_adapter = PublicSearchSource.for_seed_with_search(
        caf_seed.source_url, (DummyProvider(),), max_queries=2, question_focus=caf_focus
    )
    caf_adapter.queries_executed.extend(
        ["CAF Awards 2026 lauréats club masculin", "CAF Awards 2026 winners men club"]
    )
    caf_vocab = seed_vocabulary(caf_seed.title, caf_seed.text)
    football_caf = Candidate(
        "https://www.cafonline.com/caf-awards/news/caf-awards-2026-winners/",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "CAF Awards 2026 winners: Mamelodi Sundowns named Men's Club of the Year.",
    )
    welfare_caf = Candidate(
        "https://www.caf.fr/allocataires/actualites/2026/aides-logement",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "CAF 2026 : barème des allocations familiales et aides au logement en France.",
    )
    caf_admitted = [
        url
        for url, _ in caf_adapter.admit_search_candidates(
            [welfare_caf, football_caf], caf_vocab, {caf_seed.source_url}, caf_seed
        )
    ]
    assert caf_admitted[0] == football_caf.url
    assert welfare_caf.url not in caf_admitted


def test_url_publication_date_distinguished_from_future_event_year():
    from civiscope_api.acquisition.rank import seed_vocabulary

    seed = _seed(
        "https://www.alpes-presse.civiscope-demo.org/transport/chantier-lyon-turin-2025",
        "Chantier ferroviaire Lyon-Turin : point d'étape sur le tunnel en 2025",
        "Les travaux du tunnel de base de la ligne ferroviaire Lyon-Turin avancent en 2025.",
        language="fr",
    )
    focus = QueryFocus.from_question("When is the Lyon-Turin rail tunnel scheduled to open?")

    class DummyProvider:
        name = "dummy"
        endpoint = "https://search.example.test/v1"

        def origin_rule(self) -> OriginRule:
            return OriginRule(scheme="https", host="search.example.test", path_prefixes=("/v1",))

        async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
            return []

    adapter = PublicSearchSource.for_seed_with_search(
        seed.source_url, (DummyProvider(),), max_queries=2, question_focus=focus
    )
    queries = question_queries(seed, focus)
    # Compact entity + year fallback keeps proper nouns concise for cross-language matching.
    assert "Lyon-Turin" in queries[0]
    assert len(queries[0].split()) <= 5
    adapter.queries_executed.extend(queries)
    vocab = seed_vocabulary(seed.title, seed.text)

    # Compact YYYYMMDD pub date (20250610) + future event year (2033) must NOT be rejected.
    future_event = Candidate(
        "https://www.france24.com/en/europe/20250610-lyon-turin-rail-tunnel-opening-2033",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Officials confirmed in 2025 that the Lyon-Turin rail tunnel is expected to open in 2033.",
    )
    # Past article (2019) must still be rejected.
    stale_past = Candidate(
        "https://www.alpes-presse.civiscope-demo.org/transport/manifestation-lyon-turin-2019",
        DiscoveryMethod.SEARCH_INDEX,
        "https://search.example.test/v1",
        "Retour sur la manifestation contre le Lyon-Turin en 2019.",
    )
    admitted = [
        url
        for url, _ in adapter.admit_search_candidates(
            [stale_past, future_event], vocab, {seed.source_url}, seed
        )
    ]
    assert future_event.url in admitted
    assert stale_past.url not in admitted
