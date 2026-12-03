import { notFound } from "next/navigation";

import { AuthShell } from "../../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { getTranslator } from "../../../lib/i18n-server";
import { AccountActionClient } from "./account-action-client";

export const dynamic = "force-dynamic";

export async function generateMetadata() {
  const { t } = await getTranslator();
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: t("action.kicker"),
    description: t(passwordAuth ? "action.metaPassword" : "action.metaGoogle"),
  };
}

export default async function AccountActionPage() {
  const { t } = await getTranslator();
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  const passwordAuth = clientConfig.passwordAuthEnabled;
  return (
    <AuthShell
      kicker={t("action.kicker")}
      title={t(passwordAuth ? "action.passwordTitle" : "action.googleTitle")}
      lead={t(passwordAuth ? "action.passwordLead" : "action.googleLead")}
      mode={clientConfig.mode}
      alternatePrompt={t(passwordAuth ? "action.passwordPrompt" : "recover.googleTitle")}
      alternateHref="/recover"
      alternateLabel={t(passwordAuth ? "action.passwordLink" : "action.googleLink")}
    >
      <AccountActionClient config={clientConfig} />
    </AuthShell>
  );
}
