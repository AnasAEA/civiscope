import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { LoginForm } from "./login-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Sign in",
  description: "Sign in to your Civiscope citizen dashboard with Google or email and password.",
};

export default function LoginPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker="Citizen sign-in"
      title="Sign in to Civiscope"
      lead="Access your citizen dashboard, explore investigations, respond to open evidence requests, and inspect your private receipts."
      mode={clientConfig.mode}
      alternatePrompt="New to Civiscope?"
      alternateHref="/register"
      alternateLabel="Create a citizen account"
    >
      <LoginForm config={clientConfig} />
    </AuthShell>
  );
}
