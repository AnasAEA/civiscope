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
import { citizenErrorText } from "../../lib/live-i18n";
import { useI18n } from "@/lib/i18n/react";

export function RegisterForm({ config }: { config: CitizenClientConfig }) {
  const tr = useI18n();
  const { t } = tr;
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  // The account language starts as the interface language the visitor chose.
  const [locale, setLocale] = useState<CitizenLocale>(tr.locale);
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
      setError(citizenErrorText(tr, err));
    }
  }

  async function handleGoogleRegister() {
    setError("");
    setStatusMessage("");
    if (!acceptedTerms) {
      setError(t("register.confirmTerms"));
      return;
    }
    setBusy("google");
    try {
      const user = await signInCitizenWithGoogle(config, rememberMe);
      await completeBackendRegistration(user);
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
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
      setError(t("login.invalidEmail"));
      return;
    }
    if (password !== confirm) {
      setError(t("register.mismatch"));
      return;
    }
    if (!acceptedTerms) {
      setError(t("register.confirmTerms"));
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
      setStatusMessage(t("register.linkSent"));
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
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
        setError(t("register.notVerified"));
        return;
      }
      await completeBackendRegistration(pendingUser);
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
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
      setStatusMessage(t("register.resent"));
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
    } finally {
      setBusy(null);
    }
  }

  if (pendingUser) {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>{t("register.verifyTitle")}</h2>
          <StatusBadge label={t("register.verifyBadge")} tone="warn" />
        </div>
        <p className="hosted-subnote">
          {t("register.verifyBodyBefore")} <code>{pendingUser.email ?? email}</code>. {t("register.verifyBodyAfter")}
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
            {t(busy === "verify" ? "register.checking" : "register.verified")}
          </button>
          <button
            type="button"
            className="button-secondary"
            disabled={busy !== null}
            onClick={handleResend}
          >
            {t(busy === "resend" ? "register.sending" : "register.resend")}
          </button>
        </div>
      </div>
    );
  }

  if (!config.registrationOpen) {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>{t("register.noAccounts")}</h2>
          <StatusBadge label={t("register.closedBadge")} tone="warn" />
        </div>
        <p role="status" className="hosted-subnote">
          {t("citizenError.closed")}
        </p>
        <p className="hosted-subnote">{t("register.stillSignIn")}</p>
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            {t("nav.signIn")}
          </Link>
          <Link href="/cases" className="button-secondary">
            {t("login.browse")}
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
      {t(busy === "google"
        ? "login.openingGoogle"
        : config.passwordAuthEnabled
          ? "register.googleRecommended"
          : "login.continueGoogle")}
    </button>
  );

  const passwordForm = (
    <form className="auth-form" onSubmit={handleSubmit} noValidate>
      <div className="field-group">
        <label className="field-label" htmlFor="reg-email">
          {t("login.email")}
        </label>
        <input
          id="reg-email"
          name="email"
          type="email"
          className="field-input"
          autoComplete="email"
          placeholder={t("login.emailPlaceholder")}
          maxLength={160}
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>

      <div className="field-group">
        <label className="field-label" htmlFor="reg-password">
          {t("login.password")}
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
          {t("register.confirmPassword")}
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
        {t(busy === "email" ? "register.creating" : "login.createAccount")}
      </button>
    </form>
  );

  return (
    <>
      <div className="citizen-card-head">
        <h2>{t("nav.createAccount")}</h2>
      </div>

      <p className="hosted-subnote">
        {t("register.handleBefore")} (<code>citizen-...</code>). {t("register.handleAfter")}
      </p>

      {config.passwordAuthEnabled ? null : (
        <p className="hosted-subnote">{t("register.googleOnly")}</p>
      )}

      <div className="field-group">
        <label className="field-label" htmlFor="reg-locale">
          {t("register.language")}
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
          {t("register.termsBefore")} (<code>{config.termsVersion}</code>){t("register.termsAfter")}
        </span>
      </label>

      <label className="auth-checkbox-row">
        <input
          type="checkbox"
          checked={rememberMe}
          onChange={(event) => setRememberMe(event.target.checked)}
        />
        <span>{t("login.remember")}</span>
      </label>

      {config.passwordAuthEnabled ? (
        <>
          {googleButton}

          <div className="auth-divider" role="separator">
            <span>{t("register.orEmail")}</span>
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
