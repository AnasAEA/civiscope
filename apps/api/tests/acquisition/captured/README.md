# Captured pages

Real pages kept because their reuse terms allow it. Each URL got one plain GET on 2026-11-29 after
its robots.txt was read, with no cookies, no JavaScript and a generic user agent. Nothing here was
obtained by solving or passing an access check. `manifest.json` lists, for every file, the URL,
HTTP status, the headers we kept, the licence and what was redacted.

| File | Source | Terms |
|---|---|---|
| `govuk-news-short.html`, `govuk-speech.html` | gov.uk | Open Government Licence v3.0, stated on each page |
| `service-public-actualite.html` | service-public.gouv.fr | Licence Ouverte / Etalab 2.0 ("Sauf mention contraire, tous les contenus de ce site sont sous licence etalab-2.0", in the page footer) |
| `crowdsec-captcha-template.html`, `crowdsec-ban-template.html` | crowdsecurity/lua-cs-bouncer, `templates/` | MIT, notice in `LICENSE-crowdsec.txt`; vendor templates with dummy values, not captures from a site |

Attribution:

- Contains public sector information licensed under the Open Government Licence v3.0
  (gov.uk pages above).
- Source: service-public.gouv.fr, Direction de l'information légale et administrative, page
  retrieved on 2026-11-29, reused under Licence Ouverte 2.0.

What was changed from the capture:

- script and style bodies are emptied, except JSON-LD, which the date tests read;
- cookie values and tokens are removed;
- the GOV.UK mask-icon hash is dropped from its file name, because the repository safety
  check reads it as a key.

Pages whose reuse terms we could not confirm (four vendor check pages, two linc.cnil.fr
articles, justice.gouv.fr and elysee.fr) are not in the repository any more. Their structure is
reproduced, with our own text, in `../structural/`. They were committed once, in 01dc037 on
`feat/acquisition-reliability`; see the reliability contract, section "Fixture history", for
where that commit is still reachable.
