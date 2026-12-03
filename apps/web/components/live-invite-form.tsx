"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

function inviteErrorMessage(code: string | null | undefined, status: number): string {
  const labels: Record<string, string> = {
    invalid_origin:
      "Sign-in was rejected because the request origin did not match the hosted service. Reload this page from the official Civiscope live link and try again.",
    live_window_closed: "The hosted live investigation window has closed.",
    actor_rate_limit: "Too many sign-in attempts. Wait a moment before trying again.",
    not_found: "The live sign-in endpoint is unavailable on this host.",
    live_backend_unavailable: "The hosted investigation service is temporarily unavailable. Try again shortly.",
  };
  if (code && labels[code]) return labels[code];
  if (status === 403) return labels.invalid_origin;
  if (status === 503) return labels.live_window_closed;
  return "Could not sign in with that invitation code. Check the code and try again.";
}

export function LiveInviteForm({
  requestedJob,
  version,
  initialInvalid = false,
}: {
  requestedJob: string | null;
  version: number | null;
  initialInvalid?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [invite, setInvite] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(
    initialInvalid ? "That invitation code is invalid or expired. Check the code and try again." : ""
  );

  useEffect(() => {
    if (initialInvalid) {
      inputRef.current?.focus();
    }
  }, [initialInvalid]);

  function showError(message: string) {
    setError(message);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = invite.trim();
    if (!trimmed) {
      showError("Enter your invitation code to continue.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams();
      params.set("invite", trimmed);
      if (requestedJob) params.set("job", requestedJob);
      if (version !== null) params.set("version", String(version));

      const response = await fetch("/api/live/session", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: params.toString(),
        credentials: "same-origin",
        cache: "no-store",
      });

      if (response.redirected && response.url) {
        const dest = new URL(response.url, window.location.origin);
        if (dest.searchParams.get("access") === "invalid") {
          showError("That invitation code is invalid or expired. Check the code and try again.");
          return;
        }
        window.location.assign(dest.pathname + dest.search);
        return;
      }

      if (!response.ok) {
        const body = (await response.json().catch(() => ({}))) as { detail?: string };
        showError(inviteErrorMessage(typeof body.detail === "string" ? body.detail : null, response.status));
        return;
      }

      // Fallback if the proxy returned 200 HTML directly (e.g., test harness redirect wrapper)
      const destParams = new URLSearchParams();
      if (requestedJob) destParams.set("job", requestedJob);
      if (version !== null) destParams.set("v", String(version));
      const qs = destParams.toString();
      window.location.assign(qs ? `/live-demo?${qs}` : "/live-demo");
    } catch {
      showError("Could not reach the hosted sign-in service. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {error ? (
        <p id="live-invite-error" role="alert" className="live-alert">
          {error}
        </p>
      ) : null}
      <form
        action="/api/live/session"
        method="post"
        className="live-form-section"
        onSubmit={(event) => void handleSubmit(event)}
      >
        <label className="live-label" htmlFor="live-invite">
          Invitation code
        </label>
        <div className="live-url-row">
          <input
            ref={inputRef}
            className="live-input"
            id="live-invite"
            name="invite"
            type="password"
            value={invite}
            readOnly={busy}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "live-invite-error" : undefined}
            onChange={(event) => setInvite(event.target.value)}
            autoComplete="off"
            maxLength={120}
            placeholder="Paste your invitation code"
            required
          />
          <button type="submit" className="live-btn live-btn--primary" disabled={busy}>
            {busy ? "Signing in..." : "Continue"}
          </button>
        </div>
        <input type="hidden" name="job" value={requestedJob ?? ""} />
        <input type="hidden" name="version" value={version ?? ""} />
        <p className="field-hint">
          Your session cookie is short-lived and scoped strictly to this live investigation service. Separate from citizen platform accounts.
        </p>
      </form>
    </>
  );
}
