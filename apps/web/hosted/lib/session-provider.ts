export const PASSWORD_SESSION_ENDED_MESSAGE =
  "Password sign-in is turned off on Civiscope, so this browser's earlier password session was signed out. Sign in with Google to continue.";
export const SESSION_CHECK_FAILED_MESSAGE =
  "Civiscope couldn't confirm how this browser signed in, so the session was signed out. Sign in with Google to continue.";

export type SessionRejection = "not_google" | "unverified";

/**
 * A session the pages must not use in Google-only mode. `code` lets the API client recognise it
 * without importing this module (its unit tests load it on its own).
 */
export class SessionProviderError extends Error {
  readonly code = "civiscope/session-not-allowed";
  readonly reason: SessionRejection;

  constructor(reason: SessionRejection, options?: { cause?: unknown }) {
    super(reason === "not_google" ? PASSWORD_SESSION_ENDED_MESSAGE : SESSION_CHECK_FAILED_MESSAGE, options);
    this.name = "SessionProviderError";
    this.reason = reason;
  }
}

type TokenSource = {
  getIdTokenResult(forceRefresh?: boolean): Promise<{ token: string; signInProvider: string | null }>;
};

/**
 * The ID token a page may send to the API. Every request, retry and forced refresh gets its token
 * here.
 *
 * In Google-only mode the token and its sign-in method come from the same `getIdTokenResult()`
 * answer, and that exact token is returned. Never follow this with `getIdToken()`: Firebase can
 * swap the tokens of the same User object at any time, for example when another tab of this
 * browser signs the same account in with its password (it copies that session in and only fires
 * onIdTokenChanged). So a second call can hand back a token nobody checked.
 *
 * `signInProvider` is the token's `firebase.sign_in_provider`, how this session signed in.
 * `providerData` lists every method linked to the account, so it can't be used for this.
 */
export async function validatedIdToken(
  passwordAuthEnabled: boolean,
  user: TokenSource,
  forceRefresh = false,
): Promise<string> {
  if (passwordAuthEnabled) {
    // Full-provider mode: any session, and Firebase errors pass through for the callers to map.
    return (await user.getIdTokenResult(forceRefresh)).token;
  }
  let result: { token: string; signInProvider: string | null };
  try {
    result = await user.getIdTokenResult(forceRefresh);
  } catch (error) {
    // Fail closed: a session we can't read the sign-in method of is not used.
    throw new SessionProviderError("unverified", { cause: error });
  }
  if (result.signInProvider !== "google.com") throw new SessionProviderError("not_google");
  return result.token;
}
