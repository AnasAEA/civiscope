import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { GoogleRecovery } from "./google-recovery";
import { RecoverForm } from "./recover-form";

export const dynamic = "force-dynamic";

export function generateMetadata() {
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: "Account recovery",
    description: passwordAuth
      ? "Reset your Civiscope citizen password or resend your email verification link."
      : "Recover access to the Google Account you use for Civiscope.",
  };
}

export default function RecoverPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  if (!clientConfig.passwordAuthEnabled) {
    return (
      <AuthShell
        kicker="Account recovery"
        title="Can't sign in?"
        lead="Civiscope uses Google sign-in, so your password and recovery options are managed in your Google Account."
        mode={clientConfig.mode}
        alternatePrompt="Back in your Google Account?"
        alternateHref="/login"
        alternateLabel="Sign in"
      >
        <GoogleRecovery />
      </AuthShell>
    );
  }
  return (
    <AuthShell
      kicker="Account recovery"
      title="Password recovery & email verification"
      lead="Request a password reset link or resend your verification email. Responses stay neutral so account existence cannot be enumerated."
      mode={clientConfig.mode}
      alternatePrompt="Remembered your password?"
      alternateHref="/login"
      alternateLabel="Back to sign in"
    >
      <RecoverForm config={clientConfig} />
    </AuthShell>
  );
}
