import { getApps, initializeApp } from "firebase/app";
import {
  applyActionCode,
  browserLocalPersistence,
  browserPopupRedirectResolver,
  browserSessionPersistence,
  confirmPasswordReset,
  connectAuthEmulator,
  createUserWithEmailAndPassword,
  EmailAuthProvider,
  getAuth,
  GoogleAuthProvider,
  initializeAuth,
  onAuthStateChanged,
  onIdTokenChanged,
  reauthenticateWithCredential,
  reauthenticateWithPopup,
  sendEmailVerification,
  sendPasswordResetEmail,
  setPersistence,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  validatePassword,
  verifyPasswordResetCode,
  type ActionCodeSettings,
  type Auth,
  type User,
} from "firebase/auth";

import type { CitizenClientConfig } from "./citizen-config";
import { passwordPolicyError, passwordPolicyHint } from "./citizen-password";
import { SessionProviderError, validatedIdToken } from "./session-provider";

export { PASSWORD_SESSION_ENDED_MESSAGE, SESSION_CHECK_FAILED_MESSAGE } from "./session-provider";

const CITIZEN_APP_NAME = "civiscope-citizen";
const connectedEmulators = new WeakSet<Auth>();

export const RESET_NEUTRAL_MESSAGE = "If an account exists for this address, we sent a link";
export const CLOSE_DELETE_RECOVERY_MESSAGE =
  "Your Civiscope account is closed. To free your address for a new account, contact us";
// Firebase answers ADMIN_ONLY_OPERATION when client sign-up is off (disabledUserSignup) and
// the person has no Firebase account yet, for a first Google sign-in as well as a password sign-up.
export const SIGN_UP_CLOSED_MESSAGE =
  "Registration is closed right now, so no new account can be created. If you already have a Civiscope account, sign in with the one you registered with.";
export const GOOGLE_UNVERIFIED_MESSAGE =
  "Google still reports this address as unverified. Verify it in your Google Account, then check again.";

export function citizenAuth(config: CitizenClientConfig): Auth {
  const existing = getApps().find((app) => app.name === CITIZEN_APP_NAME);
  const auth = existing
    ? getAuth(existing)
    : initializeAuth(initializeApp(config.firebase, CITIZEN_APP_NAME), {
        persistence: [browserSessionPersistence, browserLocalPersistence],
        popupRedirectResolver: browserPopupRedirectResolver,
      });

  if (config.mode === "emulator" && config.emulatorUrl && !connectedEmulators.has(auth)) {
    connectAuthEmulator(auth, config.emulatorUrl, { disableWarnings: true });
    connectedEmulators.add(auth);
  }
  return auth;
}

export async function citizenPasswordError(config: CitizenClientConfig, password: string): Promise<string | null> {
  if (!password) return "Enter a password.";

  const auth = citizenAuth(config);
  // Firebase still enforces its policy during signup and reset if policy lookup fails.
  const status = await validatePassword(auth, password).catch(() => null);
  return status ? passwordPolicyError(status) : null;
}

export async function citizenPasswordHint(config: CitizenClientConfig): Promise<string | null> {
  try {
    // An empty candidate is enough to read the policy, which the SDK then caches for the submit check.
    const status = await validatePassword(citizenAuth(config), "");
    return passwordPolicyHint(status.passwordPolicy);
  } catch {
    return null;
  }
}

export function subscribeCitizenAuth(
  config: CitizenClientConfig,
  callback: (user: User | null) => void,
): () => void {
  return onAuthStateChanged(citizenAuth(config), callback);
}

const rejectionListeners = new Set<(message: string) => void>();

/**
 * The only way the pages get an ID token for the API (requests, retries, forced refreshes and the
 * refresh before account closure). See validatedIdToken: in Google-only mode the returned token
 * is the one whose sign-in method was checked.
 *
 * A session refused here is signed out, and the page showing it is told why (subscribeCitizenSession).
 * Nothing is sent with it. Whether an old token still works is up to the API, which refuses
 * password tokens itself in Google-only mode (HOSTED_SIGN_IN_PROVIDERS).
 */
export async function citizenIdToken(
  config: CitizenClientConfig,
  user: User,
  forceRefresh = false,
): Promise<string> {
  try {
    return await validatedIdToken(config.passwordAuthEnabled, user, forceRefresh);
  } catch (error) {
    if (error instanceof SessionProviderError) {
      const auth = citizenAuth(config);
      // Only this session. If someone else signed in on this tab since, they stay signed in.
      if (auth.currentUser === user) await signOut(auth).catch(() => {});
      for (const listener of rejectionListeners) listener(error.message);
    }
    throw error;
  }
}

