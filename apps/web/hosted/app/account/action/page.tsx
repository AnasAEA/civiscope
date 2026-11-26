import { notFound } from "next/navigation";

import { AuthShell } from "../../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { AccountActionClient } from "./account-action-client";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Account action",
  description: "Verify your Civiscope email address or complete a password reset.",
};

export default function AccountActionPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker="Account action"
      title="Email verification & password reset"
      lead="One-time account codes are processed directly on Civiscope and removed from the browser URL immediately."
      mode={clientConfig.mode}
      alternatePrompt="Need another link?"
      alternateHref="/recover"
      alternateLabel="Go to account recovery"
    >
      <AccountActionClient config={clientConfig} />
    </AuthShell>
  );
}
