import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { getTranslator } from "../../lib/i18n-server";
import { GoogleRecovery } from "./google-recovery";
import { RecoverForm } from "./recover-form";

export const dynamic = "force-dynamic";

export async function generateMetadata() {
  const { t } = await getTranslator();
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: t("recover.kicker"),
    description: t(passwordAuth ? "recover.metaPassword" : "recover.metaGoogle"),
  };
}

export default async function RecoverPage() {
  const { t } = await getTranslator();
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  if (!clientConfig.passwordAuthEnabled) {
    return (
      <AuthShell
        kicker={t("recover.kicker")}
        title={t("recover.googleTitle")}
        lead={t("recover.googleLead")}
        mode={clientConfig.mode}
        alternatePrompt={t("recover.googlePrompt")}
        alternateHref="/login"
        alternateLabel={t("nav.signIn")}
      >
        <GoogleRecovery />
      </AuthShell>
    );
  }
  return (
    <AuthShell
      kicker={t("recover.kicker")}
      title={t("recover.passwordTitle")}
      lead={t("recover.passwordLead")}
      mode={clientConfig.mode}
      alternatePrompt={t("recover.passwordPrompt")}
      alternateHref="/login"
      alternateLabel={t("recover.backToSignIn")}
    >
      <RecoverForm config={clientConfig} />
    </AuthShell>
  );
}
