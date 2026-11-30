"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import {
  mapFirebaseAuthError,
  signInCitizenWithEmail,
  signInCitizenWithGoogle,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";

export function LoginForm({ config }: { config: CitizenClientConfig }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(false);
  const [busy, setBusy] = useState<"google" | "email" | null>(null);
  const [error, setError] = useState("");

  async function handleGoogleSignIn() {
    setError("");
    setBusy("google");
    try {
      await signInCitizenWithGoogle(config, rememberMe);
      router.push("/dashboard");
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmedEmail = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError("Enter a valid email address.");
      return;
    }
    if (!password) {
      setError("Enter your password.");
      return;
    }
    setBusy("email");
    try {
      await signInCitizenWithEmail(config, trimmedEmail, password, rememberMe);
      router.push("/dashboard");
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  const rememberMeRow = (
    <label className="auth-checkbox-row">
      <input
        type="checkbox"
        checked={rememberMe}
        onChange={(event) => setRememberMe(event.target.checked)}
      />
      <span>Keep me signed in on this device (leave unchecked on shared computers)</span>
    </label>
  );

  const errorAlert = error ? (
    <p role="alert" className="form-alert">
      {error}
    </p>
  ) : null;

  if (!config.passwordAuthEnabled) {
    return (
      <>
        <div className="citizen-card-head">
          <h2>Sign in</h2>
          <StatusBadge label="Google sign-in" tone="info" />
        </div>

        <p className="hosted-subnote">
          Civiscope signs you in with your Google Account. Use the same Google Account you registered with.
        </p>

        {rememberMeRow}
        {errorAlert}

        <button
          type="button"
          className="button-primary auth-provider-btn"
          disabled={busy !== null}
          onClick={handleGoogleSignIn}
        >
          {busy === "google" ? "Opening Google sign-in..." : "Continue with Google"}
        </button>

        <p className="hosted-subnote">
          <Link href="/recover" className="auth-inline-link">
            Can&apos;t sign in to your Google Account?
          </Link>
        </p>
      </>
    );
  }

  return (
    <>
      <div className="citizen-card-head">
        <h2>Sign in</h2>
        <StatusBadge label="Google recommended" tone="info" />
      </div>

      <p className="hosted-subnote">
        Google sign-in is the fastest option at the venue (no verification email required).
      </p>

      <button
        type="button"
        className="button-primary auth-provider-btn"
        disabled={busy !== null}
        onClick={handleGoogleSignIn}
      >
        {busy === "google" ? "Opening Google sign-in..." : "Continue with Google"}
      </button>

      <div className="auth-divider" role="separator">
        <span>or sign in with email</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label className="field-label" htmlFor="login-email">
            Email address
          </label>
          <input
            id="login-email"
            name="email"
            type="email"
            className="text-input"
            autoComplete="email"
            placeholder="Enter your email address"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="field-group">
          <div className="auth-field-row">
            <label className="field-label" htmlFor="login-password">
              Password
            </label>
            <Link href="/recover" className="auth-inline-link">
              Forgot password?
            </Link>
          </div>
          <input
            id="login-password"
            name="password"
            type="password"
            className="text-input"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>

        {rememberMeRow}
        {errorAlert}

        <button type="submit" className="button-secondary auth-submit-btn" disabled={busy !== null}>
          {busy === "email" ? "Signing in..." : "Sign in with email"}
        </button>
      </form>
    </>
  );
}
