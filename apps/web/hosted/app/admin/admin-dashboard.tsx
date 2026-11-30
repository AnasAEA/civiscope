"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import {
  ADMIN_REASON_CODES,
  canAccessAdminSection,
  canApplyModerationAction,
  canManageTargetAccount,
  canWithdrawCorrectionAsModerator,
  defaultAdminSection,
  findCorrectionChainHead,
  moderationActionTargetForRequest,
  partitionRestrictions,
  validateAdminNote,
  validateFutureEndsAt,
  withdrawCorrectionAsModerator,
  type AdminReasonCode,
  type AdminSection,
  type ModerationActionKind,
  type ModerationTargetKind,
} from "../../lib/admin-controls";
import {
  CitizenApiError,
  createCitizenApiClient,
  formatCorrectionAction,
  mapCitizenApiError,
  type AdminAccountDetail,
  type AdminAccountItem,
  type AdminAccountStatus,
  type AdminAuditActor,
  type AdminAuditRow,
  type AdminModerationActionItem,
  type AdminModerationRequestItem,
  type AdminQueueStateFilter,
  type AdminRestrictionItem,
  type CitizenComment,
  type CitizenCorrection,
  type CitizenInvestigationDetail,
  type CitizenInvestigationItem,
  type CitizenMe,
  type PlatformControlKey,
  type PlatformControls,
} from "../../lib/citizen-api";
import {
  mapFirebaseAuthError,
  PASSWORD_SESSION_ENDED_MESSAGE,
  primarySignInProvider,
  reauthenticateCitizen,
  sessionAllowedInMode,
  signOutCitizen,
  subscribeCitizenAuth,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";

type PendingReauthAction = {
  label: string;
  run: () => Promise<void>;
};

type ModerationActionDraft = {
  targetKind: ModerationTargetKind;
  targetId: string;
  targetLabel: string;
  action: ModerationActionKind;
  requestId: string | null;
  reasonCode: AdminReasonCode;
  note: string;
  confirmed: boolean;
  source: "queue" | "investigations" | "actions";
};

type ResolveDraft = {
  request: AdminModerationRequestItem;
  outcome: "actioned" | "dismissed" | "upheld" | "overturned";
  note: string;
  confirmed: boolean;
};

type DisputeCorrectionState = {
  requestId: string;
  investigationId: string;
  loading: boolean;
  error: string;
  head: CitizenCorrection | null;
  reason: string;
  confirmed: boolean;
  hiddenTarget: boolean;
};

type SuspendDraft = {
  account: AdminAccountItem;
  reasonCode: AdminReasonCode;
  note: string;
  endsAtLocal: string;
  confirmed: boolean;
};

type LiftDraft = {
  restriction: AdminRestrictionItem;
  accountHandle: string;
  note: string;
  confirmed: boolean;
};

type WithdrawDraft = {
  investigationId: string;
  correction: CitizenCorrection;
  reason: string;
  confirmed: boolean;
};

const UUID_RE = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;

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

function actionLabel(action: ModerationActionKind): string {
  switch (action) {
    case "hide":
      return "Hide";
    case "restore":
      return "Restore";
    case "lock":
      return "Lock";
    case "unlock":
      return "Unlock";
  }
}

function createApiError(status: number, detail: string, retryAfter?: string): CitizenApiError {
  return new CitizenApiError(status, detail, retryAfter);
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
  const [pendingReauth, setPendingReauth] = useState<PendingReauthAction | null>(null);
  const [reauthPassword, setReauthPassword] = useState("");
  const [reauthError, setReauthError] = useState("");
  const [reauthBusy, setReauthBusy] = useState(false);

  // Accounts state
  const [accounts, setAccounts] = useState<AdminAccountItem[]>([]);
  const [accountStatusFilter, setAccountStatusFilter] = useState<"" | AdminAccountStatus>("");
  const [accountHandleFilter, setAccountHandleFilter] = useState("");
  const [selectedAccount, setSelectedAccount] = useState<AdminAccountDetail | null>(null);
  const [accountDetailLoading, setAccountDetailLoading] = useState(false);
  const [suspendDraft, setSuspendDraft] = useState<SuspendDraft | null>(null);
  const [liftDraft, setLiftDraft] = useState<LiftDraft | null>(null);
  const [cutSessionsTarget, setCutSessionsTarget] = useState<AdminAccountItem | null>(null);

  // Moderation queue state
  const [modRequests, setModRequests] = useState<AdminModerationRequestItem[]>([]);
  const [queueStateFilter, setQueueStateFilter] = useState<AdminQueueStateFilter>("open");
  const [queueKindFilter, setQueueKindFilter] = useState<"" | "flag" | "dispute">("");
  const [resolveDraft, setResolveDraft] = useState<ResolveDraft | null>(null);
  const [disputeCorrection, setDisputeCorrection] = useState<DisputeCorrectionState | null>(null);

  // Investigations inspection state
  const [investigations, setInvestigations] = useState<CitizenInvestigationItem[]>([]);
  const [inspectedInv, setInspectedInv] = useState<CitizenInvestigationDetail | null>(null);
  const [inspectedCorrections, setInspectedCorrections] = useState<CitizenCorrection[]>([]);
  const [inspectedComments, setInspectedComments] = useState<CitizenComment[]>([]);
  const [invInspectLoading, setInvInspectLoading] = useState(false);
  const [withdrawDraft, setWithdrawDraft] = useState<WithdrawDraft | null>(null);
  const [directInvId, setDirectInvId] = useState("");
  const [directInvAction, setDirectInvAction] = useState<"lock" | "unlock">("lock");
  const [directInvReason, setDirectInvReason] = useState<AdminReasonCode>("other");
  const [directInvNote, setDirectInvNote] = useState("");
  const [directInvConfirmed, setDirectInvConfirmed] = useState(false);

  // Moderation actions state
  const [modActions, setModActions] = useState<AdminModerationActionItem[]>([]);
  const [actionDraft, setActionDraft] = useState<ModerationActionDraft | null>(null);
  const [directTargetKind, setDirectTargetKind] = useState<ModerationTargetKind>("investigation");
  const [directTargetId, setDirectTargetId] = useState("");
  const [directAction, setDirectAction] = useState<ModerationActionKind>("hide");
  const [directReason, setDirectReason] = useState<AdminReasonCode>("other");
  const [directNote, setDirectNote] = useState("");
  const [directConfirmed, setDirectConfirmed] = useState(false);

  // Controls & audit state
  const [controls, setControls] = useState<PlatformControls | null>(null);
  const [pendingControlToggle, setPendingControlToggle] = useState<{
    key: PlatformControlKey;
    enabled: boolean;
  } | null>(null);
  const [auditRows, setAuditRows] = useState<AdminAuditRow[]>([]);

  const [busy, setBusy] = useState(false);
  const [actionNotice, setActionNotice] = useState("");
  const [actionError, setActionError] = useState("");
  const [providerNotice, setProviderNotice] = useState("");

  useEffect(() => {
    return subscribeCitizenAuth(config, (nextUser) => {
      if (nextUser && !sessionAllowedInMode(config, nextUser)) {
        setProviderNotice(PASSWORD_SESSION_ENDED_MESSAGE);
        setUser(null);
        setAuthReady(true);
        void signOutCitizen(config).catch(() => {});
        return;
      }
      setUser(nextUser);
      setAuthReady(true);
    });
  }, [config]);

  const getToken = useCallback(
    (forceRefresh?: boolean) => {
      if (!user) return Promise.reject(new Error("Sign in required"));
      return user.getIdToken(forceRefresh);
    },
    [user],
  );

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
      if (nextMe.account_type === "administrator" && nextMe.admin_permissions.length > 0) {
        setSection((prev) =>
          canAccessAdminSection(prev, nextMe.admin_permissions)
            ? prev
            : defaultAdminSection(nextMe.admin_permissions),
        );
      }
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

  const permissions = useMemo(() => me?.admin_permissions ?? [], [me]);

  const hasPerm = useCallback(
    (perm: CitizenMe["admin_permissions"][number]) => permissions.includes(perm),
    [permissions],
  );

  const handleApiError = useCallback(
    (err: unknown, retryable?: PendingReauthAction, isRetry = false) => {
      if (err instanceof CitizenApiError && err.status === 403 && err.detail === "Recent sign-in required") {
        if (!isRetry) {
          setNeedsReauth(true);
          setPendingReauth(retryable ?? null);
        }
      }
      setActionError(mapCitizenApiError(err));
    },
    [],
  );

  const runAction = useCallback(
    async (label: string, operation: () => Promise<void>, isRetry = false) => {
      setBusy(true);
      setActionError("");
      setActionNotice("");
      try {
        await operation();
      } catch (err) {
        handleApiError(err, { label, run: operation }, isRetry);
      } finally {
        setBusy(false);
      }
    },
    [handleApiError],
  );

  const loadSectionData = useCallback(async () => {
    if (!api || !me || me.account_type !== "administrator" || me.access_mode === "read_only") return;
    setActionError("");
    try {
      if (section === "accounts" && hasPerm("admin:accounts")) {
        const page = await api.adminListAccounts({
          status: accountStatusFilter || undefined,
          handle: accountHandleFilter.trim() || undefined,
          limit: 25,
        });
        setAccounts(page.items);
      } else if (section === "moderation" && hasPerm("admin:moderation")) {
        const page = await api.adminListModerationRequests({
          state: queueStateFilter,
          kind: queueKindFilter || undefined,
          limit: 25,
        });
        setModRequests(page.items);
      } else if (section === "investigations" && (hasPerm("admin:investigations") || hasPerm("admin:moderation"))) {
        const page = await api.listInvestigations({ limit: 25 });
        setInvestigations(page.items);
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
      handleApiError(err, { label: `Reload ${section}`, run: loadSectionData });
    }
  }, [
    accountHandleFilter,
    accountStatusFilter,
    api,
    handleApiError,
    hasPerm,
    me,
    queueKindFilter,
    queueStateFilter,
    section,
  ]);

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

  const inspectAccount = useCallback(
    async (principalId: string) => {
      if (!api) return;
      setAccountDetailLoading(true);
      setActionError("");
      try {
        const detail = await api.adminGetAccount(principalId);
        setSelectedAccount(detail);
      } catch (err) {
        handleApiError(err, {
          label: "Inspect account details",
          run: () => inspectAccount(principalId),
        });
      } finally {
        setAccountDetailLoading(false);
      }
    },
    [api, handleApiError],
  );

  const inspectInvestigation = useCallback(
    async (investigationId: string) => {
      if (!api) return;
      setInvInspectLoading(true);
      setActionError("");
      try {
        const [detail, corrPage, commentPage] = await Promise.all([
          api.getInvestigation(investigationId),
          api.listCorrections(investigationId, true),
          api.listComments(investigationId, { limit: 25 }),
        ]);
        setInspectedInv(detail);
        setInspectedCorrections(corrPage.items);
        setInspectedComments(commentPage.items);
      } catch (err) {
        handleApiError(err, {
          label: "Inspect investigation",
          run: () => inspectInvestigation(investigationId),
        });
      } finally {
        setInvInspectLoading(false);
      }
    },
    [api, handleApiError],
  );

  const inspectDisputeCorrection = useCallback(
    async (req: AdminModerationRequestItem) => {
      if (!api || !req.investigation_id) return;
      setDisputeCorrection({
        requestId: req.request_id,
        investigationId: req.investigation_id,
        loading: true,
        error: "",
        head: null,
        reason: "",
        confirmed: false,
        hiddenTarget: req.target_summary.hidden,
      });
      try {
        const corrPage = await api.listCorrections(req.investigation_id, true);
        const head = findCorrectionChainHead(corrPage.items, req.target.id);
        setDisputeCorrection({
          requestId: req.request_id,
          investigationId: req.investigation_id,
          loading: false,
          error: "",
          head,
          reason: "",
          confirmed: false,
          hiddenTarget: head === null && req.target_summary.hidden,
        });
      } catch (err) {
        setDisputeCorrection((prev) =>
          prev && prev.requestId === req.request_id
            ? { ...prev, loading: false, error: mapCitizenApiError(err) }
            : prev,
        );
      }
    },
    [api],
  );

  async function handleReauthenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;
    setReauthError("");
    setReauthBusy(true);
    try {
      await reauthenticateCitizen(user, reauthPassword || undefined);
      await user.getIdToken(true);
      const retry = pendingReauth;
      setReauthPassword("");
      setNeedsReauth(false);
      setPendingReauth(null);
      setActionError("");
      if (retry) {
        setActionNotice(`Recent sign-in confirmed. Retrying: ${retry.label}.`);
        await runAction(retry.label, retry.run, true);
      } else {
        setActionNotice("Recent sign-in confirmed. Reloading administrator view.");
        await loadSectionData();
      }
    } catch (err) {
      setReauthError(mapFirebaseAuthError(err));
    } finally {
      setReauthBusy(false);
    }
  }

  async function submitSuspend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !suspendDraft) return;
    if (!canManageTargetAccount(suspendDraft.account)) return;
    const noteCheck = validateAdminNote(suspendDraft.note);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    const endsCheck = validateFutureEndsAt(suspendDraft.endsAtLocal);
    if (!endsCheck.ok) {
      setActionError(endsCheck.error);
      return;
    }
    if (!suspendDraft.confirmed) {
      setActionError("Confirm the suspension before submitting.");
      return;
    }
    const target = suspendDraft.account;
    const reasonCode = suspendDraft.reasonCode;
    const note = noteCheck.value;
    const endsAt = endsCheck.value;

    await runAction(`Suspend @${target.handle}`, async () => {
      await api.adminSuspendAccount(target.principal_id, {
        reason_code: reasonCode,
        note,
        ends_at: endsAt,
      });
      setSuspendDraft(null);
      setActionNotice(`Suspended @${target.handle}.`);
      await loadSectionData();
      if (selectedAccount?.principal_id === target.principal_id) {
        await inspectAccount(target.principal_id);
      }
    });
  }

  async function submitLift(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !liftDraft) return;
    const noteCheck = validateAdminNote(liftDraft.note);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    if (!liftDraft.confirmed) {
      setActionError("Confirm lifting this suspension before submitting.");
      return;
    }
    const { restriction, accountHandle } = liftDraft;
    const note = noteCheck.value;
    const principalId = selectedAccount?.principal_id;

    await runAction(`Lift suspension for @${accountHandle}`, async () => {
      try {
        await api.adminLiftRestriction(restriction.restriction_id, note);
        setLiftDraft(null);
        setActionNotice(`Lifted suspension for @${accountHandle}.`);
      } catch (err) {
        if (err instanceof CitizenApiError && err.status === 409 && err.detail === "Restriction is already lifted") {
          setLiftDraft(null);
          await loadSectionData();
          if (principalId) await inspectAccount(principalId);
        }
        throw err;
      }
      await loadSectionData();
      if (principalId) await inspectAccount(principalId);
    });
  }

  async function confirmCutSessions() {
    if (!api || !cutSessionsTarget || !canManageTargetAccount(cutSessionsTarget)) return;
    const target = cutSessionsTarget;
    await runAction(`Cut sessions for @${target.handle}`, async () => {
      await api.adminRevokeSessions(target.principal_id);
      setCutSessionsTarget(null);
      setActionNotice(`Revoked active sessions for @${target.handle}.`);
    });
  }

  async function submitModerationActionDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !actionDraft) return;
    if (!canApplyModerationAction(actionDraft.action, actionDraft.targetKind, permissions)) {
      setActionError("You do not hold the required administrator permission for this action.");
      return;
    }
    const noteCheck = validateAdminNote(actionDraft.note);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    if (!actionDraft.confirmed) {
      setActionError("Confirm this moderation action before submitting.");
      return;
    }
    const draft = actionDraft;
    const note = noteCheck.value;
    await runAction(`${actionLabel(draft.action)} ${draft.targetKind}`, async () => {
      await api.adminCreateModerationAction({
        target: { kind: draft.targetKind, id: draft.targetId },
        action: draft.action,
        reason_code: draft.reasonCode,
        note,
        request_id: draft.requestId,
      });
      setActionDraft(null);
      setActionNotice(`${actionLabel(draft.action)} recorded for ${draft.targetKind} (${draft.targetLabel}).`);
      await loadSectionData();
      if (inspectedInv) {
        if (draft.targetKind === "investigation" && draft.targetId === inspectedInv.investigation_id && draft.action === "hide") {
          setInspectedInv(null);
          setInspectedCorrections([]);
          setInspectedComments([]);
        } else {
          await inspectInvestigation(inspectedInv.investigation_id);
        }
      }
      if (
        disputeCorrection
        && draft.targetKind === "correction"
        && draft.action === "restore"
      ) {
        const req = modRequests.find((item) => item.request_id === disputeCorrection.requestId);
        if (req) await inspectDisputeCorrection(req);
      }
    });
  }

  async function submitDirectModerationAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api) return;
    const trimmedId = directTargetId.trim();
    if (!UUID_RE.test(trimmedId)) {
      setActionError("Enter a valid target UUID.");
      return;
    }
    if (!canApplyModerationAction(directAction, directTargetKind, permissions)) {
      setActionError("You do not hold the required administrator permission for this action.");
      return;
    }
    const noteCheck = validateAdminNote(directNote);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    if (!directConfirmed) {
      setActionError("Confirm this moderation action before submitting.");
      return;
    }
    const targetKind = directTargetKind;
    const action = directAction;
    const reasonCode = directReason;
    const note = noteCheck.value;
    await runAction(`${actionLabel(action)} ${targetKind}`, async () => {
      await api.adminCreateModerationAction({
        target: { kind: targetKind, id: trimmedId },
        action,
        reason_code: reasonCode,
        note,
        request_id: null,
      });
      setDirectTargetId("");
      setDirectNote("");
      setDirectConfirmed(false);
      setActionNotice(`${actionLabel(action)} recorded for ${targetKind} ${trimmedId.slice(0, 8)}.`);
      await loadSectionData();
    });
  }

  async function submitDirectInvestigationLock(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !hasPerm("admin:investigations")) return;
    const trimmedId = directInvId.trim();
    if (!UUID_RE.test(trimmedId)) {
      setActionError("Enter a valid investigation UUID.");
      return;
    }
    const noteCheck = validateAdminNote(directInvNote);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    if (!directInvConfirmed) {
      setActionError("Confirm this investigation lock change before submitting.");
      return;
    }
    const action = directInvAction;
    const reasonCode = directInvReason;
    const note = noteCheck.value;
    await runAction(`${actionLabel(action)} investigation`, async () => {
      await api.adminCreateModerationAction({
        target: { kind: "investigation", id: trimmedId },
        action,
        reason_code: reasonCode,
        note,
        request_id: null,
      });
      setDirectInvId("");
      setDirectInvNote("");
      setDirectInvConfirmed(false);
      setActionNotice(`${actionLabel(action)} recorded for investigation ${trimmedId.slice(0, 8)}.`);
      await loadSectionData();
      if (inspectedInv?.investigation_id === trimmedId) {
        await inspectInvestigation(trimmedId);
      }
    });
  }

  async function submitResolveRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !resolveDraft) return;
    const noteCheck = validateAdminNote(resolveDraft.note);
    if (!noteCheck.ok) {
      setActionError(noteCheck.error);
      return;
    }
    if (!resolveDraft.confirmed) {
      setActionError("Confirm this resolution before submitting.");
      return;
    }
    const { request: req, outcome } = resolveDraft;
    const note = noteCheck.value;
    await runAction(`Resolve request ${req.request_id.slice(0, 8)} as ${outcome}`, async () => {
      try {
        await api.adminResolveModerationRequest(req.request_id, { outcome, note });
        setResolveDraft(null);
        if (disputeCorrection?.requestId === req.request_id) {
          setDisputeCorrection(null);
        }
        setActionNotice(`Request ${req.request_id.slice(0, 8)} resolved as ${outcome}.`);
        await loadSectionData();
      } catch (err) {
        if (err instanceof CitizenApiError && err.status === 409) {
          if (err.detail === "Correction is still active" && req.investigation_id) {
            void inspectDisputeCorrection(req);
          } else if (
            err.detail === "Moderation request is already resolved"
            || err.detail === "Moderation action was superseded"
          ) {
            setResolveDraft(null);
            await loadSectionData();
          }
        }
        throw err;
      }
    });
  }

  async function submitDisputeCorrectionWithdrawal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !disputeCorrection || !disputeCorrection.head) return;
    if (!canWithdrawCorrectionAsModerator(disputeCorrection.head, permissions)) {
      setActionError("This correction cannot be withdrawn from here.");
      return;
    }
    const reasonCheck = validateAdminNote(disputeCorrection.reason, 2000);
    if (!reasonCheck.ok) {
      setActionError(reasonCheck.error);
      return;
    }
    if (!disputeCorrection.confirmed) {
      setActionError("Confirm withdrawing the active correction before submitting.");
      return;
    }
    const { investigationId, head, requestId } = disputeCorrection;
    const reason = reasonCheck.value;
    await runAction(`Withdraw correction ${head.correction_id.slice(0, 8)}`, async () => {
      await withdrawCorrectionAsModerator(
        api,
        getToken,
        { investigationId, correction: head, reason },
        fetch,
        createApiError,
      );
      setActionNotice(
        `Withdrew active correction ${head.correction_id.slice(0, 8)}. You can now resolve the dispute as overturned.`,
      );
      const req = modRequests.find((item) => item.request_id === requestId);
      if (req) {
        await inspectDisputeCorrection(req);
      }
      if (inspectedInv?.investigation_id === investigationId) {
        await inspectInvestigation(investigationId);
      }
    });
  }

  async function submitInvestigationCorrectionWithdrawal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !withdrawDraft) return;
    if (!canWithdrawCorrectionAsModerator(withdrawDraft.correction, permissions)) {
      setActionError("This correction cannot be withdrawn.");
      return;
    }
    const reasonCheck = validateAdminNote(withdrawDraft.reason, 2000);
    if (!reasonCheck.ok) {
      setActionError(reasonCheck.error);
      return;
    }
    if (!withdrawDraft.confirmed) {
      setActionError("Confirm withdrawing this correction before submitting.");
      return;
    }
    const { investigationId, correction } = withdrawDraft;
    const reason = reasonCheck.value;
    await runAction(`Withdraw correction ${correction.correction_id.slice(0, 8)}`, async () => {
      await withdrawCorrectionAsModerator(
        api,
        getToken,
        { investigationId, correction, reason },
        fetch,
        createApiError,
      );
      setWithdrawDraft(null);
      setActionNotice(`Withdrew correction ${correction.correction_id.slice(0, 8)}.`);
      await inspectInvestigation(investigationId);
    });
  }

  async function confirmToggleControl() {
    if (!api || !pendingControlToggle) return;
    const { key, enabled } = pendingControlToggle;
    await runAction(`${enabled ? "Resume" : "Pause"} ${key}`, async () => {
      await api.adminSetControl(key, enabled);
      setPendingControlToggle(null);
      setActionNotice(`Control "${key}" set to ${enabled ? "open" : "paused"}.`);
      await loadSectionData();
    });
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
        {providerNotice ? (
          <p role="status" className="hosted-subnote">
            {providerNotice}
          </p>
        ) : null}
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
  const readOnly = me.access_mode === "read_only";

  const ADMIN_NAV: { id: AdminSection; label: string; allowed: boolean }[] = [
    { id: "accounts", label: "Accounts", allowed: canAccessAdminSection("accounts", permissions) },
    { id: "moderation", label: "Moderation queue", allowed: canAccessAdminSection("moderation", permissions) },
    { id: "investigations", label: "Investigations", allowed: canAccessAdminSection("investigations", permissions) },
    { id: "actions", label: "Moderation actions", allowed: canAccessAdminSection("actions", permissions) },
    { id: "controls", label: "Platform pauses", allowed: canAccessAdminSection("controls", permissions) },
    { id: "audit", label: "Audit trail", allowed: canAccessAdminSection("audit", permissions) },
  ];

  const selectedRestrictions = selectedAccount ? partitionRestrictions(selectedAccount.restrictions) : null;

  function renderModerationActionForm(draft: ModerationActionDraft) {
    return (
      <form
        className="hosted-panel citizen-card auth-form"
        aria-label="Moderation action"
        onSubmit={submitModerationActionDraft}
      >
        <div className="citizen-card-head">
          <h3>
            {actionLabel(draft.action)} {draft.targetKind}
          </h3>
          <StatusBadge label={draft.action} tone={draft.action === "hide" || draft.action === "lock" ? "warn" : "info"} />
        </div>
        <p className="hosted-subnote">
          Target: <strong>{draft.targetLabel}</strong> (<code>{draft.targetId}</code>)
          {draft.requestId ? ` · Linked request ${draft.requestId.slice(0, 8)}` : ""}
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="mod-action-reason">
            Reason code
          </label>
          <select
            id="mod-action-reason"
            className="text-input"
            value={draft.reasonCode}
            onChange={(event) =>
              setActionDraft((prev) =>
                prev ? { ...prev, reasonCode: event.target.value as AdminReasonCode } : null,
              )
            }
          >
            {ADMIN_REASON_CODES.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label} ({opt.value})
              </option>
            ))}
          </select>
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="mod-action-note">
            Moderation note (required)
          </label>
          <textarea
            id="mod-action-note"
            className="text-input"
            rows={2}
            maxLength={1000}
            value={draft.note}
            placeholder="Record why this action is being taken"
            onChange={(event) =>
              setActionDraft((prev) => (prev ? { ...prev, note: event.target.value } : null))
            }
          />
        </div>
        <label className="citizen-checkbox">
          <input
            type="checkbox"
            checked={draft.confirmed}
            onChange={(event) =>
              setActionDraft((prev) => (prev ? { ...prev, confirmed: event.target.checked } : null))
            }
          />
          <span>
            Confirm {draft.action} on {draft.targetKind}
          </span>
        </label>
        <div className="workspace-toolbar">
          <button type="submit" className="button-primary" disabled={busy || readOnly}>
            Confirm {draft.action}
          </button>
          <button type="button" className="button-secondary" onClick={() => setActionDraft(null)}>
            Cancel
          </button>
        </div>
      </form>
    );
  }

  return (
    <>
      <header className="citizen-hero">
        <div className="citizen-hero-identity">
          <p className="hosted-kicker">Administrator console (P0)</p>
          <h1>Civiscope platform operations</h1>
          <div className="citizen-hero-badges">
            <StatusBadge label={`@${me.handle}`} tone="info" />
            <StatusBadge label={`Access mode: ${me.access_mode}`} tone={readOnly ? "warn" : "ok"} />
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

      {readOnly ? (
        <div className="hosted-banner-note" role="alert">
          <strong>Read-only mode active:</strong> Per the P0 contract, no <code>/admin/*</code> routes are served while
          hosted access is read-only.
        </div>
      ) : null}

      {needsReauth ? (
        <section className="hosted-panel citizen-card" role="alert" aria-label="Recent sign-in required">
          <h2>Recent sign-in required</h2>
          <p className="hosted-subnote">
            Admin reads require a sign-in within 12 hours and admin writes require a sign-in within 1 hour.
            {pendingReauth ? ` Pending action: ${pendingReauth.label}.` : ""}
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
            {reauthError ? (
              <p role="alert" className="form-alert">
                {reauthError}
              </p>
            ) : null}
            <div className="workspace-toolbar">
              <button type="submit" className="button-primary" disabled={reauthBusy}>
                {reauthBusy
                  ? "Confirming sign-in..."
                  : pendingReauth
                    ? "Reauthenticate and retry"
                    : "Reauthenticate now"}
              </button>
              <button
                type="button"
                className="button-secondary"
                onClick={() => {
                  setNeedsReauth(false);
                  setPendingReauth(null);
                  setReauthPassword("");
                  setReauthError("");
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        </section>
      ) : null}

      {actionNotice ? (
        <p role="status" className="hosted-panel">
          {actionNotice}
        </p>
      ) : null}
      {actionError ? (
        <p role="alert" className="form-alert">
          {actionError}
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
              disabled={!item.allowed || readOnly}
              className="platform-rail-btn"
              onClick={() => setSection(item.id)}
            >
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="platform-content">
          {section === "accounts" && hasPerm("admin:accounts") ? (
            <section className="citizen-stack">
              <div className="hosted-panel citizen-card">
                <div className="citizen-card-head">
                  <h2>Accounts (admin:accounts)</h2>
                  <StatusBadge label="No emails exposed" tone="observed" />
                </div>
                <p className="hosted-subnote">
                  P0 restrictions support <code>suspended</code> only. Administrator accounts are managed by the
                  infrastructure operator.
                </p>

                <form
                  className="workspace-toolbar"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void loadSectionData();
                  }}
                >
                  <select
                    aria-label="Filter by account status"
                    className="text-input"
                    value={accountStatusFilter}
                    onChange={(event) => setAccountStatusFilter(event.target.value as "" | AdminAccountStatus)}
                  >
                    <option value="">All statuses</option>
                    <option value="active">Active</option>
                    <option value="suspended">Suspended</option>
                    <option value="disabled">Disabled</option>
                    <option value="closed">Closed</option>
                  </select>
                  <input
                    type="text"
                    aria-label="Filter by handle"
                    className="text-input"
                    placeholder="Exact handle (e.g. citizen-...)"
                    value={accountHandleFilter}
                    onChange={(event) => setAccountHandleFilter(event.target.value)}
                  />
                  <button type="submit" className="button-secondary" disabled={busy || readOnly}>
                    Filter accounts
                  </button>
                </form>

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
                        const manageable = canManageTargetAccount(acc);
                        return (
                          <tr key={acc.principal_id}>
                            <td>
                              <strong>@{acc.handle}</strong>
                              <div className="hosted-subnote">
                                <code>{acc.principal_id.slice(0, 13)}...</code>
                              </div>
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
                                  disabled={readOnly}
                                  onClick={() => void inspectAccount(acc.principal_id)}
                                >
                                  Inspect
                                </button>
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={!manageable || acc.status !== "active" || readOnly}
                                  onClick={() =>
                                    setSuspendDraft({
                                      account: acc,
                                      reasonCode: "abuse",
                                      note: "",
                                      endsAtLocal: "",
                                      confirmed: false,
                                    })
                                  }
                                >
                                  Suspend
                                </button>
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={!manageable || acc.status === "closed" || readOnly}
                                  onClick={() => setCutSessionsTarget(acc)}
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
              </div>

              {suspendDraft ? (
                <form
                  className="hosted-panel citizen-card auth-form"
                  aria-label="Suspend account"
                  onSubmit={submitSuspend}
                >
                  <div className="citizen-card-head">
                    <h3>Suspend @{suspendDraft.account.handle}</h3>
                    <StatusBadge label="suspended" tone="danger" />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="suspend-reason-code">
                      Reason code
                    </label>
                    <select
                      id="suspend-reason-code"
                      className="text-input"
                      value={suspendDraft.reasonCode}
                      onChange={(event) =>
                        setSuspendDraft((prev) =>
                          prev ? { ...prev, reasonCode: event.target.value as AdminReasonCode } : null,
                        )
                      }
                    >
                      {ADMIN_REASON_CODES.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label} ({opt.value})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="suspend-note">
                      Suspension note (required)
                    </label>
                    <textarea
                      id="suspend-note"
                      className="text-input"
                      rows={2}
                      maxLength={1000}
                      value={suspendDraft.note}
                      placeholder="Explain why this account is being suspended"
                      onChange={(event) =>
                        setSuspendDraft((prev) => (prev ? { ...prev, note: event.target.value } : null))
                      }
                    />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="suspend-ends-at">
                      Ends at (optional, leave blank for indefinite)
                    </label>
                    <input
                      id="suspend-ends-at"
                      type="datetime-local"
                      className="text-input"
                      value={suspendDraft.endsAtLocal}
                      onChange={(event) =>
                        setSuspendDraft((prev) => (prev ? { ...prev, endsAtLocal: event.target.value } : null))
                      }
                    />
                  </div>
                  <label className="citizen-checkbox">
                    <input
                      type="checkbox"
                      checked={suspendDraft.confirmed}
                      onChange={(event) =>
                        setSuspendDraft((prev) => (prev ? { ...prev, confirmed: event.target.checked } : null))
                      }
                    />
                    <span>Confirm suspension for @{suspendDraft.account.handle}</span>
                  </label>
                  <div className="workspace-toolbar">
                    <button type="submit" className="button-primary" disabled={busy || readOnly}>
                      Confirm suspension
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setSuspendDraft(null)}>
                      Cancel
                    </button>
                  </div>
                </form>
              ) : null}

              {cutSessionsTarget ? (
                <section className="hosted-panel citizen-card" aria-label="Confirm session cut">
                  <h3>Cut active sessions for @{cutSessionsTarget.handle}</h3>
                  <p className="hosted-subnote">
                    Active sessions for this account will be rejected immediately and the user will need to sign in
                    again.
                  </p>
                  <div className="workspace-toolbar">
                    <button
                      type="button"
                      className="button-primary"
                      disabled={busy || readOnly}
                      onClick={() => void confirmCutSessions()}
                    >
                      Confirm session cut
                    </button>
                    <button type="button" className="button-secondary" onClick={() => setCutSessionsTarget(null)}>
                      Cancel
                    </button>
                  </div>
                </section>
              ) : null}

              {accountDetailLoading ? (
                <p className="hosted-panel" role="status">
                  Loading account details...
                </p>
              ) : null}

              {selectedAccount && selectedRestrictions ? (
                <section className="hosted-panel citizen-card" aria-label="Account details">
                  <div className="citizen-card-head">
                    <div>
                      <h3>Account details: @{selectedAccount.handle}</h3>
                      <p className="hosted-subnote">
                        <code>{selectedAccount.principal_id}</code> · {selectedAccount.account_type} ·{" "}
                        {selectedAccount.enrollment} · Created {formatUtc(selectedAccount.created_at)}
                      </p>
                    </div>
                    <div className="citizen-hero-badges">
                      <StatusBadge
                        label={selectedAccount.status}
                        tone={accountStatusTone(selectedAccount.status)}
                      />
                      <StatusBadge label={`${selectedAccount.open_requests} open requests`} tone="neutral" />
                    </div>
                  </div>

                  <div>
                    <h4>Activity counts</h4>
                    <p className="hosted-subnote">
                      Investigations: {selectedAccount.activity_counts.investigations} · Contributions:{" "}
                      {selectedAccount.activity_counts.contributions} · Corrections:{" "}
                      {selectedAccount.activity_counts.corrections} · Comments:{" "}
                      {selectedAccount.activity_counts.comments} · Moderation requests:{" "}
                      {selectedAccount.activity_counts.moderation_requests}
                    </p>
                  </div>

                  <div>
                    <h4>Active restrictions ({selectedRestrictions.active.length})</h4>
                    {selectedRestrictions.active.length === 0 ? (
                      <p className="hosted-subnote">No active restrictions on this account.</p>
                    ) : (
                      <ul className="citizen-activity-list">
                        {selectedRestrictions.active.map((r) => (
                          <li key={r.restriction_id} className="citizen-activity-item">
                            <div className="citizen-activity-meta">
                              <StatusBadge label={r.kind} tone="danger" />
                              <StatusBadge label={r.reason_code} tone="warn" />
                              <span>by @{r.actor.handle}</span>
                              <time dateTime={r.created_at}>{formatUtc(r.created_at)}</time>
                              <span>Ends: {r.ends_at ? formatUtc(r.ends_at) : "Indefinite"}</span>
                            </div>
                            <p className="hosted-subnote">{r.note}</p>
                            {canManageTargetAccount(selectedAccount) ? (
                              <div className="workspace-toolbar">
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={busy || readOnly}
                                  onClick={() =>
                                    setLiftDraft({
                                      restriction: r,
                                      accountHandle: selectedAccount.handle,
                                      note: "",
                                      confirmed: false,
                                    })
                                  }
                                >
                                  Lift suspension
                                </button>
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  {liftDraft ? (
                    <form className="auth-form" aria-label="Lift suspension" onSubmit={submitLift}>
                      <h4>Lift suspension for @{liftDraft.accountHandle}</h4>
                      <div className="field-group">
                        <label className="field-label" htmlFor="lift-note">
                          Lift note (required)
                        </label>
                        <textarea
                          id="lift-note"
                          className="text-input"
                          rows={2}
                          maxLength={1000}
                          value={liftDraft.note}
                          placeholder="Explain why this suspension is being lifted"
                          onChange={(event) =>
                            setLiftDraft((prev) => (prev ? { ...prev, note: event.target.value } : null))
                          }
                        />
                      </div>
                      <label className="citizen-checkbox">
                        <input
                          type="checkbox"
                          checked={liftDraft.confirmed}
                          onChange={(event) =>
                            setLiftDraft((prev) => (prev ? { ...prev, confirmed: event.target.checked } : null))
                          }
                        />
                        <span>Confirm lifting this suspension</span>
                      </label>
                      <div className="workspace-toolbar">
                        <button type="submit" className="button-primary" disabled={busy || readOnly}>
                          Confirm lift
                        </button>
                        <button type="button" className="button-secondary" onClick={() => setLiftDraft(null)}>
                          Cancel
                        </button>
                      </div>
                    </form>
                  ) : null}

                  <div>
                    <h4>Restriction history ({selectedRestrictions.historical.length})</h4>
                    {selectedRestrictions.historical.length === 0 ? (
                      <p className="hosted-subnote">No past restrictions.</p>
                    ) : (
                      <ul className="citizen-activity-list">
                        {selectedRestrictions.historical.map((r) => (
                          <li key={r.restriction_id} className="citizen-activity-item">
                            <div className="citizen-activity-meta">
                              <StatusBadge label={r.kind} tone="neutral" />
                              <StatusBadge label={r.reason_code} tone="neutral" />
                              <span>by @{r.actor.handle}</span>
                              {r.lifted_at ? (
                                <span>
                                  Lifted {formatUtc(r.lifted_at)}
                                  {r.lifted_by ? ` by @${r.lifted_by.handle}` : ""}
                                </span>
                              ) : (
                                <span>Expired {r.ends_at ? formatUtc(r.ends_at) : ""}</span>
                              )}
                            </div>
                            <p className="hosted-subnote">{r.note}</p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </section>
              ) : null}
            </section>
          ) : null}

          {section === "moderation" && hasPerm("admin:moderation") ? (
            <section className="citizen-stack">
              <div className="citizen-card-head">
                <h2>Moderation queue (admin:moderation)</h2>
                <StatusBadge label={`${modRequests.length} shown`} tone="warn" />
              </div>
              <p className="hosted-subnote">
                Overturning a correction dispute requires withdrawing the active correction first.
              </p>

              <div className="workspace-toolbar">
                <select
                  aria-label="Queue state filter"
                  className="text-input"
                  value={queueStateFilter}
                  onChange={(event) => setQueueStateFilter(event.target.value as AdminQueueStateFilter)}
                >
                  <option value="open">Open</option>
                  <option value="resolved">Resolved</option>
                  <option value="actioned">Actioned</option>
                  <option value="dismissed">Dismissed</option>
                  <option value="upheld">Upheld</option>
                  <option value="overturned">Overturned</option>
                  <option value="all">All</option>
                </select>
                <select
                  aria-label="Queue kind filter"
                  className="text-input"
                  value={queueKindFilter}
                  onChange={(event) => setQueueKindFilter(event.target.value as "" | "flag" | "dispute")}
                >
                  <option value="">All kinds</option>
                  <option value="flag">Flags</option>
                  <option value="dispute">Disputes</option>
                </select>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={busy || readOnly}
                  onClick={() => void loadSectionData()}
                >
                  Refresh queue
                </button>
              </div>

              {actionDraft && actionDraft.source === "queue" ? renderModerationActionForm(actionDraft) : null}

              <ul className="published-list">
                {modRequests.map((req) => {
                  const actionTarget = moderationActionTargetForRequest(req);
                  const isOpen = req.state === "open";
                  const isCorrectionDispute =
                    isOpen && req.kind === "dispute" && req.target.kind === "correction" && Boolean(req.investigation_id);
                  const isLockTarget = isOpen && req.target.kind === "investigation" && hasPerm("admin:investigations");
                  const activeDispute =
                    disputeCorrection && disputeCorrection.requestId === req.request_id ? disputeCorrection : null;
                  const activeResolve =
                    resolveDraft && resolveDraft.request.request_id === req.request_id ? resolveDraft : null;

                  return (
                    <li key={req.request_id} className="hosted-panel citizen-card">
                      <div className="citizen-card-head">
                        <div className="citizen-hero-badges">
                          <StatusBadge label={req.kind} tone="info" />
                          <StatusBadge label={req.reason_code} tone="warn" />
                          <StatusBadge label={req.target.kind} tone="neutral" />
                          <StatusBadge label={req.state} tone={isOpen ? "warn" : "ok"} />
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
                      {req.resolution ? (
                        <p className="hosted-subnote">
                          Resolved as <strong>{req.resolution.outcome}</strong> by @{req.resolution.resolved_by.handle}{" "}
                          on {formatUtc(req.resolution.resolved_at)}: {req.resolution.note}
                        </p>
                      ) : null}

                      {isOpen ? (
                        <div className="workspace-toolbar">
                          {actionTarget ? (
                            !req.target_summary.hidden ? (
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={busy || readOnly}
                                onClick={() =>
                                  setActionDraft({
                                    targetKind: actionTarget.kind,
                                    targetId: actionTarget.id,
                                    targetLabel: req.target_summary.title ?? actionTarget.id,
                                    action: "hide",
                                    requestId: req.request_id,
                                    reasonCode: req.reason_code,
                                    note: "",
                                    confirmed: false,
                                    source: "queue",
                                  })
                                }
                              >
                                {actionTarget.viaInvestigation ? "Hide investigation" : `Hide ${actionTarget.kind}`}
                              </button>
                            ) : !actionTarget.viaInvestigation ? (
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={busy || readOnly}
                                onClick={() =>
                                  setActionDraft({
                                    targetKind: actionTarget.kind,
                                    targetId: actionTarget.id,
                                    targetLabel: req.target_summary.title ?? actionTarget.id,
                                    action: "restore",
                                    requestId: req.request_id,
                                    reasonCode: "other",
                                    note: "",
                                    confirmed: false,
                                    source: "queue",
                                  })
                                }
                              >
                                Restore {actionTarget.kind}
                              </button>
                            ) : null
                          ) : null}

                          {isLockTarget ? (
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={busy || readOnly}
                              onClick={() =>
                                setActionDraft({
                                  targetKind: "investigation",
                                  targetId: req.target.id,
                                  targetLabel: req.target_summary.title ?? req.target.id,
                                  action: req.target_summary.locked ? "unlock" : "lock",
                                  requestId: req.request_id,
                                  reasonCode: "other",
                                  note: "",
                                  confirmed: false,
                                  source: "queue",
                                })
                              }
                            >
                              {req.target_summary.locked ? "Unlock investigation" : "Lock investigation"}
                            </button>
                          ) : null}

                          {isCorrectionDispute ? (
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={busy || readOnly}
                              onClick={() => void inspectDisputeCorrection(req)}
                            >
                              Inspect correction
                            </button>
                          ) : null}

                          <button
                            type="button"
                            className="button-primary"
                            disabled={busy || readOnly}
                            onClick={() =>
                              setResolveDraft({
                                request: req,
                                outcome: req.kind === "flag" ? "actioned" : "upheld",
                                note: "",
                                confirmed: false,
                              })
                            }
                          >
                            Resolve request
                          </button>
                        </div>
                      ) : null}

                      {activeDispute ? (
                        <div className="hosted-panel auth-form" aria-label="Correction dispute workflow">
                          <h4>Active correction check</h4>
                          {activeDispute.loading ? (
                            <p className="hosted-subnote">Loading correction chain...</p>
                          ) : activeDispute.error ? (
                            <p role="alert" className="form-alert">
                              {activeDispute.error}
                            </p>
                          ) : activeDispute.head ? (
                            canWithdrawCorrectionAsModerator(activeDispute.head, permissions) ? (
                              <form className="auth-form" onSubmit={submitDisputeCorrectionWithdrawal}>
                                <p className="hosted-subnote">
                                  Active head: <strong>{formatCorrectionAction(activeDispute.head.action)}</strong> on{" "}
                                  <code>{activeDispute.head.relationship_id}</code> by @
                                  {activeDispute.head.author.handle} — &ldquo;{activeDispute.head.reason}&rdquo;.
                                  Withdraw this correction first before resolving the dispute as overturned.
                                </p>
                                <div className="field-group">
                                  <label className="field-label" htmlFor={`withdraw-dispute-${req.request_id}`}>
                                    Withdrawal reason (required)
                                  </label>
                                  <textarea
                                    id={`withdraw-dispute-${req.request_id}`}
                                    className="text-input"
                                    rows={2}
                                    maxLength={2000}
                                    value={activeDispute.reason}
                                    placeholder="Explain why the correction is being withdrawn"
                                    onChange={(event) =>
                                      setDisputeCorrection((prev) =>
                                        prev ? { ...prev, reason: event.target.value } : null,
                                      )
                                    }
                                  />
                                </div>
                                <label className="citizen-checkbox">
                                  <input
                                    type="checkbox"
                                    checked={activeDispute.confirmed}
                                    onChange={(event) =>
                                      setDisputeCorrection((prev) =>
                                        prev ? { ...prev, confirmed: event.target.checked } : null,
                                      )
                                    }
                                  />
                                  <span>Confirm withdrawing this active correction</span>
                                </label>
                                <div className="workspace-toolbar">
                                  <button type="submit" className="button-primary" disabled={busy || readOnly}>
                                    Withdraw active correction
                                  </button>
                                  <button
                                    type="button"
                                    className="button-secondary"
                                    onClick={() => setDisputeCorrection(null)}
                                  >
                                    Close
                                  </button>
                                </div>
                              </form>
                            ) : (
                              <div>
                                <p className="hosted-subnote">
                                  This correction chain is already withdrawn (latest event:{" "}
                                  {formatCorrectionAction(activeDispute.head.action)}). You can now resolve this dispute
                                  as overturned.
                                </p>
                                <div className="workspace-toolbar">
                                  <button
                                    type="button"
                                    className="button-primary"
                                    onClick={() =>
                                      setResolveDraft({
                                        request: req,
                                        outcome: "overturned",
                                        note: "",
                                        confirmed: false,
                                      })
                                    }
                                  >
                                    Resolve as overturned
                                  </button>
                                  <button
                                    type="button"
                                    className="button-secondary"
                                    onClick={() => setDisputeCorrection(null)}
                                  >
                                    Close
                                  </button>
                                </div>
                              </div>
                            )
                          ) : (
                            <p className="hosted-subnote">
                              {activeDispute.hiddenTarget
                                ? "This correction is currently hidden from the visible correction list. Restore it first to inspect and withdraw it."
                                : "Correction record was not found in the visible investigation correction list."}
                            </p>
                          )}
                        </div>
                      ) : null}

                      {activeResolve ? (
                        <form
                          className="hosted-panel auth-form"
                          aria-label="Resolve moderation request"
                          onSubmit={submitResolveRequest}
                        >
                          <h4>Resolve {req.kind}</h4>
                          <div className="field-group">
                            <label className="field-label" htmlFor={`resolve-outcome-${req.request_id}`}>
                              Outcome
                            </label>
                            <select
                              id={`resolve-outcome-${req.request_id}`}
                              className="text-input"
                              value={activeResolve.outcome}
                              onChange={(event) =>
                                setResolveDraft((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        outcome: event.target.value as ResolveDraft["outcome"],
                                      }
                                    : null,
                                )
                              }
                            >
                              {req.kind === "flag" ? (
                                <>
                                  <option value="actioned">Actioned</option>
                                  <option value="dismissed">Dismissed</option>
                                </>
                              ) : (
                                <>
                                  <option value="upheld">Upheld</option>
                                  <option value="overturned">Overturned</option>
                                  <option value="dismissed">Dismissed</option>
                                </>
                              )}
                            </select>
                          </div>
                          {req.kind === "dispute"
                          && req.target.kind === "moderation_action"
                          && activeResolve.outcome === "overturned"
                          && !hasPerm("admin:investigations")
                          && (req.target_summary.title?.startsWith("lock ")
                            || req.target_summary.title?.startsWith("unlock ")) ? (
                            <p className="hosted-subnote">
                              Reversing a lock or unlock moderation action also requires{" "}
                              <code>admin:investigations</code>.
                            </p>
                          ) : null}
                          <div className="field-group">
                            <label className="field-label" htmlFor={`resolve-note-${req.request_id}`}>
                              Resolution note (required)
                            </label>
                            <textarea
                              id={`resolve-note-${req.request_id}`}
                              className="text-input"
                              rows={2}
                              maxLength={1000}
                              value={activeResolve.note}
                              placeholder="Record the reason for this resolution"
                              onChange={(event) =>
                                setResolveDraft((prev) => (prev ? { ...prev, note: event.target.value } : null))
                              }
                            />
                          </div>
                          <label className="citizen-checkbox">
                            <input
                              type="checkbox"
                              checked={activeResolve.confirmed}
                              onChange={(event) =>
                                setResolveDraft((prev) =>
                                  prev ? { ...prev, confirmed: event.target.checked } : null,
                                )
                              }
                            />
                            <span>Confirm resolving as {activeResolve.outcome}</span>
                          </label>
                          <div className="workspace-toolbar">
                            <button type="submit" className="button-primary" disabled={busy || readOnly}>
                              Confirm resolution
                            </button>
                            <button
                              type="button"
                              className="button-secondary"
                              onClick={() => setResolveDraft(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}

          {section === "investigations" && (hasPerm("admin:investigations") || hasPerm("admin:moderation")) ? (
            <section className="citizen-stack">
              <div className="hosted-panel citizen-card">
                <div className="citizen-card-head">
                  <h2>Investigations</h2>
                  <button
                    type="button"
                    className="button-secondary"
                    disabled={busy || readOnly}
                    onClick={() => void loadSectionData()}
                  >
                    Refresh list
                  </button>
                </div>
                <p className="hosted-subnote">
                  Lock and unlock require <code>admin:investigations</code>. Hiding content and withdrawing corrections
                  require <code>admin:moderation</code>.
                </p>

                {actionDraft && actionDraft.source === "investigations"
                  ? renderModerationActionForm(actionDraft)
                  : null}

                <ul className="published-list">
                  {investigations.map((inv) => (
                    <li key={inv.investigation_id} className="hosted-panel citizen-card">
                      <div className="citizen-card-head">
                        <strong>{inv.title}</strong>
                        <div className="citizen-hero-badges">
                          <StatusBadge label={inv.locked ? "Locked" : "Open"} tone={inv.locked ? "warn" : "ok"} />
                          <StatusBadge label={inv.collection_id} tone="neutral" />
                        </div>
                      </div>
                      <p className="hosted-subnote">
                        <code>{inv.investigation_id}</code> · Created by @{inv.created_by.handle}
                      </p>
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className="button-secondary"
                          disabled={readOnly}
                          onClick={() => void inspectInvestigation(inv.investigation_id)}
                        >
                          Inspect content
                        </button>
                        {hasPerm("admin:investigations") ? (
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={busy || readOnly}
                            onClick={() =>
                              setActionDraft({
                                targetKind: "investigation",
                                targetId: inv.investigation_id,
                                targetLabel: inv.title,
                                action: inv.locked ? "unlock" : "lock",
                                requestId: null,
                                reasonCode: "other",
                                note: "",
                                confirmed: false,
                                source: "investigations",
                              })
                            }
                          >
                            {inv.locked ? "Unlock investigation" : "Lock investigation"}
                          </button>
                        ) : null}
                        {hasPerm("admin:moderation") ? (
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={busy || readOnly}
                            onClick={() =>
                              setActionDraft({
                                targetKind: "investigation",
                                targetId: inv.investigation_id,
                                targetLabel: inv.title,
                                action: "hide",
                                requestId: null,
                                reasonCode: "other",
                                note: "",
                                confirmed: false,
                                source: "investigations",
                              })
                            }
                          >
                            Hide investigation
                          </button>
                        ) : null}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>

              {hasPerm("admin:investigations") ? (
                <form
                  className="hosted-panel citizen-card auth-form"
                  aria-label="Lock or unlock investigation by ID"
                  onSubmit={submitDirectInvestigationLock}
                >
                  <h3>Lock or unlock investigation by ID</h3>
                  <div className="field-group">
                    <label className="field-label" htmlFor="direct-inv-id">
                      Investigation UUID
                    </label>
                    <input
                      id="direct-inv-id"
                      type="text"
                      className="text-input"
                      placeholder="UUID of the investigation"
                      value={directInvId}
                      onChange={(event) => setDirectInvId(event.target.value)}
                    />
                  </div>
                  <div className="workspace-toolbar">
                    <select
                      aria-label="Investigation lock action"
                      className="text-input"
                      value={directInvAction}
                      onChange={(event) => setDirectInvAction(event.target.value as "lock" | "unlock")}
                    >
                      <option value="lock">Lock investigation</option>
                      <option value="unlock">Unlock investigation</option>
                    </select>
                    <select
                      aria-label="Investigation lock reason"
                      className="text-input"
                      value={directInvReason}
                      onChange={(event) => setDirectInvReason(event.target.value as AdminReasonCode)}
                    >
                      {ADMIN_REASON_CODES.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label} ({opt.value})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="direct-inv-note">
                      Moderation note (required)
                    </label>
                    <textarea
                      id="direct-inv-note"
                      className="text-input"
                      rows={2}
                      maxLength={1000}
                      value={directInvNote}
                      placeholder="Explain why this investigation is being locked or unlocked"
                      onChange={(event) => setDirectInvNote(event.target.value)}
                    />
                  </div>
                  <label className="citizen-checkbox">
                    <input
                      type="checkbox"
                      checked={directInvConfirmed}
                      onChange={(event) => setDirectInvConfirmed(event.target.checked)}
                    />
                    <span>Confirm {directInvAction} on this investigation</span>
                  </label>
                  <button type="submit" className="button-primary" disabled={busy || readOnly}>
                    Confirm {directInvAction}
                  </button>
                </form>
              ) : null}

              {invInspectLoading ? (
                <p className="hosted-panel" role="status">
                  Loading investigation content...
                </p>
              ) : null}

              {inspectedInv ? (
                <section className="hosted-panel citizen-card" aria-label="Inspected investigation">
                  <div className="citizen-card-head">
                    <div>
                      <h3>{inspectedInv.title ?? inspectedInv.investigation_id}</h3>
                      <p className="hosted-subnote">
                        <code>{inspectedInv.investigation_id}</code> · Revision {inspectedInv.revision}
                      </p>
                    </div>
                    <StatusBadge
                      label={inspectedInv.locked ? "Locked" : "Open"}
                      tone={inspectedInv.locked ? "warn" : "ok"}
                    />
                  </div>

                  <div>
                    <h4>Corrections ({inspectedCorrections.length})</h4>
                    {inspectedCorrections.length === 0 ? (
                      <p className="hosted-subnote">No visible corrections.</p>
                    ) : (
                      <ul className="citizen-activity-list">
                        {inspectedCorrections.map((corr) => (
                          <li key={corr.correction_id} className="citizen-activity-item">
                            <div className="citizen-activity-meta">
                              <StatusBadge label={formatCorrectionAction(corr.action)} tone="info" />
                              <StatusBadge label={corr.active ? "Active" : "Inactive"} tone={corr.active ? "warn" : "neutral"} />
                              {corr.authority === "admin_upheld" ? (
                                <StatusBadge label="Kept after review" tone="ok" />
                              ) : null}
                              {corr.disputed ? <StatusBadge label="Disputed" tone="danger" /> : null}
                              <span>by @{corr.author.handle}</span>
                              <code>{corr.relationship_id}</code>
                            </div>
                            <p className="hosted-subnote">{corr.reason}</p>
                            <div className="workspace-toolbar">
                              {canWithdrawCorrectionAsModerator(corr, permissions) ? (
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={busy || readOnly}
                                  onClick={() =>
                                    setWithdrawDraft({
                                      investigationId: inspectedInv.investigation_id,
                                      correction: corr,
                                      reason: "",
                                      confirmed: false,
                                    })
                                  }
                                >
                                  Withdraw correction
                                </button>
                              ) : null}
                              {hasPerm("admin:moderation") ? (
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={busy || readOnly}
                                  onClick={() =>
                                    setActionDraft({
                                      targetKind: "correction",
                                      targetId: corr.correction_id,
                                      targetLabel: `${formatCorrectionAction(corr.action)} on ${corr.relationship_id}`,
                                      action: "hide",
                                      requestId: null,
                                      reasonCode: "other",
                                      note: "",
                                      confirmed: false,
                                      source: "investigations",
                                    })
                                  }
                                >
                                  Hide correction
                                </button>
                              ) : null}
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  {withdrawDraft ? (
                    <form
                      className="auth-form"
                      aria-label="Withdraw correction"
                      onSubmit={submitInvestigationCorrectionWithdrawal}
                    >
                      <h4>Withdraw correction {withdrawDraft.correction.correction_id.slice(0, 8)}</h4>
                      <div className="field-group">
                        <label className="field-label" htmlFor="inv-withdraw-reason">
                          Withdrawal reason (required)
                        </label>
                        <textarea
                          id="inv-withdraw-reason"
                          className="text-input"
                          rows={2}
                          maxLength={2000}
                          value={withdrawDraft.reason}
                          placeholder="Explain why this correction is being withdrawn"
                          onChange={(event) =>
                            setWithdrawDraft((prev) => (prev ? { ...prev, reason: event.target.value } : null))
                          }
                        />
                      </div>
                      <label className="citizen-checkbox">
                        <input
                          type="checkbox"
                          checked={withdrawDraft.confirmed}
                          onChange={(event) =>
                            setWithdrawDraft((prev) => (prev ? { ...prev, confirmed: event.target.checked } : null))
                          }
                        />
                        <span>Confirm withdrawing this correction</span>
                      </label>
                      <div className="workspace-toolbar">
                        <button type="submit" className="button-primary" disabled={busy || readOnly}>
                          Confirm withdrawal
                        </button>
                        <button
                          type="button"
                          className="button-secondary"
                          onClick={() => setWithdrawDraft(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  ) : null}

                  <div>
                    <h4>Comments ({inspectedComments.length})</h4>
                    {inspectedComments.length === 0 ? (
                      <p className="hosted-subnote">No visible comments.</p>
                    ) : (
                      <ul className="citizen-activity-list">
                        {inspectedComments.map((cmt) => (
                          <li key={cmt.comment_id} className="citizen-activity-item">
                            <div className="citizen-activity-meta">
                              <StatusBadge label={cmt.stance} tone="neutral" />
                              <StatusBadge label={cmt.state} tone="neutral" />
                              <span>by @{cmt.author.handle}</span>
                              <time dateTime={cmt.created_at}>{formatUtc(cmt.created_at)}</time>
                            </div>
                            <p className="hosted-subnote">{cmt.body || "(retracted)"}</p>
                            {hasPerm("admin:moderation") ? (
                              <div className="workspace-toolbar">
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={busy || readOnly}
                                  onClick={() =>
                                    setActionDraft({
                                      targetKind: "comment",
                                      targetId: cmt.comment_id,
                                      targetLabel: `Comment by @${cmt.author.handle}`,
                                      action: "hide",
                                      requestId: null,
                                      reasonCode: "other",
                                      note: "",
                                      confirmed: false,
                                      source: "investigations",
                                    })
                                  }
                                >
                                  Hide comment
                                </button>
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </section>
              ) : null}
            </section>
          ) : null}

          {section === "actions" && hasPerm("admin:moderation") ? (
            <section className="citizen-stack">
              <form
                className="hosted-panel citizen-card auth-form"
                aria-label="Apply moderation action"
                onSubmit={submitDirectModerationAction}
              >
                <h2>Apply moderation action</h2>
                <p className="hosted-subnote">
                  P0 hide/restore targets are <code>investigation</code>, <code>correction</code>, and{" "}
                  <code>comment</code> (contribution hiding is P1). Lock/unlock targets <code>investigation</code> only
                  and requires <code>admin:investigations</code>.
                </p>
                <div className="workspace-toolbar">
                  <select
                    aria-label="Target kind"
                    className="text-input"
                    value={directTargetKind}
                    onChange={(event) => {
                      const nextKind = event.target.value as ModerationTargetKind;
                      setDirectTargetKind(nextKind);
                      if (nextKind !== "investigation" && (directAction === "lock" || directAction === "unlock")) {
                        setDirectAction("hide");
                      }
                    }}
                  >
                    <option value="investigation">Investigation</option>
                    <option value="correction">Correction</option>
                    <option value="comment">Comment</option>
                  </select>
                  <select
                    aria-label="Moderation action kind"
                    className="text-input"
                    value={directAction}
                    onChange={(event) => setDirectAction(event.target.value as ModerationActionKind)}
                  >
                    <option value="hide">Hide</option>
                    <option value="restore">Restore</option>
                    {directTargetKind === "investigation" && hasPerm("admin:investigations") ? (
                      <>
                        <option value="lock">Lock</option>
                        <option value="unlock">Unlock</option>
                      </>
                    ) : null}
                  </select>
                  <select
                    aria-label="Moderation reason code"
                    className="text-input"
                    value={directReason}
                    onChange={(event) => setDirectReason(event.target.value as AdminReasonCode)}
                  >
                    {ADMIN_REASON_CODES.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label} ({opt.value})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="direct-target-id">
                    Target UUID
                  </label>
                  <input
                    id="direct-target-id"
                    type="text"
                    className="text-input"
                    placeholder="UUID of the target"
                    value={directTargetId}
                    onChange={(event) => setDirectTargetId(event.target.value)}
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="direct-action-note">
                    Moderation note (required)
                  </label>
                  <textarea
                    id="direct-action-note"
                    className="text-input"
                    rows={2}
                    maxLength={1000}
                    value={directNote}
                    placeholder="Record why this moderation action is being taken"
                    onChange={(event) => setDirectNote(event.target.value)}
                  />
                </div>
                <label className="citizen-checkbox">
                  <input
                    type="checkbox"
                    checked={directConfirmed}
                    onChange={(event) => setDirectConfirmed(event.target.checked)}
                  />
                  <span>
                    Confirm {directAction} on {directTargetKind}
                  </span>
                </label>
                <button type="submit" className="button-primary" disabled={busy || readOnly}>
                  Confirm action
                </button>
              </form>

              {actionDraft && actionDraft.source === "actions" ? renderModerationActionForm(actionDraft) : null}

              <section className="hosted-panel citizen-card">
                <h2>Moderation action history (GET /admin/moderation-actions)</h2>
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
                      <div className="workspace-toolbar">
                        <button
                          type="button"
                          className="button-secondary"
                          disabled={busy || readOnly}
                          onClick={() =>
                            setActionDraft({
                              targetKind: act.target.kind,
                              targetId: act.target.id,
                              targetLabel: act.target_summary.title ?? act.target.id,
                              action: act.target_summary.hidden ? "restore" : "hide",
                              requestId: null,
                              reasonCode: "other",
                              note: "",
                              confirmed: false,
                              source: "actions",
                            })
                          }
                        >
                          {act.target_summary.hidden ? `Restore ${act.target.kind}` : `Hide ${act.target.kind}`}
                        </button>
                        {act.target.kind === "investigation" && hasPerm("admin:investigations") ? (
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={busy || readOnly}
                            onClick={() =>
                              setActionDraft({
                                targetKind: "investigation",
                                targetId: act.target.id,
                                targetLabel: act.target_summary.title ?? act.target.id,
                                action: act.target_summary.locked ? "unlock" : "lock",
                                requestId: null,
                                reasonCode: "other",
                                note: "",
                                confirmed: false,
                                source: "actions",
                              })
                            }
                          >
                            {act.target_summary.locked ? "Unlock investigation" : "Lock investigation"}
                          </button>
                        ) : null}
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            </section>
          ) : null}

          {section === "controls" && hasPerm("admin:config") ? (
            <section className="hosted-panel citizen-card">
              <div className="citizen-card-head">
                <h2>Platform pause controls (admin:config)</h2>
                <StatusBadge label="P0 pauses only" tone="info" />
              </div>
              <p className="hosted-subnote">Quota values are set at deployment and are not editable in P0.</p>
              {pendingControlToggle ? (
                <div className="hosted-panel" aria-label="Confirm platform control change">
                  <p className="hosted-subnote">
                    Confirm setting <strong>{pendingControlToggle.key}</strong> to{" "}
                    <strong>{pendingControlToggle.enabled ? "open" : "paused"}</strong>?
                  </p>
                  <div className="workspace-toolbar">
                    <button
                      type="button"
                      className="button-primary"
                      disabled={busy || readOnly}
                      onClick={() => void confirmToggleControl()}
                    >
                      Confirm {pendingControlToggle.enabled ? "resume" : "pause"}
                    </button>
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() => setPendingControlToggle(null)}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : null}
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
                        disabled={busy || readOnly}
                        onClick={() => setPendingControlToggle({ key, enabled: !enabled })}
                      >
                        {enabled ? "Pause" : "Resume"}
                      </button>
                    </div>
                  ))}
                </div>
              ) : null}
            </section>
          ) : null}

          {section === "audit" && hasPerm("admin:audit") ? (
            <section className="hosted-panel citizen-card">
              <div className="citizen-card-head">
                <h2>Audit trail (admin:audit)</h2>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={busy || readOnly}
                  onClick={() => void loadSectionData()}
                >
                  Refresh audit
                </button>
              </div>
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
