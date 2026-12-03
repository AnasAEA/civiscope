import type { Messages } from "./en";

/**
 * French spacing, applied once so the entries below stay readable: a no-break space before « : » and inside
 * « », and a narrow no-break space before ; ! ? so they never wrap onto a line of their own.
 */
function frenchSpacing(messages: Messages): Messages {
  const spaced = { ...messages };
  for (const key of Object.keys(spaced) as (keyof Messages)[]) {
    spaced[key] = spaced[key]
      .replace(/ :/g, "\u00A0:")
      .replace(/ ([;!?])/g, "\u202F$1")
      .replace(/« /g, "«\u00A0")
      .replace(/ »/g, "\u00A0»");
  }
  return spaced;
}

/**
 * French interface wording. Follow docs/project/french-glossary.md so the careful evidence vocabulary
 * stays consistent (no verdict, no « preuve » for a machine suggestion). Write ordinary spaces before
 * : ; ! ? and inside « »: frenchSpacing makes them unbreakable.
 */
export const fr: Messages = frenchSpacing({
  // Language switch
  "locale.switchLabel": "Langue",
  "locale.en": "English",
  "locale.fr": "Français",

  // Site chrome
  "site.metaTitle": "Civiscope | Suivre une information à travers les pages qui la reprennent",
  "site.metaDescription":
    "Civiscope enregistre une copie datée des pages autour d’un article d’actualité et montre lesquelles se citent ou reprennent le même paragraphe, chaque passage à un clic.",
  "site.skipToContent": "Aller au contenu principal",
  "nav.investigations": "Enquêtes",
  "nav.startInvestigation": "Lancer une enquête",
  "nav.citizenPortal": "Espace citoyen",
  "nav.method": "Méthode",
  "nav.about": "À propos",
  "nav.workspace": "Espace de travail",
  "nav.createAccount": "Créer un compte",
  "nav.signIn": "Se connecter",
  "nav.signOut": "Se déconnecter",
  "nav.signingOut": "Déconnexion…",
  "nav.menu": "Menu",
  "nav.primary": "Navigation principale",
  "footer.label": "Pied de page",
  "footer.read": "Lire",
  "footer.takePart": "Participer",
  "footer.independent":
    "Civiscope est un projet étudiant indépendant de Grenoble INP, Ensimag. Il n’est soutenu par aucun service de l’État ni aucune institution publique.",
  "footer.fictional": "Les dossiers de démonstration utilisent des sites fictifs, signalés comme tels sur chaque page.",
  "footer.creditsTitle": "Crédits images.",
  "footer.creditsVideo":
    "Vidéo : « Ocean Moon Glint and City Night Lights », accéléré filmé par l’astronaute de la NASA Jack Fischer depuis la Station spatiale internationale (NASA, domaine public). Cartes de la Terre : NASA Earth Observatory. La NASA ne soutient pas Civiscope.",
  "footer.creditsPhotos":
    "Photos Unsplash : Bank Phrom, Spencer Liao, Taylor Vick, Scott Rodgerson, Ebru Doğan, T. Selin Erkan, Marc Wieland, Thomas Bormans. Aucune photo ne montre les événements fictifs des dossiers de démonstration.",

  // Not found and error pages
  "notFound.eyebrow": "Page introuvable",
  "notFound.evidenceTitle": "Cette page enregistrée ne fait pas partie du dossier",
  "notFound.evidenceBody": "La version {version} de ce dossier ne contient aucune page à cette adresse.",
  "notFound.backToVersion": "Retour à la version {version}",
  "notFound.title": "Cette page ne fait pas partie de Civiscope",
  "notFound.body": "L’adresse est peut-être mal saisie, ou le dossier n’est pas encore publié.",
  "notFound.home": "Accueil",
  "common.browseInvestigations": "Parcourir les enquêtes",
  "error.title": "Cette page n’a pas pu se charger",
  "error.body": "Un problème est survenu pendant sa lecture. Réessayer suffit généralement.",
  "error.retry": "Réessayer",

  // Case view model
  "case.found.seed": "Lien soumis",
  "case.found.feed": "Depuis un fil d’actualité",
  "case.found.search": "Depuis un index de recherche",
  "case.found.linkedFrom": "Via un lien de {publisher}",
  "case.suggestionWord.explicit_hyperlink": "liens",
  "case.suggestionWord.shared_text": "même passage",
  "case.suggestionWord.topical_similarity": "formulation proche",
  "case.suggestionWord.same_assertion": "même affirmation",
  "case.suggestionWord.opposing_stance": "version différente",
  "case.relationship.explicit_hyperlink": "Lien",
  "case.relationship.shared_text": "Même passage, mot pour mot",
  "case.relationship.topical_similarity": "Formulation proche",
  "case.relationship.same_assertion": "Peut-être la même affirmation",
  "case.relationship.opposing_stance": "Peut-être une version différente",
  "case.gap.years.one": "{n} an",
  "case.gap.years.other": "{n} ans",
  "case.gap.months.one": "{n} mois",
  "case.gap.months.other": "{n} mois",
  "case.gap.days.one": "{n} jour",
  "case.gap.days.other": "{n} jours",
  "case.lane.shared": "Même passage",
  "case.lane.mutual": "Liens réciproques",
  "case.lane.linksTo": "Lien reçu d’elle",
  "case.lane.linksFrom": "Renvoie vers elle",
  "case.lane.suggested": "#{rank} {kind}",
  "case.group.sharedParagraph": "Reprennent son paragraphe mot pour mot",
  "case.group.sharedPassage": "Reprennent un de ses passages mot pour mot",
  "case.group.mutual": "Renvoient vers elle, et elle renvoie vers elles",
  "case.group.linksTo": "Elle renvoie vers elles",
  "case.group.linksFrom": "Elles renvoient vers elle",
  "case.group.suggested": "À lire côte à côte",
  "case.group.none": "Aucune relation enregistrée avec elle",
  "case.connections.none": "Aucune relation observée entre ces pages",
  "case.connections.oneToHub": "La seule relation observée ramène à {publisher}",
  "case.connections.allToHub": "Les {n} relations observées ramènent toutes à {publisher}",
  "case.connections.between.one": "{n} relation observée entre {pages} pages",
  "case.connections.between.other": "{n} relations observées entre {pages} pages",
  "case.findings.pair":
    "Le même paragraphe de {length} caractères apparaît sur {pages} pages. Les dates qu’elles indiquent vont du {from} au {to}.",
  "case.findings.pairLimit":
    "Chaque date est celle que la page déclare. Aucune règle automatique ne décide laquelle est juste.",
  "case.findings.pairLimitOpen":
    "Chaque date est celle que la page déclare. Aucune règle automatique ne décide laquelle est juste, donc une demande pour la copie la plus ancienne reste ouverte.",
  "case.findings.dated.one": "{n} page indique une date, du {from} au {to}.",
  "case.findings.dated.other": "{n} pages indiquent une date, du {from} au {to}.",
  "case.findings.datedLimit":
    "Chaque date est celle que la page indique pour elle-même. Civiscope ne décide pas laquelle est juste.",
  "case.findings.seeDates": "Voir les dates",
  "case.findings.repeatedPassages.one": "{n} passage repris",
  "case.findings.repeatedPassages.other": "{n} passages repris",
  "case.findings.links.one": "{n} lien",
  "case.findings.links.other": "{n} liens",
  "case.findings.observed.one": "{n} relation observée : {parts}.",
  "case.findings.observed.other": "{n} relations observées : {parts}.",
  "case.findings.observedHub.one": "{n} relation observée : {parts}, qui touche {publisher}.",
  "case.findings.observedHub.other": "{n} relations observées : {parts}, toutes liées à {publisher}.",
  "case.findings.observedLimit":
    "Seuls les liens et les passages repris trouvés dans les copies enregistrées comptent comme observés.",
  "case.findings.seeConnections": "Voir les relations",
  "case.findings.suggestionsNone": "Aucune suggestion automatique utilisée.",
  "case.findings.suggestionsOne": "Une suggestion automatique utilisée.",
  "case.findings.suggestionsRanked": "{n} suggestions automatiques utilisées, classées de #1 à #{last}.",
  "case.findings.rejected.one": "{n} autre a été rejetée par un relecteur, avec un motif.",
  "case.findings.rejected.other": "{n} autres ont été rejetées par un relecteur, avec un motif.",
  "case.findings.suggestionsLimit":
    "Un rang est un ordre, jamais un score. Une suggestion ne dit rien d’un accord ni d’une origine : lisez les deux pages avant de vous y fier.",
  "case.findings.readSuggestions": "Lire les suggestions",
  "case.findings.pages.one": "{n} page enregistrée",
  "case.findings.pages.other": "{n} pages enregistrées",
  "case.findings.unreachable.one": "{n} autre n’a pas pu être enregistrée",
  "case.findings.unreachable.other": "{n} autres n’ont pas pu être enregistrées",
  "case.findings.pagesLimit": "La collecte est restée dans les sites autorisés.",
  "case.findings.seeHowFound": "Voir comment elles ont été trouvées",

  // Investigation index
  "cases.material.fictional": "Démonstration · sites fictifs",
  "cases.material.govuk": "Enquête publiée · GOV.UK",
  "cases.material.published": "Enquête publiée",
  "cases.openEvidenceRequests.one": "{count} demande de source ouverte",
  "cases.openEvidenceRequests.other": "{count} demandes de source ouvertes",
  "cases.partlyCollected": "Collecte partielle",
  "cases.pages.one": "{count} page",
  "cases.pages.other": "{count} pages",
  "cases.openRequests.one": "{count} demande ouverte",
  "cases.openRequests.other": "{count} demandes ouvertes",
  "cases.noOpenRequests": "Aucune demande ouverte",
  "cases.updated": "Mis à jour le {date}",
  "cases.filter.label": "Filtrer les dossiers",
  "cases.filter.all": "Toutes les enquêtes",
  "cases.filter.needsEvidence": "Sources demandées",
  "cases.filter.public": "Enquêtes publiées",
  "cases.filter.fictional": "Démonstrations",
  "cases.none.title": "Aucune enquête publiée",
  "cases.none.body": "Aucune enquête n’a encore été approuvée pour publication.",

  // Case header and page
  "caseHeader.tab.overview": "Vue d’ensemble",
  "caseHeader.tab.pages": "Pages",
  "caseHeader.tab.connections": "Relations",
  "caseHeader.tab.evidence": "Sources demandées",
  "caseHeader.stat.pages": "Pages enregistrées",
  "caseHeader.stat.pagesAll": "Toutes les pages du périmètre ont été enregistrées",
  "caseHeader.stat.observed.one": "Relation observée",
  "caseHeader.stat.observed.other": "Relations observées",
  "caseHeader.stat.observedHub": "Toutes ramènent à {publisher}",
  "caseHeader.stat.observedNote": "Liens et passages repris",
  "caseHeader.stat.suggestions.one": "Suggestion automatique",
  "caseHeader.stat.suggestions.other": "Suggestions automatiques",
  "caseHeader.stat.rejected.one": "{n} autre rejetée par un relecteur",
  "caseHeader.stat.rejected.other": "{n} autres rejetées par un relecteur",
  "caseHeader.stat.suggestionsNote": "Classées, jamais notées",
  "caseHeader.stat.requests.one": "Demande ouverte",
  "caseHeader.stat.requests.other": "Demandes ouvertes",
  "caseHeader.stat.requestsNote": "Des sources que chacun peut aider à trouver",
  "caseHeader.stat.requestsNone": "Rien n’est encore demandé",
  "caseHeader.breadcrumb": "Fil d’Ariane",
  "caseHeader.fictional": "Dossier de démonstration, sites fictifs",
  "caseHeader.public": "Sources publiques",
  "caseHeader.question": "La question suivie.",
  "caseHeader.sections": "Sections du dossier",
  "casePage.earlier": "Vous lisez la V{version}, une version antérieure.",
  "casePage.openLatest": "Ouvrir la dernière version",
  "casePage.seeAllConnections": "Lire chaque relation et ses passages",
  "casePage.seeAllPages": "Où Civiscope a cherché, et ce qui le limite",

  // Version history
  "diff.relationship.explicit_hyperlink": "Lien hypertexte explicite",
  "diff.relationship.shared_text": "Texte identique",
  "diff.relationship.topical_similarity": "Similarité thématique",
  "diff.relationship.same_assertion": "Affirmation peut-être identique",
  "diff.relationship.opposing_stance": "Position peut-être opposée",
  "diff.added": "Ajout : {item}",
  "diff.removed": "Retrait : {item}",
  "diff.changed": "Modification : {item}",
  "diff.source": "source « {title} »",
  "diff.relationshipBetween": "relation entre « {from} » et « {to} » ({kind})",
  "diff.coverage": "Les notes de couverture ont changé.",
  "diff.status": "Le statut de la collecte a changé.",
  "diff.correction.reject": "Un relecteur a rejeté un résultat de la V{target}.",
  "diff.correction.supersede": "Un relecteur a remplacé une correction de la V{target}.",
  "diff.correction.withdraw": "Un relecteur a retiré une correction de la V{target}.",
  "diff.requests": "La liste publiée des demandes de source a changé.",
  "history.kind.added": "Ajout :",
  "history.kind.removed": "Retrait :",
  "history.kind.suppressed": "Rejet :",
  "history.kind.changed": "Modification :",
  "history.correction.reject": "Résultat rejeté pour la V{target}",
  "history.correction.supersede": "Correction remplacée pour la V{target}",
  "history.correction.withdraw": "Correction retirée pour la V{target}",
  "history.connections.added.one": "{count} relation ajoutée.",
  "history.connections.added.other": "{count} relations ajoutées.",
  "history.connections.removed.one": "{count} relation retirée.",
  "history.connections.removed.other": "{count} relations retirées.",
  "history.connections.changed.one": "{count} relation modifiée.",
  "history.connections.changed.other": "{count} relations modifiées.",
  "history.eyebrow": "Comment ce dossier a-t-il évolué ?",
  "history.title": "Historique des versions",
  "history.intro":
    "Chaque mise à jour est publiée comme une nouvelle version. Les versions antérieures restent lisibles telles quelles.",
  "history.summaryLabel": "Résumé de la version V{version}",
  "history.comparedWith": "comparée à la V{version}",
  "history.approved": "Versions publiques approuvées",
  "history.noChanges": "Aucun changement détecté dans le contenu publié disponible pour la comparaison.",
  "history.showEach": "Afficher chaque changement",
  "history.first": "La V{version} est la première version publiée de ce dossier.",
  "history.correctionScope":
    "La correction d’un relecteur porte sur un seul résultat. Le dossier dans son ensemble n’est pas validé.",
  "history.requestsUncomparable": "Les demandes de source n’ont pas pu être comparées entre ces publications.",
  "history.corrections": "Corrections",
  "history.noCorrections": "Aucune correction publiée pour cette version.",
  "history.applied": "Appliquée à cette version, le {date}",
  "history.recorded": "Enregistrée le {date}",
  "history.technical": "Trace technique",
  "history.analysisRun": "Exécution de l’analyse",

  // Case overview
  "overview.findings.eyebrow": "Ce que montre ce dossier",
  "overview.findings.title": "Ce que montre le dossier, et ce qui limite chaque résultat",
  "overview.findings.intro":
    "Civiscope a enregistré une copie datée de chaque page, relevé les liens et les passages repris qu’il a trouvés, et tenu les suggestions automatiques à part. Rien ici n’est un verdict.",
  "overview.findings.finding": "Résultat",
  "overview.findings.limit": "Ce qui le limite",
  "overview.findings.limitPrefix": "Ce qui le limite :",
  "overview.differs": "diffère :",
  "overview.fictionalSite": "Site fictif",
  "overview.statedDate": "Date indiquée par la page",
  "overview.twoDates.eyebrow": "Est-ce vraiment le même texte ?",
  "overview.twoDates.title": "Le paragraphe est identique mot pour mot. Les dates ont {gap} d’écart.",
  "overview.twoDates.identical": "Identique, {length} caractères",
  "overview.twoDates.between": "{gap} entre les dates",
  "overview.twoDates.caption":
    "Chaque date est celle que la page déclare. Civiscope ne décide pas laquelle est juste.",
  "overview.twoDates.alsoOn": "Le même paragraphe figure aussi sur {pages}.",
  "overview.openSavedCopy": "Ouvrir la copie enregistrée",
  "overview.stated.earlier": "Une copie date le même paragraphe {gap} plus tôt",
  "overview.stated.later": "Une copie date le même paragraphe {gap} plus tard",
  "overview.stated.title": "Quand chaque page dit avoir été publiée",
  "overview.stated.eyebrow": "Quand chaque page dit-elle avoir été publiée ?",
  "overview.stated.note": "Chaque date est celle que la page indique pour elle-même.",
  "overview.stated.gapDays.one": "{count} jour entre les deux dates du même paragraphe",
  "overview.stated.gapDays.other": "{count} jours entre les deux dates du même paragraphe",
  "overview.stated.caption": "Dates indiquées par chaque page enregistrée",
  "overview.stated.page": "Page",
  "overview.stated.date": "Date indiquée",
  "overview.stated.saved": "Enregistrée",

  // Connections and pages
  "evidence.sourceKind.institutional": "Institution",
  "evidence.sourceKind.journalistic": "Site d’information",
  "evidence.sourceKind.scientific": "Recherche",
  "evidence.sourceKind.open_data": "Données ouvertes",
  "evidence.sourceKind.civil_society": "Société civile",
  "evidence.sourceKind.legal_record": "Document juridique",
  "evidence.sourceKind.other": "Autre",
  "evidence.sourceKind.none": "Non renseigné",
  "evidence.connections.eyebrow": "Comment ces pages sont-elles reliées ?",
  "evidence.connections.noneTitle": "Aucune relation enregistrée",
  "evidence.connections.noneBody":
    "Civiscope a enregistré les pages mais n’a trouvé ni lien entre elles ni passage repris.",
  "evidence.observed": "Observé",
  "evidence.suggestion": "Suggestion automatique",
  "evidence.suggestionRank": "Suggestion automatique #{rank}",
  "evidence.noConnection": "Aucune relation",
  "evidence.connections.between": "Entre les autres pages",
  "evidence.and": "et",
  "evidence.connections.note":
    "Les suggestions sont des paires à lire côte à côte. Elles ne disent rien d’un accord, d’une coordination ni d’une origine.",
  "evidence.list.observedTitle": "Relations observées",
  "evidence.list.observedNote":
    "Liens et passages identiques relevés directement dans les pages enregistrées. Relever un lien ou une citation montre ce que la page contenait, pas que ses affirmations sont vraies.",
  "evidence.list.suggestedTitle": "Suggestions automatiques",
  "evidence.list.suggestedNote":
    "Passages qu’un modèle de langage a classés comme à lire ensemble. Une formulation proche peut venir de modèles de texte ou de reprises d’une même dépêche.",
  "evidence.list.none": "Aucune dans ce dossier.",
  "evidence.openHighlighted": "Ouvrir le passage surligné",
  "evidence.method": "Méthode : {method}",
  "evidence.pages.eyebrow": "D’où viennent ces pages ?",
  "evidence.pages.onePublisher":
    "Ces pages rapportent la version d’un seul éditeur. Une corroboration indépendante demande des pages d’autres éditeurs.",
  "evidence.pages.howFound": "Comment elle a été trouvée",
  "evidence.pages.kind": "Type de source",
  "evidence.pages.original": "Page originale sur {host}",
  "evidence.pages.noDate": "Pas de date",
  "evidence.pages.sameParagraph": "Même paragraphe",
  "evidence.scope.title": "Où Civiscope a cherché",
  "evidence.scope.body":
    "La collecte est restée dans le périmètre autorisé : {scope}. Les liens en dehors ne sont pas suivis.",
  "evidence.scope.limits": "Ce qui limite cette collecte",

  // Evidence requests
  "request.kind.missing_primary_source": "Document original demandé",
  "request.kind.inaccessible_document": "Document impossible à récupérer",
  "request.kind.conflicting_publication_date": "Dates de publication à vérifier",
  "request.kind.insufficient_independent_corroboration": "Source indépendante demandée",
  "request.kind.claim_primary_evidence": "Source primaire pour une affirmation",
  "request.change.opened": "Nouvelle demande",
  "request.change.unchanged": "Inchangée",
  "request.change.evidence_changed": "Les éléments à l’appui ont changé",
  "request.change.candidate_received": "Source candidate reçue",
  "request.change.resolved": "Manque comblé",
  "request.change.reopened": "Manque rouvert",
  "request.change.state_changed": "L’état du manque a changé",
  "request.change.withdrawn": "Demande retirée",
  "request.change.not_comparable": "Demande impossible à comparer",
  "requests.why.missing_primary_source":
    "Les pages enregistrées renvoient à un document que Civiscope n’a pas trouvé parmi elles.",
  "requests.helps.missing_primary_source": "Le document original, publié par l’organisme qui l’a émis.",
  "requests.why.inaccessible_document":
    "Une page du périmètre n’a pas pu être enregistrée : rien de ce qu’elle dit ne fait partie de ce dossier.",
  "requests.helps.inaccessible_document": "Une copie publique de la même page, ou une version archivée.",
  "requests.why.conflicting_publication_date":
    "Des pages portant le même texte indiquent des dates de publication différentes.",
  "requests.helps.conflicting_publication_date":
    "La copie datée la plus ancienne, ou une trace de la première publication du texte.",
  "requests.why.insufficient_independent_corroboration":
    "Toutes les pages enregistrées viennent du même éditeur ou reprennent la même version.",
  "requests.helps.insufficient_independent_corroboration":
    "Une page d’un autre éditeur qui rend compte des mêmes faits.",
  "requests.gap.open": "Manque ouvert",
  "requests.gap.resolved": "Manque comblé",
  "requests.gap.unknown": "Manque non évalué",
  "requests.eyebrow": "Quelles sources manquent encore ?",
  "requests.count.one": "{count} demande de source",
  "requests.count.other": "{count} demandes de source",
  "requests.seeHelp": "Voir ce qui aiderait",
  "requests.title": "Demandes de source",
  "requests.unavailable": "Les demandes de source ne sont pas disponibles pour cette publication.",
  "requests.unavailableBody":
    "Quand un dossier publie des appels à sources manquantes, chaque manque apparaît ici : un document original, une page qui n’a pas pu être enregistrée, une date à vérifier ou une source extérieure à l’éditeur d’origine.",
  "requests.unavailableLive":
    "Vous pouvez parcourir dans l’annuaire les enquêtes en direct ouvertes aux contributions.",
  "requests.unavailableInvite":
    "Envoyer une page demande une invitation, et une page envoyée ne tranche jamais une question à elle seule.",
  "requests.noneApproved": "Aucune demande de source n’a été approuvée pour cette version.",
  "requests.introFictional": "Ces demandes et les pages envoyées en réponse font partie de la démonstration fictive.",
  "requests.intro":
    "Chaque demande désigne un manque précis. Quand une source proposée est collectée, Civiscope en enregistre une copie datée et la relie comme source candidate dans une nouvelle version. Recevoir une source ne vérifie jamais automatiquement une affirmation.",
  "requests.whatHelps": "Ce qui aiderait",
  "requests.submitInvite": "Proposer une source primaire (invitation requise)",
  "requests.supporting": "Éléments à l’appui",
  "requests.noSupporting": "Aucune page à l’appui n’est enregistrée dans cette publication.",
  "requests.candidates": "Sources candidates reçues",

  // Home page
  "home.hero.title": "Suivez une information à travers les pages qui la reprennent.",
  "home.hero.lead":
    "Explorez des copies datées de pages d’actualité, examinez ce qui les relie ou les reprend, et apportez des sources primaires là où il en manque encore.",
  "home.exploreInvestigations": "Explorer les enquêtes",
  "home.openPortal": "Ouvrir l’Espace citoyen",
  "home.openDemo": "Ouvrir le dossier de démonstration",
  "home.legacy.haveCode": "Vous avez un code d’invitation ?",
  "home.legacy.investigate": "Enquêter sur un article public",
  "home.legacy.isolated": "(aperçu en direct isolé).",
  "home.demoFictional": "Le dossier de démonstration utilise des sites fictifs, signalés sur chaque page.",
  "home.legacy.eyebrow": "Aperçu en direct sur le web public",
  "home.legacy.codeRequired": "Code d’invitation requis",
  "home.legacy.title": "Enquêter sur un nouvel article public avec des collaborateurs invités",
  "home.legacy.body":
    "Un code d’invitation est nécessaire pour se connecter au service en direct isolé. Collectez des pages publiques, examinez les affirmations extraites et les comparaisons, et apportez des sources primaires au fil de versions conservées.",
  "home.legacy.open": "Ouvrir l’enquête en direct",
  "home.demo.noVerdict":
    "Civiscope ne décide pas quelle page a raison. Il montre ce que dit chacune, et demande les sources qui manquent encore.",
  "home.gives.title": "Ce qu’un seul lien vous apporte",
  "home.gives.lead":
    "Un dossier est une page publique que chacun peut lire sans compte. Il réunit quatre types de contenu, sans score ni verdict.",
  "home.bento.saved": "Enregistrée le {date}",
  "home.bento.states": "Indique {date}",
  "home.bento.copyTitle": "Une copie enregistrée de chaque page",
  "home.bento.copyBody":
    "Le texte tel qu’il était, avec le jour de l’enregistrement. Si l’original change ou disparaît, le passage reste lisible.",
  "home.bento.connectionsTitle": "Des relations vérifiables",
  "home.bento.connectionsBody":
    "Un lien, ou un paragraphe repris mot pour mot. Chacun ouvre la page enregistrée au passage exact.",
  "home.bento.suggestionsTitle": "Des suggestions, tenues à part",
  "home.bento.suggestionsBody":
    "Un modèle signale des passages à lire ensemble. Classés, jamais notés, jamais mêlés à ce qui a été observé.",
  "home.bento.open": "Ouverte",
  "home.bento.resolved": "Comblée",
  "home.bento.notEvaluated": "Non évaluée",
  "home.bento.missingTitle": "Ce qui manque",
  "home.bento.missingBody":
    "Les pages qui n’ont pas pu être enregistrées et les dates qui divergent figurent à côté des résultats, comme demandes des sources qui permettraient de trancher.",
  "home.tour.badge": "Visite guidée",
  "home.tour.title": "Voir un dossier se construire",
  "home.tour.lead":
    "Un enregistrement d’écran du dossier de démonstration : les résultats, le même paragraphe sous deux dates, les relations entre les pages et une copie enregistrée ouverte au passage surligné.",
  "home.participate.title": "Comment les citoyens participent",
  "home.participate.lead":
    "De la lecture d’un dossier publié à l’apport de sources primaires, version après version.",
  "home.stage.explore.title": "1. Explorer les enquêtes",
  "home.stage.explore.body":
    "Parcourez les dossiers publiés, filtrez par demandes de source ouvertes et voyez quelles affirmations manquent encore de sources primaires.",
  "home.stage.inspect.title": "2. Examiner les pages enregistrées",
  "home.stage.inspect.body":
    "Lisez des copies datées exactes de chaque page. Les liens et les passages repris sont observés ; les suggestions automatiques restent à part.",
  "home.stage.contribute.title": "3. Apporter des sources primaires",
  "home.stage.contribute.body":
    "Proposez un document officiel ou un compte rendu indépendant pour un manque ouvert. Recevoir une source ne vérifie jamais automatiquement une affirmation.",
  "home.stage.track.title": "4. Suivre chaque version",
  "home.stage.track.body":
    "Chaque contribution acceptée publie une nouvelle version, et les versions antérieures, leurs citations et leurs limites restent lisibles.",
  "home.readMethod": "Lire la méthode complète",
  "home.audience.title": "Pour qui",
  "home.audience.journalists.title": "Journalistes.",
  "home.audience.journalists.body":
    "Avant de citer un article, voyez si son paragraphe clé apparaît déjà ailleurs sous une autre date, et renvoyez vos lecteurs à la copie enregistrée que vous avez consultée.",
  "home.audience.citizens.title": "Citoyens.",
  "home.audience.citizens.body":
    "Quand un article alarmant arrive dans une conversation de groupe, voyez quelles pages le reprennent mot pour mot et lesquelles donnent une autre version.",
  "home.audience.moderators.title": "Modérateurs.",
  "home.audience.moderators.body":
    "Quand un forum se remplit de messages sur une même histoire, voyez s’ils reposent sur plusieurs sources ou sur un seul paragraphe copié de nombreuses fois.",
  "home.audience.researchers.title": "Chercheurs.",
  "home.audience.researchers.body":
    "Étudiez comment une information circule entre sites et langues. Chaque dossier conserve ses pages enregistrées, ses dates indiquées et ses relations, pour que vous puissiez citer ce que vous avez étudié.",
  "home.numbers.title": "Le dossier de démonstration en chiffres",
  "home.numbers.pages": "pages enregistrées",
  "home.numbers.observed": "relations relevées sur les pages elles-mêmes",
  "home.numbers.suggestions": "suggestions automatiques, listées à part",
  "home.numbers.gapDays": "jours entre deux dates du même paragraphe",
  "home.numbers.openRequests": "demandes de source ouvertes",
  "home.cases.title": "Dossiers publiés",
  "home.cases.lead":
    "Chaque dossier se lit sans compte. Les dossiers de démonstration reposent sur des sites fictifs, signalés comme tels sur chaque page.",
  "home.cases.unavailable": "Publications temporairement indisponibles",
  "home.cases.retry": "Veuillez réessayer dans un instant.",
  "home.cases.all": "Tous les dossiers",
  "home.cta.citizenTitle": "Participer à l’examen des sources",
  "home.cta.title": "Suivre les sources par vous-même",
  "home.cta.citizenBody":
    "Explorez les enquêtes publiées sans compte, ou ouvrez l’Espace citoyen pour suivre des dossiers, apporter des sources primaires et suivre vos accusés de réception privés.",
  "home.cta.body":
    "Ouvrez n’importe quel dossier publié et lisez-le passage par passage : les pages enregistrées, leurs relations et ce qui manque encore.",

  // Saved page
  "savedPage.metaTitle": "Page enregistrée",
  "savedPage.noDate": "Aucune date indiquée",
  "savedPage.savedBy": "Enregistrée par Civiscope",
  "savedPage.jurisdiction": "Juridiction",
  "savedPage.badge": "Copie enregistrée",
  "savedPage.fictionalAddress": "Adresse de source fictive {url}. Elle n’existe pas sur le web.",
  "savedPage.readOriginal": "Lire l’original sur {publisher}",
  "savedPage.eyebrow": "Que dit la copie enregistrée ?",
  "savedPage.quoted": "Passages cités",
  "savedPage.linkOnly":
    "Référence par lien uniquement : cette source n’autorise que les liens, son texte n’est donc pas reproduit ici. Lisez l’original sur {publisher}.",
  "savedPage.exact":
    "Chaque passage est cité exactement d’après la copie enregistrée à la date ci-dessus, et vérifié contre elle avant publication.",
  "savedPage.noQuote": "Aucun passage de cette page n’est cité dans le dossier.",
  "savedPage.characters": "{publisher}, caractères {start} à {end} du texte enregistré",
  "savedPage.ogl": "Texte source de {publisher} via GOV.UK, sous la licence",
  "savedPage.attribution": "Attribution de la source : {publisher}",
  "savedPage.rule": "Règle de collecte :",
  "savedPage.fingerprint": "Empreinte du texte enregistré :",
  "states.catalogUnreadable": "Le catalogue des publications n’a pas pu être lu. Veuillez réessayer dans un instant.",
  "states.back": "Retour aux enquêtes",
  "states.metaUnavailable": "Publications indisponibles",

  // Investigation directory
  "feed.participation.open": "Ouverte aux contributions",
  "feed.participation.readOnly": "Lecture seule",
  "feed.participation.invitation": "Sur invitation",
  "feed.status.complete": "Collecte terminée",
  "feed.status.partial": "Collecte partielle",
  "feed.status.running": "Collecte en cours",
  "feed.status.cancelling": "Arrêt de la collecte",
  "feed.status.failed": "Échec de la collecte",
  "feed.status.cancelled": "Collecte annulée",
  "feed.status.unknown": "Statut de la collecte indisponible",
  "feed.updated": "Mise à jour le {date}",
  "feed.published": "Publiée le {date}",
  "feed.noDate": "Date indisponible",
  "feed.untitled": "Enquête sans titre",
  "feed.savedPages.one": "{count} page enregistrée",
  "feed.savedPages.other": "{count} pages enregistrées",
  "feed.read": "Lire l’enquête",
  "feed.reviewRequests": "Voir les demandes de source",
  "feed.contribute": "Apporter une source",
  "feed.filter.all": "Toutes",
  "feed.filter.recent": "Récentes",
  "feed.searchLabel": "Rechercher des enquêtes",
  "feed.searchPlaceholder": "Trouver une enquête",
  "feed.search": "Rechercher",
  "feed.clearSearch": "Effacer la recherche",
  "feed.filterLabel": "Filtrer les enquêtes",
  "feed.recentTitle": "Mises à jour ces 30 derniers jours",
  "feed.title": "Fil des enquêtes",
  "feed.loadingLive": "Chargement des enquêtes en direct…",
  "feed.count.one": "{count} enquête",
  "feed.count.other": "{count} enquêtes",
  "feed.countAvailable.one": "{count} enquête disponible",
  "feed.countAvailable.other": "{count} enquêtes disponibles",
  "feed.retryLive": "Réessayer l’annuaire en direct",
  "feed.reloadDirectory": "Recharger l’annuaire",
  "feed.liveFailed": "L’annuaire en direct n’a pas pu être chargé.",
  "feed.reloadCatalog": "Recharger le catalogue",
  "feed.catalogFailed": "Le catalogue historique n’a pas pu être chargé.",
  "feed.noMatch": "Aucune enquête ne correspond",
  "feed.noneYet": "Aucune enquête publiée pour l’instant",
  "feed.tryDifferent": "Essayez une autre recherche ou affichez toutes les enquêtes.",
  "feed.showAll": "Afficher toutes les enquêtes",
  "feed.leadContribute":
    "Explorez les sources derrière une information, voyez où il en manque et trouvez des enquêtes auxquelles contribuer.",
  "feed.lead": "Explorez les sources derrière une information et voyez où des sources primaires manquent.",
  "feed.loading": "Chargement des enquêtes…",

  // Method page
  "method.metaDescription":
    "Comment Civiscope construit un dossier à partir d’un seul lien, et ce que chaque étape peut ou ne peut pas vous dire.",
  "method.kind.observed.label": "Observé",
  "method.kind.observed.line": "Pleine",
  "method.kind.observed.means": "Vu sur les pages enregistrées : un lien, ou un passage repris mot pour mot",
  "method.kind.observed.not": "Que l’une ou l’autre page soit exacte",
  "method.kind.suggested.label": "Suggestion automatique #n",
  "method.kind.suggested.line": "Pointillée",
  "method.kind.suggested.means": "Un modèle estime que ces passages méritent d’être lus ensemble",
  "method.kind.suggested.not": "Que les pages concordent, aient une origine commune ou aient été coordonnées",
  "method.kind.human.label": "Correction d’un relecteur",
  "method.kind.human.line": "Double",
  "method.kind.human.means": "Enregistrée par une personne, avec une date et un motif écrit",
  "method.kind.human.not": "Que le reste du dossier ait été relu",
  "method.willNot.accuracy.term": "Si une information est exacte.",
  "method.willNot.accuracy.detail":
    "Il montre ce que dit chaque page et d’où elle vient. Peser les affirmations vous revient.",
  "method.willNot.date.term": "Quelle date est juste, ou qui a écrit un passage en premier.",
  "method.willNot.date.detail":
    "La date la plus ancienne d’un dossier n’est que la date la plus ancienne qu’une page s’attribue.",
  "method.willNot.wording.term": "Si une formulation proche signifie que des gens ont agi ensemble.",
  "method.willNot.wording.detail":
    "La reprise est courante dans la diffusion de dépêches, et les modèles de texte répètent aussi des formulations.",
  "method.willNot.trust.term": "À quelles sources se fier.",
  "method.willNot.trust.detail": "Les sites, les pages et les contributeurs ne sont jamais notés.",
  "method.willNot.everything.term": "Tout sur un sujet.",
  "method.willNot.everything.detail":
    "Chaque dossier examine un ensemble limité de pages publiques et liste ce qu’il n’a pas pu atteindre.",
  "method.willNot.repetition.term": "Qu’une affirmation gagne du poids à force d’être répétée.",
  "method.willNot.repetition.detail":
    "Le même lien envoyé dix fois compte une fois, et une page trouvée par trois chemins reste une seule page.",
  "method.demo.routeFeeds": "{n} via des fils d’actualité",
  "method.demo.routeSearch": "{n} depuis un index de recherche",
  "method.demo.routeLinks": "{n} par ses liens",
  "method.demo.collect.one": "En partant de {start}, Civiscope a enregistré {n} page",
  "method.demo.collect.other": "En partant de {start}, Civiscope a enregistré {n} pages",
  "method.demo.collectRoutes": "{saved} : la page soumise, puis {routes}.",
  "method.demo.observed.one": "{n} relation observée",
  "method.demo.observed.other": "{n} relations observées",
  "method.demo.suggestions.one": "{n} suggestion automatique",
  "method.demo.suggestions.other": "{n} suggestions automatiques",
  "method.demo.suggestionsRanked.one": "{n} suggestion automatique",
  "method.demo.suggestionsRanked.other": "{n} suggestions automatiques, classées de #1 à #{last}",
  "method.demo.connect": "{observed} et {suggestions}, dans des listes séparées.",
  "method.demo.readPair":
    "Le même paragraphe de {length} caractères est surligné sur {a} et {b}. La première indique {first} ; la seconde indique {second}.",
  "method.demo.read":
    "Chaque page enregistrée montre la date qu’elle indique pour elle-même et le jour où Civiscope l’a enregistrée.",
  "method.demo.requests.one": "{n} demande est ouverte : {list}.",
  "method.demo.requests.other": "{n} demandes sont ouvertes : {list}.",
  "method.demo.rejected.one": "{n} suggestion automatique a été rejetée par un relecteur, avec un motif.",
  "method.demo.rejected.other": "{n} suggestions automatiques ont été rejetées par un relecteur, avec un motif.",
  "method.demo.noRequest": "Aucune demande de source n’est ouverte sur {title}.",
  "method.beam.linked": "Liée depuis la page soumise",
  "method.beam.hub": "La page soumise",
  "method.beam.title": "Un lien, et les pages autour",
  "method.stage.collect": "Collecter",
  "method.stage.connect": "Relier",
  "method.stage.read": "Lire",
  "method.stage.contribute": "Contribuer",
  "method.stage.correct": "Corriger",
  "method.collect.body":
    "Vous envoyez l’adresse d’un article. Civiscope la compare d’abord à la liste des sites où il a le droit de collecter ; tout ce qui est hors de cette liste est refusé avant qu’une seule page soit téléchargée. Il suit ensuite les liens de la page et les fils d’actualité du site, jusqu’à une distance fixée, et enregistre une copie de chaque page atteinte : le texte tel qu’il était à ce moment, le jour de l’enregistrement et la façon dont la page a été trouvée.",
  "method.collect.keep":
    "Le périmètre est fixé à l’avance : une page en dehors n’est pas enregistrée, même si elle compte. Le dossier indique cette limite à côté de ses résultats.",
  "method.connect.body1": "Civiscope enregistre deux types de relations, et ne les mélange jamais.",
  "method.connect.body2":
    "Les relations observées sont vérifiables par vous-même sur les pages enregistrées : un lien d’une page vers une autre, ou un passage présent mot pour mot sur les deux. Elles sont tracées en trait plein et marquées « Observé ».",
  "method.connect.body3":
    "Les suggestions automatiques sont des paires de passages qu’un modèle de langage juge utile de lire ensemble : une formulation proche, la même affirmation dans une autre langue, ou une autre version du même événement. Elles sont tracées en pointillés, classées (#1 est la paire que le modèle lirait en premier) et rangées dans leur propre liste. Une suggestion est un point de départ pour la lecture. Elle ne dit rien d’un accord ni d’une origine.",
  "method.read.body":
    "Chaque relation ouvre la page enregistrée au passage exact, surligné. Chaque page montre la date qu’elle indique pour elle-même, le jour où Civiscope l’a enregistrée et la façon dont elle a été trouvée. Chaque résultat porte, juste à côté, la limite qui le nuance.",
  "method.read.keep":
    "Une date indiquée est une affirmation de la page elle-même. Elle peut manquer, être mal saisie ou avoir été modifiée.",
  "method.contribute.titleCitizen": "Contribuer ou corriger",
  "method.contribute.title": "Relire et corriger",
  "method.contribute.bodyCitizen":
    "Chaque dossier publie des demandes de source : des manques précis, comme une page qui n’a pas pu être enregistrée ou deux dates qui divergent. Les citoyens connectés peuvent y répondre en envoyant une page, enregistrée et reliée comme les autres et traitée comme source candidate ; elle ne clôt pas une demande à elle seule. Une suggestion automatique erronée peut être rejetée avec un motif écrit, qui reste consigné avec sa date.",
  "method.contribute.body":
    "Chaque dossier publie des demandes de source : des manques précis, comme une page qui n’a pas pu être enregistrée ou deux dates qui divergent. Les relecteurs peuvent rejeter une suggestion automatique erronée avec un motif écrit. Chaque changement est publié comme une nouvelle version, et ce que disait le dossier auparavant reste lisible.",
  "method.faq.demo.q": "Les dossiers de démonstration sont-ils réels ?",
  "method.faq.demo.a":
    "Non. Les dossiers de démonstration reposent sur des sites fictifs écrits pour montrer le fonctionnement de Civiscope, et sont signalés sur chaque page. Leurs adresses se terminent par .example, un nom réservé aux exemples : aucune ne peut exister en ligne. Les dossiers issus de sources publiques renvoient aux pages originales.",
  "method.faq.earlier.q": "Si une page indique une date antérieure, est-elle parue en premier ?",
  "method.faq.earlier.a":
    "Pas forcément. La date d’une page est une affirmation de la page elle-même, et un bandeau d’archive est une affirmation comme une autre. Pour trancher, il faut la copie la plus ancienne que l’on puisse trouver, idéalement dans une archive indépendante : c’est pourquoi ces dossiers comportent une demande ouverte en ce sens.",
  "method.faq.difference.q": "Quelle différence entre « Observé » et « Suggestion automatique » ?",
  "method.faq.difference.a":
    "Une relation observée se vérifie sur les pages enregistrées : un lien, ou le même passage sur les deux pages. Une suggestion automatique est une paire de passages qu’un modèle de langage vous propose de lire ensemble. Les suggestions sont rangées dans leur propre liste et ne comptent jamais comme des résultats.",
  "method.faq.rank.q": "Pourquoi « #1 » et pas un pourcentage ?",
  "method.faq.rank.a":
    "Le numéro est un ordre, rien de plus : #1 est la paire que le modèle lirait en premier. Un pourcentage suggère une précision que le modèle n’a pas, et les lecteurs ont tendance à lire « 87 % » comme la probabilité qu’un fait se soit produit. Les rangs peuvent aussi changer à l’arrivée de nouvelles pages.",
  "method.faq.link.q": "Que devient le lien que j’envoie, et qui peut le voir ?",
  "method.faq.link.a":
    "Civiscope vérifie que l’adresse est dans le périmètre de collecte, enregistre les pages qu’il peut atteindre et construit ou met à jour un dossier. Vous recevez un accusé de réception privé qui montre chaque étape. Votre lien et les informations de votre compte ne sont pas publiés ; le dossier l’est, une fois approuvé.",
  "method.faq.undo.q": "Une correction peut-elle être annulée ?",
  "method.faq.undo.a":
    "Oui, par une contestation. Toute personne connectée peut contester une correction ; un opérateur l’examine et consigne une décision motivée. Quelle que soit l’issue, la trace antérieure reste lisible.",
  "method.hero.title": "Comment Civiscope construit un dossier",
  "method.hero.leadDemo":
    "Un dossier part d’un seul lien. Cette page parcourt chaque étape avec {title}. À chaque étape, vous verrez ce que Civiscope enregistre et ce qu’il laisse à l’appréciation des personnes.",
  "method.hero.lead":
    "Un dossier part d’un seul lien. Cette page parcourt chaque étape. À chaque étape, vous verrez ce que Civiscope enregistre et ce qu’il laisse à l’appréciation des personnes.",
  "method.stages.title": "Quatre étapes, d’un lien à un dossier",
  "method.stages.lead":
    "Civiscope collecte et compare. Décider de ce que signifient les sources reste l’affaire de celles et ceux qui les lisent.",
  "method.card.collect":
    "Enregistrer une copie datée de chaque page du périmètre, et noter comment chacune a été trouvée.",
  "method.card.connect":
    "Consigner les liens et les paragraphes repris comme observés. Ranger les suggestions automatiques dans leur propre liste classée.",
  "method.card.read": "Ouvrir la page enregistrée au passage exact, surligné, avec la date indiquée par chaque page.",
  "method.card.contribute":
    "Envoyer une page manquante, ou rejeter une suggestion erronée avec un motif. Rien n’est écrasé.",
  "method.card.correct":
    "Rejeter une suggestion erronée avec un motif. Chaque changement devient une nouvelle version.",
  "method.howItWorks": "Voir comment ça marche",
  "method.detailLabel": "Les quatre étapes en détail",
  "method.stagesNav": "Étapes",
  "method.inCase": "Dans {title}",
  "method.inDemo": "Dans le dossier de démonstration",
  "method.keepInMind": "À garder en tête",
  "method.kinds.title": "Les trois types d’énoncés",
  "method.kinds.lead": "Chaque trait d’un dossier est l’une de ces trois choses, et chacune est tracée à sa manière.",
  "method.kinds.label": "Étiquette",
  "method.kinds.line": "Trait",
  "method.kinds.means": "Ce que cela signifie",
  "method.kinds.not": "Ce que cela ne signifie pas",
  "method.willNot.title": "Ce que Civiscope ne vous dira pas",
  "method.faq.title": "Les premières questions posées",
  "method.seeDemo": "Le voir sur le dossier de démonstration",
  "method.aboutTeam": "À propos de l’équipe",

  // About page
  "about.metaDescription":
    "Pourquoi Civiscope existe, ce qu’il fait et ne fait pas, qui décide de ce que montre un dossier, et l’équipe derrière.",
  "about.isNot.factChecker.term": "Un outil de fact-checking.",
  "about.isNot.factChecker.detail":
    "Il ne se prononce pas sur l’exactitude d’une affirmation et n’appose aucune étiquette sur les pages ou les sites.",
  "about.isNot.wholeWeb.term": "Une recherche sur tout le web.",
  "about.isNot.wholeWeb.detail":
    "Chaque dossier n’examine qu’un ensemble autorisé de sites, de chemins et de profondeurs de liens, et l’indique sur la page.",
  "about.isNot.rating.term": "Un système de notation.",
  "about.isNot.rating.detail": "Les éditeurs et les contributeurs ne sont jamais notés.",
  "about.isNot.official.term": "Un service officiel.",
  "about.isNot.official.detail":
    "Civiscope est un projet étudiant indépendant. Il n’est soutenu par aucun service de l’État ni aucune institution publique.",
  "about.principle.evidence.title": "Nous montrons les sources et laissons le verdict aux personnes.",
  "about.principle.evidence.body":
    "Chaque énoncé d’un dossier renvoie à un passage d’une page enregistrée. Civiscope ne dit jamais qu’une information est exacte ou inexacte. Quand deux pages donnent des dates différentes pour le même paragraphe, il montre les deux dates et laisse la question ouverte.",
  "about.principle.method.title": "La méthode est sur la page.",
  "about.principle.method.body":
    "Chaque relation indique comment elle a été établie : un lien trouvé dans la page, un paragraphe repris mot pour mot, ou une suggestion automatique. Les limites figurent à côté des résultats qu’elles concernent. Les suggestions automatiques sont classées #1, #2, etc., sans jamais de pourcentage, car un pourcentage paraîtrait plus précis que le modèle ne l’est.",
  "about.principle.private.title": "La vie privée des contributeurs est protégée.",
  "about.principle.private.body":
    "Les adresses e-mail et les liens envoyés ne sont pas publiés. Les pages publiques n’affichent qu’un pseudonyme, et seulement pour les actions qui modifient un dossier, comme une correction.",
  "about.principle.people.title": "Les personnes décident, et cela reste consigné.",
  "about.principle.people.body":
    "Aucune règle automatique ne décide quelle date est juste ni si une source est indépendante. Ces questions restent ouvertes jusqu’à ce qu’une personne les examine. Une correction porte sa date et un motif écrit, et ce qui précédait reste lisible.",
  "about.is.record.term": "Une archive.",
  "about.is.record.detail":
    "Il enregistre une copie datée de chaque page atteinte, pour qu’un passage reste lisible après la modification ou la suppression de l’original.",
  "about.is.map.term": "Une carte des relations.",
  "about.is.map.detail":
    "Il relève les liens entre les pages et les paragraphes qu’elles reprennent mot pour mot. Dans une liste séparée, il montre les passages qu’un modèle de langage juge utile de comparer, classés et clairement signalés.",
  "about.is.missing.term": "Une liste de ce qui manque.",
  "about.is.missing.detail":
    "Chaque dossier indique les pages qu’il n’a pas pu ouvrir et les questions encore ouvertes.",
  "about.is.shared.term": "Un dossier partagé.",
  "about.is.shared.detail":
    "Les citoyens connectés peuvent ajouter une page manquée par la collecte ou corriger une erreur, et chaque changement accepté est consigné avec ce qui a changé.",
  "about.is.versioned.term": "Un dossier versionné.",
  "about.is.versioned.detail":
    "Chaque mise à jour est publiée comme une nouvelle version, et les versions antérieures restent lisibles telles quelles.",
  "about.governance.contributions.term": "Contributions.",
  "about.governance.contributions.detail":
    "Chacun peut lire un dossier publié. Ajouter une page, corriger une relation ou commenter demande un compte avec une adresse e-mail confirmée et des conditions acceptées. Chaque compte dispose d’un quota quotidien, pour qu’aucun compte ne puisse submerger un dossier, et envoyer plusieurs fois la même page ne lui donne aucun poids supplémentaire.",
  "about.governance.moderation.term": "Modération.",
  "about.governance.moderation.detail":
    "Les citoyens peuvent signaler un commentaire ou contester une correction. Les opérateurs examinent chaque demande et consignent une décision motivée : masquer un commentaire, verrouiller un dossier le temps d’une vérification, ou suspendre un compte pour une durée fixée. Chaque action d’un opérateur est inscrite dans un journal d’audit.",
  "about.governance.publication.term": "Publication.",
  "about.governance.publication.detail":
    "Un dossier n’arrive sur ce site qu’après l’approbation d’un relecteur. Chaque approbation publie une nouvelle version ; rien de déjà publié n’est écrasé.",
  "about.governance.corrections.term": "Corrections.",
  "about.governance.corrections.detail":
    "Chaque correction acceptée est consignée avec ce qui a changé et pourquoi, pour que ce que disait un dossier auparavant reste lisible. Un dossier est marqué « collecte partielle » quand certaines pages n’ont pas pu être enregistrées.",
  "about.next.method.title": "Voir la méthode",
  "about.next.method.body":
    "Comment un dossier se construit, étape par étape, avec ce que chaque étape peut ou ne peut pas vous dire.",
  "about.next.demo.body": "Lisez vous-même un dossier publié, passage par passage.",
  "about.next.trace.title": "Suivre un lien",
  "about.next.trace.body":
    "Envoyez l’adresse d’un article d’actualité et suivez chaque étape sur votre accusé de réception privé.",
  "about.next.browse.title": "Parcourir les dossiers",
  "about.next.browse.body":
    "Tous les dossiers publiés, avec leurs pages enregistrées, leurs relations et leurs demandes ouvertes.",
  "about.title": "À propos de Civiscope",
  "about.photo": "Grenoble, où l’équipe étudie à Grenoble INP, Ensimag.",
  "about.intro":
    "Civiscope aide à suivre une information à travers les pages qui la reprennent : les copies, les pages qui y renvoient et les réponses. Quatre élèves ingénieurs de Grenoble INP, Ensimag l’ont conçu.",
  "about.introMore":
    "Cette page explique pourquoi, ce qu’il fait et ne fait pas, et qui décide de ce que montre un dossier.",
  "about.onThisPage": "Sur cette page",
  "about.why.title": "Pourquoi nous l’avons créé",
  "about.nav.what": "Ce que c’est",
  "about.principles.title": "Principes",
  "about.nav.governance": "Gouvernance",
  "about.team.title": "L’équipe",
  "about.next.title": "Pour aller plus loin",
  "about.why.p1":
    "Une information reste rarement sur le site qui l’a publiée en premier. En quelques heures, un autre site peut reprendre le même texte, un collectif militant peut y renvoyer avec sa propre théorie, et l’entreprise mise en cause peut répondre par un communiqué. Des mois plus tard, une copie peut refaire surface avec une autre date, sans qu’un lecteur puisse facilement s’en apercevoir.",
  "about.why.p2":
    "Ces copies posent deux problèmes. Le premier est le volume : dix pages portant le même paragraphe ressemblent à dix sources, même quand toutes ramènent à une seule. Le second est le temps : un paragraphe qui réapparaît sous une date plus ancienne peut faire paraître ancien un événement récent, ou récent un événement ancien.",
  "about.why.p3":
    "C’est important pour le débat public. Quand on discute d’une usine, d’un avis sur l’eau ou d’une sécheresse, on discute avec les articles qu’on a lus. Si personne ne peut voir quelles pages sont des copies et quelle date chacune donne, la discussion devient un concours du lien le plus bruyant.",
  "about.why.p4":
    "Le vérifier à la main est possible, mais lent : enregistrer chaque page avant qu’elle change, comparer les paragraphes lettre par lettre, noter ce que chaque site dit de sa propre date. Les grandes rédactions ont des personnes et des outils pour ce travail. La plupart des citoyens, des modérateurs locaux et des petites rédactions n’en ont pas. Civiscope collecte et compare, montre comment il l’a fait, et laisse la lecture aux personnes.",
  "about.why.caption": "La mémoire publique dépend de copies que l’on peut retrouver et comparer.",
  "about.what.title": "Ce qu’est Civiscope, et ce qu’il n’est pas",
  "about.what.is": "C’est",
  "about.what.isNot": "Ce n’est pas",
  "about.governance.title": "Comment le travail est encadré",
  "about.team.lead": "Civiscope a été conçu par quatre élèves de Grenoble INP, Ensimag.",

  // Media
  "media.creditUnsplash": "Photo : {author} / Unsplash",
  "media.creditNasa": "Images de la Terre : NASA Earth Observatory",
  "media.alt.printingPress": "Des pages de journal défilant à toute vitesse entre les rouleaux d’une rotative.",
  "media.alt.magnifier": "Une loupe posée sur une page de texte imprimé.",
  "media.alt.archiveShelves": "Des rangées de boîtes d’archives étiquetées sur de profondes étagères.",
  "media.alt.serverRoom":
    "Une salle de serveurs lumineuse, avec des rangées de baies sous des chemins de câbles bleus.",
  "media.alt.networkCables": "Des câbles réseau bleus partant en éventail d’un commutateur.",
  "media.alt.laptopDesk": "Une personne tapant sur un ordinateur portable à côté d’un carnet de notes manuscrites.",
  "media.alt.grenoble": "Grenoble au crépuscule, avec l’Isère, les rues éclairées et les Alpes en arrière-plan.",
  "media.alt.readingRoom": "Une salle de lecture circulaire bordée d’étagères incurvées.",
  "media.alt.europeNight":
    "L’Europe de nuit vue depuis l’orbite, les lumières des villes dessinant les côtes et les grandes agglomérations.",
  "tour.alt":
    "Le dossier de démonstration dans Civiscope : son titre, les quatre chiffres clés et le début des résultats.",
  "tour.play": "Lancer la visite guidée",
  "tour.close": "Fermer la vidéo",
  "video.background": "la vidéo d’arrière-plan",
  "video.pause": "Mettre en pause {name}",
  "video.play": "Lire {name}",
});
