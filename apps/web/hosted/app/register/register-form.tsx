"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import {
  CURRENT_TERMS_VERSION,
  evaluatePassword,
  FIXTURE_ACTIVITY,
  FIXTURE_AI_SUGGESTIONS,
  FIXTURE_INVESTIGATIONS,
  FIXTURE_NOTIFICATIONS,
  FIXTURE_RECEIPTS,
  writePrototypeSession,
  type CitizenProfile,
} from "../../lib/citizen-prototype";

type PendingAccount = {
  displayName: string;
  handle: string;
  email: string;
};

export function RegisterForm() {
  const router = useRouter();
  const [displayName, setDisplayName] = useState("");
  const [handle, setHandle] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [acceptedCharter, setAcceptedCharter] = useState(false);
  const [error, setError] = useState("");
  const [googleNotice, setGoogleNotice] = useState("");
  const [pendingAccount, setPendingAccount] = useState<PendingAccount | null>(null);
  const [resendCount, setResendCount] = useState(0);

  const strength = evaluatePassword(password);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmedName = displayName.trim();
    const trimmedEmail = email.trim().toLowerCase();
    if (!trimmedName) {
      setError("Enter a display name for your citizen profile.");
      return;
    }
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
    if (!acceptedCharter) {
      setError("Confirm the citizen evidence boundaries before creating an account.");
      return;
    }
    const derivedHandle =
      handle.trim().replace(/^@/, "").toLowerCase() ||
      trimmedName.toLowerCase().replace(/[^a-z0-9]+/g, ".").replace(/^\.+|\.+$/g, "").slice(0, 24) ||
      "citizen";
    setPendingAccount({ displayName: trimmedName, handle: derivedHandle, email: trimmedEmail });
  }

  function finishPrototypeSession(emailVerified: boolean) {
    if (!pendingAccount) return;
    const profile: CitizenProfile = {
      id: `cit_${crypto.randomUUID()}`,
      displayName: pendingAccount.displayName,
      handle: pendingAccount.handle,
      email: pendingAccount.email,
      emailVerified,
      locale: "en",
      termsVersion: CURRENT_TERMS_VERSION,
      authProviders: ["password"],
      memberSince: new Date().toISOString(),
      locality: "Not specified",
      accountTier: "citizen",
      notifications: {
        receiptUpdates: true,
        evidenceRequests: true,
        versionPublications: true,
        correctionOutcomes: true,
      },
    };
    writePrototypeSession({
      profile,
      followedSlugs: emailVerified ? ["drought-relief-announcement-followup"] : [],
      myInvestigations: emailVerified ? FIXTURE_INVESTIGATIONS.filter((i) => i.ownedByCurrentUser).slice(0, 1) : [],
      aiSuggestions: [...FIXTURE_AI_SUGGESTIONS],
      notifications: emailVerified ? [...FIXTURE_NOTIFICATIONS.slice(0, 2)] : [
        {
          id: `notif-${crypto.randomUUID()}`,
          occurredAt: new Date().toISOString(),
          kind: "investigation",
          title: "Verify your email address",
          body: "Confirm your email to create investigations, contribute evidence, and review AI suggestions.",
          read: false,
          source: "fixture",
        },
      ],
      receipts: emailVerified ? [...FIXTURE_RECEIPTS.slice(0, 1)] : [],
      activity: [
        {
          id: `act-${crypto.randomUUID()}`,
          occurredAt: new Date().toISOString(),
          category: "request",
          title: emailVerified ? "Email verified and citizen account active" : "Account created (verification pending)",
          summary: emailVerified
            ? "You can now create investigations, contribute evidence, and review AI suggestions."
            : "Verify your email address before creating investigations or submitting evidence.",
          statusLabel: emailVerified ? "Verified" : "Verification pending",
          statusTone: emailVerified ? "ok" : "warn",
          source: "fixture",
        },
        ...(emailVerified ? FIXTURE_ACTIVITY.slice(0, 1) : []),
      ],
    });
    router.push("/dashboard");
  }

  if (pendingAccount) {
    return (
      <div className="citizen-card">
        <div className="citizen-card-head">
          <h2>Verify your email address</h2>
          <StatusBadge label="Verification pending" tone="warn" />
        </div>
        <p className="hosted-subnote">
          In production, Civiscope sends a one-time verification link to <code>{pendingAccount.email}</code> before
          activating report submission.
        </p>
        <div className="auth-fixture-box">
          <div className="auth-note-header">
            <StatusBadge label="Prototype fixture" tone="warn" />
            <span>No real email was sent</span>
          </div>
          <p>
            Use the controls below to preview either the verified citizen dashboard or the unverified account state.
          </p>
          <div className="auth-fixture-actions">
            <button type="button" className="button-primary" onClick={() => finishPrototypeSession(true)}>
              Simulate verified email &amp; open dashboard
            </button>
            <button type="button" className="button-secondary" onClick={() => finishPrototypeSession(false)}>
              Continue while unverified
            </button>
          </div>
        </div>
        <div className="workspace-toolbar">
          <button
            type="button"
            className="button-secondary"
            onClick={() => setResendCount((count) => count + 1)}
          >
            Resend verification email
          </button>
          <button
            type="button"
            className="button-secondary"
            onClick={() => setPendingAccount(null)}
          >
            Use a different email
          </button>
        </div>
        {resendCount > 0 ? (
          <p role="status" className="hosted-subnote">
            Prototype notice: verification email resend simulated ({resendCount}). Rate-limited in production.
          </p>
        ) : null}
      </div>
    );
  }

  return (
    <>
      <div className="citizen-card-head">
        <h2>Register with email</h2>
        <StatusBadge label="Citizen tier" tone="info" />
      </div>

      <button
        type="button"
        className="button-ghost auth-provider-btn"
        onClick={() =>
          setGoogleNotice(
            "Google sign-in reuses the existing Firebase Google provider. Live self-service onboarding is disabled on the shared rehearsal project; use the email form or fixture preview on /login.",
          )
        }
      >
        Continue with Google
      </button>
      {googleNotice ? (
        <p role="status" className="hosted-subnote">
          {googleNotice}
        </p>
      ) : null}

      <div className="auth-divider" role="separator">
        <span>or register with email &amp; password</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label className="field-label" htmlFor="reg-name">
            Display name
          </label>
          <input
            id="reg-name"
            name="displayName"
            type="text"
            className="text-input"
            autoComplete="name"
            placeholder="Camille Laurent"
            maxLength={80}
            required
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="reg-handle">
            Citizen handle <span className="optional">(optional)</span>
          </label>
          <input
            id="reg-handle"
            name="handle"
            type="text"
            className="text-input"
            autoComplete="username"
            placeholder="c.laurent"
            maxLength={32}
            value={handle}
            onChange={(event) => setHandle(event.target.value)}
          />
        </div>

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

        <label className="auth-checkbox-row">
          <input
            type="checkbox"
            checked={acceptedCharter}
            onChange={(event) => setAcceptedCharter(event.target.checked)}
          />
          <span>
            I understand that submitted links are checked against source policies, report volume does not verify a
            claim, and self-service accounts do not include reviewer permissions.
          </span>
        </label>

        {error ? (
          <p role="alert" className="form-alert">
            {error}
          </p>
        ) : null}

        <button type="submit" className="button-primary auth-submit-btn">
          Create citizen account
        </button>
      </form>
    </>
  );
}
