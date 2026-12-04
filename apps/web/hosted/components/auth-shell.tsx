import { FlaskConical, Inbox, ShieldCheck, UserRoundSearch } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/primitives/alert";
import { Card } from "@/components/primitives/card";
import { getTranslator } from "../lib/i18n-server";
import { PhotoLayer } from "./site/media";

type AuthShellProps = {
  kicker: string;
  title: string;
  lead: string;
  mode: "hosted" | "emulator";
  children: ReactNode;
  alternatePrompt: string;
  alternateHref: string;
  alternateLabel: string;
};

const UNLOCKS = [
  { Icon: UserRoundSearch, key: "trace" },
  { Icon: Inbox, key: "answer" },
  { Icon: ShieldCheck, key: "private" },
] as const;

/** Sign-in, registration and recovery: the form on the left, what an account is for on the right. */
export async function AuthShell({ kicker, title, lead, mode, children, alternatePrompt, alternateHref, alternateLabel }: AuthShellProps) {
  const { t } = await getTranslator();
  return (
    <main id="main" tabIndex={-1} className="frame grid gap-10 pb-24 pt-12 md:pt-16 lg:grid-cols-12 lg:gap-12">
      <div className="lg:col-span-6 xl:col-span-5">
        <p className="eyebrow">{kicker}</p>
        <h1 className="mt-3 text-h2">{title}</h1>
        <p className="mt-4 max-w-[52ch] text-[16px] leading-relaxed text-fg-2">{lead}</p>
        {mode === "emulator" ? (
          <Alert role="note" className="mt-6">
            <FlaskConical aria-hidden />
            <AlertTitle>{t("auth.emulatorTitle")}</AlertTitle>
            <AlertDescription>{t("auth.emulatorBody")}</AlertDescription>
          </Alert>
        ) : null}
        <Card className="auth-card mt-8 gap-6 px-6 py-7 sm:px-8" aria-label={title} role="region">
          {children}
          <p className="border-t pt-5 text-[15px] text-fg-2">
            {alternatePrompt} <Link href={alternateHref} className="link font-medium">{alternateLabel}</Link>
          </p>
        </Card>
      </div>

      <aside aria-label={t("auth.asideLabel")} className="lg:col-span-6 lg:col-start-7 xl:col-span-6 xl:col-start-7">
        <div className="relative hidden h-64 overflow-hidden rounded-xl bg-black lg:block">
          <PhotoLayer name="readingRoom" position="object-[50%_45%]" eager />
        </div>
        <h2 className="mt-8 text-[20px] font-semibold tracking-[-0.01em] max-lg:mt-0">{t("auth.asideTitle")}</h2>
        <ul className="mt-5 grid gap-5">
          {UNLOCKS.map(({ Icon, key }) => (
            <li key={key} className="flex gap-4">
              <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
              <div>
                <p className="text-[16px] font-medium">{t(`auth.unlock.${key}.title` as const)}</p>
                <p className="mt-1 text-[15px] leading-relaxed text-fg-2">{t(`auth.unlock.${key}.body` as const)}</p>
              </div>
            </li>
          ))}
        </ul>
        <p className="mt-8 text-[15px] text-fg-2">
          {t("auth.readingFree")} <Link href="/cases" className="link font-medium">{t("auth.browseCases")}</Link>
        </p>
      </aside>
    </main>
  );
}
