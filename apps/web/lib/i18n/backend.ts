import type { MessageKey } from "./en";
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

  // gaps/rules.py: evidence request titles, actions and details
  "Find an independently sourced account": "Trouver un compte rendu fondé sur ses propres sources",
  "Submit an account based on its own records, measurements or reporting.":
    "Proposez un compte rendu fondé sur ses propres registres, mesures ou reportages.",
  "No other page is stored, so nothing confirms the reported page independently.":
    "Aucune autre page n’est enregistrée : rien ne confirme la page signalée de façon indépendante.",
  "Find records for the datasets in this claim": "Trouver les données sources de cette affirmation",
  "Submit a dataset or comparison table that identifies the series, reporting period and baseline used.":
    "Proposez un jeu de données ou un tableau comparatif qui précise la série, la période couverte et la référence utilisée.",
  "The stored passages share terms with this claim and can help locate the original record.":
    "Les passages enregistrés partagent des termes avec cette affirmation et peuvent aider à retrouver le document d’origine.",
  "The search of stored passages found no distinct related passage for this claim.":
    "La recherche dans les passages enregistrés n’a trouvé aucun autre passage lié à cette affirmation.",
  "The requested page is now stored in this publication.": "La page demandée est désormais enregistrée dans cette publication.",
  "The requested page is still not stored in this publication. A failed collection does not show that the page does not exist.":
    "La page demandée n’est toujours pas enregistrée dans cette publication. Un échec de collecte ne montre pas que la page n’existe pas.",
  "The reported page is not stored in this publication, so no other page can be compared with it.":
    "La page signalée n’est pas enregistrée dans cette publication : aucune autre page ne peut lui être comparée.",
  "Find a primary record for this date": "Trouver un document primaire pour cette date",
  "Submit a dated record, official notice or archived page for the event described.":
    "Proposez un document daté, un avis officiel ou une page archivée sur l’événement décrit.",
  "Find the source of this figure": "Trouver la source de ce chiffre",
  "Submit the original report, dataset or measurement record that gives the figure and its scope.":
    "Proposez le rapport, le jeu de données ou le relevé d’origine qui donne ce chiffre et sa portée.",
  "Check when this passage was published": "Vérifier quand ce passage a été publié",
  "Submit a dated source or an archived capture that shows when this passage appeared.":
    "Proposez une source datée ou une capture archivée qui montre quand ce passage est apparu.",
  "No automatic rule can establish that a source is independent. The request stays open until a person reviews it.":
    "Aucune règle automatique ne peut établir qu’une source est indépendante. La demande reste ouverte jusqu’à l’examen d’une personne.",
  "The reported page could not be collected.": "La page signalée n’a pas pu être collectée.",
  "No automatic rule decides which date is right. The request stays open until a person reviews it.":
    "Aucune règle automatique ne décide quelle date est juste. La demande reste ouverte jusqu’à l’examen d’une personne.",
  "Someone needs to check whether a primary record addresses the claim.":
    "Quelqu’un doit vérifier si un document primaire traite cette affirmation.",
  "If you can read it, submit a permitted public copy or an archived copy of the same page.":
    "Si vous pouvez la lire, proposez une copie publique autorisée ou une copie archivée de la même page.",
  "If you can open it, submit a permitted copy of the linked page or an archived copy of it.":
    "Si vous pouvez l’ouvrir, proposez une copie autorisée de la page liée ou une copie archivée.",
  "Find a readable copy of a contributed page": "Trouver une copie lisible d’une page proposée",

  // claim_comparison/semantic/pipeline.py: comparison details
  "The cited passage states this claim with the same figures, dates and names.":
    "Le passage cité énonce cette affirmation avec les mêmes chiffres, dates et noms.",
  "The cited passage makes an incompatible statement about the same subject.":
    "Le passage cité fait une déclaration incompatible sur le même sujet.",
  "The verifier did not find enough agreement to cite this passage.":
    "Le vérificateur n’a pas trouvé assez de concordance pour citer ce passage.",
  "The verifier did not find a clear conflict in this passage.": "Le vérificateur n’a pas trouvé de contradiction nette dans ce passage.",
  "The passage does not cover the claim's date or period.": "Le passage ne couvre pas la date ou la période de l’affirmation.",
  "The passage is about a different named subject.": "Le passage porte sur un autre sujet nommé.",
  "The passage does not give the claim's figure.": "Le passage ne donne pas le chiffre de l’affirmation.",
  "The passage gives a different figure that may measure something else.":
    "Le passage donne un autre chiffre, qui mesure peut-être autre chose.",
  "The claim's figure is approximate, so a nearby value is not a conflict.":
    "Le chiffre de l’affirmation est approximatif : une valeur proche n’est pas une contradiction.",
  "The passage is on the same topic but does not address this assertion.":
    "Le passage traite du même sujet mais pas de cette affirmation.",
  "The passage reports someone making this claim, which is no evidence for it.":
    "Le passage rapporte que quelqu’un fait cette affirmation, ce qui ne la prouve pas.",
  "The passage reports what a speaker of this story said: it confirms the quote, not the claim.":
    "Le passage rapporte ce qu’a dit une personne citée dans cette histoire : il confirme la citation, pas l’affirmation.",
  "The passage carries the same story as the reported page, so it is not an independent source.":
    "Le passage reprend la même histoire que la page signalée : ce n’est pas une source indépendante.",
  "The passage does not address this claim.": "Le passage ne traite pas cette affirmation.",
  "The analysis time budget ran out before this passage was read.":
    "Le temps d’analyse s’est épuisé avant la lecture de ce passage.",
  "No finding is drawn from this passage.": "Aucun résultat n’est tiré de ce passage.",
};

