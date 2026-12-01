"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge } from "@/hosted/components/status-badge";
import {
  applyCitizenEmailVerification,
  citizenAuth,
  citizenPasswordError,
  citizenPasswordHint,
  confirmCitizenPasswordReset,
  mapFirebaseAuthError,
  reloadAndRefreshCitizenToken,
  verifyCitizenPasswordResetCode,
} from "../../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../../lib/citizen-config";
import { PASSWORD_HINT_FALLBACK } from "../../../lib/citizen-password";

type ActionState =
  | { kind: "loading" }
  | { kind: "links_disabled" }
  | { kind: "verify_ok" }
  | { kind: "reset_form"; email: string; oobCode: string }
  | { kind: "reset_ok" }
  | { kind: "error"; message: string };

export function AccountActionClient({ config }: { config: CitizenClientConfig }) {
  const [state, setState] = useState<ActionState>({ kind: "loading" });
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [passwordHint, setPasswordHint] = useState(PASSWORD_HINT_FALLBACK);
  const [passwordInvalid, setPasswordInvalid] = useState(false);
  const showsResetForm = state.kind === "reset_form";

  useEffect(() => {
    if (!showsResetForm) return;
    let cancelled = false;
    void citizenPasswordHint(config).then((hint) => {
      if (!cancelled && hint) setPasswordHint(hint);
    });
    return () => {
      cancelled = true;
    };
  }, [config, showsResetForm]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const mode = params.get("mode");
    const oobCode = params.get("oobCode");

    // Contract: drop oobCode from the URL immediately via history.replaceState.
    if (window.location.search) {
      window.history.replaceState(null, "", window.location.pathname);
    }

    let cancelled = false;
    async function run() {
      await Promise.resolve();
      // Google-only: Civiscope sends no account mail, so whatever code arrived is never sent
      // to Firebase, and the answer is the same with or without one.
      if (!config.passwordAuthEnabled) {
        if (!cancelled) setState({ kind: "links_disabled" });
        return;
      }
      if (!mode || !oobCode) {
        if (!cancelled) {
          setState({
            kind: "error",
            message: "This account action link is missing a valid code. Request a new email from account recovery.",
          });
        }
        return;
      }
      try {
        if (mode === "verifyEmail") {
          await applyCitizenEmailVerification(config, oobCode);
          const auth = citizenAuth(config);
          await auth.authStateReady();
          if (auth.currentUser) {
            await reloadAndRefreshCitizenToken(config, auth.currentUser).catch(() => {});
          }
          if (!cancelled) setState({ kind: "verify_ok" });
          return;
        }
        if (mode === "resetPassword") {
          const email = await verifyCitizenPasswordResetCode(config, oobCode);
          if (!cancelled) setState({ kind: "reset_form", email, oobCode });
          return;
        }
        if (!cancelled) {
          setState({ kind: "error", message: "Unsupported account action link." });
        }
      } catch (err) {
        if (!cancelled) setState({ kind: "error", message: mapFirebaseAuthError(err) });
      }
    }
    void run();
    return () => {
      cancelled = true;
    };
  }, [config]);

  async function handleResetSubmit(event: FormEvent<HTMLFormElement>) {
    if (state.kind !== "reset_form") return;
    event.preventDefault();
    setFormError("");
    setPasswordInvalid(false);
    if (newPassword !== confirmPassword) {
      setFormError("Password confirmation does not match.");
      return;
    }
    setBusy(true);
    try {
      const passwordError = await citizenPasswordError(config, newPassword);
      if (passwordError) {
        setFormError(passwordError);
        setPasswordInvalid(true);
        return;
      }
      await confirmCitizenPasswordReset(config, state.oobCode, newPassword);
      setState({ kind: "reset_ok" });
    } catch (err) {
      setFormError(mapFirebaseAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  if (state.kind === "loading") {
    return (
      <StatePanel
        kind="loading"
        title="Checking account link"
        description="Validating your one-time action code."
      />
    );
  }

  if (state.kind === "links_disabled") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>Email links are not in use</h2>
          <StatusBadge label="Google sign-in" tone="info" />
        </div>
        <p role="status" className="hosted-subnote">
          Civiscope signs you in with Google and doesn&apos;t send account emails right now, so this link was not
          used. Sign in with your Google Account to continue.
        </p>
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            Sign in with Google
          </Link>
          <Link href="/cases" className="button-secondary">
            Browse public dossiers
          </Link>
        </div>
      </div>
    );
  }

  if (state.kind === "verify_ok") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>Email address verified</h2>
          <StatusBadge label="Verified" tone="ok" />
        </div>
        <p className="hosted-subnote">
          Your email address is now verified. Open your dashboard to complete citizen registration if needed.
        </p>
        <div className="workspace-toolbar">
          <Link href="/dashboard" className="button-primary">
            Open citizen dashboard
          </Link>
          <Link href="/login" className="button-secondary">
            Sign in
          </Link>
        </div>
      </div>
    );
  }

  if (state.kind === "reset_ok") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>Password updated</h2>
          <StatusBadge label="Saved" tone="ok" />
        </div>
        <p className="hosted-subnote">
          Your password has been updated. Sign in with your new password to continue.
        </p>
        <Link href="/login" className="button-primary">
          Sign in
        </Link>
      </div>
    );
  }

  if (state.kind === "reset_form") {
    return (
      <form className="auth-form" onSubmit={handleResetSubmit} noValidate>
        <div className="citizen-card-head">
          <h2>Choose a new password</h2>
          <StatusBadge label="Password reset" tone="info" />
        </div>
        <p className="hosted-subnote">
          Setting a new password for <code>{state.email}</code>.
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="action-new-password">
            New password
          </label>
          <input
            id="action-new-password"
            type="password"
            className="field-input"
            autoComplete="new-password"
            required
            aria-describedby={passwordInvalid ? "action-password-hint action-form-error" : "action-password-hint"}
            aria-invalid={passwordInvalid || undefined}
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
          />
          <p id="action-password-hint" className="hosted-subnote">
            {passwordHint}
          </p>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="action-confirm-password">
            Confirm new password
          </label>
          <input
            id="action-confirm-password"
            type="password"
            className="field-input"
            autoComplete="new-password"
            required
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
          />
        </div>

        {formError ? (
          <p id="action-form-error" role="alert" className="form-alert">
            {formError}
          </p>
        ) : null}

        <button type="submit" className="button-primary auth-submit-btn" disabled={busy}>
          {busy ? "Saving password..." : "Save new password"}
        </button>
      </form>
    );
  }

  return (
    <div className="citizen-card">
      <div className="citizen-card-head">
        <h2>Link could not be used</h2>
        <StatusBadge label="Invalid or expired" tone="danger" />
      </div>
      <p role="alert" className="hosted-subnote">
        {state.message}
      </p>
      <div className="workspace-toolbar">
        <Link href="/recover" className="button-primary">
          Request a new link
        </Link>
        <Link href="/login" className="button-secondary">
          Back to sign in
        </Link>
      </div>
    </div>
  );
}
