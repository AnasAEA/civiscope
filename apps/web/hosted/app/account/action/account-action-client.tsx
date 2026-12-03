"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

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
import { useI18n } from "@/lib/i18n/react";

type ActionState =
  | { kind: "loading" }
  | { kind: "links_disabled" }
  | { kind: "verify_ok" }
  | { kind: "reset_form"; email: string; oobCode: string }
  | { kind: "reset_ok" }
  | { kind: "error"; message: string };

export function AccountActionClient({ config }: { config: CitizenClientConfig }) {
  const tr = useI18n();
  const { t } = tr;
  // The one-time code is consumed once on mount; switching language must not run that effect again.
  const trRef = useRef(tr);
  useEffect(() => {
    trRef.current = tr;
  }, [tr]);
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
            message: trRef.current.t("action.missingCode"),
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
          setState({ kind: "error", message: trRef.current.t("action.unsupported") });
        }
      } catch (err) {
        if (!cancelled) setState({ kind: "error", message: mapFirebaseAuthError(err, trRef.current) });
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
      setFormError(t("register.mismatch"));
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
      setFormError(mapFirebaseAuthError(err, tr));
    } finally {
      setBusy(false);
    }
  }

  if (state.kind === "loading") {
    return (
      <StatePanel
        kind="loading"
        title={t("action.checking")}
        description={t("action.validating")}
      />
    );
  }

  if (state.kind === "links_disabled") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>{t("action.linksOff")}</h2>
          <StatusBadge label={t("recover.google.badge")} tone="info" />
        </div>
        <p role="status" className="hosted-subnote">{t("action.linksOffBody")}</p>
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            {t("submit.form.signInGoogle")}
          </Link>
          <Link href="/cases" className="button-secondary">
            {t("login.browse")}
          </Link>
        </div>
      </div>
    );
  }

  if (state.kind === "verify_ok") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>{t("action.verifiedTitle")}</h2>
          <StatusBadge label={t("action.verifiedBadge")} tone="ok" />
        </div>
        <p className="hosted-subnote">{t("action.verifiedBody")}</p>
        <div className="workspace-toolbar">
          <Link href="/dashboard" className="button-primary">
            {t("recover.form.openDashboard")}
          </Link>
          <Link href="/login" className="button-secondary">
            {t("nav.signIn")}
          </Link>
        </div>
      </div>
    );
  }

  if (state.kind === "reset_ok") {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>{t("action.updatedTitle")}</h2>
          <StatusBadge label={t("action.savedBadge")} tone="ok" />
        </div>
        <p className="hosted-subnote">{t("action.updatedBody")}</p>
        <Link href="/login" className="button-primary">
          {t("nav.signIn")}
        </Link>
      </div>
    );
  }

  if (state.kind === "reset_form") {
    return (
      <form className="auth-form" onSubmit={handleResetSubmit} noValidate>
        <div className="citizen-card-head">
          <h2>{t("action.chooseTitle")}</h2>
          <StatusBadge label={t("action.resetBadge")} tone="info" />
        </div>
        <p className="hosted-subnote">
          {t("action.settingFor")} <code>{state.email}</code>.
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="action-new-password">
            {t("action.newPassword")}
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
            {t("action.confirmNew")}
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
          {t(busy ? "action.saving" : "action.save")}
        </button>
      </form>
    );
  }

  return (
    <div className="citizen-card">
      <div className="citizen-card-head">
        <h2>{t("action.failedTitle")}</h2>
        <StatusBadge label={t("action.invalidBadge")} tone="danger" />
      </div>
      <p role="alert" className="hosted-subnote">
        {state.message}
      </p>
      <div className="workspace-toolbar">
        <Link href="/recover" className="button-primary">
          {t("action.requestNew")}
        </Link>
        <Link href="/login" className="button-secondary">
          {t("recover.backToSignIn")}
        </Link>
      </div>
    </div>
  );
}
