// Loaded only in the disposable browser rehearsal build.
import type { FirebaseApp } from "firebase/app";

import type { User } from "firebase/auth";
export type { User } from "firebase/auth";
type Listener = (user: User | null) => void;
type Auth = { user: User | null; listeners: Set<Listener> };

const apps = new WeakMap<FirebaseApp, Auth>();

export const inMemoryPersistence = {};
export const browserPopupRedirectResolver = {};

export function getAuth(app: FirebaseApp): Auth {
  const auth = apps.get(app);
  if (auth) return auth;
  const initialized = { user: null, listeners: new Set<Listener>() };
  apps.set(app, initialized);
  return initialized;
}

export function initializeAuth(app: FirebaseApp, _options: unknown) {
  return getAuth(app);
}

export class GoogleAuthProvider {
  setCustomParameters(_params: Record<string, string>) {}
}

export function onAuthStateChanged(auth: Auth, listener: Listener) {
  auth.listeners.add(listener);
  listener(auth.user);
  return () => { auth.listeners.delete(listener); };
}

export async function signInWithPopup(auth: Auth, _provider: GoogleAuthProvider) {
  const response = await fetch("/_rehearsal/identity", { cache: "no-store" });
  if (!response.ok) throw new Error("Local rehearsal identity is unavailable");
  const { token } = await response.json() as { token: string };
  const user = { getIdToken: async () => token } as User;
  auth.user = user;
  for (const listener of auth.listeners) listener(user);
  return { user };
}

export async function signOut(auth: Auth) {
  auth.user = null;
  for (const listener of auth.listeners) listener(null);
}
