"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import { evaluatePassword } from "../../lib/citizen-prototype";

type RecoverMode = "reset" | "verify";

export function RecoverForm() {
  const [mode, setMode] = useState<RecoverMode>("reset");
  const [email, setEmail] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [showPrototypeReset, setShowPrototypeReset] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [resetDone, setResetDone] = useState(false);
  const [error, setError] = useState("");

  const strength = evaluatePassword(newPassword);

  function submitRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError("Enter a valid email address.");
      return;
    }
    setSubmitted(true);
  }

  function submitNewPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (strength.score < 5) {
      setError("Use a password that meets all five security requirements.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Password confirmation does not match.");
      return;
    }
    setResetDone(true);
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
            setShowPrototypeReset(false);
            setResetDone(false);
            setError("");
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
            setShowPrototypeReset(false);
            setResetDone(false);
            setError("");
          }}
        >
          Resend verification
        </button>
      </div>

      {resetDone ? (
        <div className="citizen-card">
          <div className="citizen-card-head">
            <h2>Password updated (prototype)</h2>
            <StatusBadge label="Simulated" tone="ok" />
          </div>
          <p className="hosted-subnote">
            In production, completing a password reset invalidates active refresh tokens and updates{" "}
            <code>tokens_valid_after</code> so older sessions must sign in again.
          </p>
          <Link href="/login" className="button-primary">
            Return to sign in
          </Link>
        </div>
      ) : showPrototypeReset ? (
        <form className="auth-form" onSubmit={submitNewPassword} noValidate>
          <div className="citizen-card-head">
            <h2>Choose a new password</h2>
            <StatusBadge label="Prototype reset link" tone="warn" />
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="recover-new-password">
              New password
            </label>
            <input
              id="recover-new-password"
              type="password"
              className="text-input"
              autoComplete="new-password"
              required
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
            />
            <div className="password-meter" aria-live="polite">
              <div className="password-meter-head">
                <span>Password strength</span>
                <strong>{newPassword ? strength.strengthLabel : "Enter a password"}</strong>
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
            <label className="field-label" htmlFor="recover-confirm-password">
              Confirm new password
            </label>
            <input
              id="recover-confirm-password"
              type="password"
              className="text-input"
              autoComplete="new-password"
              required
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
            />
          </div>

          {error ? (
            <p role="alert" className="form-alert">
              {error}
            </p>
          ) : null}

          <button type="submit" className="button-primary auth-submit-btn">
            Save new password
          </button>
        </form>
      ) : submitted ? (
        <div className="citizen-card">
          <div className="citizen-card-head">
            <h2>{mode === "reset" ? "Check your email" : "Verification request received"}</h2>
            <StatusBadge label="Neutral response" tone="info" />
          </div>
          <p role="status">
            {mode === "reset"
              ? `If a citizen account exists for ${email.trim()}, a password reset link has been sent. Links expire after 1 hour.`
              : `If an unverified citizen account exists for ${email.trim()}, a fresh verification link has been sent.`}
          </p>
          <div className="auth-fixture-box">
            <div className="auth-note-header">
              <StatusBadge label="Prototype fixture" tone="warn" />
              <span>No outbound email sent</span>
            </div>
            {mode === "reset" ? (
              <button
                type="button"
                className="button-secondary"
                onClick={() => setShowPrototypeReset(true)}
              >
                Preview password reset link screen
              </button>
            ) : (
              <Link href="/login" className="button-secondary">
                Back to sign in
              </Link>
            )}
          </div>
        </div>
      ) : (
        <form className="auth-form" onSubmit={submitRequest} noValidate>
          <h2>{mode === "reset" ? "Reset your password" : "Resend verification email"}</h2>
          <p className="hosted-subnote">
            {mode === "reset"
              ? "Enter the email address associated with your citizen account. Google-only accounts manage passwords through Google."
              : "Enter the email address you registered with to request a new verification link."}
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
          <button type="submit" className="button-primary auth-submit-btn">
            {mode === "reset" ? "Send password reset link" : "Send verification email"}
          </button>
        </form>
      )}
    </>
  );
}
