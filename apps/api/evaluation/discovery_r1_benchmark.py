# ruff: noqa: E501  (fixture snippets stay on one line, as captured)
"""Offline reproducible benchmark for question-conditioned web discovery and source selection.

Runs the real ``collect()`` pipeline against fixed, cached search catalogs and mock HTML pages
(zero live search quota, zero network calls) across 10 bilingual (FR/EN) multi-domain cases.

Usage:
    cd apps/api
    uv run --frozen python evaluation/discovery_r1_benchmark.py [--json out.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.question_focus import QueryFocus
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.urls import origin_of
from civiscope_api.acquisition.web_search import (
    MAX_CLAIM_QUERIES,
    PublicSearchSource,
)
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    DiscoveryMethod,
    FetchStatus,
    OriginRule,
)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).casefold().replace("’", "'")
    return "".join(ch for ch in text if not unicodedata.combining(ch))


_TOK = re.compile(r"[a-z0-9]{2,}")


def _toks(text: str) -> set[str]:
    return set(_TOK.findall(_fold(text)))


def _html(title: str, body: str, *, lang: str = "en") -> str:
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        f"<title>{title}</title></head><body><article><h1>{title}</h1>{body}</article></body></html>"
    )


@dataclass(frozen=True)
class MockDoc:
    url: str
    title: str
    snippet: str
    body: str
    lang: str = "en"
    relevant: bool = False
    primary: bool = False
    noise_type: str | None = (
        None  # navigation, social, wrong_year, wrong_country, wrong_facet, syndicated, unrelated
    )
    status: str = "ok"  # ok, robots, http_403, access_check


@dataclass(frozen=True)
class DiscoveryCase:
    case_id: str
    domain: str
    seed_url: str
    seed_lang: str
    seed_title: str
    seed_body: str
    question: str
    question_lang: str
    catalog: tuple[MockDoc, ...]
    seed_links: tuple[MockDoc, ...] = ()
    primary_blocked: bool = False


def build_cases() -> tuple[DiscoveryCase, ...]:
    """Ten bilingual (FR/EN) cases across sports, macroeconomics, climate, space, culture, law, policy."""
    return (
        # 1. CAF Awards: FR seed (women's club) + EN question (men's club) + tag/author traps
        DiscoveryCase(
            case_id="caf_men_club_fr_en",
            domain="sports_awards",
            seed_url="https://fr.hespress.com/498924-caf-awards-las-far-est-le-meilleur-club-feminin-de-lannee.html",
            seed_lang="fr",
            seed_title="CAF Awards: l'AS FAR est le meilleur club féminin de l'année",
            seed_body=(
                "<p>Lors de la cérémonie des CAF Awards 2026, l'AS FAR a été sacrée meilleur club "
                "féminin de l'année en Afrique.</p>"
                '<p>Voir aussi: <a href="https://fr.hespress.com/tag/caf-awards">CAF Awards</a>, '
                '<a href="https://fr.hespress.com/tag/meilleur-club-feminin-de-lannee">meilleur club féminin</a>, '
                '<a href="https://fr.hespress.com/author/zoubida-senoussi">Zoubida Senoussi</a>, '
                '<a href="https://fr.hespress.com/articles/tag/as-far">AS FAR</a>.</p>'
            ),
            question="wether the masculine team win",
            question_lang="en",
            seed_links=(
                MockDoc(
                    "https://fr.hespress.com/tag/caf-awards",
                    "CAF Awards - Hespress",
                    "Archive tag CAF Awards",
                    "<p>Tag page.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://fr.hespress.com/tag/meilleur-club-feminin-de-lannee",
                    "Meilleur club féminin",
                    "Archive tag club féminin",
                    "<p>Tag page.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://fr.hespress.com/author/zoubida-senoussi",
                    "Zoubida Senoussi",
                    "Articles by Zoubida Senoussi",
                    "<p>Author archive.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://fr.hespress.com/articles/tag/as-far",
                    "AS FAR",
                    "Archive AS FAR",
                    "<p>Nested tag page.</p>",
                    "fr",
                    noise_type="navigation",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.cafonline.com/caf-awards/news/caf-awards-2026-full-list-of-winners/",
                    "CAF Awards 2026: Full list of winners",
                    "Official Confederation of African Football announcement: Mamelodi Sundowns won Men's Club of the Year while AS FAR won Women's Club of the Year at CAF Awards 2026.",
                    "<p>Official CAF Awards 2026 winners: Men's Club of the Year: Mamelodi Sundowns. Women's Club of the Year: AS FAR.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.bbc.com/sport/football/articles/caf-awards-2026-winners-sundowns",
                    "CAF Awards 2026: Mamelodi Sundowns named men's club of the year",
                    "South Africa's Mamelodi Sundowns took the men's club prize at the 2026 CAF Awards ceremony in Rabat.",
                    "<p>Mamelodi Sundowns won the men's club of the year title at the 2026 CAF Awards.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.rfi.fr/fr/afrique-foot/20261202-caf-awards-2026-palmares-complet-laureats",
                    "CAF Awards 2026 : le palmarès complet des lauréats",
                    "Mamelodi Sundowns remporte le trophée du meilleur club masculin de l'année lors des CAF Awards 2026.",
                    "<p>Le palmarès complet des CAF Awards 2026 sacre Mamelodi Sundowns meilleur club masculin.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.cafonline.com/caf-awards/news/caf-awards-2026-shortlist-nominees/",
                    "CAF Awards 2026: Final shortlist of nominees announced",
                    "CAF reveals the top three nominees and finalists for Men's Club of the Year ahead of the 2026 ceremony.",
                    "<p>Shortlist of nominees for CAF Awards 2026.</p>",
                    "en",
                    noise_type="wrong_facet",
                ),
                MockDoc(
                    "https://fr.hespress.com/498910-caf-awards-2026-as-far-club-feminin-recompense.html",
                    "CAF Awards 2026 : l'AS FAR récompensée meilleur club féminin",
                    "L'AS FAR est sacrée meilleur club féminin de l'année lors des CAF Awards 2026.",
                    "<p>L'AS FAR a reçu le trophée du meilleur club féminin de l'année.</p>",
                    "fr",
                    noise_type="wrong_facet",
                ),
                MockDoc(
                    "https://www.cafonline.com/caf-awards/news/caf-awards-2023-winners/",
                    "CAF Awards 2023: Al Ahly named Men's Club of the Year",
                    "Al Ahly won Men's Club of the Year at the 2023 CAF Awards in Marrakech.",
                    "<p>Al Ahly won Men's Club of the Year in 2023.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
                MockDoc(
                    "https://x.com/CAF_Online/status/189999999999",
                    "CAF Online on X: CAF Awards 2026 winners",
                    "Congratulations to the CAF Awards 2026 men's club winners!",
                    "<p>Social post.</p>",
                    "en",
                    noise_type="social",
                ),
            ),
        ),
        # 2. The Best FIFA 2025: EN seed + FR question (with English loanword "The Best") + robots-blocked primary
        DiscoveryCase(
            case_id="fifa_gk_en_fr",
            domain="sports_awards",
            seed_url="https://www.thescore.com/news/3429151",
            seed_lang="en",
            seed_title="The Best FIFA Awards: Dembele, Bonmati collect top prizes",
            seed_body=(
                "<p>Ousmane Dembele and Aitana Bonmati collected the top player prizes at The Best FIFA "
                "Football Awards 2025 ceremony in Doha.</p>"
                '<p><a href="https://www.thescore.com/news/3100001">The Best FIFA Awards 2024 recap</a></p>'
            ),
            question="Qui a remporté le prix de la meilleure gardienne aux The Best FIFA Football Awards 2025 ?",
            question_lang="fr",
            primary_blocked=True,
            seed_links=(
                MockDoc(
                    "https://www.thescore.com/news/3100001",
                    "The Best FIFA Awards 2024 recap",
                    "2024 winners recap",
                    "<p>2024 FIFA winners.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.fifa.com/en/the-best-fifa-football-awards/2025/articles/all-winners-women-goalkeeper",
                    "The Best FIFA Football Awards 2025: All winners including Women's Goalkeeper",
                    "Hannah Hampton won The Best FIFA Women's Goalkeeper 2025 award at the FIFA ceremony.",
                    "<p>Hannah Hampton named Best FIFA Women's Goalkeeper 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.fifa.com/fr/the-best-fifa-football-awards/2025/articles/laureats-gardienne",
                    "The Best FIFA Football Awards 2025 : lauréats et meilleure gardienne féminine",
                    "Hannah Hampton remporte le trophée de la meilleure gardienne féminine aux The Best FIFA 2025.",
                    "<p>Hannah Hampton est sacrée meilleure gardienne 2025.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.fifa.com/en/the-best-fifa-football-awards/2025/goalkeeper",
                    "The Best FIFA Women's Goalkeeper 2025 result",
                    "Official FIFA Women's Goalkeeper 2025 winner Hannah Hampton.",
                    "<p>Hannah Hampton.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.bbc.com/sport/football/articles/the-best-fifa-2025-women-goalkeeper-hampton",
                    "The Best FIFA Awards 2025: Hannah Hampton wins women's goalkeeper prize",
                    "England and Chelsea goalkeeper Hannah Hampton won the Best FIFA Women's Goalkeeper award for 2025.",
                    "<p>Hannah Hampton was named The Best FIFA Women's Goalkeeper for 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.lequipe.fr/Football/Actualites/the-best-fifa-2025-hannah-hampton-meilleure-gardienne/1529001",
                    "The Best FIFA 2025 : Hannah Hampton élue meilleure gardienne",
                    "L'Anglaise Hannah Hampton a remporté le prix de la meilleure gardienne féminine lors des The Best FIFA Awards 2025.",
                    "<p>Hannah Hampton a été sacrée meilleure gardienne aux The Best FIFA Football Awards 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.espn.com/soccer/story/the-best-fifa-2025-donnarumma-mens-goalkeeper",
                    "The Best FIFA 2025: Donnarumma wins men's goalkeeper award",
                    "Gianluigi Donnarumma won The Best FIFA Men's Goalkeeper award for 2025.",
                    "<p>Donnarumma won the men's goalkeeper award in 2025.</p>",
                    "en",
                    noise_type="wrong_facet",
                ),
                MockDoc(
                    "https://www.footballtransfers.com/en/transfer-news/uk-premier-league/2024/10/the-best-fifa-2024-goalkeeper",
                    "The Best FIFA 2024: Women's Goalkeeper winner Alyssa Naeher",
                    "Alyssa Naeher won the 2024 Best FIFA Women's Goalkeeper award.",
                    "<p>Alyssa Naeher won in 2024.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
            ),
        ),
        # 3. Spain annual inflation Oct 2025 on Euro Area seed: geography & month disambiguation
        DiscoveryCase(
            case_id="euro_spain_cpi_en_en",
            domain="macroeconomics",
            seed_url="https://tradingeconomics.com/euro-area/inflation-cpi/news/498109",
            seed_lang="en",
            seed_title="Eurozone Inflation Eases to 2.1% in October 2025",
            seed_body=(
                "<p>Annual inflation in the Euro Area eased to 2.1% in October 2025, according to "
                "a flash estimate from Eurostat, with national rates varying across member states.</p>"
                '<p><a href="https://tradingeconomics.com/news/inflation-rate">Inflation news</a> '
                '<a href="https://tradingeconomics.com/euro-area/inflation-cpi">Euro Area CPI</a></p>'
            ),
            question="How much was Spain's annual inflation rate in October 2025?",
            question_lang="en",
            seed_links=(
                MockDoc(
                    "https://tradingeconomics.com/news/inflation-rate",
                    "Inflation Rate News",
                    "Latest inflation news stream",
                    "<p>Stream.</p>",
                    "en",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://tradingeconomics.com/euro-area/inflation-cpi",
                    "Euro Area Inflation Rate",
                    "Euro Area indicator overview",
                    "<p>Indicator.</p>",
                    "en",
                    noise_type="unrelated",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.ine.es/en/prensa/ipc_2025_10_en.htm",
                    "Consumer Price Index (CPI) Spain October 2025",
                    "INE official release: Spain's annual inflation rate (CPI) rose to 3.2% in October 2025, up two tenths from September.",
                    "<p>The annual rate of the overall Consumer Price Index (CPI) in Spain stood at 3.2% in October 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/2-19112025-ap",
                    "Eurostat: Annual inflation October 2025 across EU member states including Spain",
                    "Euro area annual inflation was 2.1% in October 2025; Spain recorded an annual HICP inflation rate of 3.2%.",
                    "<p>In October 2025, Spain recorded an annual inflation rate of 3.2% while the euro area stood at 2.1%.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/markets/europe/spain-annual-inflation-october-2025-32-2025-11-14/",
                    "Spain's annual inflation confirmed at 3.2% in October 2025",
                    "Spain's 12-month CPI inflation reached 3.2% in October 2025, National Statistics Institute INE confirmed.",
                    "<p>Spain's annual inflation was 3.2% in October 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://ekonomi.isbank.com.tr/en/reports/inflation-report-october-2025",
                    "Inflation Report October 2025 - Turkey CPI",
                    "Annual CPI inflation in Turkey eased in October 2025 according to TurkStat.",
                    "<p>Turkey October 2025 CPI report.</p>",
                    "en",
                    noise_type="wrong_country",
                    status="robots",
                ),
                MockDoc(
                    "https://www.cbe.org.eg/en/news-publications/news/2025/11/10/cpi-press-release-october-2025",
                    "Egypt Annual CPI Inflation Press Release October 2025",
                    "Central Bank of Egypt monthly and annual headline CPI report for October 2025.",
                    "<p>Egypt October 2025 CPI.</p>",
                    "en",
                    noise_type="wrong_country",
                    status="robots",
                ),
                MockDoc(
                    "https://www.nsi.bg/en/press-release/inflation-and-consumer-price-indices-october-2025",
                    "Bulgaria Consumer Price Indices October 2025",
                    "Annual inflation in Bulgaria for October 2025 released by NSI.",
                    "<p>Bulgaria CPI October 2025.</p>",
                    "en",
                    noise_type="wrong_country",
                ),
                MockDoc(
                    "https://www.reuters.com/markets/europe/spain-annual-inflation-october-2024-18/",
                    "Spain annual inflation at 1.8% in October 2024",
                    "Spain's 12-month inflation stood at 1.8% in October 2024.",
                    "<p>Spain inflation October 2024 was 1.8%.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
            ),
        ),
        # 4. France unemployment Q3 2025 (new domain outside CAF/CPI!): FR seed + EN question
        DiscoveryCase(
            case_id="france_unemployment_fr_en",
            domain="labor_market",
            seed_url="https://www.lemonde.fr/economie/article/2025/11/14/conjoncture-france-automne-2025.html",
            seed_lang="fr",
            seed_title="Économie française en 2025 : inflation modérée et tensions sur l'emploi",
            seed_body=(
                "<p>En France, l'automne 2025 est marqué par un ralentissement de l'inflation et un "
                "marché du travail surveillé de près par les économistes.</p>"
                '<p><a href="https://www.lemonde.fr/economie/rubrique/emploi">Rubrique emploi</a> '
                '<a href="https://www.lemonde.fr/auteur/jean-dupont">Jean Dupont</a></p>'
            ),
            question="What was France's unemployment rate in the third quarter of 2025?",
            question_lang="en",
            seed_links=(
                MockDoc(
                    "https://www.lemonde.fr/economie/rubrique/emploi",
                    "Emploi - Le Monde",
                    "Rubrique emploi",
                    "<p>Rubrique.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://www.lemonde.fr/auteur/jean-dupont",
                    "Jean Dupont",
                    "Articles de Jean Dupont",
                    "<p>Auteur.</p>",
                    "fr",
                    noise_type="navigation",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.insee.fr/fr/statistiques/8670123",
                    "Au troisième trimestre 2025, le taux de chômage en France s'établit à 7,4 %",
                    "Informations Rapides INSEE : au 3e trimestre 2025, le taux de chômage au sens du BIT en France s'établit à 7,4 % de la population active.",
                    "<p>Au troisième trimestre 2025, le taux de chômage en France (hors Mayotte) s'établit à 7,4 %.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.insee.fr/en/statistiques/8670125",
                    "In Q3 2025, the unemployment rate in France stood at 7.4%",
                    "INSEE statistical release: France's ILO unemployment rate reached 7.4% of the labour force in the third quarter of 2025.",
                    "<p>In Q3 2025, France's unemployment rate stood at 7.4%.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/world/europe/france-unemployment-rate-q3-2025-74-2025-11-13/",
                    "France Q3 2025 unemployment rate edges up to 7.4%",
                    "France's unemployment rate stood at 7.4% in the third quarter of 2025, statistics office INSEE reported.",
                    "<p>France's Q3 2025 unemployment rate was 7.4%.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.insee.fr/fr/statistiques/8667361",
                    "En octobre 2025, les prix à la consommation augmentent de 0,9 % sur un an",
                    "INSEE IPC France octobre 2025 : inflation annuelle de 0,9 %.",
                    "<p>En octobre 2025, l'inflation annuelle en France est de 0,9 %.</p>",
                    "fr",
                    noise_type="wrong_facet",
                ),
                MockDoc(
                    "https://www.hcp.ma/taux-de-chomage-maroc-2025",
                    "Taux de chômage au Maroc au troisième trimestre 2025",
                    "Haut-Commissariat au Plan : le taux de chômage au Maroc atteint 13,1 % en 2025.",
                    "<p>Chômage au Maroc 13,1 %.</p>",
                    "fr",
                    noise_type="wrong_country",
                ),
                MockDoc(
                    "https://www.insee.fr/fr/statistiques/7712000",
                    "Au troisième trimestre 2023, le taux de chômage en France atteint 7,4 %",
                    "INSEE chômage France 3e trimestre 2023.",
                    "<p>Taux de chômage 2023.</p>",
                    "fr",
                    noise_type="wrong_year",
                ),
            ),
        ),
        # 5. US CPI Oct 2024 with inaccessible BLS primary: EN seed + EN question
        DiscoveryCase(
            case_id="us_cpi_blocked_primary_en_en",
            domain="macroeconomics",
            seed_url="https://www.marketwatch.com/story/markets-react-to-october-2024-inflation-data",
            seed_lang="en",
            seed_title="Markets react to October 2024 US inflation report",
            seed_body=(
                "<p>Wall Street digested the latest US Consumer Price Index release for October 2024 "
                "as investors weighed Federal Reserve policy expectations.</p>"
                '<p><a href="https://www.marketwatch.com/topics/inflation">Inflation topic</a></p>'
            ),
            question="What was the US monthly headline CPI in October 2024?",
            question_lang="en",
            primary_blocked=True,
            seed_links=(
                MockDoc(
                    "https://www.marketwatch.com/topics/inflation",
                    "Inflation Topic",
                    "MarketWatch topic archive",
                    "<p>Topic.</p>",
                    "en",
                    noise_type="navigation",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.bls.gov/news.release/archives/cpi_11132024.htm",
                    "Consumer Price Index - October 2024 - Bureau of Labor Statistics",
                    "US BLS official release: The Consumer Price Index for All Urban Consumers (CPI-U) increased 0.2 percent in October 2024 on a seasonally adjusted monthly basis.",
                    "<p>The CPI-U rose 0.2 percent in October 2024.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.bls.gov/cpi/latest-numbers/october-2024.htm",
                    "US CPI October 2024 monthly headline summary - BLS",
                    "Monthly headline CPI-U increased 0.2% in October 2024.",
                    "<p>US CPI-U 0.2% monthly.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.reuters.com/markets/us/us-consumer-prices-rise-expected-october-2024-11-13/",
                    "US consumer prices rise 0.2% monthly in October 2024",
                    "The US headline Consumer Price Index rose 0.2% month-over-month in October 2024, while core CPI rose 0.3%.",
                    "<p>US monthly headline CPI increased 0.2% in October 2024, matching expectations.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://apnews.com/article/inflation-us-cpi-october-2024-monthly-headline",
                    "US monthly headline CPI rose 0.2% in October 2024",
                    "Consumer prices in the United States rose 0.2% from September to October 2024, an annual rate of 2.6%.",
                    "<p>US headline CPI climbed 0.2% monthly in October 2024.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.statcan.gc.ca/en/daily/2024/11/19/cpi-october-2024",
                    "Consumer Price Index, October 2024 - Statistics Canada",
                    "Canada's CPI rose 0.4% monthly and 2.0% annually in October 2024.",
                    "<p>Canada CPI October 2024.</p>",
                    "en",
                    noise_type="wrong_country",
                ),
                MockDoc(
                    "https://www.cnbc.com/2024/11/13/core-cpi-october-2024-forecast-preview.html",
                    "Economists forecast October 2024 US CPI core inflation",
                    "Ahead of the report, economists expected core CPI to rise 0.3%.",
                    "<p>Forecast before release.</p>",
                    "en",
                    noise_type="wrong_facet",
                ),
            ),
        ),
        # 6. Climate science: EN seed + FR question (2025 global temperature anomaly vs 2023/2024)
        DiscoveryCase(
            case_id="climate_temp_en_fr",
            domain="climate_science",
            seed_url="https://www.bbc.com/news/articles/global-heat-2025-overview",
            seed_lang="en",
            seed_title="Global heat in 2025 keeps world near key climate threshold",
            seed_body=(
                "<p>Scientists warn that global surface temperatures remained exceptionally high "
                "throughout 2025 following record warmth in 2024.</p>"
                '<p><a href="https://www.bbc.com/news/topics/cmj34zmwm1zt">Climate change topic</a></p>'
            ),
            question="De combien la température moyenne mondiale de 2025 a-t-elle dépassé le niveau préindustriel ?",
            question_lang="fr",
            seed_links=(
                MockDoc(
                    "https://www.bbc.com/news/topics/cmj34zmwm1zt",
                    "Climate change - BBC",
                    "BBC topic page",
                    "<p>Topic.</p>",
                    "en",
                    noise_type="navigation",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://climate.copernicus.eu/global-climate-highlights-2025",
                    "Global Climate Highlights 2025 - Copernicus Climate Change Service",
                    "C3S official report: 2025 global average temperature was 1.47 C above the 1850-1900 pre-industrial level.",
                    "<p>In 2025, the global average surface air temperature was 1.47 °C above the pre-industrial level.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://public.wmo.int/news/media-centre/wmo-confirms-2025-global-temperature-147c",
                    "WMO confirms 2025 global average temperature 1.47 C above pre-industrial",
                    "World Meteorological Organization consolidated analysis places 2025 global temperature at 1.47 C above pre-industrial baseline.",
                    "<p>WMO confirmed 2025 global average temperature was 1.47 °C above pre-industrial levels.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.lemonde.fr/planete/article/2026/01/10/climat-temperature-moyenne-mondiale-2025-copernicus.html",
                    "Climat : la température moyenne mondiale en 2025 a atteint +1,47 °C par rapport à l'ère préindustrielle",
                    "Selon Copernicus, l'année 2025 affiche une anomalie de température mondiale de 1,47 °C au-dessus du niveau préindustriel.",
                    "<p>En 2025, la température moyenne mondiale a dépassé de 1,47 °C le niveau préindustriel.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://climate.copernicus.eu/global-climate-highlights-2024",
                    "Global Climate Highlights 2024 - Copernicus",
                    "2024 was the first calendar year with a global average temperature exceeding 1.5 C at 1.60 C above pre-industrial.",
                    "<p>2024 global average temperature was 1.60 °C.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
                MockDoc(
                    "https://www.bbc.com/news/articles/global-heat-2025-opinion-blog",
                    "What 2025 global heat means for summer travel",
                    "Travel tips and heatwave advice for summer 2025.",
                    "<p>Travel tips.</p>",
                    "en",
                    noise_type="unrelated",
                ),
            ),
        ),
        # 7. Space / Technology: EN seed (Airbus) + FR question (Ariane 6 commercial launch date)
        DiscoveryCase(
            case_id="ariane6_launch_en_fr",
            domain="space_tech",
            seed_url="https://www.airbus.com/en/newsroom/press-releases/2025-03-ariane-6-launches-cso-3",
            seed_lang="en",
            seed_title="Ariane-6 launches CSO-3: double success for France and Europe",
            seed_body=(
                "<p>Europe's new heavy-lift launcher Ariane 6 successfully placed the French "
                "CSO-3 observation satellite into orbit on its first commercial mission in 2025.</p>"
            ),
            question="Quand Ariane 6 a-t-elle décollé pour son premier vol commercial ?",
            question_lang="fr",
            catalog=(
                MockDoc(
                    "https://www.esa.int/Enabling_Support/Space_Transportation/Ariane/Ariane_6_first_commercial_launch_CSO3_6_March_2025",
                    "Ariane 6 lifts off on first commercial launch on 6 March 2025",
                    "European Space Agency: Ariane 6 lifted off from Europe's Spaceport in Kourou at 16:24 GMT on 6 March 2025 carrying CSO-3.",
                    "<p>Ariane 6 lifted off on its first commercial launch on 6 March 2025 from Kourou.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://cnes.fr/fr/actualites/ariane-6-decollage-premier-vol-commercial-6-mars-2025-cso-3",
                    "Ariane 6 : succès du décollage du premier vol commercial le 6 mars 2025",
                    "Le lanceur Ariane 6 a décollé de Kourou le 6 mars 2025 à 13h24 heure locale avec le satellite CSO-3.",
                    "<p>Ariane 6 a décollé de Kourou le 6 mars 2025 pour son premier vol commercial.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.avionews.it/item/1262746-ariane-6-launches-cso-3-double-success-for-france-and-europe",
                    "Ariane-6 launches CSO-3: double success for France and Europe",
                    "Airbus press release reprint: Ariane-6 launches CSO-3 double success for France and Europe.",
                    "<p>Syndicated reprint without exact launch timestamp.</p>",
                    "en",
                    noise_type="syndicated",
                ),
                MockDoc(
                    "https://www.marketforecast.com/industrynews/ariane-6-launches-cso-3-double-success",
                    "Ariane-6 launches CSO-3: double success for France and Europe",
                    "Ariane-6 launches CSO-3 double success for France and Europe press release summary.",
                    "<p>Syndicated reprint.</p>",
                    "en",
                    noise_type="syndicated",
                ),
                MockDoc(
                    "https://www.esa.int/Enabling_Support/Space_Transportation/Ariane/Ariane_6_inaugural_flight_9_July_2024",
                    "Ariane 6 makes inaugural flight on 9 July 2024",
                    "Ariane 6 lifted off on its maiden flight from Kourou on 9 July 2024.",
                    "<p>Inaugural flight on 9 July 2024.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
            ),
        ),
        # 8. Culture / Public event: FR seed (Sortiraparis) + EN question + nested nav/social traps
        DiscoveryCase(
            case_id="louvre_reopen_fr_en",
            domain="culture_public_event",
            seed_url="https://www.sortiraparis.com/actualites/a-paris/articles/349405-louvre-rouvre-galerie-apollon",
            seed_lang="fr",
            seed_title="9 mois après le cambriolage, le Musée du Louvre rouvre la galerie d'Apollon",
            seed_body=(
                "<p>Neuf mois après le cambriolage d'octobre 2025 au Musée du Louvre, la galerie "
                "d'Apollon rouvre au public à Paris.</p>"
                '<p><a href="https://www.sortiraparis.com/articles/tag/ile-de-france">Ile de France</a> '
                '<a href="https://www.sortiraparis.com/actualites/a-paris/articles/353378-pass-navigo-2027">Pass Navigo 2027</a> '
                '<a href="https://www.sortiraparis.com/actualites/a-paris/articles/349445-accidents-tunnel-paris">Accidents tunnel Paris</a></p>'
            ),
            question="When did the Louvre museum reopen to visitors after the October 2025 heist?",
            question_lang="en",
            seed_links=(
                MockDoc(
                    "https://www.sortiraparis.com/articles/tag/ile-de-france",
                    "Ile-de-France - Sortiraparis",
                    "Tag Ile-de-France",
                    "<p>Tag.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://www.sortiraparis.com/actualites/a-paris/articles/353378-pass-navigo-2027",
                    "Pass Navigo 2027 à Paris",
                    "Tarifs Pass Navigo Paris",
                    "<p>Navigo.</p>",
                    "fr",
                    noise_type="unrelated",
                ),
                MockDoc(
                    "https://www.sortiraparis.com/actualites/a-paris/articles/349445-accidents-tunnel-paris",
                    "Accidents et tunnels à Paris",
                    "Circulation Paris",
                    "<p>Trafic.</p>",
                    "fr",
                    noise_type="unrelated",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.louvre.fr/en/press-releases/reopening-of-the-musee-du-louvre-october-2025",
                    "Reopening of the Musée du Louvre to visitors on Wednesday 22 October 2025",
                    "Official Musée du Louvre announcement: The Louvre museum reopened to visitors on Wednesday 22 October 2025, three days after the October 19 heist.",
                    "<p>The Musée du Louvre reopened to visitors on Wednesday 22 October 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.france24.com/en/france/20251022-louvre-museum-reopens-visitors-after-crown-jewels-heist",
                    "Louvre museum reopens to visitors three days after October 2025 heist",
                    "The Louvre museum in Paris reopened its doors on Wednesday October 22, 2025, following the daytime robbery.",
                    "<p>The Louvre museum reopened to visitors on Wednesday 22 October 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.francetvinfo.fr/culture/arts-expos/louvre/cambriolage-au-louvre-le-musee-rouvre-ses-portes-mercredi-22-octobre-2025.html",
                    "Cambriolage au Louvre : le musée rouvre ses portes mercredi 22 octobre 2025",
                    "Trois jours après le cambriolage d'octobre 2025, le musée du Louvre a rouvert au public mercredi matin.",
                    "<p>Le musée du Louvre a rouvert ses portes le mercredi 22 octobre 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.facebook.com/M6info/videos/louvre-galerie-apollon-rouvre-2026",
                    "M6info Video: Louvre galerie d'Apollon rouvre",
                    "Vidéo Facebook sur la réouverture de la galerie d'Apollon au Louvre.",
                    "<p>Facebook video.</p>",
                    "fr",
                    noise_type="social",
                    status="robots",
                ),
                MockDoc(
                    "https://www.wargny.com/fr/actualites/categorie/a-la-une/neuf-mois-apres-cambriolage-louvre",
                    "Catégorie à la une : 9 mois après le cambriolage du Louvre",
                    "Archive catégorie sur le cambriolage du Louvre.",
                    "<p>Category page.</p>",
                    "fr",
                    noise_type="navigation",
                    status="robots",
                ),
            ),
        ),
        # 9. Legal / Court ruling (new domain): FR seed + FR question
        DiscoveryCase(
            case_id="cas_ruling_fr_fr",
            domain="legal_arbitration",
            seed_url="https://fr.hibapress.com/news-287110.html",
            seed_lang="fr",
            seed_title="CAN 2025 : recours de la FRMF devant le Tribunal Arbitral du Sport (TAS)",
            seed_body=(
                "<p>Suite à la finale de la CAN 2025, la FRMF a saisi le Tribunal Arbitral du Sport "
                "(TAS) au sujet de l'application des articles 82 et 84 des règlements de la CAF.</p>"
            ),
            question="Quelle est la décision du Tribunal Arbitral du Sport (TAS) concernant la finale de la CAN 2025 ?",
            question_lang="fr",
            catalog=(
                MockDoc(
                    "https://www.tas-cas.org/fr/medias/communiques/sentence-tas-2026-a-12295-frmf-caf-can-2025",
                    "Sentence TAS 2026/A/12295 : décision du Tribunal Arbitral du Sport sur la CAN 2025",
                    "Communiqué officiel du TAS : le Tribunal Arbitral du Sport a rendu sa décision dans le litige FRMF/CAF relatif à la finale de la CAN 2025.",
                    "<p>Le Tribunal Arbitral du Sport (TAS) a rendu sa sentence 2026/A/12295 rejetant l'appel sur la finale de la CAN 2025.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.vie-publique.sn/documents/14594/sentence-tas-2026-a-12295-litige-fsf-caf-frmf-finale-can-2025",
                    "Sentence TAS 2026/A/12295 - Tribunal Arbitral du Sport finale CAN 2025",
                    "Texte intégral de la décision du TAS concernant le litige FRMF CAF finale CAN 2025.",
                    "<p>Document officiel de la sentence TAS 2026/A/12295 sur la finale de la CAN 2025.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.bbc.com/afrique/articles/cx2g2l3l0p2o",
                    "CAN 2025 : le TAS tranche le litige entre la FRMF et la CAF",
                    "Le Tribunal Arbitral du Sport a rendu sa décision définitive sur le recours de la FRMF après la finale de la CAN 2025.",
                    "<p>Le TAS a confirmé le résultat officiel de la finale de la CAN 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://fr.hibapress.com/tag/can-2025",
                    "CAN 2025 - HibaPress",
                    "Tous les articles CAN 2025 sur HibaPress.",
                    "<p>Tag page.</p>",
                    "fr",
                    noise_type="navigation",
                ),
                MockDoc(
                    "https://www.footmercato.net/a123456-can-2025-resume-finale-buts",
                    "CAN 2025 : le résumé complet de la finale et les buts",
                    "Revivez les meilleurs moments de la finale de la CAN 2025.",
                    "<p>Résumé du match.</p>",
                    "fr",
                    noise_type="unrelated",
                ),
            ),
        ),
        # 10. Public Policy / EU Emissions 2030 (new domain): EN seed + FR question
        DiscoveryCase(
            case_id="eu_emissions_en_fr",
            domain="public_policy",
            seed_url="https://www.theguardian.com/environment/2025/05/10/eu-climate-targets-debate-2030",
            seed_lang="en",
            seed_title="EU member states debate 2030 greenhouse gas emissions reduction pathway",
            seed_body=(
                "<p>European Union ministers met in Brussels in 2025 to review national progress "
                "toward the EU's binding 2030 greenhouse gas emissions target under Fit for 55.</p>"
                '<p><a href="https://www.theguardian.com/environment/climate-crisis">Climate crisis</a></p>'
            ),
            question="Quel est l'objectif officiel de réduction des émissions de l'UE pour 2030 ?",
            question_lang="fr",
            seed_links=(
                MockDoc(
                    "https://www.theguardian.com/environment/climate-crisis",
                    "Climate crisis | The Guardian",
                    "Section page",
                    "<p>Section.</p>",
                    "en",
                    noise_type="navigation",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://climate.ec.europa.eu/eu-action/climate-strategies-targets/2030-climate-target-plan_en",
                    "2030 Climate Target Plan - European Commission",
                    "Official EU legislation: The European Climate Law sets a binding EU target of reducing net greenhouse gas emissions by at least 55% by 2030 compared to 1990 levels.",
                    "<p>Under the European Climate Law, the EU has a binding target to reduce net greenhouse gas emissions by at least 55% by 2030 compared to 1990.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.europarl.europa.eu/topics/fr/article/eu-emissions-2030-objectif-55",
                    "Objectif climatique de l'UE pour 2030 : réduire les émissions de 55 %",
                    "Parlement européen : la loi européenne sur le climat fixe un objectif contraignant de réduction d'au moins 55 % des émissions de gaz à effet de serre d'ici 2030.",
                    "<p>L'UE s'est engagée à réduire ses émissions nettes de gaz à effet de serre d'au moins 55 % d'ici 2030.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/sustainability/eu-2030-emissions-target-55-percent-progress-2025/",
                    "EU on track toward 55% emissions reduction target for 2030, report shows",
                    "The European Union's binding 2030 climate target requires a 55% net cut in greenhouse gas emissions from 1990 levels.",
                    "<p>The EU 2030 emissions reduction target is at least 55% below 1990 levels.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://climate.ec.europa.eu/eu-action/climate-strategies-targets/2020-climate-energy-package_en",
                    "2020 climate & energy package - European Commission",
                    "The EU 2020 target set a 20% cut in greenhouse gas emissions from 1990 levels.",
                    "<p>2020 target was 20%.</p>",
                    "en",
                    noise_type="wrong_year",
                ),
                MockDoc(
                    "https://www.reddit.com/r/europe/comments/eu_2030_emissions_debate",
                    "Reddit discussion on EU 2030 emissions target",
                    "Users debate EU 2030 greenhouse gas emissions reduction targets.",
                    "<p>Reddit thread.</p>",
                    "en",
                    noise_type="social",
                ),
            ),
        ),
    )


class MockSearchProvider:
    """Deterministic lexical search engine over a case's fixed catalog."""

    name = "mock-cached-search"
    endpoint = "https://search.civiscope-bench.test/v1/search"
    max_results = 8

    def __init__(self, catalog: tuple[MockDoc, ...]) -> None:
        self.catalog = catalog
        self.queries_seen: list[str] = []

    def origin_rule(self) -> OriginRule:
        return OriginRule(
            scheme="https", host="search.civiscope-bench.test", path_prefixes=("/v1/search",)
        )

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        self.queries_seen.append(query)
        q_toks = _toks(query)
        scored: list[tuple[float, int, MockDoc]] = []
        for idx, doc in enumerate(self.catalog):
            doc_text = f"{doc.title} {doc.snippet} {urlsplit(doc.url).path}"
            d_toks = _toks(doc_text)
            overlap = len(q_toks & d_toks)
            if overlap == 0:
                continue
            # Realistic search engine: rewards query term coverage + slight title boost.
            title_overlap = len(q_toks & _toks(doc.title))
            score = overlap / max(len(q_toks), 1) + 0.15 * title_overlap
            scored.append((-score, idx, doc))
        scored.sort()
        return [
            Candidate(
                url=doc.url,
                method=DiscoveryMethod.SEARCH_INDEX,
                parent_url=self.endpoint,
                hint=f"{doc.title} {doc.snippet}"[:300],
            )
            for _, _, doc in scored[: self.max_results]
        ]


