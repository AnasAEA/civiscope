"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import {
  CitizenApiError,
  createCitizenApiClient,
  mapCitizenApiError,
  type AdminAccountItem,
  type AdminAccountStatus,
  type AdminAuditActor,
  type AdminAuditRow,
  type AdminModerationActionItem,
  type AdminModerationRequestItem,
  type CitizenMe,
  type PlatformControlKey,
  type PlatformControls,
} from "../../lib/citizen-api";
import {
  mapFirebaseAuthError,
  primarySignInProvider,
  reauthenticateCitizen,
  signOutCitizen,
  subscribeCitizenAuth,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";

type AdminSection = "accounts" | "moderation" | "actions" | "controls" | "audit";

function accountStatusTone(status: AdminAccountStatus): BadgeTone {
  switch (status) {
    case "active":
      return "ok";
    case "suspended":
      return "danger";
    case "disabled":
      return "warn";
    case "closed":
      return "neutral";
  }
}

function formatAuditActor(actor: AdminAuditActor): string {
  return actor === "operator" ? "operator" : `@${actor.handle}`;
}

function formatAuditTarget(row: AdminAuditRow): string | null {
  const detailKind = typeof row.detail.target_kind === "string" ? row.detail.target_kind : null;
  const detailId = typeof row.detail.target_id === "string" ? row.detail.target_id : null;
  if (detailKind) {
    return detailId ? `${detailKind} ${detailId}` : detailKind;
  }
  if (row.object_id) {
    return `object ${row.object_id}`;
  }
  if (row.investigation_id) {
    return `investigation ${row.investigation_id}`;
  }
  return null;
}

export function AdminDashboard({ config }: { config: CitizenClientConfig }) {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [me, setMe] = useState<CitizenMe | null>(null);
  const [loadError, setLoadError] = useState("");
  const [loading, setLoading] = useState(true);
  const [section, setSection] = useState<AdminSection>("accounts");

  // Reauthentication prompt for 403 Recent sign-in required (12h reads / 1h writes)
  const [needsReauth, setNeedsReauth] = useState(false);
  const [reauthPassword, setReauthPassword] = useState("");
  const [reauthError, setReauthError] = useState("");
  const [reauthBusy, setReauthBusy] = useState(false);

  // Admin data
  const [accounts, setAccounts] = useState<AdminAccountItem[]>([]);
  const [modRequests, setModRequests] = useState<AdminModerationRequestItem[]>([]);
  const [modActions, setModActions] = useState<AdminModerationActionItem[]>([]);
  const [controls, setControls] = useState<PlatformControls | null>(null);
  const [auditRows, setAuditRows] = useState<AdminAuditRow[]>([]);
  const [actionNotice, setActionNotice] = useState("");
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    return subscribeCitizenAuth(config, (nextUser) => {
      setUser(nextUser);
      setAuthReady(true);
    });
  }, [config]);

  const api = useMemo(() => {
    if (!user) return null;
    return createCitizenApiClient((forceRefresh) => user.getIdToken(forceRefresh));
  }, [user]);

  const loadMe = useCallback(async () => {
    if (!user || !api) {
      setLoading(false);
      return;
    }
    if (!config.apiConfigured) {
      setLoadError("Firebase authentication is active, but no citizen backend API origin is configured yet.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setLoadError("");
    try {
      const nextMe = await api.getMe();
      setMe(nextMe);
    } catch (err) {
      setLoadError(mapCitizenApiError(err));
    } finally {
      setLoading(false);
    }
  }, [api, config.apiConfigured, user]);

  useEffect(() => {
    if (!authReady) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadMe();
    });
    return () => {
      cancelled = true;
    };
  }, [authReady, loadMe]);

  const hasPerm = useCallback(
    (perm: CitizenMe["admin_permissions"][number]) => Boolean(me?.admin_permissions.includes(perm)),
    [me],
  );

  const handleApiError = useCallback((err: unknown) => {
    if (err instanceof CitizenApiError && err.status === 403 && err.detail === "Recent sign-in required") {
      setNeedsReauth(true);
    }
    setActionError(mapCitizenApiError(err));
  }, []);

  const loadSectionData = useCallback(async () => {
    if (!api || !me || me.account_type !== "administrator" || me.access_mode === "read_only") return;
    setActionError("");
    try {
      if (section === "accounts" && hasPerm("admin:accounts")) {
        const page = await api.adminListAccounts({ limit: 25 });
        setAccounts(page.items);
      } else if (section === "moderation" && hasPerm("admin:moderation")) {
        const page = await api.adminListModerationRequests({ state: "open", limit: 25 });
        setModRequests(page.items);
      } else if (section === "actions" && hasPerm("admin:moderation")) {
        const page = await api.adminListModerationActions({ limit: 25 });
        setModActions(page.items);
      } else if (section === "controls" && hasPerm("admin:config")) {
        setControls(await api.adminGetControls());
      } else if (section === "audit" && hasPerm("admin:audit")) {
        const page = await api.adminListAudit({ limit: 25 });
        setAuditRows(page.items);
      }
    } catch (err) {
      handleApiError(err);
    }
  }, [api, handleApiError, hasPerm, me, section]);

  useEffect(() => {
    if (me?.account_type !== "administrator") return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadSectionData();
    });
    return () => {
      cancelled = true;
    };
  }, [loadSectionData, me]);

  async function handleReauthenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;
    setReauthError("");
    setReauthBusy(true);
    try {
      await reauthenticateCitizen(user, reauthPassword || undefined);
      await user.getIdToken(true);
      setReauthPassword("");
      setNeedsReauth(false);
      setActionError("");
      setActionNotice("Recent sign-in confirmed. Retrying admin view.");
      await loadSectionData();
    } catch (err) {
      setReauthError(mapFirebaseAuthError(err));
    } finally {
      setReauthBusy(false);
    }
  }

  async function handleSuspend(account: AdminAccountItem) {
    if (!api || account.account_type === "administrator") return;
    setActionError("");
    setActionNotice("");
    try {
      await api.adminSuspendAccount(account.principal_id, {
        reason_code: "abuse",
        note: "Suspended from P0 admin console",
        ends_at: null,
      });
      setActionNotice(`Suspended @${account.handle}.`);
      await loadSectionData();
    } catch (err) {
      handleApiError(err);
    }
  }

  async function handleCutSessions(account: AdminAccountItem) {
    if (!api || account.account_type === "administrator") return;
    setActionError("");
    setActionNotice("");
    try {
      await api.adminRevokeSessions(account.principal_id);
      setActionNotice(`Revoked active sessions for @${account.handle}.`);
    } catch (err) {
      handleApiError(err);
    }
  }

  async function handleResolveRequest(
    req: AdminModerationRequestItem,
    outcome: "actioned" | "dismissed" | "upheld" | "overturned",
  ) {
    if (!api) return;
    setActionError("");
    setActionNotice("");
    try {
      await api.adminResolveModerationRequest(req.request_id, {
        outcome,
        note: `Resolved as ${outcome}`,
      });
      setActionNotice(`Request ${req.request_id.slice(0, 8)} resolved as ${outcome}.`);
      await loadSectionData();
    } catch (err) {
      handleApiError(err);
    }
  }

  async function handleToggleControl(key: PlatformControlKey, enabled: boolean) {
    if (!api) return;
    setActionError("");
    setActionNotice("");
    try {
      await api.adminSetControl(key, enabled);
      setActionNotice(`Control "${key}" set to ${enabled ? "open" : "paused"}.`);
      await loadSectionData();
    } catch (err) {
      handleApiError(err);
    }
  }

  if (!authReady || loading) {
    return (
      <StatePanel
        kind="loading"
        title="Loading administrator console"
        description="Checking authentication and server-enforced administrator permissions."
      />
    );
  }

  if (!user) {
    return (
      <section className="hosted-panel citizen-card">
        <div className="citizen-card-head">
          <h1>Administrator sign-in required</h1>
          <StatusBadge label="Server-enforced" tone="danger" />
        </div>
        <p className="hosted-subnote">
          Sign in with an operator-granted administrator account to access P0 moderation and control routes.
        </p>
        <Link href="/login" className="button-primary">
          Sign in
        </Link>
      </section>
    );
  }

  if (loadError) {
    return (
      <section className="hosted-panel citizen-card">
        <div className="citizen-card-head">
          <h1>Administrator API unavailable</h1>
          <StatusBadge label="Backend required" tone="warn" />
        </div>
        <p role="status">{loadError}</p>
        <div className="workspace-toolbar">
          <Link href="/dashboard" className="button-secondary">
            Citizen dashboard
          </Link>
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            Sign out
          </button>
        </div>
      </section>
    );
  }

  if (!me || me.account_type !== "administrator" || me.admin_permissions.length === 0) {
    return (
      <section className="hosted-panel citizen-card">
        <div className="citizen-card-head">
          <h1>Administrator access required</h1>
          <StatusBadge label="403 Forbidden" tone="danger" />
        </div>
        <p className="hosted-subnote">
          Your account (<code>@{me?.handle ?? "citizen"}</code>) does not hold administrator permissions. Admin grants
          are managed exclusively by the infrastructure operator.
        </p>
        <Link href="/dashboard" className="button-primary">
          Return to citizen dashboard
        </Link>
      </section>
    );
  }

  const provider = primarySignInProvider(user);

  const ADMIN_NAV: { id: AdminSection; label: string; allowed: boolean }[] = [
    { id: "accounts", label: "Accounts", allowed: hasPerm("admin:accounts") },
    { id: "moderation", label: "Moderation queue", allowed: hasPerm("admin:moderation") },
    { id: "actions", label: "Moderation actions", allowed: hasPerm("admin:moderation") },
    { id: "controls", label: "Platform pauses", allowed: hasPerm("admin:config") },
    { id: "audit", label: "Audit trail", allowed: hasPerm("admin:audit") },
  ];

  return (
    <>
      <header className="citizen-hero">
        <div className="citizen-hero-identity">
          <p className="hosted-kicker">Administrator console (P0)</p>
          <h1>Civiscope platform operations</h1>
          <div className="citizen-hero-badges">
            <StatusBadge label={`@${me.handle}`} tone="info" />
            <StatusBadge label={`Access mode: ${me.access_mode}`} tone={me.access_mode === "read_only" ? "warn" : "ok"} />
            {me.admin_permissions.map((perm) => (
              <StatusBadge key={perm} label={perm} tone="observed" />
            ))}
          </div>
        </div>
        <div className="citizen-hero-actions">
          <Link href="/dashboard" className="button-secondary">
            Citizen dashboard
          </Link>
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            Sign out
          </button>
        </div>
      </header>

      {me.access_mode === "read_only" ? (
        <div className="hosted-banner-note" role="alert">
          <strong>Read-only mode active:</strong> Per the P0 contract, no <code>/admin/*</code> routes are served while
          hosted access is read-only.
        </div>
      ) : null}

      {needsReauth ? (
        <section className="hosted-panel citizen-card" role="alert">
          <h2>Recent sign-in required</h2>
          <p className="hosted-subnote">
            Admin reads require a sign-in within 12 hours and admin writes require a sign-in within 1 hour.
          </p>
          <form className="auth-form" onSubmit={handleReauthenticate}>
            {provider === "password" ? (
              <div className="field-group">
                <label className="field-label" htmlFor="admin-reauth-password">
                  Current password
                </label>
                <input
                  id="admin-reauth-password"
                  type="password"
                  className="text-input"
                  value={reauthPassword}
                  onChange={(event) => setReauthPassword(event.target.value)}
                />
              </div>
            ) : null}
            {reauthError ? <p role="alert" className="form-alert">{reauthError}</p> : null}
            <button type="submit" className="button-primary" disabled={reauthBusy}>
              {reauthBusy ? "Confirming sign-in..." : "Reauthenticate now"}
            </button>
          </form>
        </section>
      ) : null}

      {actionNotice ? <p role="status" className="hosted-panel">{actionNotice}</p> : null}
      {actionError ? <p role="alert" className="form-alert">{actionError}</p> : null}

      <div className="platform-shell">
        <nav className="platform-rail" role="tablist" aria-label="Administrator sections">
          {ADMIN_NAV.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={section === item.id}
              disabled={!item.allowed || me.access_mode === "read_only"}
              className="platform-rail-btn"
              onClick={() => setSection(item.id)}
            >
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="platform-content">
          {section === "accounts" ? (
            <section className="hosted-panel citizen-card">
              <div className="citizen-card-head">
                <h2>Accounts (admin:accounts)</h2>
                <StatusBadge label="No emails exposed" tone="observed" />
              </div>
              <p className="hosted-subnote">
                P0 restrictions support <code>suspended</code> only. Administrator accounts are managed by the
                infrastructure operator.
              </p>
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Handle</th>
                      <th>Type</th>
                      <th>Enrollment</th>
                      <th>Status</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {accounts.map((acc) => {
                      const isAdminTarget = acc.account_type === "administrator";
                      return (
                        <tr key={acc.principal_id}>
                          <td>
                            <strong>@{acc.handle}</strong>
                            <div className="hosted-subnote"><code>{acc.principal_id.slice(0, 13)}...</code></div>
                          </td>
                          <td>{acc.account_type}</td>
                          <td>{acc.enrollment}</td>
                          <td>
                            <StatusBadge label={acc.status} tone={accountStatusTone(acc.status)} />
                          </td>
                          <td>
                            <div className="workspace-toolbar">
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={isAdminTarget || acc.status !== "active"}
                                onClick={() => void handleSuspend(acc)}
                              >
                                Suspend
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={isAdminTarget || acc.status === "closed"}
                                onClick={() => void handleCutSessions(acc)}
                              >
                                Cut sessions
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {section === "moderation" ? (
            <section className="citizen-stack">
              <div className="citizen-card-head">
                <h2>Open moderation requests (admin:moderation)</h2>
                <StatusBadge label={`${modRequests.length} open`} tone="warn" />
              </div>
              <p className="hosted-subnote">
                Overturning a correction dispute requires withdrawing the active correction first.
              </p>
              <ul className="published-list">
                {modRequests.map((req) => (
                  <li key={req.request_id} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <div className="citizen-hero-badges">
                        <StatusBadge label={req.kind} tone="info" />
                        <StatusBadge label={req.reason_code} tone="warn" />
                        <StatusBadge label={req.target.kind} tone="neutral" />
                        {req.target_summary.hidden ? <StatusBadge label="hidden" tone="danger" /> : null}
                        {req.target_summary.locked ? <StatusBadge label="locked" tone="warn" /> : null}
                      </div>
                      <time dateTime={req.created_at}>{formatUtc(req.created_at)}</time>
                    </div>
                    <strong>{req.target_summary.title ?? req.target.id}</strong>
                    {req.target_summary.excerpt ? <p className="hosted-subnote">{req.target_summary.excerpt}</p> : null}
                    {req.note ? <p className="hosted-subnote">Reporter note: {req.note}</p> : null}
                    <p className="hosted-subnote">
                      Reported by @{req.reporter.handle}
                      {req.target_summary.author ? ` · Target author: @${req.target_summary.author.handle}` : ""}
                    </p>
                    <div className="workspace-toolbar">
                      {req.kind === "flag" ? (
                        <>
                          <button
                            type="button"
                            className="button-primary"
                            onClick={() => void handleResolveRequest(req, "actioned")}
                          >
                            Mark actioned
                          </button>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => void handleResolveRequest(req, "dismissed")}
                          >
                            Dismiss
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="button-primary"
                            onClick={() => void handleResolveRequest(req, "upheld")}
                          >
                            Uphold
                          </button>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => void handleResolveRequest(req, "overturned")}
                          >
                            Overturn
                          </button>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => void handleResolveRequest(req, "dismissed")}
                          >
                            Dismiss
                          </button>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "actions" ? (
            <section className="hosted-panel citizen-card">
              <h2>Moderation action history (GET /admin/moderation-actions)</h2>
              <p className="hosted-subnote">
                P0 hide/restore targets are <code>investigation</code>, <code>correction</code>, and{" "}
                <code>comment</code> (contribution hiding is P1). Lock/unlock targets <code>investigation</code> only.
              </p>
              <ul className="citizen-activity-list">
                {modActions.map((act) => (
                  <li key={act.action_id} className="citizen-activity-item">
                    <div className="citizen-activity-meta">
                      <StatusBadge label={act.action} tone="info" />
                      <span>{act.target.kind}</span>
                      <span>by @{act.actor.handle}</span>
                      {act.target_summary.hidden ? <StatusBadge label="hidden" tone="danger" /> : null}
                      {act.target_summary.locked ? <StatusBadge label="locked" tone="warn" /> : null}
                      <time dateTime={act.created_at}>{formatUtc(act.created_at)}</time>
                    </div>
                    <strong>{act.target_summary.title ?? act.target.id}</strong>
                    {act.target_summary.excerpt ? <p className="hosted-subnote">{act.target_summary.excerpt}</p> : null}
                    <p className="hosted-subnote">
                      {act.reason_code}: {act.note}
                      {act.target_summary.author ? ` · Author: @${act.target_summary.author.handle}` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "controls" ? (
            <section className="hosted-panel citizen-card">
              <div className="citizen-card-head">
                <h2>Platform pause controls (admin:config)</h2>
                <StatusBadge label="P0 pauses only" tone="info" />
              </div>
              <p className="hosted-subnote">
                Quota values are set at deployment and are not editable in P0.
              </p>
              {controls ? (
                <div className="citizen-toggle-list">
                  {(Object.entries(controls) as [PlatformControlKey, boolean][]).map(([key, enabled]) => (
                    <div key={key} className="citizen-toggle-item">
                      <div>
                        <strong>{key}</strong>
                        <p className="hosted-subnote">{enabled ? "Currently open" : "Paused by administrators"}</p>
                      </div>
                      <button
                        type="button"
                        className="button-secondary"
                        onClick={() => void handleToggleControl(key, !enabled)}
                      >
                        {enabled ? "Pause" : "Resume"}
                      </button>
                    </div>
                  ))}
                </div>
              ) : null}
            </section>
          ) : null}

          {section === "audit" ? (
            <section className="hosted-panel citizen-card">
              <h2>Audit trail (admin:audit)</h2>
              <ul className="citizen-activity-list">
                {auditRows.map((row) => {
                  const target = formatAuditTarget(row);
                  return (
                    <li key={row.event_id} className="citizen-activity-item">
                      <div className="citizen-activity-meta">
                        <StatusBadge label={row.action} tone="neutral" />
                        <span>{formatAuditActor(row.actor)}</span>
                        <time dateTime={row.occurred_at}>{formatUtc(row.occurred_at)}</time>
                      </div>
                      {target ? <p className="hosted-subnote">Target: {target}</p> : null}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}
        </div>
      </div>
    </>
  );
}
