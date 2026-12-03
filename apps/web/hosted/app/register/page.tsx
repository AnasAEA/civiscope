import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { getTranslator } from "../../lib/i18n-server";
import { RegisterForm } from "./register-form";

export const dynamic = "force-dynamic";

export async function generateMetadata() {
  const { t } = await getTranslator();
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: t("register.metaTitle"),
    description: t(passwordAuth ? "register.metaPassword" : "register.metaGoogle"),
  };
}

export default async function RegisterPage() {
  const { t } = await getTranslator();
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker={t("register.kicker")}
      title={t(clientConfig.registrationOpen ? "register.title" : "register.closedTitle")}
      lead={t(
        !clientConfig.registrationOpen
          ? "register.leadClosed"
          : clientConfig.passwordAuthEnabled ? "register.leadPassword" : "register.leadGoogle",
      )}
      mode={clientConfig.mode}
      alternatePrompt={t("register.alreadyPrompt")}
      alternateHref="/login"
      alternateLabel={t("nav.signIn")}
    >
      <RegisterForm config={clientConfig} />
    </AuthShell>
  );
}