@dataclass
class CaseMetrics:
    case_id: str
    domain: str
    queries: list[str]
    relevant_total: int
    relevant_fetched: int
    recall: float
    hit: bool
    first_relevant_rank: int | None
    mrr: float
    external_origins_fetched: int
    non_seed_fetched: int
    primary_fetched: bool
    primary_blocked: bool
    alternative_recovered: bool
    noise_fetched: int
    useful_per_fetch: float
    query_efficiency: float
    latency_ms: float
    fetched_urls: list[str] = field(default_factory=list)


async def run_case(case: DiscoveryCase, strategy: str) -> CaseMetrics:
    """Run one case under strategy in ('hyperlink_only', 'claim_search', 'question_search')."""
    all_docs: dict[str, MockDoc] = {doc.url: doc for doc in (*case.seed_links, *case.catalog)}
    seed_html = _html(case.seed_title, case.seed_body, lang=case.seed_lang)
    robots_blocked_origins = {
        origin_of(doc.url) for doc in all_docs.values() if doc.status == "robots"
    }

    async def fake_get(
        fetcher,
        url,
        *,
        internal_path=None,
        **_,
    ):
        if internal_path == "/robots.txt":
            origin = origin_of(url)
            if origin in robots_blocked_origins:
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
        if url == case.seed_url:
            body = seed_html.encode("utf-8")
            return FetchOutcome(
                FetchStatus.FETCHED,
                url,
                final_url=url,
                http_status=200,
                content_type="text/html; charset=utf-8",
                content_language=case.seed_lang,
                body=body,
                requests_made=1,
                bytes_received=len(body),
            )
        doc = all_docs.get(url)
        if doc is None:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        if doc.status == "http_403":
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=403, requests_made=1)
        if doc.status == "access_check":
            return FetchOutcome(FetchStatus.ACCESS_CHECK, url, http_status=403, requests_made=1)
        body = _html(doc.title, doc.body, lang=doc.lang).encode("utf-8")
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html; charset=utf-8",
            content_language=doc.lang,
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    orig_get = Fetcher.get
    Fetcher.get = fake_get  # type: ignore[method-assign]
    t0 = time.perf_counter()
    try:
        provider = MockSearchProvider(case.catalog)
        if strategy == "hyperlink_only":
            adapter = PublicLinkSource.for_seed(case.seed_url)
            disc_budget = 0
        elif strategy == "claim_search":
            adapter = PublicSearchSource.for_seed_with_search(
                case.seed_url, (provider,), max_queries=MAX_CLAIM_QUERIES
            )
            disc_budget = MAX_CLAIM_QUERIES
        elif strategy == "question_search":
            focus = QueryFocus.from_question(case.question)
            adapter = PublicSearchSource.for_seed_with_search(
                case.seed_url, (provider,), max_queries=MAX_CLAIM_QUERIES, question_focus=focus
            )
            disc_budget = MAX_CLAIM_QUERIES
        else:
            raise ValueError(f"unknown strategy: {strategy}")

        req = AcquisitionRequest(
            run_id=f"bench-{case.case_id}-{strategy}",
            investigation_id=f"inv-{case.case_id}",
            seed_url=case.seed_url,
            source_policy=adapter.policy.ref,
            max_depth=2,
            budget=AcquisitionBudget(
                max_page_fetches=5,
                max_discovery_requests=disc_budget,
                max_elapsed_seconds=22,
                max_concurrency=3,
                max_retries_per_url=0,
                max_response_bytes=1_000_000,
            ),
        )
        run = await collect(
            req,
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            now=lambda: datetime(2026, 12, 4, tzinfo=UTC),
        )
    finally:
        Fetcher.get = orig_get  # type: ignore[method-assign]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Evaluate non-seed fetched documents
    seed_origin = origin_of(case.seed_url)
    non_seed_acqs = [a for a in run.acquisitions if a.discovery_method is not DiscoveryMethod.SEED]
    fetched_non_seed = [a for a in non_seed_acqs if a.fetch_status is FetchStatus.FETCHED]
    fetched_urls = [a.requested_url for a in fetched_non_seed]

    accessible_relevant = [d for d in case.catalog if d.relevant and d.status == "ok"]
    relevant_total = len(accessible_relevant)

    relevant_fetched = 0
    first_rank: int | None = None
    primary_fetched = False
    noise_fetched = 0
    external_origins: set[str] = set()

    for idx, url in enumerate(fetched_urls, start=1):
        origin = origin_of(url)
        if origin != seed_origin:
            external_origins.add(origin)
        doc = all_docs.get(url)
        if doc is None:
            continue
        if doc.relevant:
            relevant_fetched += 1
            if first_rank is None:
                first_rank = idx
            if doc.primary:
                primary_fetched = True
        else:
            noise_fetched += 1

    queries = list(provider.queries_seen)
    recall = relevant_fetched / relevant_total if relevant_total else 0.0
    mrr = (1.0 / first_rank) if first_rank is not None else 0.0
    useful_per_fetch = relevant_fetched / len(fetched_non_seed) if fetched_non_seed else 0.0
    query_efficiency = relevant_fetched / len(queries) if queries else 0.0
    alternative_recovered = case.primary_blocked and relevant_fetched > 0

    return CaseMetrics(
        case_id=case.case_id,
        domain=case.domain,
        queries=queries,
        relevant_total=relevant_total,
        relevant_fetched=relevant_fetched,
        recall=round(recall, 4),
        hit=relevant_fetched > 0,
        first_relevant_rank=first_rank,
        mrr=round(mrr, 4),
        external_origins_fetched=len(external_origins),
        non_seed_fetched=len(fetched_non_seed),
        primary_fetched=primary_fetched,
        primary_blocked=case.primary_blocked,
        alternative_recovered=alternative_recovered,
        noise_fetched=noise_fetched,
        useful_per_fetch=round(useful_per_fetch, 4),
        query_efficiency=round(query_efficiency, 4),
        latency_ms=round(elapsed_ms, 2),
        fetched_urls=fetched_urls,
    )


