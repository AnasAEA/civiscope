import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { getTranslator } from "../../lib/i18n-server";
import { LoginForm } from "./login-form";

export const dynamic = "force-dynamic";

export async function generateMetadata() {
  const { t } = await getTranslator();
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: t("nav.signIn"),
    description: t(passwordAuth ? "login.metaPassword" : "login.metaGoogle"),
  };
}

export default async function LoginPage() {
  const { t } = await getTranslator();
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker={t("login.kicker")}
      title={t("login.title")}
      lead={t("login.lead")}
      mode={clientConfig.mode}
      alternatePrompt={t(clientConfig.registrationOpen ? "login.newPrompt" : "login.closedPrompt")}
      alternateHref={clientConfig.registrationOpen ? "/register" : "/cases"}
      alternateLabel={t(clientConfig.registrationOpen ? "login.createAccount" : "login.browse")}
    >
      <LoginForm config={clientConfig} />
    </AuthShell>
  );
}
