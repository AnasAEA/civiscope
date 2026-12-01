"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { GoogleMark } from "@/hosted/components/google-mark";

import { StatusBadge } from "@/hosted/components/status-badge";
import {
  CitizenApiError,
  createCitizenApiClient,
  mapCitizenApiError,
  REGISTRATION_CLOSED_MESSAGE,
  type CitizenLocale,
} from "../../lib/citizen-api";
import {
  citizenIdToken,
  citizenPasswordError,
  citizenPasswordHint,
  mapFirebaseAuthError,
  registerCitizenWithEmail,
  reloadAndRefreshCitizenToken,
  resendCitizenVerification,
  signInCitizenWithGoogle,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import { PASSWORD_HINT_FALLBACK } from "../../lib/citizen-password";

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
  const [passwordHint, setPasswordHint] = useState(PASSWORD_HINT_FALLBACK);
  const [passwordInvalid, setPasswordInvalid] = useState(false);

  useEffect(() => {
    if (!config.passwordAuthEnabled || !config.registrationOpen) return;
    let cancelled = false;
    void citizenPasswordHint(config).then((hint) => {
      if (!cancelled && hint) setPasswordHint(hint);
    });
    return () => {
      cancelled = true;
    };
  }, [config]);

  async function completeBackendRegistration(user: User) {
    if (!config.apiConfigured) {
      router.push("/dashboard");
      return;
    }
    const api = createCitizenApiClient((forceRefresh) => citizenIdToken(config, user, forceRefresh));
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
    setPasswordInvalid(false);
    const trimmedEmail = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError("Enter a valid email address.");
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
      const passwordError = await citizenPasswordError(config, password);
      if (passwordError) {
        setError(passwordError);
        setPasswordInvalid(true);
        return;
      }
      const user = await registerCitizenWithEmail(config, trimmedEmail, password, rememberMe);
      setPendingUser(user);
      setStatusMessage("Verification link sent.");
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
      const { emailVerified } = await reloadAndRefreshCitizenToken(config, pendingUser);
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
          Open the verification link sent to <code>{pendingUser.email ?? email}</code>. Finish registration in your
          dashboard or return here after verifying.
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

  if (!config.registrationOpen) {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>No new accounts right now</h2>
          <StatusBadge label="Registration closed" tone="warn" />
        </div>
        <p role="status" className="hosted-subnote">
          {REGISTRATION_CLOSED_MESSAGE}
        </p>
        <p className="hosted-subnote">If you already have a citizen account, you can still sign in.</p>
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            Sign in
          </Link>
          <Link href="/cases" className="button-secondary">
            Browse public dossiers
          </Link>
        </div>
      </div>
    );
  }

  const googleButton = (
    <button
      type="button"
      className={config.passwordAuthEnabled ? "button-secondary auth-provider-btn" : "button-primary auth-provider-btn"}
      disabled={busy !== null}
      onClick={handleGoogleRegister}
    >
      <GoogleMark />
      {busy === "google"
        ? "Opening Google sign-in..."
        : config.passwordAuthEnabled
          ? "Continue with Google (recommended)"
          : "Continue with Google"}
    </button>
  );

  const passwordForm = (
    <form className="auth-form" onSubmit={handleSubmit} noValidate>
      <div className="field-group">
        <label className="field-label" htmlFor="reg-email">
          Email address
        </label>
        <input
          id="reg-email"
          name="email"
          type="email"
          className="field-input"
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
          className="field-input"
          autoComplete="new-password"
          required
          aria-describedby={passwordInvalid ? "reg-password-hint reg-form-error" : "reg-password-hint"}
          aria-invalid={passwordInvalid || undefined}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <p id="reg-password-hint" className="hosted-subnote">
          {passwordHint}
        </p>
      </div>

      <div className="field-group">
        <label className="field-label" htmlFor="reg-confirm">
          Confirm password
        </label>
        <input
          id="reg-confirm"
          name="confirm"
          type="password"
          className="field-input"
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
        />
      </div>

      {error ? (
        <p id="reg-form-error" role="alert" className="form-alert">
          {error}
        </p>
      ) : null}

      <button type="submit" className="button-primary auth-submit-btn" disabled={busy !== null}>
        {busy === "email" ? "Creating account..." : "Create citizen account"}
      </button>
    </form>
  );

  return (
    <>
      <div className="citizen-card-head">
        <h2>Create account</h2>
      </div>

      <p className="hosted-subnote">
        Civiscope gives you a public handle (<code>citizen-...</code>) at registration. Your email address is never
        shown to other participants.
      </p>

      {config.passwordAuthEnabled ? null : (
        <p className="hosted-subnote">
          Accounts are created with Google sign-in. Civiscope doesn&apos;t keep a password for you.
        </p>
      )}

      <div className="field-group">
        <label className="field-label" htmlFor="reg-locale">
          Preferred language (set at registration)
        </label>
        <select
          id="reg-locale"
          name="locale"
          className="field-input"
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
          I accept the Civiscope citizen participation terms (<code>{config.termsVersion}</code>): links I send are checked before
          anything is collected, my corrections can be disputed and reviewed, and my account has no administrator rights.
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

      {config.passwordAuthEnabled ? (
        <>
          {googleButton}

          <div className="auth-divider" role="separator">
            <span>or register with email &amp; password</span>
          </div>

          {passwordForm}
        </>
      ) : (
        <>
          {error ? (
            <p id="reg-form-error" role="alert" className="form-alert">
              {error}
            </p>
          ) : null}
          {googleButton}
        </>
      )}
    </>
  );
}