/**
 * Keeps the dashboard and admin console in step with the session, including changes made in
 * another tab (Firebase copies a same-account session in and only fires onIdTokenChanged). This is
 * for what the page shows. It does not authorize anything: requests check their own token in
 * citizenIdToken.
 *
 * In Google-only mode a session is shown once citizenIdToken has accepted it, and checked again
 * whenever its refresh token changes, which is when a different session was copied in. An ordinary
 * refresh keeps the refresh token, so it isn't checked again (and a check that refreshes the
 * token doesn't start another one). `onRejected` gets the reason when a session is refused, here
 * or by a request.
 */
export function subscribeCitizenSession(
  config: CitizenClientConfig,
  onUser: (user: User | null) => void,
  onRejected: (message: string) => void,
): () => void {
  rejectionListeners.add(onRejected);
  let session: string | null = null;
  const unsubscribe = onIdTokenChanged(citizenAuth(config), (nextUser) => {
    if (!nextUser || config.passwordAuthEnabled) {
      session = null;
      onUser(nextUser);
      return;
    }
    const refreshToken = nextUser.refreshToken;
    if (refreshToken === session) return;
    session = refreshToken;
    void citizenIdToken(config, nextUser).then(
      () => {
        // A newer session (or unmount) took over while the token was read.
        if (session === refreshToken) onUser(nextUser);
      },
      () => {
        if (session === refreshToken) onUser(null);
      },
    );
  });
  return () => {
    session = null;
    rejectionListeners.delete(onRejected);
    unsubscribe();
  };
}

export async function applyCitizenPersistence(auth: Auth, rememberMe: boolean): Promise<void> {
  // Contract: browserSessionPersistence by default, browserLocalPersistence only when ticked.
  // Never use inMemoryPersistence in citizen mode.
  await setPersistence(auth, rememberMe ? browserLocalPersistence : browserSessionPersistence);
}

function actionSettings(continuePath: "/dashboard" | "/login"): ActionCodeSettings | undefined {
  if (typeof window === "undefined") return undefined;
  return {
    url: `${window.location.origin}${continuePath}`,
    handleCodeInApp: false,
  };
}

export async function registerCitizenWithEmail(
  config: CitizenClientConfig,
  email: string,
  password: string,
  rememberMe: boolean,
): Promise<User> {
  const auth = citizenAuth(config);
  await applyCitizenPersistence(auth, rememberMe);
  const credential = await createUserWithEmailAndPassword(auth, email.trim(), password);
  await sendEmailVerification(credential.user, actionSettings("/dashboard"));
  return credential.user;
}

export async function signInCitizenWithEmail(
  config: CitizenClientConfig,
  email: string,
  password: string,
  rememberMe: boolean,
): Promise<User> {
  const auth = citizenAuth(config);
  await applyCitizenPersistence(auth, rememberMe);
  const credential = await signInWithEmailAndPassword(auth, email.trim(), password);
  return credential.user;
}

export async function signInCitizenWithGoogle(
  config: CitizenClientConfig,
  rememberMe: boolean,
): Promise<User> {
  const auth = citizenAuth(config);
  await applyCitizenPersistence(auth, rememberMe);
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  // Never call linkWithPopup or linkWithCredential in P0.
  const credential = await signInWithPopup(auth, provider);
  return credential.user;
}

