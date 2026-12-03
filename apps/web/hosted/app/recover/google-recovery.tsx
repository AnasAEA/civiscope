"use client";

import Link from "next/link";

import { StatusBadge } from "@/hosted/components/status-badge";
import { useI18n } from "@/lib/i18n/react";

// Google's own recovery flow. With password sign-in off, Civiscope has no reset or
// verification mail to send, so this page only points there.
export const GOOGLE_ACCOUNT_RECOVERY_URL = "https://accounts.google.com/signin/recovery";

export function GoogleRecovery() {
  const { t } = useI18n();
  return (
    <div className="citizen-card">
      <div className="citizen-card-head">
        <h2>{t("recover.google.title")}</h2>
        <StatusBadge label={t("recover.google.badge")} tone="info" />
      </div>
      <p className="hosted-subnote">
        {t("recover.google.body")} <strong>{t("login.continueGoogle")}</strong>.
      </p>
      <p className="hosted-subnote">{t("recover.google.wrongAccount")}</p>
      <div className="workspace-toolbar">
        <a
          href={GOOGLE_ACCOUNT_RECOVERY_URL}
          className="button-primary"
          target="_blank"
          rel="noopener noreferrer"
        >
          {t("recover.google.open")}
        </a>
        <Link href="/login" className="button-secondary">
          {t("recover.backToSignIn")}
        </Link>
      </div>
    </div>
  );
}
