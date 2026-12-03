# French interface glossary

The hosted site has an EN | FR switch in its header. English is the default. The choice is kept in the
`civiscope_locale` cookie, and the server renders each page in that language. The wording lives in
`apps/web/lib/i18n/en.ts` (the reference) and `apps/web/lib/i18n/fr.ts`. The build fails if a French
entry is missing.

Civiscope never issues a verdict, and the French has to keep that care. Use these words everywhere.

| English | French | Note |
|---|---|---|
| case | dossier | |
| investigation | enquête | |
| evidence (what a request asks for) | source | "preuve" suggests proof; avoid it |
| evidence request | demande de source | |
| evidence gap | manque (de source) | "Manque ouvert", "Manque comblé" |
| connection | relation | |
| link (hyperlink) | lien | |
| observed | observé | |
| model suggestion | suggestion automatique | never "preuve" or "confirmation" |
| rank (#1) | rang (#1) | keep "#1", never a percentage |
| finding | résultat | |
| what limits it | ce qui le limite | |
| saved copy / saved page | copie enregistrée / page enregistrée | |
| stated date | date indiquée (par la page) | the page's own claim |
| primary source | source primaire | |
| candidate evidence | source candidate | |
| reviewer | relecteur | not "vérificateur", which reads as fact-checking |
| correction | correction | |
| dispute | contestation | |
| receipt | accusé de réception | |
| claim | affirmation | |
| supports / contradicts | confirme / contredit | always with "assistée par modèle" or "règle" |
| Citizen Portal | Espace citoyen | |
| handle | pseudonyme | |

## Typography

Write ordinary spaces before `:` `;` `!` `?` and inside `« »`. `fr.ts` turns them into no-break spaces
when it loads, so the punctuation never wraps onto a line of its own. Use typographic apostrophes (`’`).
Counts are digits in French: number words would have to agree in gender with the noun.

## What stays in its own language

Article and source titles, quotations, case summaries, investigation questions, reviewer notes and
anything else a person wrote. Fixed sentences the backend writes into published data (collection and
analysis limitations, evidence-request wording) are shown in French through
`apps/web/lib/i18n/backend.ts`. The API keeps sending English, and code that classifies those sentences
still matches the English.
