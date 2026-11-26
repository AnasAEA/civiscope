"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import {
  createFixtureSession,
  FIXTURE_CITIZEN_VERIFIED,
  writePrototypeSession,
} from "../../lib/citizen-prototype";

export function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [googleNotice, setGoogleNotice] = useState("");

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmedEmail = email.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError("Enter a valid email address.");
      return;
    }
    if (password.length < 8) {
      setError("Enter your password.");
      return;
    }
    const base = createFixtureSession("verified");
    const localPart = trimmedEmail.split("@")[0] || "citizen";
    writePrototypeSession({
      ...base,
      profile: {
        ...base.profile,
        email: trimmedEmail,
        displayName:
          trimmedEmail === FIXTURE_CITIZEN_VERIFIED.email
            ? FIXTURE_CITIZEN_VERIFIED.displayName
            : localPart.replace(/[._-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
        handle: localPart.slice(0, 24),
      },
    });
    router.push("/dashboard");
  }

  function enterFixture(preset: "verified" | "unverified") {
    writePrototypeSession(createFixtureSession(preset));
    router.push("/dashboard");
  }

  return (
    <>
      <div className="citizen-card-head">
        <h2>Sign in</h2>
        <StatusBadge label="Email or Google" tone="info" />
      </div>

      <button
        type="button"
        className="button-ghost auth-provider-btn"
        onClick={() =>
          setGoogleNotice(
            "Google sign-in uses the existing Firebase Google provider. Enrolled rehearsal participants can continue directly in /workspace; citizens can preview the redesigned dashboard with the fixture buttons below.",
          )
        }
      >
        Continue with Google
      </button>
      {googleNotice ? (
        <p role="status" className="hosted-subnote">
          {googleNotice} <Link href="/workspace">Open enrolled workspace</Link>
        </p>
      ) : null}

      <div className="auth-divider" role="separator">
        <span>or sign in with email</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label className="field-label" htmlFor="login-email">
            Email address
          </label>
          <input
            id="login-email"
            name="email"
            type="email"
            className="text-input"
            autoComplete="email"
            placeholder="camille.laurent@citizen.example"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="field-group">
          <div className="auth-field-row">
            <label className="field-label" htmlFor="login-password">
              Password
            </label>
            <Link href="/recover" className="auth-inline-link">
              Forgot password?
            </Link>
          </div>
          <input
            id="login-password"
            name="password"
            type="password"
            className="text-input"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>

        {error ? (
          <p role="alert" className="form-alert">
            {error}
          </p>
        ) : null}

        <button type="submit" className="button-primary auth-submit-btn">
          Sign in to dashboard
        </button>
      </form>

      <div className="auth-fixture-box">
        <div className="auth-note-header">
          <StatusBadge label="Local fixture preview" tone="warn" />
          <span>No live backend auth required</span>
        </div>
        <p>Load a pre-populated citizen session to inspect the dashboard states immediately:</p>
        <div className="auth-fixture-actions">
          <button type="button" className="button-secondary" onClick={() => enterFixture("verified")}>
            Verified citizen (with receipts)
          </button>
          <button type="button" className="button-secondary" onClick={() => enterFixture("unverified")}>
            Unverified new citizen
          </button>
        </div>
      </div>
    </>
  );
}