def summarize(results: list[CaseMetrics]) -> dict[str, Any]:
    n = len(results)
    blocked_cases = [r for r in results if r.primary_blocked]
    open_primary_cases = [r for r in results if not r.primary_blocked]
    total_fetched = sum(r.non_seed_fetched for r in results)
    total_relevant = sum(r.relevant_fetched for r in results)
    total_noise = sum(r.noise_fetched for r in results)
    total_queries = sum(len(r.queries) for r in results)
    return {
        "cases": n,
        "hit_rate": round(sum(r.hit for r in results) / n, 4),
        "mean_recall": round(sum(r.recall for r in results) / n, 4),
        "mrr": round(sum(r.mrr for r in results) / n, 4),
        "mean_external_origins": round(sum(r.external_origins_fetched for r in results) / n, 3),
        "open_primary_capture_rate": round(
            sum(r.primary_fetched for r in open_primary_cases) / max(len(open_primary_cases), 1), 4
        ),
        "blocked_primary_recovery_rate": round(
            sum(r.alternative_recovered for r in blocked_cases) / max(len(blocked_cases), 1), 4
        ),
        "useful_per_fetch": round(total_relevant / max(total_fetched, 1), 4),
        "noise_rate": round(total_noise / max(total_fetched, 1), 4),
        "query_efficiency": round(total_relevant / max(total_queries, 1), 4)
        if total_queries
        else 0.0,
        "total_queries": total_queries,
        "total_non_seed_fetched": total_fetched,
        "mean_latency_ms": round(sum(r.latency_ms for r in results) / n, 2),
    }


