"use client";

import type { User } from "firebase/auth";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import {
  CitizenApiError,
  createCitizenApiClient,
  mapCitizenApiError,
  type CitizenLocale,
} from "../../lib/citizen-api";
import {
  evaluatePassword,
  mapFirebaseAuthError,
  registerCitizenWithEmail,
  reloadAndRefreshCitizenToken,
  resendCitizenVerification,
  signInCitizenWithGoogle,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";

export function RegisterForm({ config }: { config: CitizenClientConfig }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [locale, setLocale] = useState<CitizenLocale>("en");
  const [rememberMe, setRememberMe] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [busy, setBusy] = useState<"google" | "email" | "verify" | "resend" | null>(null);
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [pendingUser, setPendingUser] = useState<User | null>(null);

  const strength = evaluatePassword(password);

  async function completeBackendRegistration(user: User) {
    if (!config.apiConfigured) {
      router.push("/dashboard");
      return;
    }
    const api = createCitizenApiClient((forceRefresh) => user.getIdToken(forceRefresh));
    try {
      await api.register({ terms_version: config.termsVersion, locale });
      router.push("/dashboard");
    } catch (err) {
      if (err instanceof CitizenApiError && err.status === 503) {
        // Backend is not reachable yet; Firebase auth succeeded, let dashboard display backend state.
        router.push("/dashboard");
        return;
      }
      setError(mapCitizenApiError(err));
    }
  }

  async function handleGoogleRegister() {
    setError("");
    setStatusMessage("");
    if (!acceptedTerms) {
      setError("Confirm the citizen terms before creating an account.");
      return;
    }
    setBusy("google");
    try {
      const user = await signInCitizenWithGoogle(config, rememberMe);
      await completeBackendRegistration(user);
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setStatusMessage("");
    const trimmedEmail = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError("Enter a valid email address.");
      return;
    }
    if (strength.score < 5) {
      setError("Use a password that meets all five security requirements.");
      return;
    }
    if (password !== confirm) {
      setError("Password confirmation does not match.");
      return;
    }
    if (!acceptedTerms) {
      setError("Confirm the citizen terms before creating an account.");
      return;
    }

    setBusy("email");
    try {
      const user = await registerCitizenWithEmail(config, trimmedEmail, password, rememberMe);
      setPendingUser(user);
      setStatusMessage("Verification link sent. Open the link in your inbox, then continue below.");
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleCheckVerification() {
    if (!pendingUser) return;
    setError("");
    setStatusMessage("");
    setBusy("verify");
    try {
      const { emailVerified } = await reloadAndRefreshCitizenToken(pendingUser);
      if (!emailVerified) {
        setError("Your email is not verified yet. Open the verification link first, then try again.");
        return;
      }
      await completeBackendRegistration(pendingUser);
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleResend() {
    if (!pendingUser) return;
    setError("");
    setBusy("resend");
    try {
      await resendCitizenVerification(pendingUser);
      setStatusMessage("A new verification email has been sent.");
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  if (pendingUser) {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>Verify your email address</h2>
          <StatusBadge label="Verification required" tone="warn" />
        </div>
        <p className="hosted-subnote">
          We sent a verification link to <code>{pendingUser.email ?? email}</code>. Open the link on{" "}
          <code>/account/action</code> to verify your address, then continue here to finish registration.
        </p>
        {statusMessage ? (
          <p role="status" className="hosted-subnote">
            {statusMessage}
          </p>
        ) : null}
        {error ? (
          <p role="alert" className="form-alert">
            {error}
          </p>
        ) : null}
        <div className="workspace-toolbar">
          <button
            type="button"
            className="button-primary"
            disabled={busy !== null}
            onClick={handleCheckVerification}
          >
            {busy === "verify" ? "Checking verification..." : "I have verified my email"}
          </button>
          <button
            type="button"
            className="button-secondary"
            disabled={busy !== null}
            onClick={handleResend}
          >
            {busy === "resend" ? "Sending..." : "Resend verification email"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="citizen-card-head">
        <h2>Create account</h2>
        <StatusBadge label="Citizen tier" tone="info" />
      </div>

      <p className="hosted-subnote">
        Civiscope assigns an opaque handle (<code>citizen-...</code>) at registration. Your email address is never
        shown to other participants.
      </p>

      <div className="field-group">
        <label className="field-label" htmlFor="reg-locale">
          Preferred language (set at registration)
        </label>
        <select
          id="reg-locale"
          name="locale"
          className="text-input"
          value={locale}
          onChange={(event) => setLocale(event.target.value === "fr" ? "fr" : "en")}
        >
          <option value="en">English (en)</option>
          <option value="fr">Français (fr)</option>
        </select>
      </div>

      <label className="auth-checkbox-row">
        <input
          type="checkbox"
          checked={acceptedTerms}
          onChange={(event) => setAcceptedTerms(event.target.checked)}
        />
        <span>
          I accept the Civiscope citizen participation terms (<code>{config.termsVersion}</code>): submitted links are
          checked against source profiles, citizen corrections are non-authoritative, and self-service accounts carry
          no administrator grants.
        </span>
      </label>

      <label className="auth-checkbox-row">
        <input
          type="checkbox"
          checked={rememberMe}
          onChange={(event) => setRememberMe(event.target.checked)}
        />
        <span>Keep me signed in on this device (leave unchecked on shared computers)</span>
      </label>

      <button
        type="button"
        className="button-primary auth-provider-btn"
        disabled={busy !== null}
        onClick={handleGoogleRegister}
      >
        {busy === "google" ? "Opening Google sign-in..." : "Continue with Google (recommended)"}
      </button>

      <div className="auth-divider" role="separator">
        <span>or register with email &amp; password</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label className="field-label" htmlFor="reg-email">
            Email address
          </label>
          <input
            id="reg-email"
            name="email"
            type="email"
            className="text-input"
            autoComplete="email"
            placeholder="Enter your email address"
            maxLength={160}
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="reg-password">
            Password
          </label>
          <input
            id="reg-password"
            name="password"
            type="password"
            className="text-input"
            autoComplete="new-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <div className="password-meter" aria-live="polite">
            <div className="password-meter-head">
              <span>Password strength</span>
              <strong>{password ? strength.strengthLabel : "Enter a password"}</strong>
            </div>
            <div className="password-meter-bars" aria-hidden="true">
              {[0, 1, 2, 3, 4].map((index) => (
                <span
                  key={index}
                  className="password-meter-bar"
                  data-active={index < strength.score && strength.score >= 3}
                  data-weak={index < strength.score && strength.score < 3}
                />
              ))}
            </div>
            <ul className="password-checklist">
              {strength.checks.map((item) => (
                <li key={item.id} data-passed={item.passed}>
                  {item.passed ? "✓" : "·"} {item.label}
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="reg-confirm">
            Confirm password
          </label>
          <input
            id="reg-confirm"
            name="confirm"
            type="password"
            className="text-input"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
          />
        </div>

        {error ? (
          <p role="alert" className="form-alert">
            {error}
          </p>
        ) : null}

        <button type="submit" className="button-secondary auth-submit-btn" disabled={busy !== null}>
          {busy === "email" ? "Creating account..." : "Create citizen account"}
        </button>
      </form>
    </>
  );
}
