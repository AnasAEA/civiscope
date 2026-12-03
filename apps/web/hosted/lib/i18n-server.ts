import { cookies } from "next/headers";

import { en, type Messages } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { createTranslator, LOCALE_COOKIE, parseLocale, type Locale, type Translator } from "@/lib/i18n/translator";

const MESSAGES: Record<Locale, Messages> = { en, fr };

/** The visitor's chosen interface language, from the cookie the language switch writes. */
export async function getLocale(): Promise<Locale> {
  return parseLocale((await cookies()).get(LOCALE_COOKIE)?.value);
}

export function messagesFor(locale: Locale): Messages {
  return MESSAGES[locale];
}

/** The translator for server components and metadata. */
export async function getTranslator(): Promise<Translator> {
  const locale = await getLocale();
  return createTranslator(locale, MESSAGES[locale]);
}
