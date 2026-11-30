"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { StatusBadge } from "@/hosted/components/status-badge";
import {
  mapFirebaseAuthError,
  requestCitizenPasswordReset,
  resendCitizenVerification,
  RESET_NEUTRAL_MESSAGE,
  subscribeCitizenAuth,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";

type RecoverMode = "reset" | "verify";

export function RecoverForm({ config }: { config: CitizenClientConfig }) {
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
      setError("Enter a valid email address.");
      return;
    }
    setBusy(true);
    try {
      await requestCitizenPasswordReset(config, email);
      setSubmitted(true);
    } catch (err) {
      setError(mapFirebaseAuthError(err));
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
      setVerifyStatus("A fresh verification email has been sent to your address.");
    } catch (err) {
      setError(mapFirebaseAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="citizen-filter-bar" role="tablist" aria-label="Recovery action">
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
          Reset password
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
          Resend verification
        </button>
      </div>

      {mode === "reset" ? (
        submitted ? (
          <div className="citizen-card">
            <div className="citizen-card-head">
              <h2>Check your email</h2>
              <StatusBadge label="Neutral response" tone="info" />
            </div>
            <p role="status">{RESET_NEUTRAL_MESSAGE}</p>
            <p className="hosted-subnote">
              Use the link in your email, then sign in with your new password. Google-only accounts manage passwords
              through Google.
            </p>
            <Link href="/login" className="button-secondary">
              Back to sign in
            </Link>
          </div>
        ) : (
          <form className="auth-form" onSubmit={submitReset} noValidate>
            <h2>Reset your password</h2>
            <p className="hosted-subnote">
              Enter the email address associated with your citizen account. Google-only accounts manage passwords
              through Google.
            </p>
            <div className="field-group">
              <label className="field-label" htmlFor="recover-email">
                Email address
              </label>
              <input
                id="recover-email"
                type="email"
                className="text-input"
                autoComplete="email"
                placeholder="Enter your email address"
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
              {busy ? "Sending..." : "Send password reset link"}
            </button>
          </form>
        )
      ) : (
        <div className="citizen-card">
          <h2>Resend email verification</h2>
          {currentUser ? (
            currentUser.emailVerified ? (
              <>
                <p className="hosted-subnote">
                  Your signed-in address (<code>{currentUser.email}</code>) is already verified.
                </p>
                <Link href="/dashboard" className="button-primary">
                  Open citizen dashboard
                </Link>
              </>
            ) : (
              <>
                <p className="hosted-subnote">
                  Signed in as <code>{currentUser.email}</code> (unverified). Send a new verification link below.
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
                  {busy ? "Sending..." : "Resend verification email"}
                </button>
              </>
            )
          ) : (
            <>
              <p className="hosted-subnote">
                Sign in with your email and password first so we can send a new verification link for your account.
              </p>
              <Link href="/login" className="button-primary">
                Sign in to resend verification
              </Link>
            </>
          )}
        </div>
      )}
    </>
  );
}
