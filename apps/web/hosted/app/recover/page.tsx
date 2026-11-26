import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { RecoverForm } from "./recover-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Account recovery",
  description: "Reset your Civiscope citizen password or resend your email verification link.",
};

export default function RecoverPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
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
