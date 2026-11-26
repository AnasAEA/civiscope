import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { RegisterForm } from "./register-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Create citizen account",
  description: "Create a Civiscope citizen account with Google or email and password.",
};

export default function RegisterPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const clientConfig = toCitizenClientConfig(runtime);
  return (
    <AuthShell
      kicker="Citizen registration"
      title="Create your citizen account"
      lead="Once your email is verified and registration is completed, you receive an opaque citizen handle and can participate in investigations."
      mode={clientConfig.mode}
      alternatePrompt="Already have a citizen account?"
      alternateHref="/login"
      alternateLabel="Sign in"
    >
      <RegisterForm config={clientConfig} />
    </AuthShell>
  );
}