/** gaps/rules.py WHY: why a page could not be stored. */
const WHY_FR: Readonly<Record<string, string>> = {
  "it requires sign-in": "elle demande une connexion",
  "the server answered with an error": "le serveur a répondu par une erreur",
  "it did not answer in time": "elle n’a pas répondu à temps",
  "it could not be reached": "elle était injoignable",
  "it was larger than the collection limit": "elle dépassait la limite de collecte",
  "it is not a supported document type": "ce type de document n’est pas pris en charge",
  "the site answered with an access check instead of the document": "le site a répondu par un contrôle d’accès au lieu du document",
  "the site's robots.txt does not allow collection": "le robots.txt du site n’autorise pas la collecte",
  "it redirected outside the source policy": "elle redirigeait hors de la politique de source",
  "it resolved to a blocked network address": "elle pointait vers une adresse réseau bloquée",
  "no readable text could be extracted from it": "aucun texte lisible n’a pu en être extrait",
  "the collection's budget ran out before it was reached": "le budget de la collecte s’est épuisé avant de l’atteindre",
  "it is beyond the collection's link-depth limit": "elle dépasse la profondeur de liens de la collecte",
  "it is outside the source policy": "elle est hors de la politique de source",
  "the collection did not try it": "la collecte ne l’a pas tentée",
};

const why = (because: string) => because.split("; ").map((part) => WHY_FR[part] ?? part).join(" ; ");
const where = (text: string) => {
  const host = /^a page on (.+)$/.exec(text)?.[1];
  return host ? `une page sur ${host}` : text === "a contributed page" ? "une page proposée" : text;
};
const pages = (n: string, one: string, many: string) => `${n} ${n === "1" ? one : many}`;

/** Sentences the gap rules build around a host name, a count or a list of reasons. */
const PATTERNS: readonly [RegExp, (...groups: string[]) => string][] = [
  [/^Find the linked page on (.+)$/, (host) => `Trouver la page liée sur ${host}`],
  [/^Find a readable copy of (a page on .+)$/, (place) => `Trouver une copie lisible d’${where(place)}`],
  [
    /^(\d+) stored pages? links? to (a page on .+|a contributed page) that was not collected: (.+)\.$/,
    (n, place, because) =>
      `${pages(n, "page enregistrée renvoie", "pages enregistrées renvoient")} vers ${where(place)} non collectée : ${why(because)}.`,
  ],
  [
    /^The collection could not store (a page on .+?|a contributed page): (.+?)\.(?: (\d+) stored pages? links? to it\.)?$/,
    (place, because, n) =>
      `La collecte n’a pas pu enregistrer ${where(place)} : ${why(because)}.${
        n ? ` ${pages(n, "page enregistrée y renvoie", "pages enregistrées y renvoient")}.` : ""
      }`,
  ],
];

// Fixed request wording published by gaps/question_requests.py in either language.
const QUESTION_REQUEST_MESSAGES = new Map<string, MessageKey>([
  ["Find the official result for this award category", "questionRequest.award"],
  ["Trouver le résultat officiel pour cette catégorie", "questionRequest.award"],
  ["Find the original release for this measure and period", "questionRequest.measure"],
  ["Trouver la publication d’origine pour cet indicateur et cette période", "questionRequest.measure"],
  ["Find a source recording when or where this event took place", "questionRequest.event"],
  ["Trouver une source établissant quand ou où l’événement a eu lieu", "questionRequest.event"],
  ["The saved passages leave part of the question open or give incompatible answers.", "questionRequest.reason"],
  ["Les passages conservés laissent une partie de la question ouverte ou donnent des réponses incompatibles.", "questionRequest.reason"],
  ["Submit a source that addresses the same subject and period as the question.", "questionRequest.action"],
  ["Proposez une source qui porte sur le même sujet et la même période que la question.", "questionRequest.action"],
  ["The question still needs a directly relevant record.", "questionRequest.detail"],
  ["Il manque une source qui réponde directement à la question.", "questionRequest.detail"],
]);

/**
 * A backend sentence in the reader's language: an exact match, or one of the gap-rule patterns. Anything
 * unknown, or written by a person, is returned unchanged.
 */
export function backendText(tr: Pick<Translator, "locale" | "t">, text: string): string {
  const request = QUESTION_REQUEST_MESSAGES.get(text);
  if (request) return tr.t(request);
  if (tr.locale !== "fr") return text;
  const exact = BACKEND_TEXT_FR[text];
  if (exact) return exact;
  for (const [pattern, render] of PATTERNS) {
    const match = pattern.exec(text);
    if (match) return render(...match.slice(1).map((group) => group ?? ""));
  }
  return text;
}
