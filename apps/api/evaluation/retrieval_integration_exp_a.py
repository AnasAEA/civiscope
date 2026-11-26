# ruff: noqa: E501
"""Experiment A: independent structural cleaner robustness evaluation.

Compares unfiltered extraction, PR #80's text-regex filter (e0ca0af), Salah's S0-C DOM-aware
cleaner (7877e1b), and a conservative structural cleaner on a small, template-diverse corpus
outside train_9, bench_20, and the reserved ville_a holdout.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from lxml import html as lxml_html

from civiscope_api.acquisition.extract import (
    _BLOCK,
    _DROP,
    _DROP_AT_PAGE_LEVEL,
    EXTRACTION_METHOD,
    _content_root,
    _TextBuilder,
    extract_html,
)
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)

# ---------------------------------------------------------------------------
# Independent 12-document template-diverse evaluation corpus (6 FR, 6 EN).
# Synthetic fixtures created outside train_9, bench_20, and ville_a.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalDocSpec:
    doc_id: str
    language: str
    layout: str
    url: str
    html: str
    # Map passage substring -> (role: "evidence" | "boilerplate", category)
    # Matched against extracted passages in order; every passage must be labeled.
    passage_labels: tuple[tuple[str, str, str], ...]


INDEPENDENT_CORPUS: tuple[EvalDocSpec, ...] = (
    # 1. FR newsroom article with HTML5 <article><header><h1> genuine headline + cookie/nav/byline
    EvalDocSpec(
        doc_id="fr_01_article_header",
        language="fr",
        layout="article_with_html5_header",
        url="http://quotidien-local.example/pont-nord-fermeture.html",
        html="""<!doctype html><html lang="fr"><body>
        <header class="site-header"><nav><a href="/">Accueil</a> | <a href="/region">Région</a></nav></header>
        <div class="cookie-banner">Nous utilisons des cookies pour mesurer l'audience.</div>
        <article>
          <header class="article-header">
            <h1>Le pont nord reste fermé</h1>
            <p class="dateline">Publié le 14 novembre 2026</p>
          </header>
          <p>La mairie a prolongé la fermeture du pont nord pour trois semaines après la découverte d'une fissure sur la pile centrale.</p>
          <p>Le préfet confirme la fermeture du tunnel.</p>
          <div class="paywall-box"><p>Connectez-vous pour lire la suite de cet article.</p></div>
          <footer class="article-footer"><p><a href="/contact">Contacter la rédaction</a></p></footer>
        </article>
        </body></html>""",
        passage_labels=(
            ("Le pont nord reste fermé", "evidence", "article_header_headline"),
            ("Publié le 14 novembre 2026", "boilerplate", "date_or_byline"),
            ("La mairie a prolongé", "evidence", "body_claim"),
            ("Le préfet confirme la fermeture du tunnel.", "evidence", "repeated_assertion"),
            ("Connectez-vous pour lire", "boilerplate", "paywall_or_cookie"),
            ("Contacter la rédaction", "boilerplate", "footer_or_nav"),
        ),
    ),
    # 2. EN newsroom article with <article><header><h1> short unpunctuated headline + linked claim
    EvalDocSpec(
        doc_id="en_01_article_header_linked",
        language="en",
        layout="article_with_html5_header_and_linked_claim",
        url="http://metro-herald.example/water-lead-tests.html",
        html="""<!doctype html><html lang="en"><body>
        <nav class="navbar"><a href="/home">Home</a> <a href="/news">News</a></nav>
        <article>
          <header>
            <h1>Water lead tests failed</h1>
            <p class="timestamp">Published on November 14, 2026</p>
          </header>
          <p><a href="http://regulator.example/order-2026">The regional water board ordered an immediate flush of school pipes across District 4.</a></p>
          <p>Independent lab assays measured 28 micrograms per liter at three elementary schools.</p>
          <div class="links-box">
            <p>Related read:</p>
            <ul>
              <li><a href="/schools">School board budget overview</a></li>
              <li><a href="/weather">Weekend rain forecast</a></li>
            </ul>
          </div>
        </article>
        </body></html>""",
        passage_labels=(
            ("Water lead tests failed", "evidence", "article_header_headline"),
            ("Published on November 14, 2026", "boilerplate", "date_or_byline"),
            ("The regional water board ordered", "evidence", "linked_claim"),
            ("Independent lab assays measured", "evidence", "body_claim"),
            ("Related read:", "boilerplate", "section_lead_in"),
            ("School board budget overview", "boilerplate", "nav_link_item"),
            ("Weekend rain forecast", "boilerplate", "nav_link_item"),
        ),
    ),
    # 3. FR official decree inside <main> with evidence in <table> and numbered <ol>
    EvalDocSpec(
        doc_id="fr_02_official_table_list",
        language="fr",
        layout="main_official_table_and_ordered_list",
        url="http://prefecture-isere.example/arrete-nitrates.html",
        html="""<!doctype html><html lang="fr"><body>
        <main>
          <header class="header-pref">
            <h1>Arrêté préfectoral relatif aux nitrates</h1>
            <p class="metadata">Date du rapport : 12 novembre 2026</p>
          </header>
          <table>
            <thead><tr><th>Station</th><th>Mesure</th><th>Seuil</th></tr></thead>
            <tbody>
              <tr><td>Captage Belledonne</td><td>62 mg/L</td><td>50 mg/L</td></tr>
              <tr><td>Captage Chartreuse</td><td>18 mg/L</td><td>50 mg/L</td></tr>
            </tbody>
          </table>
          <ol>
            <li>1. La consommation d'eau du robinet est restreinte pour les nourrissons du secteur Est.</li>
            <li>2. Une distribution de bouteilles débute dès 14 heures en mairie.</li>
          </ol>
          <p>Le préfet confirme la fermeture du tunnel.</p>
        </main>
        </body></html>""",
        passage_labels=(
            ("Arrêté préfectoral relatif aux nitrates", "evidence", "article_header_headline"),
            ("Date du rapport : 12 novembre 2026", "boilerplate", "date_or_byline"),
            ("Station", "boilerplate", "table_header_or_meta"),
            ("Mesure", "boilerplate", "table_header_or_meta"),
            ("Seuil", "boilerplate", "table_header_or_meta"),
            ("Captage Belledonne", "evidence", "table_evidence"),
            ("62 mg/L", "evidence", "table_evidence"),
            ("50 mg/L", "evidence", "table_evidence"),
            ("Captage Chartreuse", "evidence", "table_evidence"),
            ("18 mg/L", "evidence", "table_evidence"),
            ("50 mg/L", "evidence", "table_evidence"),
            ("1. La consommation d'eau", "evidence", "list_evidence"),
            ("2. Une distribution de bouteilles", "evidence", "list_evidence"),
            ("Le préfet confirme la fermeture du tunnel.", "evidence", "repeated_assertion"),
        ),
    ),
    # 4. EN official inspection bulletin with <table> and dashed bullet list
    EvalDocSpec(
        doc_id="en_02_official_table_bullets",
        language="en",
        layout="main_official_bullets_and_table",
        url="http://safety-agency.example/bulletin-402.html",
        html="""<!doctype html><html lang="en"><body>
        <main>
          <div class="breadcrumb">Home > Bulletins > Recall 402</div>
          <h1>Safety recall of AeroBrake valves</h1>
          <p>Inspection findings:</p>
          <ul>
            <li>- Batch B-402 failed pressure testing at 140 bar.</li>
            <li>- Distributors must quarantine remaining units before Friday.</li>
          </ul>
          <table>
            <tr><td>Batch B-402</td><td>420 units affected</td></tr>
            <tr><td>Batch B-403</td><td>0 units affected</td></tr>
          </table>
          <p>The recall applies nationwide.</p>
        </main>
        </body></html>""",
        passage_labels=(
            ("Home > Bulletins > Recall 402", "boilerplate", "breadcrumb_or_cookie"),
            ("Safety recall of AeroBrake valves", "evidence", "headline"),
            ("Inspection findings:", "boilerplate", "section_lead_in"),
            ("- Batch B-402 failed pressure testing", "evidence", "list_evidence"),
            ("- Distributors must quarantine", "evidence", "list_evidence"),
            ("Batch B-402", "evidence", "table_evidence"),
            ("420 units affected", "evidence", "table_evidence"),
            ("Batch B-403", "evidence", "table_evidence"),
            ("0 units affected", "evidence", "table_evidence"),
            ("The recall applies nationwide.", "evidence", "short_claim"),
        ),
    ),
    # 5. FR quoted claim followed by refutation
    EvalDocSpec(
        doc_id="fr_03_quote_refutation",
        language="fr",
        layout="article_quote_and_refutation",
        url="http://verif-cite.example/dementi-mercure.html",
        html="""<!doctype html><html lang="fr"><body>
        <article>
          <header>
            <h1>Vérification sur la rivière Drac</h1>
          </header>
          <blockquote>« Les prélèvements municipaux montrent une contamination au mercure dans le Drac. »</blockquote>
          <p>Cette affirmation virale est fausse : les trois laboratoires agréés n'ont détecté aucune trace de mercure dans les échantillons du 10 novembre.</p>
          <p>Aucune fuite détectée</p>
        </article>
        </body></html>""",
        passage_labels=(
            ("Vérification sur la rivière Drac", "evidence", "article_header_headline"),
            ("Les prélèvements municipaux montrent", "evidence", "quoted_claim"),
            ("Cette affirmation virale est fausse", "evidence", "refutation"),
            ("Aucune fuite détectée", "evidence", "short_unpunctuated_claim"),
        ),
    ),
    # 6. EN quoted claim followed by refutation
    EvalDocSpec(
        doc_id="en_03_quote_refutation",
        language="en",
        layout="article_quote_and_refutation",
        url="http://fact-desk.example/transit-fare-denial.html",
        html="""<!doctype html><html lang="en"><body>
        <article>
          <header class="post-header">
            <h1>Transit authority denies midnight fare hike</h1>
          </header>
          <blockquote>"Metro fares will double starting Monday at midnight for all suburban commuters."</blockquote>
          <p>That claim is false. The transit board voted on Tuesday to freeze all suburban rail fares through 2027.</p>
          <p>The recall applies nationwide.</p>
        </article>
        </body></html>""",
        passage_labels=(
            ("Transit authority denies midnight fare hike", "evidence", "article_header_headline"),
            ("Metro fares will double starting Monday", "evidence", "quoted_claim"),
            ("That claim is false.", "evidence", "refutation"),
            ("The recall applies nationwide.", "evidence", "repeated_assertion"),
        ),
    ),
    # 7. FR body-only layout (no <article>/<main>) with cookie banner, sidebar div, and short headline
    EvalDocSpec(
        doc_id="fr_04_body_only_cookie_sidebar",
        language="fr",
        layout="body_only_with_chrome_divs",
        url="http://observatoire-local.example/tunnel-est.html",
        html="""<!doctype html><html lang="fr"><body>
        <header><p>Observatoire Local</p></header>
        <div class="cookie-notice"><p>Accepter tous les cookies pour continuer la navigation.</p></div>
        <div class="main-col">
          <h1>Fermeture du tunnel Est</h1>
          <p>Les capteurs de ventilation ont déclenché un arrêt automatique à 06h15.</p>
          <p>Le préfet confirme la fermeture du tunnel.</p>
        </div>
        <div class="sidebar">
          <p>À lire aussi</p>
          <p><a href="/trafic">État du trafic en temps réel</a></p>
        </div>
        <footer><p>Mentions légales</p></footer>
        </body></html>""",
        passage_labels=(
            ("Accepter tous les cookies", "boilerplate", "paywall_or_cookie"),
            ("Fermeture du tunnel Est", "evidence", "short_unpunctuated_claim"),
            ("Les capteurs de ventilation", "evidence", "body_claim"),
            ("Le préfet confirme la fermeture du tunnel.", "evidence", "repeated_assertion"),
            ("À lire aussi", "boilerplate", "sidebar_chrome"),
            ("État du trafic en temps réel", "boilerplate", "nav_link_item"),
        ),
    ),
    # 8. EN body-only layout with repeated assertion + linked claim + legal badge
    EvalDocSpec(
        doc_id="en_04_body_only_repeated",
        language="en",
        layout="body_only_with_repeated_and_links",
        url="http://wire-dispatch.example/valve-update.html",
        html="""<!doctype html><html lang="en"><body>
        <div class="banner">Breaking News Wire</div>
        <h2>AeroBrake valve recall expands</h2>
        <p>The recall applies nationwide.</p>
        <p><a href="http://safety-agency.example/bulletin-402.html">Regulators confirmed 420 defective valves were shipped to regional depots.</a></p>
        <div class="legal"><p>All rights reserved Wire Dispatch 2026.</p></div>
        </body></html>""",
        passage_labels=(
            ("Breaking News Wire", "boilerplate", "banner_chrome"),
            ("AeroBrake valve recall expands", "evidence", "short_unpunctuated_claim"),
            ("The recall applies nationwide.", "evidence", "repeated_assertion"),
            ("Regulators confirmed 420 defective valves", "evidence", "linked_claim"),
            ("All rights reserved Wire Dispatch 2026.", "boilerplate", "legal_footer"),
        ),
    ),
    # 9. FR wire syndication repeating legitimate assertion (4th occurrence -> triggers repeated_count >= 4)
    EvalDocSpec(
        doc_id="fr_05_wire_repeat",
        language="fr",
        layout="article_wire_repeat",
        url="http://depeche-alpes.example/tunnel-communique.html",
        html="""<!doctype html><html lang="fr"><body>
        <article>
          <p class="metastamp">Dépêche du 14 novembre 2026</p>
          <h1>Circulation interrompue sous le massif</h1>
          <p>Le préfet confirme la fermeture du tunnel.</p>
          <p>Les poids lourds sont déviés par la départementale 1091 jusqu'à nouvel ordre.</p>
        </article>
        </body></html>""",
        passage_labels=(
            ("Dépêche du 14 novembre 2026", "boilerplate", "date_or_byline"),
            ("Circulation interrompue sous le massif", "evidence", "headline"),
            ("Le préfet confirme la fermeture du tunnel.", "evidence", "repeated_assertion"),
            ("Les poids lourds sont déviés", "evidence", "body_claim"),
        ),
    ),
    # 10. EN wire syndication repeating legitimate assertion (4th occurrence -> triggers repeated_count >= 4)
    EvalDocSpec(
        doc_id="en_05_wire_repeat",
        language="en",
        layout="article_wire_repeat",
        url="http://auto-wire.example/recall-brief.html",
        html="""<!doctype html><html lang="en"><body>
        <article>
          <p class="dateline">November 14, 2026</p>
          <h1>Suppliers halt AeroBrake shipments</h1>
          <p>The recall applies nationwide.</p>
          <p>Dealerships received stop-sale notices early Thursday morning.</p>
        </article>
        </body></html>""",
        passage_labels=(
            ("November 14, 2026", "boilerplate", "date_or_byline"),
            ("Suppliers halt AeroBrake shipments", "evidence", "headline"),
            ("The recall applies nationwide.", "evidence", "repeated_assertion"),
            ("Dealerships received stop-sale notices", "evidence", "body_claim"),
        ),
    ),
    # 11. FR press release with corporate wrapper class & archive banner + short claim
    EvalDocSpec(
        doc_id="fr_06_archive_and_claim",
        language="fr",
        layout="article_with_archive_banner",
        url="http://archives-presse.example/bilan-tunnel.html",
        html="""<!doctype html><html lang="fr"><body>
        <article>
          <div class="archive-banner"><p>Mode archive web - version figée</p></div>
          <header>
            <h2>Bilan technique de l'incident</h2>
          </header>
          <p>Le préfet confirme la fermeture du tunnel.</p>
          <p>Les experts excluent tout risque d'effondrement mais exigent le remplacement de deux ventilateurs.</p>
          <p><a href="http://prefecture.example/rapport.pdf">Télécharger le rapport complet de l'inspection des tunnels 2026.</a></p>
        </article>
        </body></html>""",
        passage_labels=(
            ("Mode archive web", "boilerplate", "archive_banner"),
            ("Bilan technique de l'incident", "evidence", "article_header_headline"),
            ("Le préfet confirme la fermeture du tunnel.", "evidence", "repeated_assertion"),
            ("Les experts excluent tout risque", "evidence", "body_claim"),
            ("Télécharger le rapport complet", "boilerplate", "nav_link_item"),
        ),
    ),
    # 12. EN civic portal with nested <article><header> + cookie + table + repeated assertion
    EvalDocSpec(
        doc_id="en_06_civic_portal",
        language="en",
        layout="article_header_with_metadata_and_cookie",
        url="http://city-portal.example/recall-notice.html",
        html="""<!doctype html><html lang="en"><body>
        <article>
          <div class="cookie"><p>Manage cookie preferences</p></div>
          <header class="article-head">
            <h1>City fleet pauses AeroBrake buses</h1>
            <p class="byline">Published: November 15, 2026</p>
          </header>
          <p>The recall applies nationwide.</p>
          <p>Fourteen articulated buses were pulled from Route 9 pending valve replacement.</p>
          <p>No injuries reported</p>
          <div class="footer-links"><p><a href="/privacy">Privacy Policy</a></p></div>
        </article>
        </body></html>""",
        passage_labels=(
            ("Manage cookie preferences", "boilerplate", "paywall_or_cookie"),
            ("City fleet pauses AeroBrake buses", "evidence", "article_header_headline"),
            ("Published: November 15, 2026", "boilerplate", "date_or_byline"),
            ("The recall applies nationwide.", "evidence", "repeated_assertion"),
            ("Fourteen articulated buses were pulled", "evidence", "body_claim"),
            ("No injuries reported", "evidence", "short_unpunctuated_claim"),
            ("Privacy Policy", "boilerplate", "footer_or_nav"),
        ),
    ),
)


# ---------------------------------------------------------------------------
# DOM profiling (mirroring extract_html exactly)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PassageProfile:
    doc_id: str
    passage_id: str
    start: int
    end: int
    text: str
    block_tag: str
    ancestor_tags: tuple[str, ...]
    css_tokens: frozenset[str]
    link_density: float
    repeated_count: int
    in_article_or_main_header: bool
    role: str
    category: str


def _split_css_tokens(attr_val: str | None) -> list[str]:
    if not attr_val:
        return []
    return [tok for tok in re.split(r"[^a-z0-9]+", attr_val.lower()) if tok]


def trace_dom_blocks(raw_html: bytes) -> list[tuple[str, str, tuple[str, ...], frozenset[str]]]:
    parser = lxml_html.HTMLParser(encoding="utf-8", remove_comments=True, remove_pis=True)
    doc = lxml_html.document_fromstring(raw_html, parser=parser)
    root, page_level = _content_root(doc)
    builder = _TextBuilder()
    ctx_per_passage: list[tuple[str, tuple[str, ...], frozenset[str]]] = []
    cur_ctx: tuple[str, tuple[str, ...], frozenset[str]] | None = None

    def flush() -> None:
        nonlocal cur_ctx
        prev = len(builder.passages)
        builder.end_paragraph()
        if len(builder.passages) > prev and cur_ctx is not None:
            ctx_per_passage.append(cur_ctx)
        cur_ctx = None

    def add_piece(piece: str, ancestors: list[lxml_html.HtmlElement]) -> None:
        nonlocal cur_ctx
        was_none = builder._paragraph_start is None
        builder.add(piece)
        if was_none and builder._paragraph_start is not None:
            tags = tuple(a.tag for a in ancestors if isinstance(a.tag, str))
            block_tag = next(
                (t for t in reversed(tags) if t in _BLOCK), tags[-1] if tags else "body"
            )
            tokens: set[str] = set()
            for anc in ancestors:
                tokens.update(_split_css_tokens(anc.get("class")))
                tokens.update(_split_css_tokens(anc.get("id")))
                tokens.update(_split_css_tokens(anc.get("role")))
            cur_ctx = (block_tag, tags, frozenset(tokens))

    stack: list[tuple[lxml_html.HtmlElement, bool, list[lxml_html.HtmlElement]]] = [
        (root, False, [root])
    ]
    while stack:
        node, leaving, path = stack.pop()
        tag = node.tag if isinstance(node.tag, str) else ""
        if leaving:
            if tag in _BLOCK:
                flush()
            if node.tail and node is not root:
                add_piece(node.tail, path[:-1] or [root])
            continue
        if not tag or tag in _DROP or (page_level and tag in _DROP_AT_PAGE_LEVEL):
            if node.tail and node is not root:
                add_piece(node.tail, path[:-1] or [root])
            continue
        if tag in _BLOCK:
            flush()
        stack.append((node, True, path))
        if node.text:
            add_piece(node.text, path)
        for child in reversed(node):
            stack.append((child, False, [*path, child]))
    flush()
    full_text = builder.text()
    return [
        (full_text[s:e], b_tag, anc_tags, css_toks)
        for (s, e), (b_tag, anc_tags, css_toks) in zip(
            builder.passages, ctx_per_passage, strict=True
        )
    ]


# ---------------------------------------------------------------------------
# Exact copies of PR #80 (e0ca0af), Salah S0-C (7877e1b), and Conservative cleaner
# ---------------------------------------------------------------------------

_SYNTHETIC_BANNERS = frozenset({"contenu synthétique", "contenu synthetique", "synthetic content"})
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
        "navigation",
        "dans cette édition",
        "à lire aussi",
        "ressources et documents",
        "ressources et réactions",
    }
)
_GENERAL_PAYWALL_PREFIXES = (
    "connectez-vous pour ",
    "abonnez-vous pour ",
    "veuillez insérer votre carte",
    "authentification ",
    "accès défense requis",
    "accès chercheur requis",
)
_MONTHS = (
    "janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|septembre|octobre|novembre|"
    "décembre|decembre|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|january|february|march|"
    "april|june|july|august|september|october|november|december"
)
_DATE_LINE_RE = re.compile(
    r"^(?:"
    r"publi[ée]\s+le\b|published(?:\s+on)?\s*:?|date\s+(?:du\s+rapport|d['’]édition(?:\s+du\s+rapport)?)?\s*:|"
    r"observation\s+du\b|diffus[ée]\s+le\b|post[ée]\s+(?:le|par)\b|fait\s+le\b|"
    r"article\s+publi[ée]\s+le\b|d[ée]p[êe]che\s+du\b|commit\s+from\s*:|"
    r"article\s+syndiqu[ée]\s*\||flux\s+syndiqu[ée]\s*-|source\s*:\s*|"
    r"[ée]dition\s+du\b|mise\s+[àa]\s+jour\b|alerte\s+publi[ée]e\s+le\b|"
    r"le\s+\d{1,2}\s+(?:" + _MONTHS + r")\b|"
    r"\d{1,2}\s+(?:" + _MONTHS + r")\s+\d{4}\b|"
    r"(?:" + _MONTHS + r")\s+\d{1,2},\s+\d{4}\b|"
    r"[a-z0-9\s\-']+-\s+\d{1,2}\s+(?:" + _MONTHS + r")\s+\d{4}"
    r")",
    re.IGNORECASE,
)

# PR #80 (e0ca0af)
_PR80_PAYWALL_EXACT = _GENERAL_PAYWALL_EXACT | frozenset(
    {"metrics", "dépôt sécurisé", "action en justice", "fuite de données massive", "république"}
)
_PR80_NAV_PREFIXES = (
    "- ",
    "↪",
    "▶",
    "🔗",
    "➡️",
    ">>> ",
    "> la ",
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
    "fichiers analysés :",
    "taux de biais :",
    "statut :",
)


def classify_pr80(p: PassageProfile) -> tuple[bool, str]:
    stripped = p.text.strip()
    if not stripped:
        return False, "empty"
    low = stripped.casefold()
    n = len(stripped)
    if low in _SYNTHETIC_BANNERS:
        return False, "synthetic_banner"
    if p.repeated_count >= 4 and n < 60:
        return False, "repeated_boilerplate"
    if low in _PR80_PAYWALL_EXACT or low.startswith(
        (*_GENERAL_PAYWALL_PREFIXES, "top secret - niveau", "format : ", "source : ", "tree: /")
    ):
        return False, "paywall_or_chrome"
    if low.startswith(_ARCHIVE_PREFIXES):
        return False, "archive_banner"
    if n < 120 and (
        _DATE_LINE_RE.match(stripped)
        or re.match(r"^(?:analyse\s+algorithmique\s*-|syndicalisme\s*-\s*\d)", stripped, re.I)
    ):
        return False, "date_or_byline"
    if n < 100 and stripped.endswith(":"):
        return False, "section_header"
    if n < 120 and low.startswith(_PR80_NAV_PREFIXES):
        return False, "navigation_or_link"
    if n <= 45 and not any(ch in stripped for ch in (".", "!", "?", ":", "%", "$", "€")):
        words = stripped.split()
        if len(words) <= 6 and not any(w.isdigit() for w in words):
            return False, "short_label"
    return True, "kept"


# Salah S0-C (7877e1b exact rules)
_DOM_CHROME_TOKENS = frozenset(
    {
        "navbar",
        "intranet",
        "sidebar",
        "side",
        "timestamp",
        "dateline",
        "metadata",
        "metainfo",
        "metastamp",
        "seal",
        "legal",
        "paywall",
        "breadcrumb",
        "breadcrumbs",
        "cookie",
        "banner",
        "badge",
    }
)
_DOM_CHROME_PAIRS = (
    ("synthetic", "notice"),
    ("header", "logo"),
    ("header", "corp"),
    ("header", "pref"),
    ("republique", "header"),
    ("dashboard", "header"),
    ("col", "side"),
    ("footer", "links"),
    ("footer", "legal"),
    ("footer", "ref"),
    ("link", "cluster"),
    ("link", "network"),
    ("link", "section"),
    ("links", "box"),
    ("ref", "box"),
    ("ref", "link"),
    ("market", "data"),
    ("data", "badge"),
    ("meta", "info"),
    ("meta", "data"),
    ("meta", "stamp"),
    ("date", "line"),
    ("date", "tag"),
    ("date", "right"),
)
_GENERAL_NAV_BULLET_PREFIXES = ("- ", "↪", "▶", "🔗", "➡️", ">>> ", "[+] ", ">> ")


def classify_salah_s0c(p: PassageProfile) -> tuple[bool, str]:
    stripped = p.text.strip()
    if not stripped:
        return False, "empty"
    low = stripped.casefold()
    n = len(stripped)
    toks = p.css_tokens
    anc = set(p.ancestor_tags)

    if p.link_density >= 0.75 and n < 240:
        return False, f"high_link_density({p.link_density:.2f})"
    if anc & {"header", "footer", "nav", "aside"}:
        return False, "dom_chrome_tag"

    is_primary_headline = p.block_tag in {"h1", "h2"}
    if not is_primary_headline:
        if toks & _DOM_CHROME_TOKENS:
            return False, "dom_chrome_class"
        if any(a in toks and b in toks for a, b in _DOM_CHROME_PAIRS):
            return False, "dom_chrome_class"

    if p.repeated_count >= 4 and n < 60:
        return False, "repeated_boilerplate"
    if low in _SYNTHETIC_BANNERS or low == "metrics":
        return False, "synthetic_or_widget_banner"
    if low.startswith(_ARCHIVE_PREFIXES):
        return False, "archive_banner"
    if low in _GENERAL_PAYWALL_EXACT or low.startswith(_GENERAL_PAYWALL_PREFIXES):
        return False, "paywall_or_chrome"
    if n < 120 and _DATE_LINE_RE.match(stripped):
        return False, "date_or_byline"
    if n < 90 and stripped.endswith(":") and not is_primary_headline:
        return False, "section_lead_in"
    if n < 120 and low.startswith(_GENERAL_NAV_BULLET_PREFIXES):
        return False, "nav_bullet"
    return True, "kept"


# Conservative structural cleaner (fixes S0-C's bugs without corpus literals or cross-doc repetition)
_CONSERVATIVE_CHROME_TOKENS = frozenset(
    {
        "navbar",
        "sidebar",
        "timestamp",
        "dateline",
        "metadata",
        "metainfo",
        "metastamp",
        "legal",
        "paywall",
        "breadcrumb",
        "breadcrumbs",
        "cookie",
        "banner",
    }
)
_CONSERVATIVE_CHROME_PAIRS = (
    ("synthetic", "notice"),
    ("footer", "links"),
    ("footer", "legal"),
    ("links", "box"),
    ("link", "cluster"),
    ("link", "network"),
    ("link", "section"),
    ("meta", "info"),
    ("meta", "data"),
    ("meta", "stamp"),
    ("date", "line"),
    ("date", "tag"),
)


def classify_conservative(p: PassageProfile) -> tuple[bool, str]:
    """Conservative DOM-structural cleaner.

    Key fixes vs Salah S0-C:
    1. Protect primary h1/h2 headlines even when inside <article><header> or <main><header>.
    2. Only drop <header> chrome for non-headline elements; still drop <footer>/<nav>/<aside>.
    3. Restrict link-density dropping to short nav/link-list items (n < 120 and either not a
       sentence with punctuation, or inside <li>/<footer>/<nav>/<aside>/link-box), preserving
       full linked claim sentences in <p>.
    4. Never drop evidence inside <table>/<td>/<li> solely because of a leading "- " bullet.
    5. Disable cross-document repetition dropping (unsafe for wire syndication / repeated claims).
    6. Remove corpus-specific literals like "metrics".
    """
    stripped = p.text.strip()
    if not stripped:
        return False, "empty"
    low = stripped.casefold()
    n = len(stripped)
    toks = p.css_tokens
    anc = set(p.ancestor_tags)
    is_primary_headline = p.block_tag in {"h1", "h2"}

    # Always drop explicit non-content containers (footer, nav, aside).
    if anc & {"footer", "nav", "aside"}:
        return False, "dom_chrome_tag"

    # Inside <header>, keep primary h1/h2 headlines; drop metadata/bylines/logos.
    if "header" in anc and not is_primary_headline:
        return False, "header_non_headline"

    # High link density: drop nav/menu items and short link labels, NOT full linked claim sentences.
    if p.link_density >= 0.85 and not is_primary_headline:
        in_list_or_link_box = p.block_tag == "li" or any(
            a in toks and b in toks for a, b in _CONSERVATIVE_CHROME_PAIRS
        )
        ends_like_sentence = stripped.endswith((".", "!", "?")) and len(stripped.split()) >= 8
        if in_list_or_link_box or (n < 120 and not ends_like_sentence):
            return False, f"nav_link_density({p.link_density:.2f})"

    if not is_primary_headline:
        if toks & _CONSERVATIVE_CHROME_TOKENS:
            return False, "dom_chrome_class"
        if any(a in toks and b in toks for a, b in _CONSERVATIVE_CHROME_PAIRS):
            return False, "dom_chrome_class"

    if low in _SYNTHETIC_BANNERS:
        return False, "synthetic_banner"
    if low.startswith(_ARCHIVE_PREFIXES):
        return False, "archive_banner"
    if low in _GENERAL_PAYWALL_EXACT or low.startswith(_GENERAL_PAYWALL_PREFIXES):
        return False, "paywall_or_chrome"
    if n < 120 and _DATE_LINE_RE.match(stripped):
        return False, "date_or_byline"
    if n < 90 and stripped.endswith(":") and not is_primary_headline:
        return False, "section_lead_in"
    return True, "kept"


def main() -> None:
    t0 = time.perf_counter()
    policy = SourcePolicyRef(policy_id="eval-independent-exp-a", version="1")
    collected_at = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)

    docs_artifacts: list[tuple[EvalDocSpec, ArtifactVersion, list[tuple]]] = []
    text_doc_freq: Counter[str] = Counter()

    for spec in INDEPENDENT_CORPUS:
        raw = spec.html.encode("utf-8")
        ex = extract_html(raw, base_url=spec.url, content_type="text/html; charset=utf-8")
        traced = trace_dom_blocks(raw)
        assert len(traced) == len(ex.passages), (
            f"{spec.doc_id}: traced {len(traced)} != extracted {len(ex.passages)}"
        )
        art_id = artifact_id_for(spec.url)
        t_dig = text_digest(ex.text)
        ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
        art = ArtifactVersion(
            artifact_id=art_id,
            version_id=ver_id,
            source_url=spec.url,
            provenance=ProvenanceRef(
                run_id="run-exp-a",
                requested_url=spec.url,
                collected_at=collected_at,
                connector=ConnectorKind.FIXTURE,
                source_policy=policy,
                discovery_method=DiscoveryMethod.SEED,
            ),
            title=ex.title,
            language=ex.language,
            text=ex.text,
            passages=tuple(
                Passage(passage_id=f"p{i:04d}", start=s, end=e)
                for i, (s, e) in enumerate(ex.passages)
            ),
            extraction=EXTRACTION_METHOD,
            content_digest=sha256_digest(raw),
            text_digest=t_dig,
            declared_published_at=ex.declared_published_at,
        )
        # Verify span immutability invariant on every passage
        for p in art.passages:
            sp = art.span(p.start, p.end)
            assert art.supports(sp), f"Span invariant failed on {spec.doc_id}:{p.passage_id}"

        for t in {art.passage_text(p).strip() for p in art.passages}:
            if t:
                text_doc_freq[t] += 1
        docs_artifacts.append((spec, art, list(zip(art.passages, traced, strict=True))))
        # Attach extracted links via closure below
    # Build profiles
    profiles: list[PassageProfile] = []
    for spec, art, pairs in docs_artifacts:
        ex = extract_html(
            spec.html.encode("utf-8"), base_url=spec.url, content_type="text/html; charset=utf-8"
        )
        assert len(pairs) == len(spec.passage_labels), (
            f"{spec.doc_id}: got {len(pairs)} passages ({[art.passage_text(p) for p, _ in pairs]}), "
            f"expected {len(spec.passage_labels)}"
        )
        for (passage, (traced_txt, b_tag, anc_tags, css_toks)), (substr, role, cat) in zip(
            pairs, spec.passage_labels, strict=True
        ):
            p_txt = art.passage_text(passage)
            assert p_txt == traced_txt
            assert substr in p_txt, (
                f"{spec.doc_id}:{passage.passage_id}: {substr!r} not in {p_txt!r}"
            )
            p_len = max(1, passage.end - passage.start)
            linked_chars = sum(
                max(0, min(passage.end, lnk.end) - max(passage.start, lnk.start))
                for lnk in ex.links
                if lnk.start is not None and lnk.end is not None
            )
            profiles.append(
                PassageProfile(
                    doc_id=spec.doc_id,
                    passage_id=passage.passage_id,
                    start=passage.start,
                    end=passage.end,
                    text=p_txt,
                    block_tag=b_tag,
                    ancestor_tags=anc_tags,
                    css_tokens=css_toks,
                    link_density=round(min(1.0, linked_chars / p_len), 4),
                    repeated_count=text_doc_freq.get(p_txt.strip(), 1),
                    in_article_or_main_header=(
                        "header" in anc_tags and bool(set(anc_tags) & {"article", "main"})
                    ),
                    role=role,
                    category=cat,
                )
            )

    cleaners = {
        "raw_unfiltered": lambda p: (bool(p.text.strip()), "kept"),
        "pr80_regex": classify_pr80,
        "salah_s0c": classify_salah_s0c,
        "conservative_dom": classify_conservative,
    }

    summary: dict[str, dict] = {}
    for name, fn in cleaners.items():
        ev_total = ev_kept = bp_total = bp_dropped = 0
        dropped_evidence: list[dict] = []
        kept_boilerplate: list[dict] = []
        cat_stats: dict[str, dict[str, int]] = {}

        for p in profiles:
            kept, reason = fn(p)
            cs = cat_stats.setdefault(p.category, {"total": 0, "kept": 0, "dropped": 0})
            cs["total"] += 1
            cs["kept" if kept else "dropped"] += 1
            if p.role == "evidence":
                ev_total += 1
                if kept:
                    ev_kept += 1
                else:
                    dropped_evidence.append(
                        {
                            "doc_id": p.doc_id,
                            "passage_id": p.passage_id,
                            "category": p.category,
                            "block_tag": p.block_tag,
                            "ancestors": list(p.ancestor_tags),
                            "link_density": p.link_density,
                            "repeated_count": p.repeated_count,
                            "reason": reason,
                            "text": p.text,
                        }
                    )
            else:
                bp_total += 1
                if not kept:
                    bp_dropped += 1
                else:
                    kept_boilerplate.append(
                        {
                            "doc_id": p.doc_id,
                            "passage_id": p.passage_id,
                            "category": p.category,
                            "text": p.text,
                        }
                    )

        summary[name] = {
            "evidence_kept": ev_kept,
            "evidence_total": ev_total,
            "evidence_recall": round(ev_kept / ev_total, 4),
            "evidence_loss_count": ev_total - ev_kept,
            "boilerplate_dropped": bp_dropped,
            "boilerplate_total": bp_total,
            "boilerplate_removal_rate": round(bp_dropped / bp_total, 4),
            "category_breakdown": cat_stats,
            "dropped_evidence": dropped_evidence,
            "kept_boilerplate": kept_boilerplate,
        }

    out = {
        "experiment": "A_structural_cleaner_robustness",
        "documents": len(INDEPENDENT_CORPUS),
        "total_passages": len(profiles),
        "evidence_passages": sum(1 for p in profiles if p.role == "evidence"),
        "boilerplate_passages": sum(1 for p in profiles if p.role == "boilerplate"),
        "span_invariants_verified": True,
        "runtime_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "results": summary,
    }
    out_dir = (
        Path(__file__).resolve().parents[3]
        / "docs/evaluation/results/retrieval-integration-2026-11-26"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "exp_a_cleaner_robustness.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Wrote {out_path} ({out['documents']} docs, {out['total_passages']} passages)")
    print(
        f"{'Cleaner':<20} {'Ev Kept':<12} {'Ev Loss':<10} {'BP Removed':<14} {'Header H1/H2 Kept'}"
    )
    for name, s in summary.items():
        hdr = s["category_breakdown"].get("article_header_headline", {})
        print(
            f"{name:<20} {s['evidence_kept']}/{s['evidence_total']} ({s['evidence_recall']:.1%})  "
            f"{s['evidence_loss_count']:<10} {s['boilerplate_dropped']}/{s['boilerplate_total']} "
            f"({s['boilerplate_removal_rate']:.1%})   {hdr.get('kept', 0)}/{hdr.get('total', 0)}"
        )
    print("\n--- Dropped evidence under Salah S0-C ---")
    for item in summary["salah_s0c"]["dropped_evidence"]:
        print(
            f"  [{item['category']}] {item['doc_id']}:{item['passage_id']} ({item['reason']}): {item['text']!r}"
        )
    print("\n--- Dropped evidence under PR #80 ---")
    for item in summary["pr80_regex"]["dropped_evidence"]:
        print(
            f"  [{item['category']}] {item['doc_id']}:{item['passage_id']} ({item['reason']}): {item['text']!r}"
        )
    print("\n--- Dropped evidence under Conservative DOM ---")
    for item in summary["conservative_dom"]["dropped_evidence"]:
        print(
            f"  [{item['category']}] {item['doc_id']}:{item['passage_id']} ({item['reason']}): {item['text']!r}"
        )


if __name__ == "__main__":
    main()
