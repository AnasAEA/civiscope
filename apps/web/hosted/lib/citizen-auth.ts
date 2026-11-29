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

const CITIZEN_APP_NAME = "civiscope-citizen";
const connectedEmulators = new WeakSet<Auth>();

export const RESET_NEUTRAL_MESSAGE = "If an account exists for this address, we sent a link";
export const CLOSE_DELETE_RECOVERY_MESSAGE =
  "Your Civiscope account is closed. To free your address for a new account, contact us";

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
  if (!status || status.isValid || status.passwordPolicy.enforcementState !== "ENFORCE") return null;

  const { customStrengthOptions, allowedNonAlphanumericCharacters } = status.passwordPolicy;
  const requirements = [];
  if (status.meetsMinPasswordLength === false) {
    requirements.push(`be at least ${customStrengthOptions.minPasswordLength} characters long`);
  }
  if (status.meetsMaxPasswordLength === false) {
    requirements.push(`be at most ${customStrengthOptions.maxPasswordLength} characters long`);
  }
  if (status.containsLowercaseLetter === false) requirements.push("include a lowercase letter");
  if (status.containsUppercaseLetter === false) requirements.push("include an uppercase letter");
  if (status.containsNumericCharacter === false) requirements.push("include a number");
  if (status.containsNonAlphanumericCharacter === false) {
    requirements.push(`include an allowed symbol (${allowedNonAlphanumericCharacters})`);
  }
  return `Password must ${requirements.join(", ")}.`;
}

export function subscribeCitizenAuth(
  config: CitizenClientConfig,
  callback: (user: User | null) => void,
): () => void {
  return onAuthStateChanged(citizenAuth(config), callback);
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

export async function signOutCitizen(config: CitizenClientConfig): Promise<void> {
  await signOut(citizenAuth(config));
}

export async function resendCitizenVerification(user: User): Promise<void> {
  await sendEmailVerification(user, actionSettings("/dashboard"));
}

export async function reloadAndRefreshCitizenToken(user: User): Promise<{ emailVerified: boolean; token: string }> {
  await user.reload();
  const token = await user.getIdToken(true);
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
  await user.getIdToken(true);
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
