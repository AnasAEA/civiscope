import { FlaskConical, Inbox, ShieldCheck, UserRoundSearch } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/primitives/alert";
import { Card } from "@/components/primitives/card";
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
  { Icon: UserRoundSearch, title: "Trace a link", body: "Send the address of a news article from an allowed site and follow each step on a private receipt." },
  { Icon: Inbox, title: "Answer open requests", body: "Send a page a case is missing, comment, or reject a model suggestion with a written reason." },
  { Icon: ShieldCheck, title: "Stay private", body: "Other people only ever see your citizen handle, never your email address or the links you send." },
];

/** Sign-in, registration and recovery: the form on the left, what an account is for on the right. */
export function AuthShell({ kicker, title, lead, mode, children, alternatePrompt, alternateHref, alternateLabel }: AuthShellProps) {
  return (
    <main id="main" tabIndex={-1} className="frame grid gap-10 pb-24 pt-12 md:pt-16 lg:grid-cols-12 lg:gap-12">
      <div className="lg:col-span-6 xl:col-span-5">
        <p className="eyebrow">{kicker}</p>
        <h1 className="mt-3 text-h2">{title}</h1>
        <p className="mt-4 max-w-[52ch] text-[16px] leading-relaxed text-fg-2">{lead}</p>
        {mode === "emulator" ? (
          <Alert role="note" className="mt-6">
            <FlaskConical aria-hidden />
            <AlertTitle>Local development mode</AlertTitle>
            <AlertDescription>Sign-in runs against the local Firebase Auth emulator. No cloud project or live credentials are touched.</AlertDescription>
          </Alert>
        ) : null}
        <Card className="auth-card mt-8 gap-6 px-6 py-7 sm:px-8" aria-label={title} role="region">
          {children}
          <p className="border-t pt-5 text-[15px] text-fg-2">
            {alternatePrompt} <Link href={alternateHref} className="link font-medium">{alternateLabel}</Link>
          </p>
        </Card>
      </div>

      <aside aria-label="What a citizen account is for" className="lg:col-span-6 lg:col-start-7 xl:col-span-6 xl:col-start-7">
        <div className="relative hidden h-64 overflow-hidden rounded-xl bg-black lg:block">
          <PhotoLayer name="readingRoom" position="object-[50%_45%]" eager />
        </div>
        <h2 className="mt-8 text-[20px] font-semibold tracking-[-0.01em] max-lg:mt-0">What an account is for</h2>
        <ul className="mt-5 grid gap-5">
          {UNLOCKS.map(({ Icon, title: heading, body }) => (
            <li key={heading} className="flex gap-4">
              <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
              <div>
                <p className="text-[16px] font-medium">{heading}</p>
                <p className="mt-1 text-[15px] leading-relaxed text-fg-2">{body}</p>
              </div>
            </li>
          ))}
        </ul>
        <p className="mt-8 text-[15px] text-fg-2">
          Reading never needs an account. <Link href="/cases" className="link font-medium">Browse the published cases</Link>
        </p>
      </aside>
    </main>
  );
}
