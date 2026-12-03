"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { useI18n } from "@/lib/i18n/react";
import { LOCALE_COOKIE, LOCALE_COOKIE_MAX_AGE, LOCALES, type Locale } from "@/lib/i18n/translator";
import { cn } from "@/lib/utils";

/** Remembers the choice for a year. html[lang] is updated at once; the server render then confirms it. */
function persistLocale(next: Locale) {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${LOCALE_COOKIE}=${next}; Path=/; Max-Age=${LOCALE_COOKIE_MAX_AGE}; SameSite=Lax${secure}`;
  document.documentElement.lang = next;
}

/**
 * EN | FR switch. The CSP forbids form posts, so the choice is written to a cookie from the page and the
 * server components are rendered again in place: the visitor keeps the same page, scroll position and form state.
 */
export function LocaleSwitch({ className }: { className?: string }) {
  const i18n = useI18n();
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function choose(next: Locale) {
    if (next === i18n.locale || pending) return;
    persistLocale(next);
    startTransition(() => router.refresh());
  }

  return (
    <div
      role="group"
      aria-label={i18n.t("locale.switchLabel")}
      aria-busy={pending || undefined}
      className={cn("locale-switch inline-flex h-9 shrink-0 items-center rounded-md border border-current/25 p-0.5 text-[13px] font-medium", className)}
    >
      {LOCALES.map((code) => {
        const active = code === i18n.locale;
        return (
          <button
            key={code}
            type="button"
            lang={code}
            aria-pressed={active}
            data-locale={code}
            onClick={() => choose(code)}
            className={cn(
              "inline-flex h-full min-w-9 items-center justify-center rounded-[5px] px-2 transition-colors",
              active ? "bg-current/12 text-current" : "opacity-70 hover:opacity-100",
            )}
          >
            <span aria-hidden>{code.toUpperCase()}</span>
            <span className="sr-only">{i18n.t(code === "en" ? "locale.en" : "locale.fr")}</span>
          </button>
        );
      })}
    </div>
  );
}
