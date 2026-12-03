"use client";

import { useState, type FormEvent } from "react";

import {
  LiveGoogleSignInButton,
  type LiveFirebaseClientConfig,
} from "@/components/live-google-auth";
import { LiveInviteForm } from "@/components/live-invite-form";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import {
  formatEpochSeconds,
  visibilityMeta,
  type LiveVisibility,
  type MyLiveContribution,
  type MyLiveInvestigation,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";

const CONTRIB_OUTCOME_TONE: Record<string, BadgeTone> = {
  incorporated: "ok",
  in_progress: "info",
  running: "info",
  failed: "danger",
  cancelled: "warn",
};

export function LiveAuthPromptCard({
  title,
  description,
  firebaseAuth,
  requestedJob,
  version,
  initialInvalidInvite = false,
  onSignedIn,
}: {
  title: string;
  description: string;
  firebaseAuth: LiveFirebaseClientConfig | null;
  requestedJob: string | null;
  version: number | null;
  initialInvalidInvite?: boolean;
  onSignedIn: (actor: string) => void;
}) {
  const [authError, setAuthError] = useState("");

  return (
    <section className="live-panel live-auth-card" aria-label={title} data-section="live-auth-prompt">
      <h2>{title}</h2>
      <p className="live-subnote">{description}</p>
      {authError ? (
        <p role="alert" className="live-alert">
          {authError}
        </p>
      ) : null}
      <div className="live-badge-row">
        {firebaseAuth ? (
          <LiveGoogleSignInButton
            config={firebaseAuth}
            onSignedIn={(actor) => {
              setAuthError("");
              onSignedIn(actor);
            }}
            onError={setAuthError}
          />
        ) : null}
      </div>
      <details className="live-diagnostics-disclosure" open={initialInvalidInvite || !firebaseAuth}>
        <summary>Have an invitation code instead?</summary>
        <LiveInviteForm
          requestedJob={requestedJob}
          version={version}
          initialInvalid={initialInvalidInvite}
        />
      </details>
    </section>
  );
}

export function LiveDirectoryPanel({
  items,
  loading,
  error,
  openOnly,
  search,
  onToggleOpenOnly,
  onChangeSearch,
  onRefresh,
  onOpenInvestigation,
  onContributeInvestigation,
  onStartNew,
}: {
  items: PublicLiveInvestigation[];
  loading: boolean;
  error: string;
  openOnly: boolean;
  search: string;
  onToggleOpenOnly: (next: boolean) => void;
  onChangeSearch: (value: string) => void;
  onRefresh: () => void;
  onOpenInvestigation: (jobId: string, version: number | null) => void;
  onContributeInvestigation: (jobId: string, version: number | null) => void;
  onStartNew: () => void;
}) {
  const q = search.trim().toLowerCase();
  const filtered = q
    ? items.filter((item) =>
        `${item.title} ${item.question ?? ""} ${item.publisher} ${item.seedUrl}`
          .toLowerCase()
          .includes(q)
      )
    : items;

  return (
    <section className="live-panel" aria-label="Public investigations directory" data-section="live-public-directory">
      <div className="live-panel-head">
        <div>
          <h2>Public investigations</h2>
          <p className="field-hint">
            Published public-web investigations sorted by most recently updated. Anyone can read; signed-in citizens can contribute to open investigations.
          </p>
        </div>
        <div className="live-badge-row">
          <button type="button" className="live-btn live-btn--primary" onClick={onStartNew}>
            Start investigation
          </button>
          <button type="button" className="live-btn live-btn--secondary" onClick={onRefresh} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        </div>
      </div>

      <div className="live-directory-controls">
        <div className="live-badge-row" role="group" aria-label="Directory filter">
          <button
            type="button"
            className={!openOnly ? "live-btn live-btn--primary" : "live-btn live-btn--secondary"}
            aria-pressed={!openOnly}
            onClick={() => onToggleOpenOnly(false)}
          >
            All published
          </button>
          <button
            type="button"
            className={openOnly ? "live-btn live-btn--primary" : "live-btn live-btn--secondary"}
            aria-pressed={openOnly}
            onClick={() => onToggleOpenOnly(true)}
          >
            Needs evidence
          </button>
        </div>
        <div className="live-directory-search">
          <label htmlFor="live-directory-search" className="sr-only">
            Search public investigations
          </label>
          <input
            id="live-directory-search"
            type="search"
            className="live-input"
            value={search}
            onChange={(event) => onChangeSearch(event.target.value)}
            placeholder="Search by topic, title, or publisher…"
          />
        </div>
      </div>

      {error ? (
        <p role="alert" className="live-alert">
          {error}
        </p>
      ) : null}

      {loading && items.length === 0 ? (
        <p className="field-hint">Loading public investigations…</p>
      ) : filtered.length === 0 ? (
        <div className="live-empty-box" data-section="live-directory-empty">
          <h3>{openOnly ? "No public investigations currently need evidence" : "No public investigations published yet"}</h3>
          <p className="field-hint">
            {q
              ? `No published investigations matched “${search.trim()}”.`
              : openOnly
                ? "Switch to All published to browse read-only investigations, or start a new public investigation."
                : "Investigations start private by default and appear here once an author explicitly publishes them."}
          </p>
          <div className="live-badge-row">
            {openOnly || q ? (
              <button
                type="button"
                className="live-btn live-btn--secondary"
                onClick={() => {
                  onToggleOpenOnly(false);
                  onChangeSearch("");
                }}
              >
                Show all published
              </button>
            ) : null}
            <button type="button" className="live-btn live-btn--primary" onClick={onStartNew}>
              Start investigation
            </button>
          </div>
        </div>
      ) : (
        <ul className="live-directory-grid">
          {filtered.map((item) => {
            const vis = visibilityMeta(item.visibility);
            return (
              <li key={item.id} className="live-directory-card" data-investigation-id={item.id}>
                <div className="live-badge-row">
                  <StatusBadge label={vis.shortLabel} tone={vis.tone} />
                  {item.openRequestCount > 0 ? (
                    <StatusBadge
                      label={`${item.openRequestCount} open ${item.openRequestCount === 1 ? "request" : "requests"}`}
                      tone="warn"
                    />
                  ) : (
                    <StatusBadge label="No open requests" tone="neutral" />
                  )}
                  {item.latestVersion ? (
                    <StatusBadge label={`V${item.latestVersion}`} tone="neutral" />
                  ) : null}
                </div>
                <h3>{item.title}</h3>
                {item.question ? <p className="live-subnote">{item.question}</p> : null}
                <p className="field-hint">
                  <code>{item.publisher}</code>
                  {" · "}
                  {item.storedArticles} {item.storedArticles === 1 ? "stored page" : "stored pages"}
                  {item.updatedAt ? ` · Updated ${formatEpochSeconds(item.updatedAt)}` : ""}
                </p>
                <div className="live-badge-row">
                  <button
                    type="button"
                    className="live-btn live-btn--secondary"
                    onClick={() => onOpenInvestigation(item.id, item.latestVersion)}
                  >
                    Open investigation
                  </button>
                  {item.visibility === "public_open" && item.openRequestCount > 0 ? (
                    <button
                      type="button"
                      className="live-btn live-btn--primary"
                      onClick={() => onContributeInvestigation(item.id, item.latestVersion)}
                    >
                      Contribute evidence
                    </button>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function LivePortalPanel({
  participant,
  investigations,
  contributions,
  loading,
  error,
  firebaseAuth,
  onSignedIn,
  onRefresh,
  onOpenInvestigation,
  onStartNew,
}: {
  participant: string | null;
  investigations: MyLiveInvestigation[];
  contributions: MyLiveContribution[];
  loading: boolean;
  error: string;
  firebaseAuth: LiveFirebaseClientConfig | null;
  onSignedIn: (actor: string) => void;
  onRefresh: () => void;
  onOpenInvestigation: (jobId: string, version: number | null) => void;
  onStartNew: () => void;
}) {
  const [tab, setTab] = useState<"investigations" | "contributions">("investigations");

  if (!participant) {
    return (
      <LiveAuthPromptCard
        title="Sign in to open your Citizen Portal"
        description="View investigations you started or contributed to, track submitted primary sources and outcomes, and manage visibility for your own investigations."
        firebaseAuth={firebaseAuth}
        requestedJob={null}
        version={null}
        onSignedIn={onSignedIn}
      />
    );
  }

  return (
    <section className="live-panel" aria-label="Citizen Portal" data-section="live-citizen-portal">
      <div className="live-panel-head">
        <div>
          <h2>Citizen Portal</h2>
          <p className="field-hint">
            Your investigations, submitted sources, outcomes, and version updates.
          </p>
        </div>
        <div className="live-badge-row">
          <button type="button" className="live-btn live-btn--primary" onClick={onStartNew}>
            Start investigation
          </button>
          <button type="button" className="live-btn live-btn--secondary" onClick={onRefresh} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        </div>
      </div>

      <div className="live-badge-row" role="tablist" aria-label="Citizen Portal sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "investigations"}
          className={tab === "investigations" ? "live-btn live-btn--primary" : "live-btn live-btn--secondary"}
          onClick={() => setTab("investigations")}
        >
          My investigations ({investigations.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "contributions"}
          className={tab === "contributions" ? "live-btn live-btn--primary" : "live-btn live-btn--secondary"}
          onClick={() => setTab("contributions")}
        >
          My contributions ({contributions.length})
        </button>
      </div>

      {error ? (
        <p role="alert" className="live-alert">
          {error}
        </p>
      ) : null}

      {tab === "investigations" ? (
        investigations.length === 0 ? (
          <div className="live-empty-box">
            <h3>No investigations in your portal yet</h3>
            <p className="field-hint">
              Start a new public-web investigation or contribute a primary source to an open public investigation.
            </p>
            <button type="button" className="live-btn live-btn--primary" onClick={onStartNew}>
              Start investigation
            </button>
          </div>
        ) : (
          <ul className="live-directory-grid">
            {investigations.map((item) => {
              const vis = visibilityMeta(item.visibility);
              return (
                <li key={item.id} className="live-directory-card" data-portal-investigation={item.id}>
                  <div className="live-badge-row">
                    <StatusBadge
                      label={item.role === "owner" ? "Started by you" : "Contributed"}
                      tone={item.role === "owner" ? "ok" : "info"}
                    />
                    <StatusBadge label={vis.shortLabel} tone={vis.tone} />
                    {item.openRequestCount > 0 ? (
                      <StatusBadge
                        label={`${item.openRequestCount} open ${item.openRequestCount === 1 ? "request" : "requests"}`}
                        tone="warn"
                      />
                    ) : null}
                  </div>
                  <h3>{item.title}</h3>
                  {item.question ? <p className="live-subnote">{item.question}</p> : null}
                  <p className="field-hint">
                    <code>{item.publisher}</code>
                    {item.latestVersion ? ` · V${item.latestVersion}` : ""}
                    {item.updatedAt ? ` · Updated ${formatEpochSeconds(item.updatedAt)}` : ""}
                  </p>
                  <div className="live-badge-row">
                    <button
                      type="button"
                      className="live-btn live-btn--secondary"
                      onClick={() => onOpenInvestigation(item.id, item.latestVersion)}
                    >
                      Open investigation
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )
      ) : contributions.length === 0 ? (
        <div className="live-empty-box">
          <h3>No contributions recorded yet</h3>
          <p className="field-hint">
            When you submit a primary source to an open evidence request, its status and resulting version will appear here.
          </p>
        </div>
      ) : (
        <ul className="live-list">
          {contributions.map((item, index) => (
            <li
              key={`${item.jobId}-${item.submittedAt ?? index}`}
              className="live-directory-card"
              data-portal-contribution={item.jobId}
            >
              <div className="live-panel-head">
                <div className="live-badge-row">
                  <StatusBadge
                    label={item.outcome.replaceAll("_", " ")}
                    tone={CONTRIB_OUTCOME_TONE[item.outcome] ?? "neutral"}
                  />
                  {item.version ? <StatusBadge label={`Result: V${item.version}`} tone="info" /> : null}
                  {item.evidenceRequestId ? (
                    <StatusBadge label={`Request ${item.evidenceRequestId.slice(0, 12)}`} tone="neutral" />
                  ) : null}
                </div>
                {item.submittedAt ? (
                  <span className="field-hint">{formatEpochSeconds(item.submittedAt)}</span>
                ) : null}
              </div>
              <p className="live-subnote">
                Submitted source:{" "}
                <a href={item.submittedUrl} target="_blank" rel="noreferrer" className="quote-link">
                  {item.submittedUrl}
                </a>
              </p>
              <div className="live-badge-row">
                {item.accessible ? (
                  <button
                    type="button"
                    className="live-btn live-btn--secondary"
                    onClick={() => onOpenInvestigation(item.jobId, item.version)}
                  >
                    Open investigation{item.version ? ` (V${item.version})` : ""}
                  </button>
                ) : (
                  <span className="field-hint">This private investigation is no longer shared with your account.</span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function LiveVisibilityPanel({
  currentVisibility,
  currentTitle,
  currentQuestion,
  hasPublishedVersion,
  busy,
  error,
  notice,
  onSave,
}: {
  currentVisibility: LiveVisibility;
  currentTitle: string;
  currentQuestion: string;
  hasPublishedVersion: boolean;
  busy: boolean;
  error: string;
  notice: string;
  onSave: (payload: { visibility: LiveVisibility; title?: string; question?: string }) => void;
}) {
  const [visibility, setVisibility] = useState<LiveVisibility>(currentVisibility);
  const [title, setTitle] = useState(currentTitle);
  const [question, setQuestion] = useState(currentQuestion);
  const currentMeta = visibilityMeta(currentVisibility);
  const selectedMeta = visibilityMeta(visibility);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSave({
      visibility,
      ...(title.trim() ? { title: title.trim() } : {}),
      ...(question.trim() ? { question: question.trim() } : {}),
    });
  }

  return (
    <section
      className="live-panel"
      aria-label="Investigation visibility and publishing"
      data-section="live-visibility-panel"
    >
      <div className="live-panel-head">
        <div className="live-badge-row">
          <strong>Visibility &amp; publishing</strong>
          <StatusBadge label={currentMeta.label} tone={currentMeta.tone} />
        </div>
      </div>
      <p className="field-hint">
        Investigations stay private until you explicitly publish them. Publishing makes the dossier, saved passages, and evidence requests visible in the public Investigations directory.
      </p>
      <form className="live-form-section" onSubmit={handleSubmit}>
        <label className="live-label" htmlFor="live-visibility-select">
          Visibility setting
        </label>
        <select
          id="live-visibility-select"
          className="live-input"
          value={visibility}
          disabled={busy}
          onChange={(event) => setVisibility(event.target.value as LiveVisibility)}
        >
          <option value="private">Private — only you and invited collaborators</option>
          <option value="public_read" disabled={!hasPublishedVersion}>
            Public — read only (anyone can read; owner/invited can contribute)
          </option>
          <option value="public_open" disabled={!hasPublishedVersion}>
            Public — open to contributions (anyone can read; signed-in citizens can contribute)
          </option>
        </select>
        <p className="field-hint">{selectedMeta.description}</p>
        {!hasPublishedVersion ? (
          <p className="field-hint">Wait until V1 finishes before publishing this investigation publicly.</p>
        ) : null}
        <div className="live-two-col">
          <div>
            <label className="live-label" htmlFor="live-visibility-title">
              Directory title (optional)
            </label>
            <input
              id="live-visibility-title"
              type="text"
              className="live-input"
              maxLength={160}
              value={title}
              disabled={busy}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Clear headline for citizens"
            />
          </div>
          <div>
            <label className="live-label" htmlFor="live-visibility-question">
              Question being investigated (optional)
            </label>
            <input
              id="live-visibility-question"
              type="text"
              className="live-input"
              maxLength={280}
              value={question}
              disabled={busy}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="What claim or question does this investigation examine?"
            />
          </div>
        </div>
        {error ? (
          <p role="alert" className="live-alert">
            {error}
          </p>
        ) : null}
        {notice ? (
          <p role="status" className="live-notice live-notice--ok">
            {notice}
          </p>
        ) : null}
        <div className="live-badge-row">
          <button type="submit" className="live-btn live-btn--primary" disabled={busy}>
            {busy ? "Saving visibility..." : "Save visibility"}
          </button>
        </div>
      </form>
    </section>
  );
}
