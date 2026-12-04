"""Independent held-out acquisition evaluation of PR #195 (08744ae) vs baseline (4ac0b1f).

Uses 10 completely unseen bilingual (FR/EN) cases outside CAF, inflation/CPI, climate/temperature,
Ariane, and Louvre, including 3 deliberately uncovered domains (central bank rates, rail
infrastructure, university tuition) to test real generalization without tuning against held-out
cases. Zero live search quota, zero network calls.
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
from civiscope_api.acquisition.web_search import MAX_CLAIM_QUERIES, PublicSearchSource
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
    status: str = "ok"


@dataclass(frozen=True)
class HeldOutCase:
    case_id: str
    domain: str
    covered_by_cues: bool
    seed_url: str
    seed_lang: str
    seed_title: str
    seed_body: str
    question: str
    catalog: tuple[MockDoc, ...]
    seed_links: tuple[MockDoc, ...] = ()
    primary_blocked: bool = False


def build_held_out_cases() -> tuple[HeldOutCase, ...]:
    return (
        # 1. Public Health / Vaccines (FR seed -> EN question)
        HeldOutCase(
            case_id="ema_rsv_vaccine_fr_en",
            domain="public_health",
            covered_by_cues=True,
            seed_url="https://www.sante-actu.civiscope-demo.org/articles/vaccin-vrs-europe-2025",
            seed_lang="fr",
            seed_title="Santé : l'EMA examine un nouveau vaccin contre le VRS en Europe en 2025",
            seed_body=(
                "<p>En 2025, l'Agence européenne des médicaments (EMA) a rendu son avis sur "
                "l'extension d'un vaccin contre le VRS dans l'Union européenne.</p>"
                '<p><a href="https://www.sante-actu.civiscope-demo.org/articles/tag/sante">Santé</a></p>'
            ),
            question="What did the European Medicines Agency decide on the RSV vaccine in 2025?",
            seed_links=(
                MockDoc(
                    "https://www.sante-actu.civiscope-demo.org/articles/tag/sante",
                    "Tag Santé",
                    "Archive santé",
                    "<p>Tag.</p>",
                    "fr",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.ema.europa.eu/en/news/ema-recommends-rsv-vaccine-2025-ruling",
                    "EMA 2025 decision: European Medicines Agency recommends RSV vaccine",
                    "Official EU health ruling: EMA recommended granting marketing authorization for the RSV vaccine in 2025.",
                    "<p>EMA recommended approval of the RSV vaccine in 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.who.int/news/item/2025-eu-rsv-vaccine-health-update",
                    "WHO 2025 health update on EU RSV vaccine authorization",
                    "World Health Organization notes the 2025 EMA ruling on the RSV vaccine in the EU.",
                    "<p>WHO welcomed the 2025 EMA decision on RSV vaccination.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/business/healthcare-pharmaceuticals/eu-ema-rsv-vaccine-decision-2025/",
                    "EU regulator EMA backs RSV vaccine expansion in 2025",
                    "The European Medicines Agency issued a positive health ruling on the RSV vaccine in 2025.",
                    "<p>EMA backed the RSV vaccine in 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.ema.europa.eu/en/news/ema-rsv-vaccine-2023-review",
                    "EMA 2023 review of first RSV vaccine",
                    "In 2023, EMA reviewed the initial RSV vaccine candidate.",
                    "<p>2023 review.</p>",
                    "en",
                ),
                MockDoc(
                    "https://www.healthblog.civiscope-demo.org/winter-tea-remedies-2025",
                    "Winter health tips for 2025",
                    "Herbal remedies and seasonal advice for winter 2025.",
                    "<p>Blog.</p>",
                    "en",
                ),
            ),
        ),
        # 2. Central Bank Monetary Policy (EN seed -> FR question, UNCOVERED domain!)
        HeldOutCase(
            case_id="ecb_interest_rate_en_fr",
            domain="monetary_policy",
            covered_by_cues=False,
            seed_url="https://www.marketsbrief.civiscope-demo.org/news/ecb-june-2025-policy-meeting",
            seed_lang="en",
            seed_title="Markets watch ECB June 2025 policy decision in Frankfurt",
            seed_body=(
                "<p>European bond markets reacted to the European Central Bank (ECB) monetary "
                "policy meeting in Frankfurt in June 2025.</p>"
                '<p><a href="https://www.marketsbrief.civiscope-demo.org/topics/central-banks">Central banks</a></p>'
            ),
            question="Quel est le taux directeur décidé par la BCE en juin 2025 ?",
            seed_links=(
                MockDoc(
                    "https://www.marketsbrief.civiscope-demo.org/topics/central-banks",
                    "Central banks topic",
                    "Topic archive",
                    "<p>Topic.</p>",
                    "en",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.ecb.europa.eu/press/pr/date/2025/html/ecb.mp250605.en.html",
                    "ECB Monetary Policy Decisions June 2025: deposit facility rate at 2.00%",
                    "Official ECB Governing Council decision on 5 June 2025 lowering the deposit facility interest rate to 2.00%.",
                    "<p>The ECB lowered its key deposit facility rate to 2.00% in June 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.banque-france.fr/fr/communiques-de-presse/decision-politique-monetaire-bce-juin-2025",
                    "Décision de politique monétaire de la BCE en juin 2025 : taux directeur à 2,00 %",
                    "La Banque centrale européenne (BCE) fixe son taux de facilité de dépôt à 2,00 % en juin 2025.",
                    "<p>En juin 2025, la BCE a fixé son taux directeur à 2,00 %.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/markets/europe/ecb-cuts-rate-2-percent-june-2025/",
                    "ECB cuts key interest rate to 2.00% in June 2025",
                    "The European Central Bank cut its deposit rate to 2.00% at its June 2025 meeting in Frankfurt.",
                    "<p>ECB lowered the deposit rate to 2.00% in June 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.ecb.europa.eu/press/pr/date/2023/html/ecb.mp230615.en.html",
                    "ECB Monetary Policy Decisions June 2023: deposit rate 3.50%",
                    "In June 2023, the ECB raised its deposit facility rate to 3.50%.",
                    "<p>June 2023 ECB rate was 3.50%.</p>",
                    "en",
                ),
                MockDoc(
                    "https://www.federalreserve.gov/newsevents/pressreleases/monetary20250618a.htm",
                    "Federal Reserve issues FOMC statement June 2025",
                    "US Federal Reserve kept the federal funds rate unchanged in June 2025.",
                    "<p>US Fed rate June 2025.</p>",
                    "en",
                ),
            ),
        ),
        # 3. Elections (FR seed -> EN question)
        HeldOutCase(
            case_id="germany_election_fr_en",
            domain="elections",
            covered_by_cues=True,
            seed_url="https://www.europe-actu.civiscope-demo.org/politique/elections-allemagne-2025",
            seed_lang="fr",
            seed_title="Allemagne : scrutin fédéral anticipé en février 2025",
            seed_body=(
                "<p>Les électeurs allemands se sont rendus aux urnes en février 2025 pour élire "
                "le nouveau Bundestag.</p>"
                '<p><a href="https://www.europe-actu.civiscope-demo.org/auteur/marc-lefevre">Marc Lefèvre</a></p>'
            ),
            question="Who won the 2025 German federal election?",
            seed_links=(
                MockDoc(
                    "https://www.europe-actu.civiscope-demo.org/auteur/marc-lefevre",
                    "Marc Lefèvre",
                    "Author archive",
                    "<p>Author.</p>",
                    "fr",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://www.bundeswahlleiterin.de/en/bundestagswahlen/2025/ergebnisse.html",
                    "Bundestag election 2025: official results in Germany",
                    "Official Federal Returning Officer results: CDU/CSU won the 2025 German federal election with 28.5% of the vote.",
                    "<p>CDU/CSU won the 2025 German federal election with 28.5%.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.dw.com/en/germany-federal-election-2025-cdu-csu-winner/a-71700001",
                    "German election 2025: CDU/CSU wins most votes",
                    "Conservatives led by Friedrich Merz won the 2025 German federal election ahead of rivals.",
                    "<p>CDU/CSU won the 2025 German election.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.bbc.com/news/articles/germany-election-2025-results",
                    "Germany election 2025: CDU/CSU winners as Bundestag shifts",
                    "Official 2025 Germany election results show CDU/CSU finishing first with 28.5%.",
                    "<p>CDU/CSU won the 2025 Germany federal election.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.bundeswahlleiterin.de/en/bundestagswahlen/2021/ergebnisse.html",
                    "Bundestag election 2021: official results in Germany",
                    "SPD won the 2021 German federal election with 25.7%.",
                    "<p>2021 election.</p>",
                    "en",
                ),
            ),
        ),
        # 4. Tech Antitrust / DMA Ruling (EN seed -> FR question)
        HeldOutCase(
            case_id="eu_dma_antitrust_en_fr",
            domain="tech_regulation",
            covered_by_cues=True,
            seed_url="https://www.techwatch.civiscope-demo.org/news/eu-dma-antitrust-enforcement-2025",
            seed_lang="en",
            seed_title="EU Digital Markets Act enforcement reaches milestone in 2025",
            seed_body=(
                "<p>Brussels regulators concluded major Digital Markets Act (DMA) compliance "
                "proceedings against large tech gatekeepers in 2025.</p>"
            ),
            question="Quelle est la décision de l'UE sur l'amende antitrust DMA en 2025 ?",
            catalog=(
                MockDoc(
                    "https://ec.europa.eu/commission/presscorner/detail/en/ip_25_1085",
                    "European Commission 2025 DMA ruling: fines for non-compliance",
                    "Official EU decision under the Digital Markets Act in 2025 imposing fines for steering and consent breaches.",
                    "<p>The European Commission issued DMA non-compliance rulings and fines in 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://ec.europa.eu/commission/presscorner/detail/fr/ip_25_1085",
                    "Décision de la Commission européenne 2025 : amendes au titre du DMA dans l'UE",
                    "L'UE impose des amendes antitrust en 2025 pour non-respect du règlement sur les marchés numériques (DMA).",
                    "<p>La Commission européenne a prononcé des amendes DMA en 2025.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.reuters.com/technology/eu-dma-fines-ruling-2025/",
                    "EU issues first Digital Markets Act fines in 2025 ruling",
                    "European Union antitrust regulators issued 2025 DMA non-compliance decisions.",
                    "<p>EU issued DMA fines in 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://ec.europa.eu/commission/presscorner/detail/en/ip_18_4581",
                    "EU antitrust ruling 2018: Android fine",
                    "In 2018, the EU fined Google 4.34 billion euros.",
                    "<p>2018 ruling.</p>",
                    "en",
                ),
                MockDoc(
                    "https://www.reddit.com/r/technology/comments/eu_dma_2025_fines",
                    "Reddit: EU DMA 2025 antitrust ruling discussion",
                    "Users discuss the EU 2025 DMA ruling and fines.",
                    "<p>Reddit thread.</p>",
                    "en",
                ),
            ),
        ),
        # 5. UK GDP Growth with blocked primary ONS (EN seed -> EN question)
        HeldOutCase(
            case_id="uk_gdp_blocked_en_en",
            domain="macro_gdp",
            covered_by_cues=True,
            seed_url="https://www.citybrief.civiscope-demo.org/economy/uk-output-2025-update",
            seed_lang="en",
            seed_title="UK economy slows in late 2025 amid weak manufacturing",
            seed_body=(
                "<p>British economic output showed modest expansion across 2025 as services "
                "offset slower manufacturing growth.</p>"
            ),
            question="What was the UK GDP growth rate in 2025?",
            primary_blocked=True,
            catalog=(
                MockDoc(
                    "https://www.ons.gov.uk/economy/grossdomesticproductgdp/bulletins/gdpfirstquarterlyestimateuk/2025",
                    "GDP estimate, UK: 2025 - Office for National Statistics",
                    "Official ONS release: UK annual GDP growth was 1.1% in 2025.",
                    "<p>UK GDP grew 1.1% in 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.ons.gov.uk/economy/grossdomesticproductgdp/timeseries/ihyp/2025",
                    "UK GDP annual growth 2025 time series - ONS",
                    "ONS UK GDP growth 2025 series: 1.1%.",
                    "<p>1.1%.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                    status="robots",
                ),
                MockDoc(
                    "https://www.bbc.com/news/articles/uk-gdp-growth-2025-ons",
                    "UK GDP grew by 1.1% in 2025, ONS figures show",
                    "Official UK GDP growth reached 1.1% across 2025, according to Office for National Statistics data.",
                    "<p>UK GDP growth was 1.1% in 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.reuters.com/world/uk/uk-gdp-growth-2025-11-percent/",
                    "UK 2025 GDP growth confirmed at 1.1%",
                    "Britain's gross domestic product (GDP) expanded 1.1% in 2025.",
                    "<p>UK GDP expanded 1.1% in 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.statcan.gc.ca/en/daily/2025/gdp-annual-canada",
                    "Canada GDP growth 2025 - Statistics Canada",
                    "Canada's real GDP grew 1.5% in 2025.",
                    "<p>Canada GDP 1.5%.</p>",
                    "en",
                ),
                MockDoc(
                    "https://www.bbc.com/news/articles/uk-gdp-growth-2023",
                    "UK GDP grew 0.3% in 2023",
                    "UK gross domestic product expanded 0.3% in 2023.",
                    "<p>2023 GDP.</p>",
                    "en",
                ),
            ),
        ),
        # 6. France Energy / Electricity Prices (FR seed -> FR question)
        HeldOutCase(
            case_id="france_electricity_fr_fr",
            domain="energy_policy",
            covered_by_cues=True,
            seed_url="https://www.conso-info.civiscope-demo.org/factures/electricite-menages-2025",
            seed_lang="fr",
            seed_title="Factures des ménages en 2025 : ce qui change pour l'électricité en France",
            seed_body=(
                "<p>En 2025, les tarifs réglementés de l'électricité en France font l'objet "
                "d'une révision majeure pour les particuliers.</p>"
            ),
            question="De combien les prix de l'énergie ont-ils évolué en France en 2025 ?",
            catalog=(
                MockDoc(
                    "https://www.insee.fr/fr/statistiques/8675001",
                    "Prix de l'énergie en France en 2025 : baisse de 5,6 % sur un an",
                    "INSEE France 2025 : les prix de l'énergie reculent de 5,6 % en France sous l'effet de la baisse des tarifs d'électricité.",
                    "<p>En France en 2025, les prix de l'énergie ont baissé de 5,6 %.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.service-public.fr/particuliers/actualites/A18025-tarifs-energie-2025",
                    "Énergie en France 2025 : baisse des tarifs réglementés de l'électricité",
                    "Service-Public.fr : en février 2025, les tarifs réglementés de l'électricité baissent de 15 % en France.",
                    "<p>En 2025, les tarifs d'électricité en France baissent de 15 %.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.lemonde.fr/economie/article/2025/02/01/prix-energie-electricite-france-2025.html",
                    "Prix de l'énergie en France en 2025 : recul des tarifs d'électricité",
                    "Les prix de l'énergie en France diminuent en 2025 après le pic de 2022.",
                    "<p>Les prix de l'énergie en France reculent en 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.destatis.de/EN/Press/2025/energy-prices-germany-2025.html",
                    "Energy prices in Germany in 2025 - Destatis",
                    "Destatis release on German energy and electricity prices in 2025.",
                    "<p>Germany energy 2025.</p>",
                    "en",
                ),
                MockDoc(
                    "https://www.insee.fr/fr/statistiques/6450000",
                    "Prix de l'énergie en France en 2022 : forte hausse",
                    "En 2022, les prix de l'énergie en France ont bondi de 23 %.",
                    "<p>2022 energy prices.</p>",
                    "fr",
                ),
            ),
        ),
        # 7. UK Food Prices (EN seed -> FR question)
        HeldOutCase(
            case_id="uk_food_prices_en_fr",
            domain="food_retail",
            covered_by_cues=True,
            seed_url="https://www.retailnews.civiscope-demo.org/uk/supermarket-basket-2025",
            seed_lang="en",
            seed_title="UK supermarket shoppers face higher grocery bills in 2025",
            seed_body=(
                "<p>British households saw renewed upward pressure on supermarket food prices "
                "during autumn 2025.</p>"
            ),
            question="De combien les prix de l'alimentation ont-ils augmenté au Royaume-Uni en 2025 ?",
            catalog=(
                MockDoc(
                    "https://www.ons.gov.uk/economy/inflationandpriceindices/bulletins/foodprices/2025",
                    "UK food prices in 2025 - Office for National Statistics",
                    "Official ONS bulletin: UK food and non-alcoholic beverage prices rose 4.5% in 2025.",
                    "<p>UK food prices rose 4.5% in 2025.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.bbc.com/news/articles/uk-food-prices-2025-grocery",
                    "UK food prices rise 4.5% in 2025 as grocery costs climb",
                    "Food prices in the United Kingdom climbed 4.5% over the 12 months to autumn 2025.",
                    "<p>UK food prices rose 4.5% in 2025.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.theguardian.com/business/2025/10/22/uk-food-prices-2025-rise",
                    "UK food price rises hit 4.5% in 2025",
                    "Shoppers in the UK faced 4.5% food price growth in 2025.",
                    "<p>UK food prices rose 4.5%.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.ine.es/en/prensa/food_prices_spain_2025.htm",
                    "Spain food prices 2025 - INE",
                    "Food prices in Spain rose 2.1% in 2025.",
                    "<p>Spain food 2.1%.</p>",
                    "en",
                ),
            ),
        ),
        # 8. High-Speed Rail Infrastructure (FR seed -> EN question, UNCOVERED domain!)
        HeldOutCase(
            case_id="lyon_turin_rail_fr_en",
            domain="transport_infra",
            covered_by_cues=False,
            seed_url="https://www.alpes-presse.civiscope-demo.org/transport/chantier-lyon-turin-2025",
            seed_lang="fr",
            seed_title="Chantier ferroviaire Lyon-Turin : point d'étape sur le tunnel en 2025",
            seed_body=(
                "<p>Les travaux du tunnel de base de la ligne ferroviaire Lyon-Turin franchissent "
                "un nouveau jalon d'excavation en 2025.</p>"
                '<p><a href="https://www.alpes-presse.civiscope-demo.org/rubrique/transports">Rubrique transports</a></p>'
            ),
            question="When is the Lyon-Turin rail tunnel scheduled to open?",
            seed_links=(
                MockDoc(
                    "https://www.alpes-presse.civiscope-demo.org/rubrique/transports",
                    "Transports",
                    "Rubrique transports",
                    "<p>Rubrique.</p>",
                    "fr",
                ),
            ),
            catalog=(
                MockDoc(
                    "https://ec.europa.eu/transport/themes/infrastructure/lyon-turin-rail-tunnel-2025_en",
                    "Lyon-Turin rail tunnel 2025 progress: scheduled to open in 2033",
                    "European Commission TEN-T update 2025: the Lyon-Turin base rail tunnel is scheduled to enter service in 2033.",
                    "<p>The Lyon-Turin rail tunnel is scheduled to open in 2033.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.france24.com/en/europe/20250610-lyon-turin-rail-tunnel-opening-2033",
                    "Lyon-Turin high-speed rail tunnel set for 2033 opening",
                    "Officials confirmed in 2025 that the Lyon-Turin rail tunnel is expected to open in 2033.",
                    "<p>The Lyon-Turin tunnel is scheduled to open in 2033.</p>",
                    "en",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.lemonde.fr/economie/article/2025/06/10/lyon-turin-tunnel-mise-en-service-2033.html",
                    "Lyon-Turin : la mise en service du tunnel ferroviaire confirmée pour 2033",
                    "En 2025, le calendrier du tunnel ferroviaire Lyon-Turin prévoit une ouverture en 2033.",
                    "<p>Le tunnel Lyon-Turin doit ouvrir en 2033.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.alpes-presse.civiscope-demo.org/transport/manifestation-lyon-turin-2019",
                    "Manifestation contre le Lyon-Turin en 2019",
                    "Retour sur la manifestation de 2019 en Maurienne.",
                    "<p>2019 protest.</p>",
                    "fr",
                ),
            ),
        ),
        # 9. International Law / ICJ Ruling (EN seed -> FR question)
        HeldOutCase(
            case_id="icj_ruling_en_fr",
            domain="international_law",
            covered_by_cues=True,
            seed_url="https://www.diplomacy-wire.civiscope-demo.org/news/icj-hague-opinion-2025",
            seed_lang="en",
            seed_title="International Court of Justice delivers landmark 2025 opinion in The Hague",
            seed_body=(
                "<p>Judges at the International Court of Justice (ICJ) in The Hague delivered a "
                "major advisory opinion in 2025 on state legal obligations.</p>"
            ),
            question="Quelle est la décision de la Cour internationale de justice (CIJ) en 2025 ?",
            catalog=(
                MockDoc(
                    "https://www.icj-cij.org/en/case/187/advisory-opinion-2025",
                    "ICJ Advisory Opinion 2025 - International Court of Justice ruling",
                    "Official ICJ ruling 2025: the International Court of Justice affirmed binding state duties under international law.",
                    "<p>In its 2025 ruling, the ICJ affirmed binding legal obligations of states.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.un.org/en/global-issues/icj-advisory-opinion-ruling-2025",
                    "UN News: International Court of Justice 2025 ruling summary",
                    "United Nations summary of the 2025 International Court of Justice (ICJ) advisory ruling.",
                    "<p>UN summary of the 2025 ICJ decision.</p>",
                    "en",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.france24.com/fr/monde/20250723-cij-decision-cour-internationale-justice-2025",
                    "CIJ 2025 : la décision historique de la Cour internationale de justice",
                    "La Cour internationale de justice (CIJ) a rendu sa décision en 2025 à La Haye.",
                    "<p>La CIJ a rendu sa décision en 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.icj-cij.org/en/case/178/order-2020",
                    "ICJ Order 2020 - provisional measures",
                    "2020 ICJ provisional measures order.",
                    "<p>2020 order.</p>",
                    "en",
                ),
                MockDoc(
                    "https://x.com/CIJ_ICJ/status/2025072301",
                    "ICJ on X: 2025 ruling",
                    "Watch the 2025 ICJ advisory opinion reading live.",
                    "<p>Social.</p>",
                    "en",
                ),
            ),
        ),
        # 10. Higher Education / Tuition Policy (FR seed -> EN question, UNCOVERED domain!)
        HeldOutCase(
            case_id="france_tuition_fr_en",
            domain="education_policy",
            covered_by_cues=False,
            seed_url="https://www.campus-actu.civiscope-demo.org/universite/rentree-droits-inscription-2025",
            seed_lang="fr",
            seed_title="Rentrée universitaire 2025 en France : débats sur les droits d'inscription",
            seed_body=(
                "<p>À la rentrée 2025, les syndicats étudiants débattent du montant des droits "
                "d'inscription dans les universités publiques en France.</p>"
            ),
            question="How much are public university tuition fees in France in 2025?",
            catalog=(
                MockDoc(
                    "https://www.service-public.fr/particuliers/vosdroits/F2865-frais-inscription-universite-2025",
                    "Droits d'inscription à l'université en France en 2025 : 175 € en licence",
                    "Service-Public.fr 2025 : les droits d'inscription en université publique en France sont de 175 € en licence et 250 € en master.",
                    "<p>En 2025 en France, les droits d'inscription en licence sont de 175 euros.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.enseignementsup-recherche.gouv.fr/fr/droits-inscription-universite-2025",
                    "Ministère ESR : droits d'inscription universitaire en France 2025",
                    "Barème officiel 2025 des frais d'inscription en université publique en France : 175 € (licence), 250 € (master).",
                    "<p>Barème 2025 : 175 euros en licence, 250 euros en master.</p>",
                    "fr",
                    relevant=True,
                    primary=True,
                ),
                MockDoc(
                    "https://www.lemonde.fr/campus/article/2025/09/01/frais-inscription-universite-france-2025.html",
                    "Université en France en 2025 : 175 euros en licence, 250 euros en master",
                    "Les frais d'inscription dans les universités publiques françaises atteignent 175 euros en 2025.",
                    "<p>Les droits d'inscription sont de 175 euros en licence en 2025.</p>",
                    "fr",
                    relevant=True,
                ),
                MockDoc(
                    "https://www.gov.uk/student-finance/tuition-fees-2025",
                    "UK university tuition fees 2025 - GOV.UK",
                    "Tuition fees in the UK rise to 9,535 pounds in 2025.",
                    "<p>UK tuition fees.</p>",
                    "en",
                ),
            ),
        ),
    )


class CachedSearchProvider:
    name = "cached-heldout-search"
    endpoint = "https://search.civiscope-heldout.test/v1/search"
    max_results = 8

    def __init__(self, catalog: tuple[MockDoc, ...]) -> None:
        self.catalog = catalog
        self.queries_seen: list[str] = []

    def origin_rule(self) -> OriginRule:
        return OriginRule(
            scheme="https",
            host="search.civiscope-heldout.test",
            path_prefixes=("/v1/search",),
        )

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        self.queries_seen.append(query)
        q_toks = _toks(query)
        scored: list[tuple[float, int, MockDoc]] = []
        for idx, doc in enumerate(self.catalog):
            d_toks = _toks(f"{doc.title} {doc.snippet} {urlsplit(doc.url).path}")
            overlap = len(q_toks & d_toks)
            if overlap == 0:
                continue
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


async def eval_case(case: HeldOutCase) -> dict[str, Any]:
    all_docs = {doc.url: doc for doc in (*case.seed_links, *case.catalog)}
    seed_html = _html(case.seed_title, case.seed_body, lang=case.seed_lang)
    robots_blocked = {origin_of(d.url) for d in all_docs.values() if d.status == "robots"}

    async def fake_get(fetcher, url, *, internal_path=None, **_):
        if internal_path == "/robots.txt":
            if origin_of(url) in robots_blocked:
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
        provider = CachedSearchProvider(case.catalog)
        focus = QueryFocus.from_question(case.question)
        adapter = PublicSearchSource.for_seed_with_search(
            case.seed_url, (provider,), max_queries=MAX_CLAIM_QUERIES, question_focus=focus
        )
        req = AcquisitionRequest(
            run_id=f"heldout-{case.case_id}",
            investigation_id=f"inv-{case.case_id}",
            seed_url=case.seed_url,
            source_policy=adapter.policy.ref,
            max_depth=2,
            budget=AcquisitionBudget(
                max_page_fetches=5,
                max_discovery_requests=MAX_CLAIM_QUERIES,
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
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    seed_origin = origin_of(case.seed_url)
    fetched = [
        a.requested_url
        for a in run.acquisitions
        if a.discovery_method is not DiscoveryMethod.SEED and a.fetch_status is FetchStatus.FETCHED
    ]
    rel_total = sum(1 for d in case.catalog if d.relevant and d.status == "ok")
    rel_fetched = 0
    first_rank = None
    primary_fetched = False
    noise = 0
    ext_origins: set[str] = set()
    for idx, url in enumerate(fetched, start=1):
        if origin_of(url) != seed_origin:
            ext_origins.add(origin_of(url))
        doc = all_docs.get(url)
        if doc and doc.relevant:
            rel_fetched += 1
            if first_rank is None:
                first_rank = idx
            if doc.primary:
                primary_fetched = True
        else:
            noise += 1

    return {
        "case_id": case.case_id,
        "domain": case.domain,
        "covered_by_cues": case.covered_by_cues,
        "focus_arg": focus.argument(),
        "queries": provider.queries_seen,
        "rel_fetched": rel_fetched,
        "rel_total": rel_total,
        "recall": round(rel_fetched / max(rel_total, 1), 4),
        "hit": rel_fetched > 0,
        "first_rank": first_rank,
        "mrr": round(1.0 / first_rank, 4) if first_rank else 0.0,
        "ext_origins": len(ext_origins),
        "primary_fetched": primary_fetched,
        "primary_blocked": case.primary_blocked,
        "noise": noise,
        "non_seed_fetched": len(fetched),
        "latency_ms": elapsed_ms,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    open_p = [r for r in rows if not r["primary_blocked"]]
    blocked_p = [r for r in rows if r["primary_blocked"]]
    tot_f = sum(r["non_seed_fetched"] for r in rows)
    tot_r = sum(r["rel_fetched"] for r in rows)
    tot_n = sum(r["noise"] for r in rows)
    tot_q = sum(len(r["queries"]) for r in rows)
    return {
        "cases": n,
        "hit_rate": round(sum(r["hit"] for r in rows) / n, 4),
        "mean_recall": round(sum(r["recall"] for r in rows) / n, 4),
        "mrr": round(sum(r["mrr"] for r in rows) / n, 4),
        "mean_ext_origins": round(sum(r["ext_origins"] for r in rows) / n, 2),
        "open_primary": round(sum(r["primary_fetched"] for r in open_p) / max(len(open_p), 1), 4),
        "blocked_recovery": round(sum(r["hit"] for r in blocked_p) / max(len(blocked_p), 1), 4),
        "useful_per_fetch": round(tot_r / max(tot_f, 1), 4),
        "noise_rate": round(tot_n / max(tot_f, 1), 4),
        "rel_per_query": round(tot_r / max(tot_q, 1), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="run")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    cases = build_held_out_cases()
    rows = asyncio.run(_run_all(cases))
    overall = summarize(rows)
    covered = summarize([r for r in rows if r["covered_by_cues"]])
    uncovered = summarize([r for r in rows if not r["covered_by_cues"]])
    payload = {
        "label": args.label,
        "overall": overall,
        "covered": covered,
        "uncovered": uncovered,
        "cases": rows,
    }
    if args.json:
        args.json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\n=== {args.label} (10 unseen held-out cases) ===")
    for name, s in (("OVERALL  ", overall), ("COVERED  ", covered), ("UNCOVERED", uncovered)):
        print(
            f"  {name} (n={s['cases']:2d}): hit={s['hit_rate'] * 100:3.0f}% recall={s['mean_recall']:.3f} "
            f"MRR={s['mrr']:.3f} ext={s['mean_ext_origins']:.2f} primary={s['open_primary'] * 100:3.0f}% "
            f"useful/fetch={s['useful_per_fetch']:.3f} noise={s['noise_rate'] * 100:4.1f}% rel/q={s['rel_per_query']:.2f}"
        )
    for r in rows:
        tag = "cov" if r["covered_by_cues"] else "UNC"
        print(
            f"  [{tag}] {r['case_id']:26s} rel={r['rel_fetched']}/{r['rel_total']} "
            f"rank={str(r['first_rank']):4s} noise={r['noise']} q={r['queries']}"
        )


async def _run_all(cases: tuple[HeldOutCase, ...]) -> list[dict[str, Any]]:
    return [await eval_case(c) for c in cases]


if __name__ == "__main__":
    main()
