import Link from "next/link";

import { StatusBadge } from "@/hosted/components/status-badge";

// Google's own recovery flow. With password sign-in off, Civiscope has no reset or
// verification mail to send, so this page only points there.
export const GOOGLE_ACCOUNT_RECOVERY_URL = "https://accounts.google.com/signin/recovery";

export function GoogleRecovery() {
  return (
    <div className="citizen-card">
      <div className="citizen-card-head">
        <h2>Recover your Google Account</h2>
        <StatusBadge label="Google sign-in" tone="info" />
      </div>
      <p className="hosted-subnote">
        Civiscope signs you in with Google and doesn&apos;t keep a password for you, so there is nothing to reset
        here. If you can&apos;t sign in to your Google Account, recover it with Google first, then come back and
        select <strong>Continue with Google</strong>.
      </p>
      <p className="hosted-subnote">
        Signed in with the wrong account? Sign out and pick the Google Account you registered with. Civiscope will
        never ask for your Google password.
      </p>
      <div className="workspace-toolbar">
        <a
          href={GOOGLE_ACCOUNT_RECOVERY_URL}
          className="button-primary"
          target="_blank"
          rel="noopener noreferrer"
        >
          Open Google Account recovery
        </a>
        <Link href="/login" className="button-secondary">
          Back to sign in
        </Link>
      </div>
    </div>
  );
}
