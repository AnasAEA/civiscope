"use client";

import Link from "next/link";

import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";
import { useI18n } from "@/lib/i18n/react";

export default function ErrorPage({ reset }: { reset: () => void }) {
  const { t } = useI18n();
  return (
    <main id="main" tabIndex={-1} className="frame py-24">
      <Card role="alert" className="mx-auto max-w-xl items-start gap-3 px-8 py-10">
        <h1 className="text-h3">{t("error.title")}</h1>
        <p className="text-[15px] text-fg-2">{t("error.body")}</p>
        <div className="mt-3 flex flex-wrap gap-3">
          <Button onClick={reset}>{t("error.retry")}</Button>
          <Button asChild variant="outline"><Link href="/cases">{t("common.browseInvestigations")}</Link></Button>
        </div>
      </Card>
    </main>
  );
}
