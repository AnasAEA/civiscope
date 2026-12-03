import type { Translator } from "./translator";

/**
 * French renderings of fixed sentences the backend writes into published data (collection and analysis
 * limitations). The API keeps sending English, and code that classifies a limitation still matches the
 * English: only the displayed text changes. A sentence not listed here, or anything a person wrote, is shown
 * as it came. Keep each key byte-identical to the constant in apps/api/src/civiscope_api.
 * No value imports, so Node unit tests can load this file directly.
 */
export const BACKEND_TEXT_FR: Readonly<Record<string, string>> = {
  // publication_export.LIMITATIONS
  "Collection was limited to the approved publisher, paths and depth.":
    "La collecte s’est limitée à l’éditeur, aux chemins et à la profondeur autorisés.",
  "Some links fell outside the approved source scope and were skipped.":
    "Certains liens sortaient du périmètre de sources autorisé et ont été ignorés.",
  "The collection reached its budget. More related pages may exist.":
    "La collecte a atteint son budget. D’autres pages liées peuvent exister.",
  "Some eligible pages could not be retrieved.": "Certaines pages éligibles n’ont pas pu être récupérées.",
  "Text could not be extracted from every retrieved page.":
    "Le texte n’a pas pu être extrait de toutes les pages récupérées.",
  "A discovery source was unavailable.": "Une source de découverte était indisponible.",
  "Some documents had no reliable declared publication date.":
    "Certains documents n’avaient pas de date de publication déclarée fiable.",
  "The discovery filter skipped pages with low vocabulary overlap.":
    "Le filtre de découverte a écarté les pages au vocabulaire trop peu commun avec la page soumise.",
  "The discovery record reached its storage limit.": "Le journal de découverte a atteint sa limite de stockage.",

  // publication_export public analysis notices
  "Automated suggestion analysis timed out before finishing; only directly observed links and passages are shown for this version.":
    "L’analyse automatique des suggestions a dépassé son temps limite ; seuls les liens et passages observés directement sont affichés pour cette version.",
  "Automated suggestion analysis was skipped because collection used most of the run's time budget; only directly observed links and passages are shown.":
    "L’analyse automatique des suggestions n’a pas été lancée, car la collecte a utilisé l’essentiel du temps disponible ; seuls les liens et passages observés directement sont affichés.",
  "Automated suggestion analysis stopped unexpectedly and was discarded; only directly observed links and passages are shown.":
    "L’analyse automatique des suggestions s’est arrêtée de façon inattendue et a été écartée ; seuls les liens et passages observés directement sont affichés.",
  "The investigation's seed page was not collected, so automated suggestion analysis did not run for this version.":
    "La page de départ de l’enquête n’a pas été collectée : l’analyse automatique des suggestions n’a pas eu lieu pour cette version.",
  "Automated suggestion analysis was disabled for this run; only directly observed links and passages are shown.":
    "L’analyse automatique des suggestions était désactivée pour cette exécution ; seuls les liens et passages observés directement sont affichés.",
  "Automated suggestion analysis could not complete for this version; only directly observed links and passages are shown.":
    "L’analyse automatique des suggestions n’a pas pu aboutir pour cette version ; seuls les liens et passages observés directement sont affichés.",

  // Analysis limitations (orchestration, pipeline, worker, reassembly, retrieval, collector)
  "Suggested relationships come from an automatic method. They indicate material worth reading together, not agreement, coordination, origin or truth.":
    "Les relations suggérées viennent d’une méthode automatique. Elles signalent des contenus à lire ensemble, pas un accord, une coordination, une origine ni une vérité.",
  "Lexical overlap (bm25s Lucene BM25) only; does not distinguish negation, paraphrase, or date/place changes.":
    "Recouvrement lexical seulement (bm25s Lucene BM25) ; ne distingue ni la négation, ni la paraphrase, ni les changements de date ou de lieu.",
  "BM25 scores are unnormalised lexical match strengths against the submitted page. They are comparable only within one run, are not probabilities, and say nothing about agreement.":
    "Les scores BM25 sont des forces de correspondance lexicale non normalisées par rapport à la page soumise. Ils ne se comparent qu’au sein d’une même exécution, ne sont pas des probabilités et ne disent rien d’un accord.",
  "Multilingual bi-encoder cosine similarity (intfloat/multilingual-e5-small, MIT); captures cross-language and paraphrase similarity but does not prove agreement, factual accuracy, or shared event date/location.":
    "Similarité cosinus d’un bi-encodeur multilingue (intfloat/multilingual-e5-small, MIT) ; repère les similitudes entre langues et les paraphrases, mais ne prouve ni un accord, ni l’exactitude des faits, ni une date ou un lieu communs.",
  "Two-stage retrieval (multilingual-e5-small + mDeBERTa-v3-base-xnli + date/location check); separates same_assertion, opposing_stance and topical_similarity, but remains a machine suggestion requiring human review.":
    "Recherche en deux étapes (multilingual-e5-small + mDeBERTa-v3-base-xnli + contrôle de date et de lieu) ; distingue same_assertion, opposing_stance et topical_similarity, mais reste une suggestion automatique à faire relire par une personne.",
  "Explicit year or location mismatch between passages; downgraded to topical_similarity.":
    "Année ou lieu explicitement différents entre les passages ; ramené à topical_similarity.",
  "Retrieval did not finish within its time limit and was stopped. Related material may exist that is not suggested here.":
    "La recherche ne s’est pas terminée dans le temps imparti et a été arrêtée. Des contenus liés peuvent exister sans être suggérés ici.",
  "Collection used most of the run's time, so retrieval was not started for this version.":
    "La collecte a utilisé l’essentiel du temps de l’exécution : la recherche n’a pas été lancée pour cette version.",
  "The retrieval process stopped unexpectedly or returned an invalid result, so it was discarded.":
    "Le processus de recherche s’est arrêté de façon inattendue ou a renvoyé un résultat invalide : il a été écarté.",
  "The retrieval method failed, so no related material is suggested for this version.":
    "La méthode de recherche a échoué : aucun contenu lié n’est suggéré pour cette version.",
  "The investigation's original page could not be collected, so no related material is suggested: suggestions are always ranked against that page.":
    "La page d’origine de l’enquête n’a pas pu être collectée, donc aucun contenu lié n’est suggéré : les suggestions sont toujours classées par rapport à cette page.",
  "No retrieval method is installed. Only hyperlinks and identical passages observed during collection are listed; related material that is paraphrased or unlinked is not suggested.":
    "Aucune méthode de recherche n’est installée. Seuls les liens et les passages identiques observés pendant la collecte sont listés ; les contenus paraphrasés ou non liés ne sont pas suggérés.",
  "Fewer than two documents were collected, so nothing could be compared.":
    "Moins de deux documents ont été collectés : rien n’a pu être comparé.",
  "Identical wording only. It does not show who wrote it first, that one page copied the other, or that the publishers acted together.":
    "Formulation identique seulement. Cela ne montre ni qui l’a écrit en premier, ni qu’une page a copié l’autre, ni que les éditeurs ont agi ensemble.",
  "DISCLOSED_LEXICAL_FALLBACK: Multilingual encoder unavailable or disabled offline; degraded to bm25s-lucene lexical baseline. Does not count as semantic encoder success.":
    "DISCLOSED_LEXICAL_FALLBACK : encodeur multilingue indisponible ou désactivé hors ligne ; repli sur la base lexicale bm25s-lucene. Ne compte pas comme un succès de l’encodeur sémantique.",
};

/** A fixed backend sentence in the reader's language; anything unknown is returned unchanged. */
export function backendText(tr: Pick<Translator, "locale">, text: string): string {
  return tr.locale === "fr" ? BACKEND_TEXT_FR[text] ?? text : text;
}
