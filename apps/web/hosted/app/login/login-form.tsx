"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { GoogleMark } from "@/hosted/components/google-mark";

import {
  mapFirebaseAuthError,
  signInCitizenWithEmail,
  signInCitizenWithGoogle,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import { useI18n } from "@/lib/i18n/react";

export function LoginForm({ config }: { config: CitizenClientConfig }) {
  const tr = useI18n();
  const { t } = tr;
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
      setError(mapFirebaseAuthError(err, tr));
    } finally {
      setBusy(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmedEmail = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError(t("login.invalidEmail"));
      return;
    }
    if (!password) {
      setError(t("login.enterPassword"));
      return;
    }
    setBusy("email");
    try {
      await signInCitizenWithEmail(config, trimmedEmail, password, rememberMe);
      router.push("/dashboard");
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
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
      <span>{t("login.remember")}</span>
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
          <h2>{t("nav.signIn")}</h2>
        </div>

        <p className="hosted-subnote">{t("login.googleOnly")}</p>

        {rememberMeRow}
        {errorAlert}

        <button
          type="button"
          className="button-primary auth-provider-btn"
          disabled={busy !== null}
          onClick={handleGoogleSignIn}
        >
          <GoogleMark />
          {t(busy === "google" ? "login.openingGoogle" : "login.continueGoogle")}
        </button>

        <p className="hosted-subnote">
          <Link href="/recover" className="auth-inline-link">
            {t("login.cantSignIn")}
          </Link>
        </p>
      </>
    );
  }

  return (
    <>
      <div className="citizen-card-head">
        <h2>{t("nav.signIn")}</h2>
      </div>

      <p className="hosted-subnote">{t("login.googleFastest")}</p>

      <button
        type="button"
        className="button-secondary auth-provider-btn"
        disabled={busy !== null}
        onClick={handleGoogleSignIn}
      >
        <GoogleMark />
        {t(busy === "google" ? "login.openingGoogle" : "login.continueGoogle")}
      </button>

      <div className="auth-divider" role="separator">
        <span>{t("login.orEmail")}</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label className="field-label" htmlFor="login-email">
            {t("login.email")}
          </label>
          <input
            id="login-email"
            name="email"
            type="email"
            className="field-input"
            autoComplete="email"
            placeholder={t("login.emailPlaceholder")}
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="field-group">
          <div className="auth-field-row">
            <label className="field-label" htmlFor="login-password">
              {t("login.password")}
            </label>
            <Link href="/recover" className="auth-inline-link">
              {t("login.forgot")}
            </Link>
          </div>
          <input
            id="login-password"
            name="password"
            type="password"
            className="field-input"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>

        {rememberMeRow}
        {errorAlert}

        <button type="submit" className="button-primary auth-submit-btn" disabled={busy !== null}>
          {t(busy === "email" ? "login.signingIn" : "login.signInEmail")}
        </button>
      </form>
    </>
  );
}
