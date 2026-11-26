import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenPrototypeEnabled } from "../../lib/prototype-config";
import { RegisterForm } from "./register-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Create citizen account",
  description: "Create a Civiscope citizen account to start investigations, contribute evidence, and review AI suggestions.",
};

export default function RegisterPage() {
  if (!citizenPrototypeEnabled()) notFound();
  return (
    <AuthShell
      kicker="Citizen registration"
      title="Create your citizen account"
      lead="Once your email is verified, you can start public investigations, contribute sources, respond to open evidence requests, and review AI suggestions."
      alternatePrompt="Already have a citizen account?"
      alternateHref="/login"
      alternateLabel="Sign in"
    >
      <RegisterForm />
    </AuthShell>
  );
}
