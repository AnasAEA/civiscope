import { notFound } from "next/navigation";

import { AuthShell } from "../../components/auth-shell";
import { citizenPrototypeEnabled } from "../../lib/prototype-config";
import { LoginForm } from "./login-form";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Sign in",
  description: "Sign in to your Civiscope citizen dashboard with email and password or Google.",
};

export default function LoginPage() {
  if (!citizenPrototypeEnabled()) notFound();
  return (
    <AuthShell
      kicker="Citizen sign-in"
      title="Sign in to Civiscope"
      lead="Access your personal dashboard, explore citizen investigations, respond to evidence requests, and inspect private receipts."
      alternatePrompt="New to Civiscope?"
      alternateHref="/register"
      alternateLabel="Create a citizen account"
    >
      <LoginForm />
    </AuthShell>
  );
}
