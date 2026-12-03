/**
 * English interface wording, the reference dictionary. fr.ts must define every key (the type check fails
 * otherwise). Keys are grouped by area; `<key>.one` / `<key>.other` pairs are counted wording for `plural()`.
 * Placeholders use {name}. Keep this file free of value imports so Node unit tests can load it directly.
 */
export const en = {
  // Language switch
  "locale.switchLabel": "Language",
  "locale.en": "English",
  "locale.fr": "Français",

  // Site chrome
  "site.metaTitle": "Civiscope | Trace a story across the pages that pick it up",
  "site.metaDescription":
    "Civiscope saves a dated copy of the pages around a news article and shows which ones link to each other or repeat the same paragraph, with every passage one click away.",
  "site.skipToContent": "Skip to main content",
  "nav.investigations": "Investigations",
  "nav.startInvestigation": "Start investigation",
  "nav.citizenPortal": "Citizen Portal",
  "nav.method": "Method",
  "nav.about": "About",
  "nav.workspace": "Workspace",
  "nav.createAccount": "Create account",
  "nav.signIn": "Sign in",
  "nav.signOut": "Sign out",
  "nav.signingOut": "Signing out…",
  "nav.menu": "Menu",
  "nav.primary": "Primary",
  "footer.label": "Footer",
  "footer.read": "Read",
  "footer.takePart": "Take part",
  "footer.independent":
    "Civiscope is an independent student project from Grenoble INP, Ensimag. It carries no endorsement from any government service or public institution.",
  "footer.fictional": "Demo cases use fictional websites, labelled as such on every page.",
  "footer.creditsTitle": "Image credits.",
  "footer.creditsVideo":
    "Video: “Ocean Moon Glint and City Night Lights”, time-lapse by NASA astronaut Jack Fischer from the International Space Station (NASA, public domain). Earth maps: NASA Earth Observatory. NASA does not endorse Civiscope.",
  "footer.creditsPhotos":
    "Photos from Unsplash: Bank Phrom, Spencer Liao, Taylor Vick, Scott Rodgerson, Ebru Doğan, T. Selin Erkan, Marc Wieland, Thomas Bormans. No photo shows the fictional events in the demo cases.",

  // Not found and error pages
  "notFound.eyebrow": "Page not found",
  "notFound.evidenceTitle": "This saved page is not part of the case",
  "notFound.evidenceBody": "Version {version} of this case holds no page at this address.",
  "notFound.backToVersion": "Back to version {version}",
  "notFound.title": "This page is not part of Civiscope",
  "notFound.body": "The address may be mistyped, or the case may not be published yet.",
  "notFound.home": "Home",
  "common.browseInvestigations": "Browse investigations",
  "error.title": "This page could not load",
  "error.body": "Something went wrong while reading it. Trying again usually works.",
  "error.retry": "Try again",
} satisfies Record<string, string>;

export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;
