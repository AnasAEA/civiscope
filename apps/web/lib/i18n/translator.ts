import type { MessageKey, Messages } from "./en";

/**
 * Interface languages. English stays the default: a visitor sees French only after choosing it.
 * The site's own wording is translated; evidence, quotations, source titles and anything people
 * wrote keep their original language.
 */
export const LOCALES = ["en", "fr"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

/** Not HttpOnly: the language switch writes it from the page, since the CSP forbids form posts. */
export const LOCALE_COOKIE = "civiscope_locale";
export const LOCALE_COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

export function parseLocale(value: string | null | undefined): Locale {
  return value === "fr" ? "fr" : DEFAULT_LOCALE;
}

/** BCP 47 tags for Intl formatters. en-GB keeps the existing "2 Dec 2026" day order. */
const INTL_TAG: Record<Locale, string> = { en: "en-GB", fr: "fr-FR" };

export type Vars = Readonly<Record<string, string | number>>;

/** Keys that exist as `<base>.one` and `<base>.other` pairs, for counted wording. */
export type PluralKey = {
  [K in MessageKey]: K extends `${infer Base}.one` ? (`${Base}.other` extends MessageKey ? Base : never) : never;
}[MessageKey];

export interface Translator {
  readonly locale: Locale;
  /** The message for `key`, with `{name}` placeholders filled from `vars`. Numbers are locale-formatted. */
  t(key: MessageKey, vars?: Vars): string;
  /** Counted wording: picks `<key>.one` or `<key>.other` by the locale's plural rules and fills `{count}`. */
  plural(key: PluralKey, count: number, vars?: Vars): string;
  /** Like `t`, but returns undefined for keys built at run time that have no message. */
  maybe(key: string, vars?: Vars): string | undefined;
  number(value: number): string;
  /** "2 Dec 2026" or "2 déc. 2026", in UTC. */
  day(iso: string | Date): string;
  /** "08:00" in UTC. */
  time(iso: string | Date): string;
  /** "2 Dec 2026, 08:00" or "2 déc. 2026, 08:00", in UTC. */
  dayTime(iso: string | Date): string;
  /** Joins items as "a, b and c" or "a, b et c". */
  list(items: readonly string[]): string;
}

const PLACEHOLDER = /\{([a-zA-Z0-9_]+)\}/g;

export function createTranslator(locale: Locale, messages: Messages): Translator {
  const tag = INTL_TAG[locale];
  // "min2" leaves four-digit values such as years ungrouped: 2026, but 12,000 / 12 000.
  const numbers = new Intl.NumberFormat(tag, { useGrouping: "min2" });
  const plurals = new Intl.PluralRules(tag);
  const days = new Intl.DateTimeFormat(tag, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const times = new Intl.DateTimeFormat(tag, { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
  const lists = new Intl.ListFormat(tag, { style: "long", type: "conjunction" });
  const table = messages as Readonly<Record<string, string>>;

  const fill = (template: string, vars?: Vars) =>
    vars
      ? template.replace(PLACEHOLDER, (whole, name: string) => {
          const value = vars[name];
          if (value === undefined) return whole;
          return typeof value === "number" ? numbers.format(value) : value;
        })
      : template;

  const toDate = (value: string | Date) => (value instanceof Date ? value : new Date(value));

  return {
    locale,
    t: (key, vars) => fill(table[key] ?? key, vars),
    plural: (key, count, vars) => {
      const form = plurals.select(count) === "one" ? "one" : "other";
      return fill(table[`${key}.${form}`] ?? table[`${key}.other`] ?? key, { count, ...vars });
    },
    maybe: (key, vars) => (key in table ? fill(table[key], vars) : undefined),
    number: (value) => numbers.format(value),
    day: (value) => days.format(toDate(value)),
    time: (value) => times.format(toDate(value)),
    dayTime: (value) => `${days.format(toDate(value))}, ${times.format(toDate(value))}`,
    list: (items) => lists.format(items),
  };
}
