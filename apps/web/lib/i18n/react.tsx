"use client";

import { createContext, useContext, useMemo, type ReactNode } from "react";

import { en, type Messages } from "./en";
import { createTranslator, DEFAULT_LOCALE, type Locale, type Translator } from "./translator";

const I18nContext = createContext<Translator | null>(null);
let englishFallback: Translator | null = null;

/**
 * Gives client components the active language. The server layout passes only the chosen
 * locale's messages, so a page never ships both dictionaries.
 */
export function I18nProvider({ locale, messages, children }: { locale: Locale; messages: Messages; children: ReactNode }) {
  const translator = useMemo(() => createTranslator(locale, messages), [locale, messages]);
  return <I18nContext.Provider value={translator}>{children}</I18nContext.Provider>;
}

/** The active translator. Outside a provider (the local demo app) it is English. */
export function useI18n(): Translator {
  const translator = useContext(I18nContext);
  if (translator) return translator;
  englishFallback ??= createTranslator(DEFAULT_LOCALE, en);
  return englishFallback;
}
