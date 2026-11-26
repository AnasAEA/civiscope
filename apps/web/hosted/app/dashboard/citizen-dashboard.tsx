"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { EvidenceRequestCard } from "@/components/evidence-request-card";
import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import type { JobStatus } from "@/lib/receipt-types";
import {
  CITIZEN_COLLECTIONS,
  createFixtureSession,
  FIXTURE_EVIDENCE_REQUESTS,
  FIXTURE_INVESTIGATIONS,
  readPrototypeSession,
  writePrototypeSession,
  type CitizenLocale,
  type CitizenReceipt,
  type DiscoveryEvidenceRequest,
  type PrototypeSessionState,
  type PublicCitizenInvestigation,
} from "../../lib/citizen-prototype";
import { collectionLabel, type ReceiptIncorporation } from "../../lib/workspace-client";

type DashboardSection =
  | "overview"
  | "explore"
  | "create"
  | "my-investigations"
  | "reviews"
  | "requests"
  | "activity"
  | "notifications"
  | "settings";

type ReceiptFilter = "all" | "report" | "contribution" | "active";
type RequestFilter = "open" | "all" | "resolved";

const JOB_STATUS_LABEL: Record<JobStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: "Waiting for collection", tone: "info" },
  running: { label: "Collecting sources", tone: "info" },
  succeeded: { label: "Source collected", tone: "ok" },
  partial: { label: "Collection incomplete", tone: "warn" },
  blocked: { label: "Collection blocked", tone: "danger" },
  failed: { label: "Collection failed", tone: "danger" },
};

const INCORPORATION_COPY: Record<ReceiptIncorporation["state"], string> = {
  collecting: "Collection is still in progress.",
  nothing_to_add: "No new source was stored from this submission.",
  pending: "Collected and waiting to be included in the next investigation update.",
  included: "Included in an investigation update.",
  unknown: "Incorporation status is unavailable.",
};

