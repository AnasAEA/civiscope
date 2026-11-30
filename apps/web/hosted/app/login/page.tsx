import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { LoginForm } from "./login-form";

export const dynamic = "force-dynamic";

export function generateMetadata() {
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: "Sign in",
    description: passwordAuth
      ? "Sign in to your Civiscope citizen dashboard with Google or email and password."
      : "Sign in to your Civiscope citizen dashboard with Google.",
  };
}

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
      alternatePrompt={clientConfig.registrationOpen ? "New to Civiscope?" : "Registration is closed right now."}
      alternateHref={clientConfig.registrationOpen ? "/register" : "/cases"}
      alternateLabel={clientConfig.registrationOpen ? "Create a citizen account" : "Browse public dossiers"}
    >
      <LoginForm config={clientConfig} />
    </AuthShell>
  );
}
