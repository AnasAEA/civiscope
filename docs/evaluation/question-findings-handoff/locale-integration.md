# Findings integration with PR #190

The Findings implementation in `research/question-focused-findings` is frozen. Integrate the locale hookup when combining the Findings work with PR #190. The bundle and authorized job summary contracts stay as agreed with G2.

PR #190 resolves `civiscope_locale` in `hosted/lib/i18n-server.ts` and provides it to client components with `I18nProvider`. In the combined tree, use `useI18n()` for the Findings tab, statuses, reason messages, diagnostics and contribution actions. Move the new copy from `question-findings-view.tsx` into the shared `lib/i18n/en.ts` and `lib/i18n/fr.ts` dictionaries. Reuse existing keys where the wording matches. Drop the Findings-specific `Accept-Language` reader and `findingsLocale` props. The EN/FR switch is the source of the explicit locale choice. Keep the existing site default when there is no choice.

PR #190 still uses `overview` on the detail page and dossier. During the merge keep `findings` as the default tab and map `?tab=overview` to it. Keep the other dossier labels on the shared translator. Render the frozen citizen question, source titles and exact artifact passages directly. Keep each quote's original `lang` attribute and offsets. Keep focused request IDs and the historical fallback intact.

On the combined tree, run the locale-switch and Findings browser suites. Set FR with an English browser and EN with a French browser, then reload the dossier. Check labels, the selected version, unchanged question and title text, and exact saved quote and citation offsets. Also check a historical bundle without the question sidecar. Coordinate release from the integrated branch.
