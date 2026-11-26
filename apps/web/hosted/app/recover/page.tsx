import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenPrototypeEnabled } from "../../lib/prototype-config";
import { RecoverForm } from "./recover-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Account recovery",
  description: "Reset your Civiscope citizen password or resend an email verification link.",
};

export default function RecoverPage() {
  if (!citizenPrototypeEnabled()) notFound();
  return (
    <AuthShell
      kicker="Account recovery"
      title="Password recovery & email verification"
      lead="Request a password reset link or resend your verification message. Responses stay neutral so account existence cannot be enumerated."
      alternatePrompt="Remembered your password?"
      alternateHref="/login"
      alternateLabel="Back to sign in"
    >
      <RecoverForm />
    </AuthShell>
  );
}
