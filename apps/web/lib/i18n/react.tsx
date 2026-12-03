"use client";

import { createContext, useContext, useMemo, type ReactNode } from "react";

import { en } from "./en";
import { fr } from "./fr";
import { createTranslator, DEFAULT_LOCALE, type Locale, type Translator } from "./translator";

const I18nContext = createContext<Translator | null>(null);
let englishFallback: Translator | null = null;

/**
 * Gives client components the active language. The dictionaries come with the client bundle, which the
 * browser caches once, so a page's HTML carries only the locale code and never the whole dictionary.
 */
export function I18nProvider({ locale, children }: { locale: Locale; children: ReactNode }) {
  const translator = useMemo(() => createTranslator(locale, locale === "fr" ? fr : en), [locale]);
  return <I18nContext.Provider value={translator}>{children}</I18nContext.Provider>;
}

/** The active translator. Outside a provider (the local demo app) it is English. */
export function useI18n(): Translator {
  const translator = useContext(I18nContext);
  if (translator) return translator;
  englishFallback ??= createTranslator(DEFAULT_LOCALE, en);
  return englishFallback;
}