export function CitizenDashboard({
  catalogRequests,
  catalogInvestigations,
}: {
  catalogRequests: DiscoveryEvidenceRequest[];
  catalogInvestigations: PublicCitizenInvestigation[];
}) {
  const [hydrated, setHydrated] = useState(false);
  const [session, setSession] = useState<PrototypeSessionState | null>(null);
  const [section, setSection] = useState<DashboardSection>("overview");
  const [exploreQuery, setExploreQuery] = useState("");
  const [receiptFilter, setReceiptFilter] = useState<ReceiptFilter>("all");
  const [selectedReceiptId, setSelectedReceiptId] = useState<string | null>(null);
  const [requestFilter, setRequestFilter] = useState<RequestFilter>("open");
  const [requestQuery, setRequestQuery] = useState("");
  const [contributingTo, setContributingTo] = useState<DiscoveryEvidenceRequest | null>(null);

  // Create investigation form state
  const [newTitle, setNewTitle] = useState("");
  const [newQuestion, setNewQuestion] = useState("");
  const [newCollection, setNewCollection] = useState(CITIZEN_COLLECTIONS[0].collection_id);
  const [newUrl, setNewUrl] = useState("");
  const [newNote, setNewNote] = useState("");
  const [createError, setCreateError] = useState("");
  const [createStatus, setCreateStatus] = useState("");

  // Contribution form state
  const [contribUrl, setContribUrl] = useState("");
  const [contribNote, setContribNote] = useState("");
  const [contribError, setContribError] = useState("");

  // Review / correction state
  const [reviewReasons, setReviewReasons] = useState<Record<string, string>>({});
  const [reviewFeedback, setReviewFeedback] = useState("");

  // Profile / security state
  const [settingsSaved, setSettingsSaved] = useState("");
  const [securityNotice, setSecurityNotice] = useState("");
  const [closeConfirm, setCloseConfirm] = useState("");

  useEffect(() => {
    const stored = readPrototypeSession();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSession(stored);
    setHydrated(true);
  }, []);

  function updateSession(next: PrototypeSessionState | null) {
    setSession(next);
    writePrototypeSession(next);
  }

  function loadPreset(preset: "verified" | "unverified") {
    const next = createFixtureSession(preset);
    updateSession(next);
    setSelectedReceiptId(next.receipts[0]?.receipt_id ?? null);
    setSection("overview");
  }

  function signOut() {
    updateSession(null);
    setSelectedReceiptId(null);
  }

  function verifyEmailInPrototype() {
    if (!session) return;
    updateSession({
      ...session,
      profile: { ...session.profile, emailVerified: true },
      activity: [
        {
          id: `act-${crypto.randomUUID()}`,
          occurredAt: new Date().toISOString(),
          category: "request",
          title: "Email verified (prototype)",
          summary: "You can now create investigations, contribute evidence, and review AI suggestions.",
          statusLabel: "Verified",
          statusTone: "ok",
          source: "fixture",
        },
        ...session.activity,
      ],
    });
  }

  const allPublicInvestigations = useMemo(() => {
    const bySlug = new Map<string, PublicCitizenInvestigation>();
    for (const item of catalogInvestigations) bySlug.set(item.slug, item);
    for (const item of FIXTURE_INVESTIGATIONS) {
      if (!bySlug.has(item.slug)) bySlug.set(item.slug, item);
    }
    if (session) {
      for (const item of session.myInvestigations) bySlug.set(item.slug, item);
    }
    return Array.from(bySlug.values());
  }, [catalogInvestigations, session]);

  const filteredExplore = useMemo(() => {
    const q = exploreQuery.trim().toLowerCase();
    if (!q) return allPublicInvestigations;
    return allPublicInvestigations.filter(
      (item) =>
        item.title.toLowerCase().includes(q) ||
        item.question.toLowerCase().includes(q) ||
        item.authorHandle.toLowerCase().includes(q),
    );
  }, [allPublicInvestigations, exploreQuery]);

  const allRequests = useMemo(() => [...catalogRequests, ...FIXTURE_EVIDENCE_REQUESTS], [catalogRequests]);

  const filteredRequests = useMemo(() => {
    const q = requestQuery.trim().toLowerCase();
    return allRequests.filter((req) => {
      if (requestFilter !== "all" && req.gap !== requestFilter) return false;
      if (!q) return true;
      return (
        req.title.toLowerCase().includes(q) ||
        req.investigationTitle.toLowerCase().includes(q) ||
        req.whyNeeded.toLowerCase().includes(q)
      );
    });
  }, [allRequests, requestFilter, requestQuery]);

  if (!hydrated) {
    return (
      <StatePanel
        kind="loading"
        title="Loading citizen dashboard"
        description="Checking isolated local prototype session."
      />
    );
  }

  if (!session) {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="dashboard-gate-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">Citizen platform prototype</p>
            <h1 id="dashboard-gate-title">Sign in to open your citizen dashboard</h1>
          </div>
          <StatusBadge label="Isolated prototype" tone="warn" />
        </div>
        <p className="hosted-subnote">
          Public investigations are always readable without an account. Every email-verified citizen can create
          investigations, contribute evidence, respond to open evidence requests, and review AI suggestions.
        </p>
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            Sign in
          </Link>
          <Link href="/register" className="button-ghost">
            Create citizen account
          </Link>
          <Link href="/admin" className="button-secondary">
            Admin prototype
          </Link>
        </div>
        <div className="auth-fixture-box">
          <div className="auth-note-header">
            <StatusBadge label="Local fixture preview" tone="warn" />
            <span>No live backend writes</span>
          </div>
          <p>Preview the full 9-section citizen dashboard with clearly labeled fixture data:</p>
          <div className="auth-fixture-actions">
            <button type="button" className="button-secondary" onClick={() => loadPreset("verified")}>
              Preview as verified citizen
            </button>
            <button type="button" className="button-secondary" onClick={() => loadPreset("unverified")}>
              Preview as unverified citizen
            </button>
          </div>
        </div>
      </section>
    );
  }

  const { profile, followedSlugs, myInvestigations, aiSuggestions, notifications, receipts, activity } = session;
  const unreadNotifications = notifications.filter((n) => !n.read).length;
  const openRequestsCount = allRequests.filter((r) => r.gap === "open").length;
  const pendingSuggestionsCount = aiSuggestions.filter((s) => s.status === "pending").length;
  const activeReceiptsCount = receipts.filter(
    (r) => r.incorporation.state === "collecting" || r.incorporation.state === "pending",
  ).length;

  function toggleFollow(slug: string) {
    if (!session) return;
    const exists = session.followedSlugs.includes(slug);
    const nextSlugs = exists
      ? session.followedSlugs.filter((s) => s !== slug)
      : [slug, ...session.followedSlugs];
    updateSession({ ...session, followedSlugs: nextSlugs });
  }

  function handleCreateInvestigation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;
    setCreateError("");
    setCreateStatus("");
    if (!profile.emailVerified) {
      setCreateError("Verify your email address before creating an investigation.");
      return;
    }
    const trimmedTitle = newTitle.trim();
    const trimmedQuestion = newQuestion.trim();
    if (trimmedTitle.length < 6) {
      setCreateError("Enter a clear investigation title (at least 6 characters).");
      return;
    }
    let parsedUrl: URL;
    try {
      parsedUrl = new URL(newUrl.trim());
    } catch {
      setCreateError("Enter a valid public http(s) starting source URL.");
      return;
    }
    if (!["http:", "https:"].includes(parsedUrl.protocol)) {
      setCreateError("Only http and https URLs are accepted.");
      return;
    }

    const col = CITIZEN_COLLECTIONS.find((c) => c.collection_id === newCollection) ?? CITIZEN_COLLECTIONS[0];
    const invId = crypto.randomUUID();
    const receiptId = crypto.randomUUID();
    const now = new Date().toISOString();
    const slug = trimmedTitle
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 48) || `case-${invId.slice(0, 8)}`;

    const createdInvestigation: PublicCitizenInvestigation = {
      id: invId,
      slug,
      title: trimmedTitle,
      question: trimmedQuestion || `Verify public sources linked to ${parsedUrl.hostname}.`,
      collectionId: col.collection_id,
      work: col.work,
      authorHandle: profile.handle,
      ownedByCurrentUser: true,
      versionNumber: 1,
      sourceCount: 1,
      openGapCount: 0,
      aiSuggestionsPending: 0,
      updatedAt: now,
      dataOrigin: "fixture",
    };

    const newReceipt: CitizenReceipt = {
      receipt_id: receiptId,
      investigation_id: invId,
      investigationTitle: trimmedTitle,
      kind: "report",
      status: "queued",
      work: col.work,
      collection_id: col.collection_id,
      submittedUrl: parsedUrl.toString(),
      note: newNote.trim() || null,
      storedSourcesCount: 0,
      created_at: now,
      incorporation: {
        investigation_id: invId,
        state: "collecting",
        addresses_request: false,
        reader: null,
      },
      source: "fixture",
    };

    updateSession({
      ...session,
      followedSlugs: [slug, ...session.followedSlugs.filter((s) => s !== slug)],
      myInvestigations: [createdInvestigation, ...session.myInvestigations],
      receipts: [newReceipt, ...session.receipts],
      notifications: [
        {
          id: `notif-${crypto.randomUUID()}`,
          occurredAt: now,
          kind: "receipt",
          title: `Investigation queued: ${trimmedTitle}`,
          body: `Bounded collection started for ${parsedUrl.hostname} (prototype fixture).`,
          read: false,
          receiptId,
          source: "fixture",
        },
        ...session.notifications,
      ],
      activity: [
        {
          id: `act-${crypto.randomUUID()}`,
          occurredAt: now,
          category: "report",
          title: `Created investigation: ${trimmedTitle}`,
          summary: `Queued starting source from ${parsedUrl.hostname} under ${col.label}.`,
          statusLabel: "Queued",
          statusTone: "info",
          receiptId,
          source: "fixture",
        },
        ...session.activity,
      ],
    });
    setNewTitle("");
    setNewQuestion("");
    setNewUrl("");
    setNewNote("");
    setCreateStatus("Prototype investigation and private receipt created locally.");
    setSelectedReceiptId(receiptId);
  }

  function handleContributionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !contributingTo) return;
    setContribError("");
    if (!profile.emailVerified) {
      setContribError("Verify your email address before contributing evidence.");
      return;
    }
    let parsedUrl: URL;
    try {
      parsedUrl = new URL(contribUrl.trim());
    } catch {
      setContribError("Enter a valid public http(s) URL.");
      return;
    }
    const receiptId = crypto.randomUUID();
    const invId = crypto.randomUUID();
    const now = new Date().toISOString();
    const newReceipt: CitizenReceipt = {
      receipt_id: receiptId,
      investigation_id: invId,
      investigationTitle: contributingTo.investigationTitle,
      kind: "contribution",
      status: "queued",
      work: contributingTo.work,
      collection_id: contributingTo.collectionId,
      submittedUrl: parsedUrl.toString(),
      note: contribNote.trim() || null,
      storedSourcesCount: 0,
      created_at: now,
      incorporation: {
        investigation_id: invId,
        state: "collecting",
        addresses_request: true,
        reader: null,
      },
      source: "fixture",
    };
    updateSession({
      ...session,
      receipts: [newReceipt, ...session.receipts],
      activity: [
        {
          id: `act-${crypto.randomUUID()}`,
          occurredAt: now,
          category: "contribution",
          title: `Evidence submitted for "${contributingTo.title}"`,
          summary: `Direct citizen contribution queued for ${parsedUrl.hostname} (prototype fixture).`,
          statusLabel: "Collecting",
          statusTone: "info",
          receiptId,
          source: "fixture",
        },
        ...session.activity,
      ],
    });
    setContribUrl("");
    setContribNote("");
    setContributingTo(null);
    setSelectedReceiptId(receiptId);
    setSection("activity");
  }

  function submitCorrection(suggestionId: string, decision: "rejected" | "confirmed_useful") {
    if (!session) return;
    const reason = (reviewReasons[suggestionId] ?? "").trim();
    if (decision === "rejected" && reason.length < 10) {
      setReviewFeedback("Enter a brief source-grounded reason (at least 10 characters) to reject an AI suggestion.");
      return;
    }
    setReviewFeedback("");
    const now = new Date().toISOString();
    const target = session.aiSuggestions.find((s) => s.id === suggestionId);
    if (!target || target.canReviewSelfConflict) return;
    updateSession({
      ...session,
      aiSuggestions: session.aiSuggestions.map((item) =>
        item.id === suggestionId
          ? { ...item, status: decision, reviewerNote: reason || "Marked useful for dossier inspection." }
          : item,
      ),
      activity: [
        {
          id: `act-${crypto.randomUUID()}`,
          occurredAt: now,
          category: "review",
          title:
            decision === "rejected"
              ? `Submitted correction rejecting AI suggestion (${target.relationshipKind})`
              : `Reviewed AI suggestion on ${target.investigationTitle}`,
          summary: reason || "Marked suggestion as helpful for readers; machine suggestions stay visibly labeled.",
          statusLabel: decision === "rejected" ? "Correction recorded" : "Reviewed",
          statusTone: decision === "rejected" ? "warn" : "ok",
          source: "fixture",
        },
        ...session.activity,
      ],
    });
  }

  function refreshReceiptPrototype(receiptId: string) {
    if (!session) return;
    updateSession({
      ...session,
      receipts: session.receipts.map((item) => {
        if (item.receipt_id !== receiptId) return item;
        if (item.status === "queued" || item.status === "running") {
          return {
            ...item,
            status: "succeeded",
            storedSourcesCount: Math.max(item.storedSourcesCount, 2),
            incorporation: { ...item.incorporation, state: "pending" },
          };
        }
        if (item.incorporation.state === "pending") {
          return { ...item, incorporation: { ...item.incorporation, state: "included" } };
        }
        return item;
      }),
    });
  }

  function openReceipt(id: string) {
    setSelectedReceiptId(id);
    setSection("activity");
    if (typeof window !== "undefined") {
      window.history.replaceState(window.history.state, "", `#receipt=${id}`);
    }
  }

  const filteredReceipts = receipts.filter((item) => {
    if (receiptFilter === "report") return item.kind === "report";
    if (receiptFilter === "contribution") return item.kind === "contribution";
    if (receiptFilter === "active") {
      return item.incorporation.state === "collecting" || item.incorporation.state === "pending";
    }
    return true;
  });
  const selectedReceipt = receipts.find((r) => r.receipt_id === selectedReceiptId) ?? null;

  const NAV_SECTIONS: { id: DashboardSection; label: string; count?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "explore", label: "Explore investigations", count: allPublicInvestigations.length },
    { id: "create", label: "Create investigation" },
    { id: "my-investigations", label: "My investigations", count: myInvestigations.length },
    { id: "reviews", label: "Contributions & reviews", count: pendingSuggestionsCount },
    { id: "requests", label: "Open evidence requests", count: openRequestsCount },
    { id: "activity", label: "Activity & receipts", count: receipts.length },
    { id: "notifications", label: "Notifications", count: unreadNotifications },
    { id: "settings", label: "Profile & settings" },
  ];

  return (
    <>
      <header className="citizen-hero">
        <div className="citizen-hero-identity">
          <p className="hosted-kicker">Citizen platform</p>
          <h1>{profile.displayName}</h1>
          <div className="hosted-meta-strip">
            <span>@{profile.handle}</span>
            <span>&middot;</span>
            <span>{profile.email}</span>
            <span>&middot;</span>
            <span>Member since {formatUtc(profile.memberSince)}</span>
          </div>
          <div className="citizen-hero-badges">
            <StatusBadge label="Open citizen account" tone="info" />
            <StatusBadge
              label={profile.emailVerified ? "Email verified" : "Verification pending"}
              tone={profile.emailVerified ? "ok" : "warn"}
            />
            <StatusBadge label="Prototype fixture data" tone="warn" />
          </div>
        </div>
        <div className="citizen-hero-actions">
          <button type="button" className="button-primary" onClick={() => setSection("create")}>
            Create investigation
          </button>
          <Link href="/admin" className="button-secondary">
            Admin view
          </Link>
          <button type="button" className="button-secondary" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>

      {!profile.emailVerified ? (
        <div className="citizen-verify-banner" role="status">
          <div>
            <strong>Verify your email to unlock citizen actions.</strong>
            <p className="hosted-subnote">
              Unverified accounts can explore public investigations, but cannot create investigations, contribute
              evidence, or submit AI suggestion corrections.
            </p>
          </div>
          <button type="button" className="button-primary" onClick={verifyEmailInPrototype}>
            Simulate email verified (prototype)
          </button>
        </div>
      ) : null}

      <div className="hosted-banner-note" role="note">
        <strong>Implemented vs. planned:</strong> Public catalog dossiers and the private receipt incorporation model
        exist on <code>main</code>. Open self-service citizen registration, direct contributions without invitations,
        community AI review, notifications, and profile editing shown here are clearly labeled local prototype fixtures
        coordinated with the revised backend architecture.
      </div>

      <dl className="published-metrics" aria-label="Citizen summary">
        <div>
          <dt>My investigations</dt>
          <dd>{myInvestigations.length}</dd>
        </div>
        <div>
          <dt>AI suggestions to review</dt>
          <dd>{pendingSuggestionsCount}</dd>
        </div>
        <div>
          <dt>Active private receipts</dt>
          <dd>{activeReceiptsCount}</dd>
        </div>
        <div>
          <dt>Unread notifications</dt>
          <dd>{unreadNotifications}</dd>
        </div>
      </dl>

      <div className="platform-shell">
        <nav className="platform-rail" role="tablist" aria-label="Citizen dashboard sections">
          {NAV_SECTIONS.map((item) => (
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
          {section === "overview" ? (
            <div className="citizen-grid-2">
              <section className="hosted-panel citizen-card" aria-labelledby="ov-activity">
                <div className="citizen-card-head">
                  <h2 id="ov-activity">Recent activity</h2>
                  <button type="button" className="button-secondary" onClick={() => setSection("activity")}>
                    All activity &amp; receipts
                  </button>
                </div>
                <ul className="citizen-activity-list">
                  {activity.slice(0, 4).map((item) => (
                    <li key={item.id} className="citizen-activity-item">
                      <div className="citizen-activity-meta">
                        <StatusBadge label={item.statusLabel} tone={item.statusTone} />
                        <time dateTime={item.occurredAt}>{formatUtc(item.occurredAt)}</time>
                      </div>
                      <strong>{item.title}</strong>
                      <p className="hosted-subnote">{item.summary}</p>
                      {item.receiptId ? (
                        <button type="button" className="button-secondary" onClick={() => openReceipt(item.receiptId!)}>
                          Inspect private receipt
                        </button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </section>

              <div className="citizen-stack">
                <section className="hosted-panel citizen-card" aria-labelledby="ov-actions">
                  <div className="citizen-card-head">
                    <h2 id="ov-actions">Citizen actions</h2>
                    <StatusBadge label="Email-verified access" tone="ok" />
                  </div>
                  <p className="hosted-subnote">
                    No invitation code or operator enrollment is needed in the target citizen platform.
                  </p>
                  <div className="workspace-toolbar">
                    <button type="button" className="button-primary" onClick={() => setSection("create")}>
                      Create investigation
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSection("explore")}>
                      Explore public cases
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSection("reviews")}>
                      Review AI suggestions ({pendingSuggestionsCount})
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSection("requests")}>
                      Open evidence requests ({openRequestsCount})
                    </button>
                  </div>
                </section>

                <section className="hosted-panel citizen-card" aria-labelledby="ov-gaps">
                  <div className="citizen-card-head">
                    <h2 id="ov-gaps">Open evidence requests</h2>
                    <button type="button" className="button-secondary" onClick={() => setSection("requests")}>
                      See all ({openRequestsCount})
                    </button>
                  </div>
                  <ul className="published-list">
                    {allRequests
                      .filter((r) => r.gap === "open")
                      .slice(0, 2)
                      .map((req) => (
                        <li key={req.id} className="hosted-panel citizen-card">
                          <div className="citizen-card-head">
                            <StatusBadge label="Gap open" tone="warn" />
                            <StatusBadge
                              label={req.dataOrigin === "catalog" ? "Live catalog" : "Fixture"}
                              tone={req.dataOrigin === "catalog" ? "observed" : "neutral"}
                            />
                          </div>
                          <strong>{req.title}</strong>
                          <p className="hosted-subnote">{req.investigationTitle}</p>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => {
                              setContributingTo(req);
                              setSection("requests");
                            }}
                          >
                            Respond with evidence
                          </button>
                        </li>
                      ))}
                  </ul>
                </section>
              </div>
            </div>
          ) : null}

          {section === "explore" ? (
            <section className="citizen-stack" aria-labelledby="explore-heading">
              <div className="citizen-card-head">
                <h2 id="explore-heading">Explore public investigations</h2>
                <StatusBadge
                  label={catalogInvestigations.length ? "Live catalog + fixtures" : "Fixture directory"}
                  tone={catalogInvestigations.length ? "observed" : "warn"}
                />
              </div>
              <div className="citizen-filter-bar">
                <input
                  type="search"
                  className="text-input"
                  aria-label="Search public investigations"
                  placeholder="Search by title, question, or handle..."
                  value={exploreQuery}
                  onChange={(event) => setExploreQuery(event.target.value)}
                />
              </div>
              <ul className="published-list">
                {filteredExplore.map((inv) => {
                  const following = followedSlugs.includes(inv.slug);
                  return (
                    <li key={inv.id} className="hosted-panel citizen-card published-entry">
                      <div className="citizen-card-head">
                        <div className="citizen-hero-badges">
                          <StatusBadge
                            label={inv.dataOrigin === "catalog" ? "Live catalog" : "Citizen fixture"}
                            tone={inv.dataOrigin === "catalog" ? "observed" : "neutral"}
                          />
                          <StatusBadge label={`V${inv.versionNumber}`} tone="info" />
                          {inv.work === "synthetic" ? <StatusBadge label="Synthetic" tone="inferred" /> : null}
                        </div>
                        <time dateTime={inv.updatedAt}>{formatUtc(inv.updatedAt)}</time>
                      </div>
                      <h3>{inv.title}</h3>
                      <p className="hosted-subnote">{inv.question}</p>
                      <div className="hosted-meta-strip">
                        <span>Started by @{inv.authorHandle}</span>
                        <span>&middot;</span>
                        <span>{inv.sourceCount} stored sources</span>
                        <span>&middot;</span>
                        <span>{inv.openGapCount} open gaps</span>
                        <span>&middot;</span>
                        <span>{inv.aiSuggestionsPending} AI suggestions pending review</span>
                      </div>
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className={following ? "button-secondary" : "button-primary"}
                          onClick={() => toggleFollow(inv.slug)}
                        >
                          {following ? "Following" : "Follow investigation"}
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => setSection("requests")}
                        >
                          Contribute evidence
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => setSection("reviews")}
                        >
                          Review AI suggestions
                        </button>
                        {inv.dataOrigin === "catalog" ? (
                          <Link href={`/cases/${inv.slug}`} className="button-secondary">
                            Open dossier
                          </Link>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}

          {section === "create" ? (
            <section className="hosted-panel citizen-card" aria-labelledby="create-heading">
              <div className="citizen-card-head">
                <h2 id="create-heading">Create a public investigation</h2>
                <StatusBadge label="Prototype submission" tone="warn" />
              </div>
              <p className="hosted-subnote">
                Start a bounded collection from a verifiable public URL. Civiscope stores the starting source, gathers
                related public material within the source policy, and keeps observed links separate from AI suggestions.
              </p>
              <form className="auth-form" onSubmit={handleCreateInvestigation}>
                <div className="field-group">
                  <label className="field-label" htmlFor="create-title">
                    Investigation title
                  </label>
                  <input
                    id="create-title"
                    type="text"
                    className="text-input"
                    placeholder="e.g. Regional transit fare consultation timeline"
                    maxLength={120}
                    required
                    disabled={!profile.emailVerified}
                    value={newTitle}
                    onChange={(event) => setNewTitle(event.target.value)}
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="create-question">
                    Verification question
                  </label>
                  <input
                    id="create-question"
                    type="text"
                    className="text-input"
                    placeholder="What specific source link, date, or claim should this dossier examine?"
                    maxLength={200}
                    disabled={!profile.emailVerified}
                    value={newQuestion}
                    onChange={(event) => setNewQuestion(event.target.value)}
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="create-collection">
                    Source collection policy
                  </label>
                  <select
                    id="create-collection"
                    className="text-input"
                    disabled={!profile.emailVerified}
                    value={newCollection}
                    onChange={(event) => setNewCollection(event.target.value)}
                  >
                    {CITIZEN_COLLECTIONS.map((col) => (
                      <option key={col.collection_id} value={col.collection_id}>
                        {col.label} {col.work === "synthetic" ? "(synthetic)" : ""}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="create-url">
                    Starting public source URL
                  </label>
                  <input
                    id="create-url"
                    type="url"
                    className="text-input"
                    placeholder={
                      CITIZEN_COLLECTIONS.find((c) => c.collection_id === newCollection)?.exampleUrl ?? "https://..."
                    }
                    maxLength={2048}
                    required
                    disabled={!profile.emailVerified}
                    value={newUrl}
                    onChange={(event) => setNewUrl(event.target.value)}
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="create-note">
                    Private receipt note <span className="optional">(optional)</span>
                  </label>
                  <textarea
                    id="create-note"
                    className="textarea-input"
                    rows={3}
                    maxLength={2000}
                    placeholder="Notes stay on your private receipt and are never published as evidence."
                    disabled={!profile.emailVerified}
                    value={newNote}
                    onChange={(event) => setNewNote(event.target.value)}
                  />
                </div>
                {createError ? (
                  <p role="alert" className="form-alert">
                    {createError}
                  </p>
                ) : null}
                {createStatus ? (
                  <p role="status" className="hosted-subnote">
                    {createStatus}
                  </p>
                ) : null}
                <div className="workspace-toolbar">
                  <button type="submit" className="button-primary" disabled={!profile.emailVerified}>
                    Start investigation (prototype)
                  </button>
                  <button type="button" className="button-secondary" onClick={() => setSection("my-investigations")}>
                    View my investigations
                  </button>
                </div>
              </form>
            </section>
          ) : null}

          {section === "my-investigations" ? (
            <section className="citizen-stack" aria-labelledby="my-inv-heading">
              <div className="citizen-card-head">
                <h2 id="my-inv-heading">My investigations &amp; followed dossiers</h2>
                <button type="button" className="button-primary" onClick={() => setSection("create")}>
                  New investigation
                </button>
              </div>
              {myInvestigations.length ? (
                <ul className="published-list">
                  {myInvestigations.map((inv) => (
                    <li key={inv.id} className="hosted-panel citizen-card">
                      <div className="citizen-card-head">
                        <div className="citizen-hero-badges">
                          <StatusBadge label="Created by you" tone="ok" />
                          <StatusBadge label={`V${inv.versionNumber}`} tone="info" />
                          {inv.work === "synthetic" ? <StatusBadge label="Synthetic" tone="inferred" /> : null}
                        </div>
                        <time dateTime={inv.updatedAt}>{formatUtc(inv.updatedAt)}</time>
                      </div>
                      <h3>{inv.title}</h3>
                      <p className="hosted-subnote">{inv.question}</p>
                      <div className="hosted-meta-strip">
                        <span>{inv.sourceCount} stored sources</span>
                        <span>&middot;</span>
                        <span>{inv.openGapCount} open evidence requests</span>
                      </div>
                      <div className="workspace-toolbar">
                        <button type="button" className="button-secondary" onClick={() => setSection("activity")}>
                          Check private receipts
                        </button>
                        <button type="button" className="button-secondary" onClick={() => setSection("requests")}>
                          View open requests
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <StatePanel
                  kind="empty"
                  title="No investigations created yet"
                  description="Create your first public investigation from a verifiable URL."
                />
              )}

              <section className="hosted-panel citizen-card">
                <div className="citizen-card-head">
                  <h3>Followed investigations ({followedSlugs.length})</h3>
                  <StatusBadge label="Aligned with /me/follows" tone="observed" />
                </div>
                {followedSlugs.length ? (
                  <ul className="published-list">
                    {allPublicInvestigations
                      .filter((inv) => followedSlugs.includes(inv.slug))
                      .map((inv) => (
                        <li key={inv.slug} className="hosted-panel citizen-card">
                          <div className="citizen-card-head">
                            <strong>{inv.title}</strong>
                            <button
                              type="button"
                              className="button-secondary"
                              onClick={() => toggleFollow(inv.slug)}
                            >
                              Unfollow
                            </button>
                          </div>
                          <p className="hosted-subnote">
                            V{inv.versionNumber} &middot; {inv.openGapCount} open gaps &middot; {inv.aiSuggestionsPending}{" "}
                            AI suggestions pending
                          </p>
                        </li>
                      ))}
                  </ul>
                ) : (
                  <p className="hosted-subnote">You are not following any investigations yet.</p>
                )}
              </section>
            </section>
          ) : null}

          {section === "reviews" ? (
            <section className="citizen-stack" aria-labelledby="reviews-heading">
              <div className="citizen-card-head">
                <h2 id="reviews-heading">Contributions &amp; AI suggestion reviews</h2>
                <StatusBadge label="Self-review guard enforced" tone="observed" />
              </div>
              <p className="hosted-subnote">
                Verified citizens can review <code>machine_inferred</code> suggestions and submit reasoned corrections
                (rejecting spurious links). Server-side self-review checks prevent reviewing relationships affected by
                your own submitted sources.
              </p>
              {reviewFeedback ? (
                <p role="alert" className="form-alert">
                  {reviewFeedback}
                </p>
              ) : null}
              <ul className="published-list">
                {aiSuggestions.map((item) => (
                  <li key={item.id} className="hosted-panel citizen-card">
                    <div className="citizen-card-head">
                      <div className="citizen-hero-badges">
                        <StatusBadge label="Machine suggestion" tone="inferred" />
                        <StatusBadge label={item.relationshipKind.replace("_", " ")} tone="neutral" />
                        <StatusBadge
                          label={
                            item.status === "pending"
                              ? "Pending review"
                              : item.status === "rejected"
                                ? "Correction recorded"
                                : "Marked helpful"
                          }
                          tone={item.status === "pending" ? "warn" : item.status === "rejected" ? "danger" : "ok"}
                        />
                      </div>
                      <code>V{item.versionSequence}</code>
                    </div>
                    <h3>{item.investigationTitle}</h3>
                    <p className="hosted-subnote">
                      <strong>Sources compared:</strong> {item.fromSourceTitle} &harr; {item.toSourceTitle}
                    </p>
                    <p>{item.excerpt}</p>
                    <p className="hosted-subnote">
                      <strong>Method:</strong> <code>{item.method}</code>
                    </p>

                    {item.canReviewSelfConflict ? (
                      <div className="hosted-banner-note" role="note">
                        <strong>Self-review blocked:</strong> You contributed one of the affected inputs in this
                        relationship. An independent citizen must review or reject it.
                      </div>
                    ) : item.status === "pending" ? (
                      <div className="auth-form">
                        <div className="field-group">
                          <label className="field-label" htmlFor={`reason-${item.id}`}>
                            Correction rationale <span className="optional">(required to reject)</span>
                          </label>
                          <textarea
                            id={`reason-${item.id}`}
                            className="textarea-input"
                            rows={2}
                            maxLength={2000}
                            placeholder="Explain why the cited passages do or do not support this machine suggestion..."
                            disabled={!profile.emailVerified}
                            value={reviewReasons[item.id] ?? ""}
                            onChange={(event) =>
                              setReviewReasons((prev) => ({ ...prev, [item.id]: event.target.value }))
                            }
                          />
                        </div>
                        <div className="workspace-toolbar">
                          <button
                            type="button"
                            className="button-primary"
                            disabled={!profile.emailVerified}
                            onClick={() => submitCorrection(item.id, "rejected")}
                          >
                            Submit rejection correction
                          </button>
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={!profile.emailVerified}
                            onClick={() => submitCorrection(item.id, "confirmed_useful")}
                          >
                            Keep as machine suggestion
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p className="hosted-subnote">
                        <strong>Recorded note:</strong> {item.reviewerNote}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "requests" ? (
            <section className="citizen-stack" aria-labelledby="requests-discovery-heading">
              <div className="citizen-card-head">
                <h2 id="requests-discovery-heading">Open evidence requests</h2>
                <StatusBadge
                  label={catalogRequests.length > 0 ? "Live catalog + fixtures" : "Fixture directory"}
                  tone={catalogRequests.length > 0 ? "observed" : "warn"}
                />
              </div>
              <p className="hosted-subnote">
                Verified citizens can respond directly to open evidence requests with verifiable public URLs (replacing
                the earlier invitation-only flow in the target platform).
              </p>

              <div className="citizen-filter-bar">
                <input
                  type="search"
                  className="text-input"
                  aria-label="Search evidence requests"
                  placeholder="Filter by topic, dossier title, or gap..."
                  value={requestQuery}
                  onChange={(event) => setRequestQuery(event.target.value)}
                />
                {(
                  [
                    ["open", "Open gaps"],
                    ["all", "All"],
                    ["resolved", "Resolved"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className="citizen-pill-btn"
                    aria-pressed={requestFilter === value}
                    onClick={() => setRequestFilter(value)}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {contributingTo ? (
                <section
                  className="hosted-panel citizen-card citizen-receipt-inspector"
                  aria-label="Respond to evidence request"
                >
                  <div className="citizen-card-head">
                    <h3>Respond with evidence &middot; {contributingTo.title}</h3>
                    <StatusBadge label="Direct citizen contribution (planned)" tone="warn" />
                  </div>
                  <form className="auth-form" onSubmit={handleContributionSubmit}>
                    <div className="field-group">
                      <label className="field-label" htmlFor="contrib-url">
                        Public source URL
                      </label>
                      <input
                        id="contrib-url"
                        type="url"
                        className="text-input"
                        placeholder="https://www.gov.uk/government/news/..."
                        required
                        value={contribUrl}
                        onChange={(event) => setContribUrl(event.target.value)}
                      />
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="contrib-note">
                        Private context note <span className="optional">(optional)</span>
                      </label>
                      <textarea
                        id="contrib-note"
                        className="textarea-input"
                        rows={2}
                        maxLength={2000}
                        value={contribNote}
                        onChange={(event) => setContribNote(event.target.value)}
                      />
                    </div>
                    {contribError ? (
                      <p role="alert" className="form-alert">
                        {contribError}
                      </p>
                    ) : null}
                    <div className="workspace-toolbar">
                      <button type="submit" className="button-primary">
                        Submit evidence (prototype)
                      </button>
                      <button
                        type="button"
                        className="button-secondary"
                        onClick={() => setContributingTo(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                </section>
              ) : null}

              <div className="published-list">
                {filteredRequests.map((req) => (
                  <EvidenceRequestCard
                    key={req.id}
                    title={req.title}
                    gap={req.gap}
                    kind={req.kind}
                    requestId={req.id}
                  >
                    <div className="citizen-hero-badges">
                      <StatusBadge
                        label={req.dataOrigin === "catalog" ? "Live catalog" : "Fixture"}
                        tone={req.dataOrigin === "catalog" ? "observed" : "neutral"}
                      />
                      <StatusBadge
                        label={req.work === "synthetic" ? "Synthetic dossier" : collectionLabel(req.collectionId)}
                        tone={req.work === "synthetic" ? "inferred" : "info"}
                      />
                      {req.publicRef ? <code>{req.publicRef}</code> : null}
                    </div>
                    <p className="hosted-subnote">
                      <strong>Dossier:</strong> {req.investigationTitle}
                    </p>
                    <p>{req.whyNeeded}</p>
                    <div className="workspace-toolbar">
                      {req.gap === "open" ? (
                        <button
                          type="button"
                          className="button-primary"
                          onClick={() => setContributingTo(req)}
                        >
                          Respond with evidence
                        </button>
                      ) : null}
                      {req.investigationSlug ? (
                        <Link href={`/cases/${req.investigationSlug}`} className="button-secondary">
                          Open dossier
                        </Link>
                      ) : null}
                    </div>
                  </EvidenceRequestCard>
                ))}
              </div>
            </section>
          ) : null}

          {section === "activity" ? (
            <section className="citizen-stack" aria-labelledby="activity-receipts-heading">
              <div className="citizen-card-head">
                <h2 id="activity-receipts-heading">Activity &amp; private receipts</h2>
                <div className="citizen-filter-bar" role="group" aria-label="Filter receipts">
                  {(
                    [
                      ["all", "All"],
                      ["report", "Reports"],
                      ["contribution", "Contributions"],
                      ["active", "In progress"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      className="citizen-pill-btn"
                      aria-pressed={receiptFilter === value}
                      onClick={() => setReceiptFilter(value)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="citizen-grid-2">
                <div className="citizen-stack">
                  {filteredReceipts.length ? (
                    <ul className="published-list">
                      {filteredReceipts.map((item) => (
                        <li key={item.receipt_id} className="hosted-panel citizen-card">
                          <div className="citizen-card-head">
                            <div className="citizen-hero-badges">
                              <StatusBadge {...JOB_STATUS_LABEL[item.status]} />
                              <StatusBadge
                                label={item.kind === "report" ? "Report" : "Contribution"}
                                tone="neutral"
                              />
                              {item.work === "synthetic" ? <StatusBadge label="Synthetic" tone="inferred" /> : null}
                            </div>
                            <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time>
                          </div>
                          <h3>{item.investigationTitle}</h3>
                          <p className="hosted-subnote">
                            {collectionLabel(item.collection_id)} &middot; {INCORPORATION_COPY[item.incorporation.state]}
                          </p>
                          <button
                            type="button"
                            className="button-secondary"
                            aria-pressed={selectedReceiptId === item.receipt_id}
                            onClick={() => openReceipt(item.receipt_id)}
                          >
                            {selectedReceiptId === item.receipt_id ? "Inspecting receipt" : "Open private receipt"}
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <StatePanel
                      kind="empty"
                      title="No receipts match this filter"
                      description="Create an investigation or contribute evidence to receive a private receipt."
                    />
                  )}
                </div>

                <div>
                  {selectedReceipt ? (
                    <section
                      className="hosted-panel citizen-card citizen-receipt-inspector"
                      aria-label="Private receipt detail"
                    >
                      <div className="citizen-card-head">
                        <h3>Private receipt detail</h3>
                        <StatusBadge label="Owner-only projection" tone="observed" />
                      </div>
                      <dl className="citizen-kv">
                        <div>
                          <dt>Receipt ID</dt>
                          <dd>
                            <code>{selectedReceipt.receipt_id}</code>
                          </dd>
                        </div>
                        <div>
                          <dt>Collection status</dt>
                          <dd>{JOB_STATUS_LABEL[selectedReceipt.status].label}</dd>
                        </div>
                        <div>
                          <dt>Incorporation state</dt>
                          <dd>{selectedReceipt.incorporation.state}</dd>
                        </div>
                        <div>
                          <dt>Stored sources</dt>
                          <dd>{selectedReceipt.storedSourcesCount}</dd>
                        </div>
                      </dl>
                      <div>
                        <strong>Submitted URL</strong>
                        <p className="hosted-subnote">
                          <code>{selectedReceipt.submittedUrl}</code>
                        </p>
                      </div>
                      {selectedReceipt.note ? (
                        <div>
                          <strong>Private note</strong>
                          <p className="hosted-subnote">{selectedReceipt.note}</p>
                        </div>
                      ) : null}
                      <p className="hosted-subnote">
                        Collecting or including a source does not verify the claim or resolve an evidence request.
                      </p>
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => refreshReceiptPrototype(selectedReceipt.receipt_id)}
                        >
                          Refresh receipt status
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => setSelectedReceiptId(null)}
                        >
                          Close
                        </button>
                      </div>
                    </section>
                  ) : (
                    <StatePanel
                      kind="empty"
                      title="Select a private receipt"
                      description="Pick any submission on the left to inspect collection and incorporation status."
                    />
                  )}
                </div>
              </div>
            </section>
          ) : null}

          {section === "notifications" ? (
            <section className="hosted-panel citizen-card" aria-labelledby="notifications-center-heading">
              <div className="citizen-card-head">
                <div>
                  <h2 id="notifications-center-heading">Notifications</h2>
                  <p className="hosted-subnote">
                    {unreadNotifications} unread &middot; Planned backend feature (fixture feed)
                  </p>
                </div>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={unreadNotifications === 0}
                  onClick={() =>
                    updateSession({
                      ...session,
                      notifications: notifications.map((n) => ({ ...n, read: true })),
                    })
                  }
                >
                  Mark all as read
                </button>
              </div>
              <ul className="citizen-activity-list">
                {notifications.map((notif) => (
                  <li key={notif.id} className="citizen-activity-item">
                    <div className="citizen-activity-meta">
                      <StatusBadge label={notif.read ? "Read" : "Unread"} tone={notif.read ? "neutral" : "info"} />
                      <time dateTime={notif.occurredAt}>{formatUtc(notif.occurredAt)}</time>
                    </div>
                    <strong>{notif.title}</strong>
                    <p className="hosted-subnote">{notif.body}</p>
                    <div className="workspace-toolbar">
                      {!notif.read ? (
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() =>
                            updateSession({
                              ...session,
                              notifications: notifications.map((n) =>
                                n.id === notif.id ? { ...n, read: true } : n,
                              ),
                            })
                          }
                        >
                          Mark read
                        </button>
                      ) : null}
                      {notif.receiptId ? (
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => openReceipt(notif.receiptId!)}
                        >
                          Open receipt
                        </button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {section === "settings" ? (
            <div className="citizen-grid-2">
              <div className="citizen-stack">
                <section className="hosted-panel citizen-card" aria-labelledby="profile-settings-heading">
                  <div className="citizen-card-head">
                    <h2 id="profile-settings-heading">Profile &amp; locale</h2>
                    <StatusBadge label="Aligned with PUT /me/profile" tone="observed" />
                  </div>
                  <form
                    className="auth-form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      const data = new FormData(event.currentTarget);
                      const nextName = String(data.get("displayName") ?? "").trim();
                      const nextLocale = (String(data.get("locale") ?? "en") === "fr" ? "fr" : "en") as CitizenLocale;
                      const nextLocality = String(data.get("locality") ?? "").trim();
                      if (!nextName) return;
                      updateSession({
                        ...session,
                        profile: {
                          ...profile,
                          displayName: nextName,
                          locale: nextLocale,
                          locality: nextLocality || "Not specified",
                        },
                      });
                      setSettingsSaved("Profile saved in local prototype session.");
                    }}
                  >
                    <div className="field-group">
                      <label className="field-label" htmlFor="set-name">
                        Private display name (max 40 chars, no @ or URL)
                      </label>
                      <input
                        id="set-name"
                        name="displayName"
                        type="text"
                        className="text-input"
                        defaultValue={profile.displayName}
                        maxLength={40}
                        required
                      />
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="set-locale">
                        Preferred language
                      </label>
                      <select
                        id="set-locale"
                        name="locale"
                        className="text-input"
                        defaultValue={profile.locale}
                      >
                        <option value="en">English (en)</option>
                        <option value="fr">Français (fr)</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="set-locality">
                        Locality <span className="optional">(optional)</span>
                      </label>
                      <input
                        id="set-locality"
                        name="locality"
                        type="text"
                        className="text-input"
                        defaultValue={profile.locality}
                        maxLength={80}
                      />
                    </div>
                    <button type="submit" className="button-primary">
                      Save profile
                    </button>
                    {settingsSaved ? (
                      <p role="status" className="hosted-subnote">
                        {settingsSaved}
                      </p>
                    ) : null}
                  </form>
                </section>

                <section className="hosted-panel citizen-card" aria-labelledby="notif-prefs-heading">
                  <div className="citizen-card-head">
                    <h2 id="notif-prefs-heading">Notification preferences</h2>
                    <StatusBadge label="Planned" tone="neutral" />
                  </div>
                  <div className="citizen-toggle-list">
                    {(
                      [
                        ["receiptUpdates", "Private receipt updates", "Collection finished or incorporated."],
                        ["evidenceRequests", "Open evidence requests", "New gaps on followed investigations."],
                        ["versionPublications", "Dossier version releases", "New published versions."],
                        ["correctionOutcomes", "Correction & dispute outcomes", "Status changes on your reviews."],
                      ] as const
                    ).map(([key, title, desc]) => (
                      <label key={key} className="citizen-toggle-item">
                        <div>
                          <strong>{title}</strong>
                          <p className="hosted-subnote">{desc}</p>
                        </div>
                        <input
                          type="checkbox"
                          checked={profile.notifications[key]}
                          onChange={(event) =>
                            updateSession({
                              ...session,
                              profile: {
                                ...profile,
                                notifications: { ...profile.notifications, [key]: event.target.checked },
                              },
                            })
                          }
                        />
                      </label>
                    ))}
                  </div>
                </section>
              </div>

              <div className="citizen-stack">
                <section className="hosted-panel citizen-card" aria-labelledby="sec-controls-heading">
                  <div className="citizen-card-head">
                    <h2 id="sec-controls-heading">Sessions &amp; account lifecycle</h2>
                    <StatusBadge label="C's /me contract" tone="observed" />
                  </div>
                  <dl className="citizen-kv">
                    <div>
                      <dt>Email</dt>
                      <dd>{profile.email}</dd>
                    </div>
                    <div>
                      <dt>Sign-in methods</dt>
                      <dd>{profile.authProviders.join(", ")}</dd>
                    </div>
                    <div>
                      <dt>Terms accepted</dt>
                      <dd>
                        <code>{profile.termsVersion}</code>
                      </dd>
                    </div>
                    <div>
                      <dt>Account tier</dt>
                      <dd>Citizen (verified)</dd>
                    </div>
                  </dl>
                  <div className="workspace-toolbar">
                    <Link href="/recover" className="button-secondary">
                      Reset password
                    </Link>
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() =>
                        setSecurityNotice(
                          "Prototype: POST /me/sessions/revoke advances tokens_valid_after and forces fresh sign-in everywhere.",
                        )
                      }
                    >
                      Sign out everywhere
                    </button>
                  </div>
                  {securityNotice ? (
                    <p role="status" className="hosted-subnote">
                      {securityNotice}
                    </p>
                  ) : null}

                  <div className="auth-fixture-box">
                    <strong>Close citizen account (<code>POST /me/close</code>)</strong>
                    <p>
                      Retires your binding and deletes your private profile and follows. Past accepted reports stay
                      attributed to your opaque principal ID for audit integrity. Type <code>close</code> to preview.
                    </p>
                    <div className="citizen-filter-bar">
                      <input
                        type="text"
                        className="text-input"
                        aria-label="Type close to confirm account closure"
                        placeholder="Type close"
                        value={closeConfirm}
                        onChange={(event) => setCloseConfirm(event.target.value)}
                      />
                      <button
                        type="button"
                        className="button-secondary"
                        disabled={closeConfirm.trim().toLowerCase() !== "close"}
                        onClick={() => {
                          setCloseConfirm("");
                          signOut();
                        }}
                      >
                        Close account (prototype)
                      </button>
                    </div>
                  </div>
                </section>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </>
  );
}
