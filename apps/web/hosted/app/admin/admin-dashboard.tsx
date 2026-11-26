"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import {
  ADMIN_PLATFORM_STATS,
  FIXTURE_ADMIN_INVESTIGATIONS,
  FIXTURE_ADMIN_USERS,
  FIXTURE_DISPUTES,
  FIXTURE_MODERATION_QUEUE,
  FIXTURE_USAGE_COSTS,
  FIXTURE_WORKER_HEALTH,
  type AdminInvestigationRecord,
  type AdminUserRecord,
  type DisputeRecord,
  type ModerationQueueItem,
} from "../../lib/admin-prototype";

type AdminSection =
  | "stats"
  | "users"
  | "moderation"
  | "investigations"
  | "disputes"
  | "health"
  | "costs";

const SEVERITY_TONE: Record<ModerationQueueItem["severity"], BadgeTone> = {
  high: "danger",
  medium: "warn",
  low: "neutral",
};

export function AdminDashboard() {
  const [section, setSection] = useState<AdminSection>("stats");
  const [users, setUsers] = useState<AdminUserRecord[]>([...FIXTURE_ADMIN_USERS]);
  const [userQuery, setUserQuery] = useState("");
  const [modQueue, setModQueue] = useState<ModerationQueueItem[]>([...FIXTURE_MODERATION_QUEUE]);
  const [investigations, setInvestigations] = useState<AdminInvestigationRecord[]>([...FIXTURE_ADMIN_INVESTIGATIONS]);
  const [disputes, setDisputes] = useState<DisputeRecord[]>([...FIXTURE_DISPUTES]);
  const [auditNotice, setAuditNotice] = useState("");

  const filteredUsers = useMemo(() => {
    const q = userQuery.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        u.handle.toLowerCase().includes(q) ||
        u.principalId.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q),
    );
  }, [userQuery, users]);

  const pendingModCount = modQueue.filter((m) => m.status === "pending").length;
  const openDisputesCount = disputes.filter((d) => d.status === "open").length;
  const totalMonthUsd = FIXTURE_USAGE_COSTS.reduce((sum, item) => sum + item.currentMonthUsd, 0);

  function toggleUserStatus(principalId: string) {
    setUsers((prev) =>
      prev.map((user) => {
        if (user.principalId !== principalId) return user;
        const nextStatus = user.status === "active" ? "suspended" : "active";
        setAuditNotice(
          `Prototype audit: ${nextStatus === "suspended" ? "Suspended" : "Reinstated"} @${user.handle} (production disables both PostgreSQL principal and Firebase user).`,
        );
        return { ...user, status: nextStatus };
      }),
    );
  }

  function decideModeration(id: string, status: "approved" | "removed") {
    setModQueue((prev) => prev.map((item) => (item.id === id ? { ...item, status } : item)));
    setAuditNotice(`Prototype audit: Moderation item ${id} marked ${status}.`);
  }

  function setInvestigationState(id: string, state: AdminInvestigationRecord["state"]) {
    setInvestigations((prev) => prev.map((inv) => (inv.id === id ? { ...inv, state } : inv)));
    setAuditNotice(`Prototype audit: Investigation ${id.slice(0, 8)} moved to ${state}.`);
  }

  function resolveDispute(id: string, status: DisputeRecord["status"]) {
    setDisputes((prev) => prev.map((dsp) => (dsp.id === id ? { ...dsp, status } : dsp)));
    setAuditNotice(`Prototype audit: Dispute ${id} updated to ${status}.`);
  }

  const ADMIN_NAV: { id: AdminSection; label: string; count?: number }[] = [
    { id: "stats", label: "Platform statistics" },
    { id: "users", label: "User management", count: users.length },
    { id: "moderation", label: "Moderation queue", count: pendingModCount },
    { id: "investigations", label: "Investigations", count: investigations.length },
    { id: "disputes", label: "Dispute resolution", count: openDisputesCount },
    { id: "health", label: "Worker & AI health" },
    { id: "costs", label: "Usage & costs" },
  ];

  return (
    <>
      <header className="citizen-hero">
        <div className="citizen-hero-identity">
          <p className="hosted-kicker">Administrator console</p>
          <h1>Civiscope platform operations</h1>
          <div className="citizen-hero-badges">
            <StatusBadge label="Admin prototype (planned backend)" tone="warn" />
            <StatusBadge label={`Access mode: ${ADMIN_PLATFORM_STATS.hostedAccessMode}`} tone="info" />
            <StatusBadge label="Server-enforced admin role required" tone="danger" />
          </div>
        </div>
        <div className="citizen-hero-actions">
          <Link href="/dashboard" className="button-secondary">
            Citizen dashboard
          </Link>
          <Link href="/cases" className="button-secondary">
            Public dossiers
          </Link>
        </div>
      </header>

      <div className="hosted-banner-note" role="note">
        <strong>Implemented vs. planned:</strong> Today&apos;s backend performs operator actions via CLI over IAP
        (<code>civiscope_api.hosted.operator</code>) with append-only <code>audit_events</code>. Every table and
        control on <code>/admin</code> below is a local fixture prototype for the planned hosted admin API; no live
        data or Firebase settings are modified.
      </div>

      {auditNotice ? (
        <p role="status" className="hosted-panel">
          {auditNotice}
        </p>
      ) : null}

      <div className="platform-shell">
        <nav className="platform-rail" role="tablist" aria-label="Administrator sections">
          {ADMIN_NAV.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={section === item.id}
              className="platform-rail-btn"
              onClick={() => setSection(item.id)}
            >
              <span>{item.label}</span>
              {item.count !== undefined ? <span className="citizen-tab-count">{item.count}</span> : null}
            </button>
          ))}
        </nav>

        <div className="platform-content">
          {section === "stats" ? (
            <section className="citizen-stack" aria-labelledby="admin-stats-heading">
              <div className="citizen-card-head">
                <h2 id="admin-stats-heading">Platform statistics</h2>
                <StatusBadge label="Fixture telemetry" tone="neutral" />
              </div>
              <dl className="published-metrics">
                <div>
                  <dt>Registered citizens</dt>
                  <dd>{ADMIN_PLATFORM_STATS.registeredCitizens}</dd>
                </div>
                <div>
                  <dt>Email verified</dt>
                  <dd>{ADMIN_PLATFORM_STATS.verifiedCitizens}</dd>
                </div>
                <div>
                  <dt>Active investigations</dt>
                  <dd>{ADMIN_PLATFORM_STATS.activeInvestigations}</dd>
                </div>
                <div>
                  <dt>Collection jobs (24h)</dt>
                  <dd>{ADMIN_PLATFORM_STATS.jobsLast24h}</dd>
                </div>
              </dl>

              <div className="citizen-grid-2">
                <section className="hosted-panel citizen-card">
                  <h3>Operational summary</h3>
                  <dl className="citizen-kv">
                    <div>
                      <dt>Collection success rate</dt>
                      <dd>{ADMIN_PLATFORM_STATS.collectionSuccessRate}</dd>
                    </div>
                    <div>
                      <dt>Pending moderation</dt>
                      <dd>{pendingModCount}</dd>
                    </div>
                    <div>
                      <dt>Open disputes</dt>
                      <dd>{openDisputesCount}</dd>
                    </div>
                    <div>
                      <dt>Month-to-date spend</dt>
                      <dd>${totalMonthUsd.toFixed(2)}</dd>
                    </div>
                  </dl>
                </section>

                <section className="hosted-panel citizen-card">
                  <h3>Quick operational jumps</h3>
                  <p className="hosted-subnote">
                    All admin mutations in production write an append-only row in <code>audit_events</code>.
                  </p>
                  <div className="workspace-toolbar">
                    <button type="button" className="button-primary" onClick={() => setSection("moderation")}>
                      Review moderation queue ({pendingModCount})
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSection("disputes")}>
                      Resolve disputes ({openDisputesCount})
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSection("health")}>
                      Inspect worker health
                    </button>
                  </div>
                </section>
              </div>
            </section>
          ) : null}

          {section === "users" ? (
            <section className="hosted-panel citizen-card" aria-labelledby="admin-users-heading">
              <div className="citizen-card-head">
                <h2 id="admin-users-heading">User management</h2>
                <StatusBadge label="Opaque principal IDs" tone="observed" />
              </div>
              <p className="hosted-subnote">
                Suspending a citizen disables both the PostgreSQL principal and the Firebase account so the email
                cannot be re-registered to evade a ban.
              </p>
              <div className="citizen-filter-bar">
                <input
                  type="search"
                  className="text-input"
                  aria-label="Filter users"
                  placeholder="Search by handle, principal ID, or role..."
                  value={userQuery}
                  onChange={(event) => setUserQuery(event.target.value)}
                />
              </div>
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Handle</th>
                      <th>Origin</th>
                      <th>Role</th>
                      <th>Status</th>
                      <th>Activity</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map((user) => (
                      <tr key={user.principalId}>
                        <td>
                          <strong>@{user.handle}</strong>
                          <div className="hosted-subnote">
                            <code>{user.principalId.slice(0, 13)}…</code>
                          </div>
                        </td>
                        <td>{user.enrollment}</td>
                        <td>
                          <StatusBadge
                            label={user.role}
                            tone={user.role === "admin" ? "danger" : user.role === "moderator" ? "info" : "neutral"}
                          />
                        </td>
                        <td>
                          <StatusBadge
                            label={user.status}
                            tone={user.status === "active" ? "ok" : "danger"}
                          />
                        </td>
                        <td>
                          {user.reportsCount} reports &middot; {user.correctionsCount} reviews
                        </td>
                        <td>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => toggleUserStatus(user.principalId)}
                          >
                            {user.status === "active" ? "Suspend" : "Reinstate"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {section === "moderation" ? (
            <section className="citizen-stack" aria-labelledby="admin-mod-heading">
              <div className="citizen-card-head">
                <h2 id="admin-mod-heading">Content moderation queue</h2>
                <StatusBadge label={`${pendingModCount} pending`} tone={pendingModCount ? "warn" : "ok"} />
              </div>
              <ul className="published-list">
                {modQueue.map((item) => (
                  <li key={item.id} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <div className="citizen-hero-badges">
                        <StatusBadge label={item.severity} tone={SEVERITY_TONE[item.severity]} />
                        <StatusBadge label={item.kind.replace("_", " ")} tone="neutral" />
                        <StatusBadge
                          label={item.status}
                          tone={item.status === "pending" ? "warn" : item.status === "approved" ? "ok" : "danger"}
                        />
                      </div>
                      <time dateTime={item.reportedAt}>{formatUtc(item.reportedAt)}</time>
                    </div>
                    <strong>{item.targetSummary}</strong>
                    <p className="hosted-subnote">
                      Submitter: @{item.submitterHandle} &middot; {item.reason}
                    </p>
                    {item.status === "pending" ? (
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => decideModeration(item.id, "approved")}
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          className="button-primary"
                          onClick={() => decideModeration(item.id, "removed")}
                        >
                          Remove &amp; log audit
                        </button>
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "investigations" ? (
            <section className="hosted-panel citizen-card" aria-labelledby="admin-inv-heading">
              <div className="citizen-card-head">
                <h2 id="admin-inv-heading">Investigation management</h2>
                <StatusBadge label="Planned control plane" tone="neutral" />
              </div>
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Investigation</th>
                      <th>Version</th>
                      <th>State</th>
                      <th>Updated</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {investigations.map((inv) => (
                      <tr key={inv.id}>
                        <td>
                          <strong>{inv.title}</strong>
                          <div className="hosted-subnote">
                            {inv.collectionId} &middot; {inv.contributions} contributions &middot; {inv.openGaps} open gaps
                          </div>
                        </td>
                        <td>V{inv.version}</td>
                        <td>
                          <StatusBadge
                            label={inv.state}
                            tone={inv.state === "active" ? "ok" : inv.state === "paused" ? "warn" : "neutral"}
                          />
                        </td>
                        <td>{formatUtc(inv.updatedAt)}</td>
                        <td>
                          <div className="workspace-toolbar">
                            <button
                              type="button"
                              className="button-secondary"
                              onClick={() =>
                                setInvestigationState(inv.id, inv.state === "active" ? "paused" : "active")
                              }
                            >
                              {inv.state === "active" ? "Pause" : "Resume"}
                            </button>
                            <button
                              type="button"
                              className="button-secondary"
                              onClick={() => setInvestigationState(inv.id, "locked")}
                            >
                              Lock
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {section === "disputes" ? (
            <section className="citizen-stack" aria-labelledby="admin-disputes-heading">
              <div className="citizen-card-head">
                <h2 id="admin-disputes-heading">Dispute resolution</h2>
                <StatusBadge label={`${openDisputesCount} open`} tone={openDisputesCount ? "warn" : "ok"} />
              </div>
              <ul className="published-list">
                {disputes.map((dsp) => (
                  <li key={dsp.id} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <div className="citizen-hero-badges">
                        <StatusBadge
                          label={dsp.status}
                          tone={dsp.status === "open" ? "warn" : dsp.status === "escalated" ? "danger" : "ok"}
                        />
                        <StatusBadge label={`Self-review check: ${dsp.selfReviewCheck}`} tone="observed" />
                      </div>
                      <code>{dsp.relationshipId}</code>
                    </div>
                    <h3>{dsp.investigationTitle}</h3>
                    <p>{dsp.summary}</p>
                    <dl className="citizen-kv">
                      <div>
                        <dt>Correction author (@{dsp.challengerHandle})</dt>
                        <dd>{dsp.challengerReason}</dd>
                      </div>
                      <div>
                        <dt>Counter-argument</dt>
                        <dd>{dsp.counterReason}</dd>
                      </div>
                    </dl>
                    {dsp.status === "open" ? (
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className="button-primary"
                          onClick={() => resolveDispute(dsp.id, "upheld")}
                        >
                          Uphold rejection
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => resolveDispute(dsp.id, "restored")}
                        >
                          Restore suggestion
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => resolveDispute(dsp.id, "escalated")}
                        >
                          Escalate
                        </button>
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "health" ? (
            <section className="citizen-stack" aria-labelledby="admin-health-heading">
              <div className="citizen-card-head">
                <h2 id="admin-health-heading">Worker &amp; AI operational health</h2>
                <StatusBadge label="Fixture telemetry" tone="neutral" />
              </div>
              <ul className="published-list">
                {FIXTURE_WORKER_HEALTH.map((item) => (
                  <li key={item.component} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <strong>{item.component}</strong>
                      <StatusBadge
                        label={item.status}
                        tone={item.status === "healthy" ? "ok" : item.status === "degraded" ? "warn" : "danger"}
                      />
                    </div>
                    <p className="hosted-subnote">{item.detail}</p>
                    <code>{item.metric}</code>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "costs" ? (
            <section className="hosted-panel citizen-card" aria-labelledby="admin-costs-heading">
              <div className="citizen-card-head">
                <h2 id="admin-costs-heading">Usage &amp; cloud costs</h2>
                <StatusBadge label={`$${totalMonthUsd.toFixed(2)} MTD (fixture)`} tone="info" />
              </div>
              <p className="hosted-subnote">
                Hosted footprint in <code>europe-west9</code> operating independently of any local developer machine.
              </p>
              <ul className="published-list">
                {FIXTURE_USAGE_COSTS.map((item) => (
                  <li key={item.category} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <strong>{item.category}</strong>
                      <code>
                        ${item.currentMonthUsd.toFixed(2)} &middot; {item.quotaUsagePct}% of cap
                      </code>
                    </div>
                    <div className="admin-bar-track" aria-hidden="true">
                      <div
                        className={item.quotaUsagePct >= 75 ? "admin-bar-fill admin-bar-fill--warn" : "admin-bar-fill"}
                        style={{ width: `${item.quotaUsagePct}%` }}
                      />
                    </div>
                    <p className="hosted-subnote">{item.detail}</p>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      </div>
    </>
  );
}
