"use client";

import { getApp, getApps, initializeApp, type FirebaseApp } from "firebase/app";
import {
  connectAuthEmulator,
  getAuth,
  GoogleAuthProvider,
  signInWithPopup,
  signOut,
  type Auth,
} from "firebase/auth";
import { useState } from "react";

export type LiveFirebaseClientConfig = {
  projectId: string;
  apiKey: string | null;
  authDomain: string | null;
  emulatorUrl: string | null;
};

let emulatorConnected = false;

function getLiveFirebaseAuth(config: LiveFirebaseClientConfig): Auth {
  const name = "civiscope-live-auth";
  const app: FirebaseApp = getApps().some((item) => item.name === name)
    ? getApp(name)
    : initializeApp(
        {
          projectId: config.projectId,
          apiKey: config.apiKey ?? "demo-civiscope-live-key",
          authDomain: config.authDomain ?? `${config.projectId}.firebaseapp.com`,
        },
        name
      );
  const auth = getAuth(app);
  if (config.emulatorUrl && !emulatorConnected) {
    connectAuthEmulator(auth, config.emulatorUrl, { disableWarnings: true });
    emulatorConnected = true;
  }
  return auth;
}

export async function exchangeLiveFirebaseToken(idToken: string): Promise<{
  ok: true;
  actor: string;
} | {
  ok: false;
  error: string;
}> {
  const response = await fetch("/api/live/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id_token: idToken }),
    credentials: "same-origin",
    cache: "no-store",
  });
  const body = (await response.json().catch(() => ({}))) as {
    actor?: string;
    detail?: string;
  };
  if (!response.ok || typeof body.actor !== "string") {
    const labels: Record<string, string> = {
      invalid_firebase_token:
        "Your Google sign-in token could not be verified. Make sure your account email is verified and try again.",
      firebase_auth_disabled: "Google sign-in is not enabled on this live service.",
      invalid_origin: "Sign-in was rejected because the request origin did not match this service.",
      live_window_closed: "The hosted live investigation window has closed.",
    };
    return {
      ok: false,
      error: (body.detail && labels[body.detail]) || "Could not complete Google sign-in. Try again.",
    };
  }
  return { ok: true, actor: body.actor };
}

export async function signOutLiveSession(config: LiveFirebaseClientConfig | null): Promise<void> {
  try {
    await fetch("/api/live/session", {
      method: "DELETE",
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    // Ignore network failure during logout cleanup
  }
  if (config && (config.apiKey || config.emulatorUrl)) {
    try {
      await signOut(getLiveFirebaseAuth(config));
    } catch {
      // Ignore Firebase client cleanup error
    }
  }
}

export function LiveGoogleSignInButton({
  config,
  label = "Sign in with Google",
  className = "live-btn live-btn--primary",
  onSignedIn,
  onError,
}: {
  config: LiveFirebaseClientConfig;
  label?: string;
  className?: string;
  onSignedIn: (actor: string) => void;
  onError?: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);

  async function handleClick() {
    setBusy(true);
    try {
      const auth = getLiveFirebaseAuth(config);
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({ prompt: "select_account" });
      const credential = await signInWithPopup(auth, provider);
      if (!credential.user.emailVerified) {
        onError?.("Your Google account email must be verified before participating.");
        return;
      }
      const idToken = await credential.user.getIdToken(true);
      const exchanged = await exchangeLiveFirebaseToken(idToken);
      if (!exchanged.ok) {
        onError?.(exchanged.error);
        return;
      }
      onSignedIn(exchanged.actor);
    } catch (err) {
      const code = (err as { code?: string } | null)?.code ?? "";
      if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request") {
        onError?.("Google sign-in was cancelled before completing.");
      } else {
        onError?.(
          err instanceof Error && err.message
            ? `Could not sign in with Google (${err.message}).`
            : "Could not sign in with Google. Check your connection and try again."
        );
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <button
      type="button"
      className={className}
      disabled={busy}
      onClick={() => void handleClick()}
    >
      {busy ? "Signing in..." : label}
    </button>
  );
}
