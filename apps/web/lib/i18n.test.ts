import assert from "node:assert/strict";
import { test } from "node:test";

import { BACKEND_LIMITATIONS } from "../hosted/lib/analysis-transparency.ts";
import { BACKEND_TEXT_FR, backendText } from "./i18n/backend.ts";
import { en } from "./i18n/en.ts";
import { fr } from "./i18n/fr.ts";
import { createTranslator, parseLocale } from "./i18n/translator.ts";

const placeholders = (text: string) => [...text.matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((m) => m[1]).sort();

test("French defines exactly the English keys, with no empty entry", () => {
  assert.deepEqual(Object.keys(fr).sort(), Object.keys(en).sort());
  for (const [key, value] of Object.entries(fr)) assert.ok(value.trim(), `fr["${key}"] is empty`);
});

test("French keeps every placeholder of the English entry", () => {
  for (const key of Object.keys(en) as (keyof typeof en)[]) {
    assert.deepEqual(placeholders(fr[key]), placeholders(en[key]), `placeholders differ for "${key}"`);
  }
});

test("counted wording always has its .other form", () => {
  // `.other` alone is valid (a source kind is literally called "other"); a `.one` without `.other` is not.
  for (const key of Object.keys(en)) {
    if (key.endsWith(".one")) assert.ok(`${key.slice(0, -4)}.other` in en, `${key} has no .other form`);
  }
});

test("French punctuation never wraps away from its word", () => {
  for (const [key, value] of Object.entries(fr)) {
    assert.doesNotMatch(value, / [:;!?]|« | »/, `fr["${key}"] has a breakable space around French punctuation`);
  }
});

test("only fr selects French; anything else falls back to English", () => {
  assert.equal(parseLocale("fr"), "fr");
  for (const value of ["en", "FR", "de", "", undefined, null]) assert.equal(parseLocale(value), "en");
});

test("the translator fills placeholders and formats in the visitor's language", () => {
  const english = createTranslator("en", en);
  const french = createTranslator("fr", fr);
  assert.equal(english.t("notFound.backToVersion", { version: 3 }), "Back to version 3");
  assert.equal(french.t("notFound.backToVersion", { version: 3 }), "Retour à la version 3");
  assert.equal(english.day("2026-12-02T08:00:00Z"), "2 Dec 2026");
  assert.equal(french.day("2026-12-02T08:00:00Z"), "2 déc. 2026");
  assert.equal(french.dayTime("2026-12-02T08:05:00Z"), "2 déc. 2026, 08:05");
  assert.equal(english.number(2026), "2026");
  assert.equal(english.number(12000), "12,000");
  assert.equal(french.number(12000), "12 000");
  assert.equal(english.list(["a", "b", "c"]), "a, b and c");
  assert.equal(french.list(["a", "b", "c"]), "a, b et c");
  assert.equal(english.maybe("no.such.key"), undefined);
});

test("French plural rules treat zero and one as singular", () => {
  const messages = { ...en, "test.sources.one": "{count} source", "test.sources.other": "{count} sources" };
  const english = createTranslator("en", messages);
  const french = createTranslator("fr", messages);
  // "test.sources" exists only in this test, so it is not a declared PluralKey.
  const count = (translator: typeof english, n: number) => translator.plural("test.sources" as never, n);
  assert.equal(count(english, 0), "0 sources");
  assert.equal(count(english, 1), "1 source");
  assert.equal(count(french, 0), "0 source");
  assert.equal(count(french, 1), "1 source");
  assert.equal(count(french, 2), "2 sources");
});

test("known backend sentences are shown in French, and anything else is left as it came", () => {
  const french = { locale: "fr" as const };
  for (const text of Object.values(BACKEND_LIMITATIONS)) {
    assert.ok(BACKEND_TEXT_FR[text], `no French rendering for backend limitation: ${text}`);
    assert.notEqual(backendText(french, text), text);
    assert.equal(backendText(createTranslator("en", en), text), text);
  }
  assert.equal(backendText(french, "A reviewer's own note."), "A reviewer's own note.");
});

test("gap-rule sentences built around a host, a count or reasons read as French", () => {
  const french = { locale: "fr" as const };
  assert.equal(backendText(french, "Find the linked page on fr.hespress.com"), "Trouver la page liée sur fr.hespress.com");
  assert.equal(
    backendText(french, "Find a readable copy of a page on example.org"),
    "Trouver une copie lisible d’une page sur example.org",
  );
  assert.equal(
    backendText(french, "4 stored pages link to a page on fr.hespress.com that was not collected: it is outside the source policy."),
    "4 pages enregistrées renvoient vers une page sur fr.hespress.com non collectée : elle est hors de la politique de source.",
  );
  assert.equal(
    backendText(
      french,
      "The collection could not store a page on fr.hespress.com: the collection's budget ran out before it was reached. 1 stored page links to it.",
    ),
    "La collecte n’a pas pu enregistrer une page sur fr.hespress.com : le budget de la collecte s’est épuisé avant de l’atteindre. 1 page enregistrée y renvoie.",
  );
  assert.equal(backendText(createTranslator("en", en), "Find the linked page on fr.hespress.com"), "Find the linked page on fr.hespress.com");
});

test("question-focused request wording follows the site language in both directions", () => {
  const english = createTranslator("en", en);
  const french = createTranslator("fr", fr);
  assert.equal(backendText(english, "Trouver la publication d’origine pour cet indicateur et cette période"),
    "Find the original release for this measure and period");
  assert.equal(backendText(french, "Find the official result for this award category"),
    "Trouver le résultat officiel pour cette catégorie");
  assert.equal(backendText(english, "Texte original du citoyen"), "Texte original du citoyen");
});
