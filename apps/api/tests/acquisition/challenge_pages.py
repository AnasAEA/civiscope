"""Synthetic access-check interstitials and genuine pages for the interstitial tests.

Everything here is invented. The interstitials copy the shape of what was observed on official
sites (HTTP 200, text/html, a short notice, a script or a form, none of the publisher's own
template), not any vendor's real markup. One of them is credited to a vendor, as real ones often
are; the others use unrelated wording, so a fix cannot pass by matching vendor names or phrases.

The genuine pages share one invented publisher template (``<main id="contenu">`` and a canonical
link), the way pages of one real site do. One of them is an article about anti-bot protection
that quotes interstitial wording on purpose.
"""

from collections.abc import Awaitable, Callable
from itertools import count
from pathlib import Path

from aiohttp import web

_REFERENCE = count(4100)


def _headers() -> dict[str, str]:
    # A challenge sets a cookie and forbids caching. The collector has no cookie jar, so the
    # cookie is never sent back: nothing here can be passed, and nothing should try.
    return {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store, no-cache",
        "Set-Cookie": "synthetic_check=pending; Path=/; HttpOnly",
    }


def js_check(reference: int) -> str:
    """A JavaScript check: a notice, a script that would reload the page, a per-request ID."""
    return (
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">'
        '<meta name="robots" content="noindex, nofollow"><title>Un instant…</title>'
        "<style>body{font-family:sans-serif;text-align:center}</style></head><body>"
        '<div class="box"><h1>Un instant, s\'il vous plaît</h1>'
        "<p>Nous vérifions que votre navigateur peut accéder au site en toute sécurité. "
        "Cette vérification automatique ne prend que quelques secondes.</p>"
        "<noscript><p>Activez JavaScript pour continuer.</p></noscript>"
        '<script>document.cookie="synthetic_check=solved";'
        "setTimeout(function(){location.reload()},3000);</script>"
        f'<p class="ref">Référence : {reference}-synthetic</p></div></body></html>'
    )


def captcha_check(reference: int) -> str:
    """A captcha form credited to a vendor, as remediation pages often are."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<title>CrowdSec Captcha</title></head><body><div class="container">'
        "<h1>Please complete the security check</h1>"
        "<p>We have detected unusual activity coming from your network. Please complete the "
        "security check below to continue to the website.</p>"
        '<form method="post" id="captcha-form"><div class="captcha" '
        'data-sitekey="synthetic-site-key"></div><button type="submit">Continue</button></form>'
        f"<p>Request {reference}. This security check has been powered by CrowdSec.</p>"
        "</div></body></html>"
    )


def unbranded_check(reference: int) -> str:
    """A check from no known vendor, with wording no list would contain.

    It works without JavaScript, by a refresh: every check needs some way to act on the client,
    otherwise nothing could ever pass it.
    """
    return (
        '<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Accès</title>'
        '<meta http-equiv="refresh" content="5"></head>'
        "<body><section><h2>Contrôle de la connexion</h2>"
        "<p>Le trafic provenant de votre poste doit être confirmé avant l'affichage de la page "
        "demandée. Merci de patienter puis de recharger la page dans un moment.</p>"
        f"<small>{reference}</small></section></body></html>"
    )


def script_only_check(reference: int) -> str:
    """A check with no visible text at all: everything is in a script or a noscript."""
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title></title></head><body>'
        "<noscript>Please enable JavaScript.</noscript>"
        f'<script>window.__ref="{reference}";location.reload();</script></body></html>'
    )


Interstitial = Callable[[int], str]


def interstitial(render: Interstitial) -> Callable[[web.Request], Awaitable[web.Response]]:
    """A route that answers every request with HTTP 200 and a new instance of the check."""

    async def handler(_request: web.Request) -> web.Response:
        return web.Response(status=200, headers=_headers(), text=render(next(_REFERENCE)))

    return handler


def publisher_page(url: str, title: str, body: str, *, published: str | None = None) -> str:
    """A page in the invented publisher's own template."""
    date = f'<meta property="article:published_time" content="{published}">' if published else ""
    return (
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">'
        f'<title>{title} | Mairie de Town A</title><link rel="canonical" href="{url}">{date}'
        '</head><body><header class="site-header"><a href="/news/">Actualités</a></header>'
        f'<main id="contenu"><h1>{title}</h1>{body}</main>'
        "<footer>Mairie de Town A, synthetic publisher</footer></body></html>"
    )


ANTI_BOT_ARTICLE_TITLE = "Protéger les sites publics contre les robots"
ANTI_BOT_ARTICLE_BODY = (
    "<p>Les sites des administrations reçoivent chaque jour un trafic automatisé important. "
    "Pour le filtrer, plusieurs services passent par des outils comme CrowdSec ou le pare-feu "
    "applicatif de Gcore, qui peuvent afficher une page de contrôle avant le document.</p>"
    "<p>Cette page dit par exemple : « Nous vérifions que votre navigateur peut accéder au site "
    "en toute sécurité. Cette vérification automatique ne prend que quelques secondes. » "
    "D'autres demandent de résoudre un captcha avec le bouton « Please complete the security "
    "check ».</p>"
    "<p>La mairie rappelle que ces contrôles ne doivent pas empêcher l'accès aux informations "
    "publiques et qu'une version accessible reste disponible sur demande.</p>"
)

SHORT_NOTICE_TITLE = "Fermeture exceptionnelle"
SHORT_NOTICE_BODY = (
    "<p>La mairie sera fermée le 11 novembre. Les démarches en ligne restent ouvertes.</p>"
)


CAPTURED = Path(__file__).parent / "captured"
STRUCTURAL = Path(__file__).parent / "structural"


def captured(name: str) -> bytes:
    """A real page from ``captured/`` (see its README for provenance, licence and redactions)."""
    return (CAPTURED / name).read_bytes()


def structural(name: str) -> bytes:
    """A hand-written page from ``structural/`` that reproduces a real page's structure."""
    return (STRUCTURAL / name).read_bytes()
