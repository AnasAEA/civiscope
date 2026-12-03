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
  "footer.fictional": "Les cas de démonstration utilisent des sites fictifs, signalés comme tels sur chaque page.",
  "footer.creditsTitle": "Crédits images.",
  "footer.creditsVideo":
    "Vidéo : « Ocean Moon Glint and City Night Lights », accéléré filmé par l’astronaute de la NASA Jack Fischer depuis la Station spatiale internationale (NASA, domaine public). Cartes de la Terre : NASA Earth Observatory. La NASA ne soutient pas Civiscope.",
  "footer.creditsPhotos":
    "Photos Unsplash : Bank Phrom, Spencer Liao, Taylor Vick, Scott Rodgerson, Ebru Doğan, T. Selin Erkan, Marc Wieland, Thomas Bormans. Aucune photo ne montre les événements fictifs des cas de démonstration.",

  // Not found and error pages
  "notFound.eyebrow": "Page introuvable",
  "notFound.evidenceTitle": "Cette page enregistrée ne fait pas partie du cas",
  "notFound.evidenceBody": "La version {version} de ce cas ne contient aucune page à cette adresse.",
  "notFound.backToVersion": "Retour à la version {version}",
  "notFound.title": "Cette page ne fait pas partie de Civiscope",
  "notFound.body": "L’adresse est peut-être mal saisie, ou le cas n’est pas encore publié.",
  "notFound.home": "Accueil",
  "common.browseInvestigations": "Parcourir les enquêtes",
  "error.title": "Cette page n’a pas pu se charger",
  "error.body": "Un problème est survenu pendant sa lecture. Réessayer suffit généralement.",
  "error.retry": "Réessayer",
});