export async function syncUnifiedLiveSession(idToken: string): Promise<void> {
  if (typeof window === "undefined") return;
  await fetch("/api/investigations/session", {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      Authorization: `Bearer ${idToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ id_token: idToken }),
  }).catch(() => {});
}

export async function signOutCitizen(config: CitizenClientConfig): Promise<void> {
  if (typeof window !== "undefined") {
    await fetch("/api/investigations/session", {
      method: "DELETE",
      credentials: "same-origin",
      cache: "no-store",
    }).catch(() => {});
  }
  await signOut(citizenAuth(config));
}

export async function resendCitizenVerification(user: User): Promise<void> {
  await sendEmailVerification(user, actionSettings("/dashboard"));
}

export async function reloadAndRefreshCitizenToken(
  config: CitizenClientConfig,
  user: User,
): Promise<{ emailVerified: boolean; token: string }> {
  await user.reload();
  const token = await citizenIdToken(config, user, true);
  return { emailVerified: user.emailVerified, token };
}

export async function requestCitizenPasswordReset(config: CitizenClientConfig, email: string): Promise<void> {
  const auth = citizenAuth(config);
  try {
    await sendPasswordResetEmail(auth, email.trim(), actionSettings("/login"));
  } catch (error) {
    const code = firebaseErrorCode(error);
    // Neutral anti-enumeration behavior: do not expose whether the address exists.
    if (code === "auth/user-not-found" || code === "auth/invalid-email") return;
    throw error;
  }
}

export async function applyCitizenEmailVerification(config: CitizenClientConfig, oobCode: string): Promise<void> {
  await applyActionCode(citizenAuth(config), oobCode);
}

export async function verifyCitizenPasswordResetCode(config: CitizenClientConfig, oobCode: string): Promise<string> {
  return verifyPasswordResetCode(citizenAuth(config), oobCode);
}

export async function confirmCitizenPasswordReset(
  config: CitizenClientConfig,
  oobCode: string,
  newPassword: string,
): Promise<void> {
  await confirmPasswordReset(citizenAuth(config), oobCode, newPassword);
}

export function primarySignInProvider(user: User): "google.com" | "password" | "unknown" {
  const providers = user.providerData.map((entry) => entry.providerId);
  if (providers.includes("google.com")) return "google.com";
  if (providers.includes("password")) return "password";
  return "unknown";
}

export async function reauthenticateCitizen(user: User, password?: string): Promise<void> {
  const provider = primarySignInProvider(user);
  if (provider === "google.com") {
    const google = new GoogleAuthProvider();
    google.setCustomParameters({ prompt: "select_account" });
    await reauthenticateWithPopup(user, google);
    return;
  }
  if (provider === "password") {
    if (!user.email || !password) {
      throw new Error("Enter your current password to confirm this action.");
    }
    const credential = EmailAuthProvider.credential(user.email, password);
    await reauthenticateWithCredential(user, credential);
    return;
  }
  throw new Error("Unable to determine your sign-in method for reauthentication.");
}

export type CloseAccountOutcome =
  | { ok: true; firebaseDeleted: true; message: string }
  | { ok: true; firebaseDeleted: false; message: string };

/**
 * Contract order for account closure:
 * 1. Reauthenticate (5-minute window).
 * 2. Refresh token and call `POST /me/close` with `{"confirm": "close"}`.
 * 3. Immediately call `user.delete()`.
 * 4. Sign out.
 *
 * If `user.delete()` fails after the Civiscope account is closed, returns the exact
 * operator-recovery message specified by the contract.
 */
export async function executeAccountClosure(
  config: CitizenClientConfig,
  user: User,
  callCloseEndpoint: () => Promise<void>,
  password?: string,
): Promise<CloseAccountOutcome> {
  await reauthenticateCitizen(user, password);
  // Refuses a session that isn't Google in Google-only mode before anything is sent.
  await citizenIdToken(config, user, true);
  await callCloseEndpoint();
  try {
    await user.delete();
    await signOutCitizen(config).catch(() => {});
    return { ok: true, firebaseDeleted: true, message: "Your Civiscope account has been closed." };
  } catch {
    await signOutCitizen(config).catch(() => {});
    return {
      ok: true,
      firebaseDeleted: false,
      message: CLOSE_DELETE_RECOVERY_MESSAGE,
    };
  }
}

export function firebaseErrorCode(error: unknown): string | null {
  if (error && typeof error === "object" && "code" in error && typeof error.code === "string") {
    return error.code;
  }
  return null;
}

export function mapFirebaseAuthError(error: unknown): string {
  const code = firebaseErrorCode(error);
  switch (code) {
    case "auth/account-exists-with-different-credential":
      return "An account already exists for this address using a different sign-in method. Sign in with the method you used first.";
    case "auth/invalid-credential":
    case "auth/wrong-password":
    case "auth/user-not-found":
      return "Email address or password is not valid.";
    case "auth/email-already-in-use":
      return "An account with this email address already exists. Sign in or reset your password.";
    case "auth/weak-password":
    case "auth/password-does-not-meet-requirements":
      return "Password does not meet the minimum security requirements.";
    case "auth/admin-restricted-operation":
      return SIGN_UP_CLOSED_MESSAGE;
    case "auth/operation-not-allowed":
      return "This sign-in method isn't available on Civiscope right now.";
    case "auth/user-disabled":
      return "This account has been disabled. Contact the platform operator if you need help.";
    case "auth/too-many-requests":
      return "Too many attempts. Wait a moment before trying again.";
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
      return "Google sign-in was closed before finishing. Try again when ready.";
    case "auth/popup-blocked":
      return "Your browser blocked the sign-in popup. Allow popups for this site and try again.";
    case "auth/expired-action-code":
      return "This link has expired. Request a new email from the recovery page.";
    case "auth/invalid-action-code":
      return "This link is invalid or has already been used.";
    case "auth/requires-recent-login":
      return "Please confirm your sign-in again to complete this sensitive action.";
    case "auth/network-request-failed":
      return "Could not reach the authentication service. Check your connection or emulator status.";
    default:
      if (error instanceof Error && error.message) return error.message;
      return "Authentication could not be completed. Try again.";
  }
}
