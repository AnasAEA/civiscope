import { notFound } from "next/navigation";

import { AuthShell } from "../../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { AccountActionClient } from "./account-action-client";

export const dynamic = "force-dynamic";

export function generateMetadata() {
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: "Account action",
    description: passwordAuth
      ? "Verify your Civiscope email address or complete a password reset."
      : "Civiscope account email links are not in use.",
  };
}

export default function AccountActionPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  const passwordAuth = clientConfig.passwordAuthEnabled;
  return (
    <AuthShell
      kicker="Account action"
      title={passwordAuth ? "Email verification & password reset" : "Account email link"}
      lead={
        passwordAuth
          ? "One-time account codes are processed directly on Civiscope and removed from the browser URL immediately."
          : "One-time account codes are removed from the browser URL immediately and are not processed while Civiscope uses Google sign-in only."
      }
      mode={clientConfig.mode}
      alternatePrompt={passwordAuth ? "Need another link?" : "Can't sign in?"}
      alternateHref="/recover"
      alternateLabel={passwordAuth ? "Go to account recovery" : "Google Account recovery"}
    >
      <AccountActionClient config={clientConfig} />
    </AuthShell>
  );
}
