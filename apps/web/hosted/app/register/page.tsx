import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { RegisterForm } from "./register-form";

export const dynamic = "force-dynamic";

export function generateMetadata() {
  const passwordAuth = citizenConfig()?.passwordAuth ?? false;
  return {
    title: "Create citizen account",
    description: passwordAuth
      ? "Create a Civiscope citizen account with Google or email and password."
      : "Create a Civiscope citizen account with Google.",
  };
}

function registerLead(registrationOpen: boolean, passwordAuthEnabled: boolean): string {
  if (!registrationOpen) {
    return "New citizen accounts can't be created right now. Public investigations stay readable without an account.";
  }
  return passwordAuthEnabled
    ? "Once your email is verified and registration is completed, you receive an opaque citizen handle and can participate in investigations."
    : "Continue with Google and accept the terms to receive an opaque citizen handle and participate in investigations.";
}

export default function RegisterPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker="Citizen registration"
      title={clientConfig.registrationOpen ? "Create your citizen account" : "Registration is closed"}
      lead={registerLead(clientConfig.registrationOpen, clientConfig.passwordAuthEnabled)}
      mode={clientConfig.mode}
      alternatePrompt="Already have a citizen account?"
      alternateHref="/login"
      alternateLabel="Sign in"
    >
      <RegisterForm config={clientConfig} />
    </AuthShell>
  );
}
