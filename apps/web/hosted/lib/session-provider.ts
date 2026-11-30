export type SessionProviderVerdict = "allowed" | "not_google" | "unverified";

type SessionToken = {
  getIdTokenResult(): Promise<{ signInProvider: string | null }>;
};

/**
 * Decides whether the dashboard and admin console may use a Firebase session.
 *
 * In Google-only mode the session must have signed in with Google, which only its ID token says
 * (`signInProvider`, the token's `firebase.sign_in_provider`). `providerData` lists every method
 * linked to the account, so a Google-linked account signed in with its password would pass a
 * providerData check.
 */
export async function checkSessionProvider(
  passwordAuthEnabled: boolean,
  user: SessionToken,
): Promise<SessionProviderVerdict> {
  if (passwordAuthEnabled) return "allowed";
  try {
    const { signInProvider } = await user.getIdTokenResult();
    return signInProvider === "google.com" ? "allowed" : "not_google";
  } catch {
    // Fail closed: a session we can't read the sign-in method of is not used.
    return "unverified";
  }
}