async def run_all() -> dict[str, Any]:
    cases = build_cases()
    output: dict[str, Any] = {}
    for strategy in ("hyperlink_only", "claim_search", "question_search"):
        rows = [await run_case(case, strategy) for case in cases]
        output[strategy] = {
            "summary": summarize(rows),
            "cases": [r.__dict__ for r in rows],
        }
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    report = asyncio.run(run_all())
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for strategy, data in report.items():
        s = data["summary"]
        print(f"\n=== {strategy} ===")
        print(
            f"  hit={s['hit_rate'] * 100:.0f}%  recall={s['mean_recall']:.3f}  MRR={s['mrr']:.3f}  "
            f"ext_origins={s['mean_external_origins']:.2f}  primary={s['open_primary_capture_rate'] * 100:.0f}%  "
            f"blocked_recovery={s['blocked_primary_recovery_rate'] * 100:.0f}%  "
            f"useful/fetch={s['useful_per_fetch']:.3f}  noise={s['noise_rate'] * 100:.1f}%  "
            f"rel/query={s['query_efficiency']:.2f}  latency={s['mean_latency_ms']:.1f}ms"
        )
        for c in data["cases"]:
            print(
                f"  - {c['case_id']:30s} rel={c['relevant_fetched']}/{c['relevant_total']} "
                f"rank={str(c['first_relevant_rank']):4s} ext={c['external_origins_fetched']} "
                f"noise={c['noise_fetched']} q={c['queries']}"
            )


if __name__ == "__main__":
    main()
