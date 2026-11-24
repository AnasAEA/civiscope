"use client";

import { getApps, initializeApp, type FirebaseOptions } from "firebase/app";
import {
  browserPopupRedirectResolver,
  getAuth,
  GoogleAuthProvider,
  initializeAuth,
  inMemoryPersistence,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
  type User,
} from "firebase/auth";
import { useCallback, useEffect, useState } from "react";

import { UUID_RE } from "@/lib/ids";
import { StatePanel } from "@/components/ui/state-panel";
import {
  requestWorkspace,
  WorkspaceError,
  workspaceMessage,
  workspaceSchema,
  type WorkspaceData,
} from "../../lib/workspace-client";
import { PrivateReceipts } from "./receipts";
import { ContributionForm, ReportForm } from "./submissions";
import { PrivateInvestigations } from "./investigations";

const WORKSPACE_APP = "civiscope-workspace";
type SessionEnd = "expired" | "denied";

function authFor(config: FirebaseOptions) {
  const existing = getApps().find((app) => app.name === WORKSPACE_APP);
  return existing ? getAuth(existing) : initializeAuth(initializeApp(config, WORKSPACE_APP), {
    persistence: inMemoryPersistence,
    popupRedirectResolver: browserPopupRedirectResolver,
  });
}

export function Workspace({ config, writes }: { config: FirebaseOptions; writes: boolean }) {
  const [user, setUser] = useState<User | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    // A return from the public reader can reuse the active session in this tab.
    const app = getApps().find((app) => app.name === WORKSPACE_APP);
    if (app) return onAuthStateChanged(getAuth(app), setUser);
  }, []);

  async function openSession() {
    setBusy(true);
    setMessage("");
    try {
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({ prompt: "select_account" });
      const { user } = await signInWithPopup(authFor(config), provider);
      setUser(user);
    } catch {
      setMessage("Google sign-in did not finish. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const closeSession = useCallback((reason?: SessionEnd) => {
    setUser(null);
    setMessage(reason === "expired" ? "Your session ended. Sign in again."
      : reason === "denied" ? "This account does not have participant access."
      : "Signed out.");
    void signOut(authFor(config)).catch(() => {});
  }, [config]);

  return user ? (
    <Participant user={user} writes={writes} onSignOut={closeSession} />
  ) : (
    <section className="hosted-section hosted-panel workspace-card" aria-labelledby="sign-in">
      <h2 id="sign-in">Sign in</h2>
      <p>Use the Google account you enrolled with Civiscope.</p>
      <button className="button-primary" onClick={openSession} disabled={busy}>
        {busy ? "Opening Google…" : "Continue with Google"}
      </button>
      <p role="status">{message}</p>
    </section>
  );
}

function receiptAtLocation() {
  const value = window.location.hash.slice(1).match(/^receipt=(.+)$/)?.[1];
  return value && UUID_RE.test(value) ? value.toLowerCase() : null;
}

function Participant({ user, writes, onSignOut }: {
  user: User;
  writes: boolean;
  onSignOut: (reason?: SessionEnd) => void;
}) {
  const [workspace, setWorkspace] = useState<WorkspaceData | null>(null);
  const [error, setError] = useState("");
  const [load, setLoad] = useState(0);
  const [receiptId, setReceiptId] = useState(receiptAtLocation);
  const [openedCase, setOpenedCase] = useState<string | null>(null);

  useEffect(() => {
    function onHashChange() {
      const id = receiptAtLocation();
      if (id) setReceiptId(id);
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const request = useCallback(async (path: string, init?: RequestInit) => {
    try {
      return await requestWorkspace(user, path, init);
    } catch (error) {
      if (error instanceof WorkspaceError) {
        if (error.status === 401) onSignOut("expired");
        if (error.status === 403 && error.message === "Participant access required") onSignOut("denied");
      }
      throw error;
    }
  }, [onSignOut, user]);

  useEffect(() => {
    const abort = new AbortController();
    request("/me", { signal: abort.signal })
      .then((data) => {
        if (!abort.signal.aborted) setWorkspace(workspaceSchema.parse(data));
      })
      .catch((error: unknown) => {
        if (!abort.signal.aborted) setError(workspaceMessage(error));
      });
    return () => abort.abort();
  }, [request, load]);

  function onReceipt(id: string | null) {
    setReceiptId(id);
    const hash = id ? `#receipt=${id}` : "#private-receipts";
    window.history.replaceState(window.history.state, "", hash);
  }

  function onSubmission(id: string) {
    onReceipt(id);
    setLoad((value) => value + 1);
  }

  function openReceiptInvestigation(id: string) {
    setOpenedCase(id);
    document.getElementById("private-investigations")?.scrollIntoView();
  }

  const reportCollections = workspace?.collections.filter(({ actions }) => actions.includes("report")) ?? [];
  const canWrite = writes && workspace?.can_act === true;

  return (
    <>
      <div className="workspace-toolbar">
        {workspace?.stage === "rehearsal" ? <strong>Rehearsal workspace</strong> : null}
        <button className="button-secondary" onClick={() => onSignOut()}>Sign out</button>
      </div>
      {error ? (
        <section className="hosted-section workspace-card" role="alert">
          <p>{error}</p>
          <button className="button-secondary" onClick={() => { setError(""); setLoad(load + 1); }}>
            Check access again
          </button>
        </section>
      ) : workspace ? (
        <>
          {!writes ? <p role="status">You can read your workspace. Submissions and review actions are closed.</p> : null}
          {!workspace.can_act ? <p role="status">Contact the enrollment operator to enable participant actions.</p> : null}
          <nav className="hosted-jumps" aria-label="Workspace">
            <a href="#private-receipts">Private receipts</a>
            <a href="#private-investigations">Investigations</a>
            {canWrite ? <a href="#submit-evidence">Submit evidence</a> : null}
          </nav>
          {canWrite ? (
            <section id="submit-evidence" className="hosted-section workspace-card">
              <h2>Submit evidence</h2>
              {reportCollections.length ? (
                <ReportForm collections={reportCollections} request={request} onReceipt={onSubmission} />
              ) : null}
              <ContributionForm request={request} onReceipt={onSubmission} />
            </section>
          ) : null}
          <PrivateReceipts request={request} openedId={receiptId} onOpen={onReceipt}
            investigations={workspace.investigations} onInvestigation={openReceiptInvestigation} />
          <PrivateInvestigations
            request={request} cases={workspace.investigations}
            truncated={workspace.investigations_truncated} writes={canWrite} opened={openedCase} onOpen={setOpenedCase}
          />
        </>
      ) : (
        <StatePanel kind="loading" title="Checking participant access" description="Opening your workspace." />
      )}
    </>
  );
}
