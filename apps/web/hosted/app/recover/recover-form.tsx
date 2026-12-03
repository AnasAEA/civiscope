"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import {
  mapFirebaseAuthError,
  requestCitizenPasswordReset,
  resendCitizenVerification,
  subscribeCitizenAuth,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import { useI18n } from "@/lib/i18n/react";

type RecoverMode = "reset" | "verify";

export function RecoverForm({ config }: { config: CitizenClientConfig }) {
  const tr = useI18n();
  const { t } = tr;
  const [mode, setMode] = useState<RecoverMode>("reset");
  const [email, setEmail] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [verifyStatus, setVerifyStatus] = useState("");
  const [currentUser, setCurrentUser] = useState<User | null>(null);

  useEffect(() => {
    return subscribeCitizenAuth(config, setCurrentUser);
  }, [config]);

  async function submitReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError(t("login.invalidEmail"));
      return;
    }
    setBusy(true);
    try {
      await requestCitizenPasswordReset(config, email);
      setSubmitted(true);
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
    } finally {
      setBusy(false);
    }
  }

  async function handleResendVerification() {
    if (!currentUser) return;
    setError("");
    setVerifyStatus("");
    setBusy(true);
    try {
      await resendCitizenVerification(currentUser);
      setVerifyStatus(t("recover.form.freshSent"));
    } catch (err) {
      setError(mapFirebaseAuthError(err, tr));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="citizen-filter-bar" role="tablist" aria-label={t("recover.form.tabs")}>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "reset"}
          className="citizen-tab"
          onClick={() => {
            setMode("reset");
            setSubmitted(false);
            setError("");
            setVerifyStatus("");
          }}
        >
          {t("recover.form.resetTab")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "verify"}
          className="citizen-tab"
          onClick={() => {
            setMode("verify");
            setSubmitted(false);
            setError("");
            setVerifyStatus("");
          }}
        >
          {t("recover.form.verifyTab")}
        </button>
      </div>

      {mode === "reset" ? (
        submitted ? (
          <div className="citizen-card">
            <div className="citizen-card-head">
              <h2>{t("recover.form.checkEmail")}</h2>
            </div>
            <p role="status">{t("recover.form.neutral")}</p>
            <p className="hosted-subnote">{t("recover.form.useLink")}</p>
            <Link href="/login" className="button-secondary">
              {t("recover.backToSignIn")}
            </Link>
          </div>
        ) : (
          <form className="auth-form" onSubmit={submitReset} noValidate>
            <h2>{t("recover.form.resetTitle")}</h2>
            <p className="hosted-subnote">{t("recover.form.resetBody")}</p>
            <div className="field-group">
              <label className="field-label" htmlFor="recover-email">
                {t("login.email")}
              </label>
              <input
                id="recover-email"
                type="email"
                className="field-input"
                autoComplete="email"
                placeholder={t("login.emailPlaceholder")}
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>
            {error ? (
              <p role="alert" className="form-alert">
                {error}
              </p>
            ) : null}
            <button type="submit" className="button-primary auth-submit-btn" disabled={busy}>
              {t(busy ? "register.sending" : "recover.form.sendReset")}
            </button>
          </form>
        )
      ) : (
        <div className="citizen-card">
          <h2>{t("recover.form.verifyTitle")}</h2>
          {currentUser ? (
            currentUser.emailVerified ? (
              <>
                <p className="hosted-subnote">
                  {t("recover.form.alreadyBefore")} (<code>{currentUser.email}</code>) {t("recover.form.alreadyAfter")}
                </p>
                <Link href="/dashboard" className="button-primary">
                  {t("recover.form.openDashboard")}
                </Link>
              </>
            ) : (
              <>
                <p className="hosted-subnote">
                  {t("submit.form.signedInAs")} <code>{currentUser.email}</code> {t("recover.form.unverified")}
                </p>
                {verifyStatus ? (
                  <p role="status" className="hosted-subnote">
                    {verifyStatus}
                  </p>
                ) : null}
                {error ? (
                  <p role="alert" className="form-alert">
                    {error}
                  </p>
                ) : null}
                <button
                  type="button"
                  className="button-primary"
                  disabled={busy}
                  onClick={handleResendVerification}
                >
                  {t(busy ? "register.sending" : "register.resend")}
                </button>
              </>
            )
          ) : (
            <>
              <p className="hosted-subnote">
                {t("recover.form.signInFirst")}
              </p>
              <Link href="/login" className="button-primary">
                {t("recover.form.signInToResend")}
              </Link>
            </>
          )}
        </div>
      )}
    </>
  );
}
