"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { EvidenceRequestCard } from "@/components/evidence-request-card";
import { StatePanel } from "@/components/ui/state-panel";
import type { BadgeTone } from "@/components/ui/status-badge";
import { StatusBadge } from "@/hosted/components/status-badge";
import { DashboardShell, Meter } from "@/hosted/components/dashboard/dashboard-shell";
import { formatUtc } from "@/lib/investigation";
import {
  type LiveVisibility,
  type MyLiveContribution,
  type MyLiveInvestigation,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";
import {
  activityDisputableAction,
  CitizenApiError,
  correctionModerationOptions,
  createCitizenApiClient,
  createIdempotencyKey,
  formatCorrectionAction,
  investigationLockDisputableAction,
  mapCitizenApiError,
  REGISTRATION_CLOSED_MESSAGE,
  resolveCitizenLocale,
  submitCorrectionModerationRequest,
  submitModerationActionDispute,
  withVerifiedEmailTokenRetry,
  type ActivityPage,
  type CitizenComment,
  type CitizenCorrection,
  type CitizenInvestigationDetail,
  type CitizenInvestigationItem,
  type CitizenLocale,
  type CitizenMe,
  type DisputableModerationAction,
  type FollowsPage,
  type ModerationReasonCode,
  type MyModerationRequestItem,
} from "../../lib/citizen-api";
import {
  citizenIdToken,
  executeAccountClosure,
  GOOGLE_UNVERIFIED_MESSAGE,
  mapFirebaseAuthError,
  primarySignInProvider,
  reloadAndRefreshCitizenToken,
  resendCitizenVerification,
  signOutCitizen,
  subscribeCitizenSession,
  syncUnifiedLiveSession,
} from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import type {
  DiscoveryEvidenceRequest,
  PublicCitizenInvestigation,
} from "../../lib/citizen-prototype";
import {
  fetchMyContributions,
  fetchMyInvestigations,
  fetchPublicInvestigations,
  updateLiveVisibility,
} from "../../lib/live-api-client";
import { collectionLabel } from "../../lib/workspace-client";
import { CitizenDossierView } from "./citizen-dossier-view";
import { CitizenReceiptsPanel } from "./citizen-receipts-panel";
import { PortalContributionCard } from "./portal-contribution-card";
import { countOpenRequests } from "./portal-helpers";
import { PortalInvestigationCard, type PortalLiveInvestigationItem } from "./portal-investigation-card";
import { PortalOverview, type LoadStatus } from "./portal-overview";

type DashboardSection =
  | "overview"
  | "explore"
  | "reviews"
  | "requests"
  | "activity"
  | "settings";

type AccountLoadState =
  | { kind: "loading" }
  | { kind: "unverified" }
  | { kind: "registration_required" }
  | { kind: "closed"; message: string }
  | { kind: "needs_review"; message: string }
  | { kind: "backend_unavailable"; message: string }
  | { kind: "ready"; me: CitizenMe };

const LIMIT_LABELS: Record<keyof CitizenMe["limits"], string> = {
  investigations: "New investigations (24h)",
  contributions: "Evidence contributions (24h)",
  corrections: "Citizen corrections (24h)",
  comments: "Comments (24h)",
  moderation_requests: "Flags & disputes (24h)",
};

export function CitizenDashboard({
  config,
  catalogRequests,
  catalogInvestigations,
  unifiedLiveEnabled = false,
}: {
  config: CitizenClientConfig;
  catalogRequests: DiscoveryEvidenceRequest[];
  catalogInvestigations: PublicCitizenInvestigation[];
  unifiedLiveEnabled?: boolean;
}) {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [accountState, setAccountState] = useState<AccountLoadState>({ kind: "loading" });
  const [section, setSection] = useState<DashboardSection>("overview");

  // Registration completion state
  const [regLocale, setRegLocale] = useState<CitizenLocale>("en");
  const [regAccepted, setRegAccepted] = useState(false);
  const [regBusy, setRegBusy] = useState(false);
  const [regError, setRegError] = useState("");
  const [verifyNotice, setVerifyNotice] = useState("");

  // Live backend lists
  const [investigations, setInvestigations] = useState<CitizenInvestigationItem[]>([]);
  const [follows, setFollows] = useState<FollowsPage["items"]>([]);
  const [activity, setActivity] = useState<ActivityPage["items"]>([]);
  const [myModerationRequests, setMyModerationRequests] = useState<MyModerationRequestItem[]>([]);
  const [livePublicInvestigations, setLivePublicInvestigations] = useState<PublicLiveInvestigation[]>([]);
  const [myLiveInvestigations, setMyLiveInvestigations] = useState<MyLiveInvestigation[]>([]);
  const [myLiveContributions, setMyLiveContributions] = useState<MyLiveContribution[]>([]);
  const [livePublicStatus, setLivePublicStatus] = useState<LoadStatus>("idle");
  const [liveMineStatus, setLiveMineStatus] = useState<LoadStatus>("idle");
  const [livePublicError, setLivePublicError] = useState("");
  const [liveMineError, setLiveMineError] = useState("");
  const [onlyFollowing, setOnlyFollowing] = useState(false);
  const [onlyOpenRequests, setOnlyOpenRequests] = useState(false);
  const [onlyMine, setOnlyMine] = useState(false);
  const [listError, setListError] = useState("");

  // Contribution form
  const [contribInvId, setContribInvId] = useState("");
  const [contribReqId, setContribReqId] = useState("");
  const [contribUrl, setContribUrl] = useState("");
  const [contribNote, setContribNote] = useState("");
  const [contribBusy, setContribBusy] = useState(false);
  const [contribError, setContribError] = useState("");
  const [contribResult, setContribResult] = useState("");

  // Corrections & comments inspector
  const [inspectInvId, setInspectInvId] = useState("");
  const [inspectedInvestigation, setInspectedInvestigation] = useState<CitizenInvestigationDetail | null>(null);
  const [corrections, setCorrections] = useState<CitizenCorrection[]>([]);
  const [comments, setComments] = useState<CitizenComment[]>([]);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectError, setInspectError] = useState("");
  const [commentBody, setCommentBody] = useState("");
  const [commentStance, setCommentStance] = useState<"supports" | "disputes" | "context" | "question">("context");
  const [commentVersionId, setCommentVersionId] = useState("");
  const [commentFeedback, setCommentFeedback] = useState("");

  // Moderation-action dispute state (personal activity & investigation lock)
  const [activeDispute, setActiveDispute] = useState<DisputableModerationAction | null>(null);
  const [disputeReason, setDisputeReason] = useState<ModerationReasonCode>("other");
  const [disputeNote, setDisputeNote] = useState("");
  const [disputeKey, setDisputeKey] = useState("");
  const [disputeBusy, setDisputeBusy] = useState(false);
  const [disputeNotice, setDisputeNotice] = useState("");
  const [disputeError, setDisputeError] = useState("");

  // Correction moderation request state (disputes disallowed on withdraw, flags allowed)
  const [activeCorrectionReq, setActiveCorrectionReq] = useState<{
    correctionId: string;
    investigationId: string;
    kind: "flag" | "dispute";
  } | null>(null);
  const [corrReqReason, setCorrReqReason] = useState<ModerationReasonCode>("wrong_correction");
  const [corrReqNote, setCorrReqNote] = useState("");
  const [corrReqKey, setCorrReqKey] = useState("");
  const [corrReqBusy, setCorrReqBusy] = useState(false);
  const [corrReqError, setCorrReqError] = useState("");

  // Own correction lifecycle (withdraw / supersede)
  const [activeCorrLifecycle, setActiveCorrLifecycle] = useState<{
    correction: CitizenCorrection;
    action: "withdraw" | "supersede";
  } | null>(null);
  const [corrLifeReason, setCorrLifeReason] = useState("");
  const [corrLifeKey, setCorrLifeKey] = useState("");
  const [corrLifeBusy, setCorrLifeBusy] = useState(false);
  const [corrLifeError, setCorrLifeError] = useState("");

  // Comment retraction & private receipts
  const [retractBusyId, setRetractBusyId] = useState<string | null>(null);
  const [openedReceiptId, setOpenedReceiptId] = useState<string | null>(null);
  const [receiptRefreshToken, setReceiptRefreshToken] = useState(0);

  // Account & sessions state
  const [sessionBusy, setSessionBusy] = useState(false);
  const [sessionNotice, setSessionNotice] = useState("");
  const [closeConfirm, setCloseConfirm] = useState("");
  const [closePassword, setClosePassword] = useState("");
  const [closeBusy, setCloseBusy] = useState(false);
  const [closeNotice, setCloseNotice] = useState("");
  const [closeError, setCloseError] = useState("");
  const [providerNotice, setProviderNotice] = useState("");

  useEffect(() => {
    return subscribeCitizenSession(
      config,
      (nextUser) => {
        setUser(nextUser);
        setAuthReady(true);
      },
      setProviderNotice,
    );
  }, [config]);

  const api = useMemo(() => {
    if (!user) return null;
    return createCitizenApiClient((forceRefresh) => citizenIdToken(config, user, forceRefresh));
  }, [config, user]);

  const loadAccount = useCallback(async () => {
    if (!user || !api) return;
    if (!user.emailVerified) {
      try {
        const refreshed = await reloadAndRefreshCitizenToken(config, user);
        if (!refreshed.emailVerified) {
          setAccountState({ kind: "unverified" });
          return;
        }
      } catch {
        setAccountState({ kind: "unverified" });
        return;
      }
    }
    if (!config.apiConfigured) {
      setAccountState({
        kind: "backend_unavailable",
        message: "You are signed in, but the citizen service is not connected on this site yet.",
      });
      return;
    }
    setAccountState((prev) => (prev.kind === "ready" ? prev : { kind: "loading" }));
    try {
      const me = await withVerifiedEmailTokenRetry(
        (forceRefresh) => api.getMe(undefined, forceRefresh),
        () => user.emailVerified,
      );
      setAccountState({ kind: "ready", me });
    } catch (err) {
      if (err instanceof CitizenApiError) {
        if (err.status === 401) {
          await signOutCitizen(config).catch(() => {});
          return;
        }
        if (err.status === 403 && err.detail === "Email verification required") {
          setAccountState({ kind: "unverified" });
          return;
        }
        if (err.status === 403 && err.detail === "Registration required") {
          setAccountState({ kind: "registration_required" });
          return;
        }
        if (err.status === 403 && err.detail === "Account closed") {
          await signOutCitizen(config).catch(() => {});
          setAccountState({ kind: "closed", message: mapCitizenApiError(err) });
          return;
        }
        if (err.status === 403 && err.detail === "Sign-in methods need review") {
          setAccountState({ kind: "needs_review", message: mapCitizenApiError(err) });
          return;
        }
        setAccountState({ kind: "backend_unavailable", message: mapCitizenApiError(err) });
        return;
      }
      setAccountState({
        kind: "backend_unavailable",
        message: "The citizen service is unavailable right now.",
      });
    }
  }, [api, config, user]);

  useEffect(() => {
    if (!authReady || !user) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadAccount();
    });
    return () => {
      cancelled = true;
    };
  }, [authReady, loadAccount, user]);

  const loadLists = useCallback(async () => {
    if (!api || accountState.kind !== "ready" || accountState.me.status === "suspended") return;
    setListError("");
    try {
      const [invPage, followPage, actPage, modReqPage] = await Promise.all([
        api.listInvestigations({
          following: onlyFollowing ? true : undefined,
          open_requests: onlyOpenRequests ? true : undefined,
          limit: 20,
        }),
        api.listFollows({ limit: 20 }),
        api.listActivity({ limit: 20 }),
        api.listMyModerationRequests({ limit: 20 }),
      ]);
      setInvestigations(invPage.items);
      setFollows(followPage.items);
      setActivity(actPage.items);
      setMyModerationRequests(modReqPage.items);
      setReceiptRefreshToken((n) => n + 1);
    } catch (err) {
      setListError(mapCitizenApiError(err));
    }
  }, [accountState, api, onlyFollowing, onlyOpenRequests]);

  const loadLiveDirectory = useCallback(async () => {
    if (!unifiedLiveEnabled || !user) return;
    setLivePublicStatus((prev) => (prev === "ready" ? "ready" : "loading"));
    setLiveMineStatus((prev) => (prev === "ready" ? "ready" : "loading"));
    let token = "";
    try {
      token = await citizenIdToken(config, user);
      void syncUnifiedLiveSession(token);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not authenticate with the live investigation service.";
      setLivePublicStatus("error");
      setLiveMineStatus("error");
      setLivePublicError(msg);
      setLiveMineError(msg);
      return;
    }

    const [pubRes, mineRes, contribRes] = await Promise.allSettled([
      fetchPublicInvestigations(),
      fetchMyInvestigations(token),
      fetchMyContributions(token),
    ]);

    if (pubRes.status === "fulfilled") {
      setLivePublicInvestigations(pubRes.value.filter((item) => item.visibility !== "private"));
      setLivePublicStatus("ready");
      setLivePublicError("");
    } else {
      setLivePublicStatus("error");
      setLivePublicError(
        pubRes.reason instanceof Error
          ? pubRes.reason.message
          : "Could not load live public investigations.",
      );
    }

    if (mineRes.status === "fulfilled" && contribRes.status === "fulfilled") {
      setMyLiveInvestigations(mineRes.value);
      setMyLiveContributions(contribRes.value);
      setLiveMineStatus("ready");
      setLiveMineError("");
    } else {
      if (mineRes.status === "fulfilled") setMyLiveInvestigations(mineRes.value);
      if (contribRes.status === "fulfilled") setMyLiveContributions(contribRes.value);
      const reason = mineRes.status === "rejected" ? mineRes.reason : contribRes.status === "rejected" ? contribRes.reason : null;
      setLiveMineStatus("error");
      setLiveMineError(
        reason instanceof Error ? reason.message : "Could not load your live investigations and contributions.",
      );
    }
  }, [config, unifiedLiveEnabled, user]);

  const handleUpdateLiveVisibility = useCallback(
    async (jobId: string, nextVisibility: LiveVisibility) => {
      if (!user) throw new Error("Sign in to update investigation visibility.");
      const token = await citizenIdToken(config, user);
      await updateLiveVisibility(jobId, nextVisibility, token);
      await loadLiveDirectory();
    },
    [config, loadLiveDirectory, user],
  );

  useEffect(() => {
    if (!unifiedLiveEnabled || !user) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadLiveDirectory();
    });
    return () => {
      cancelled = true;
    };
  }, [loadLiveDirectory, unifiedLiveEnabled, user]);

  useEffect(() => {
    if (accountState.kind !== "ready") return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadLists();
    });
    return () => {
      cancelled = true;
    };
  }, [accountState.kind, loadLists]);

  async function handleRefreshVerification() {
    if (!user) return;
    setVerifyNotice("");
    setRegError("");
    try {
      const { emailVerified } = await reloadAndRefreshCitizenToken(config, user);
      if (!emailVerified) {
        setVerifyNotice(
          config.passwordAuthEnabled
            ? "Email is still unverified. Open the link from your inbox, then check again."
            : GOOGLE_UNVERIFIED_MESSAGE,
        );
        return;
      }
      await loadAccount();
    } catch (err) {
      setRegError(mapFirebaseAuthError(err));
    }
  }

  async function handleResendVerification() {
    if (!user) return;
    setVerifyNotice("");
    setRegError("");
    try {
      await resendCitizenVerification(user);
      setVerifyNotice("Verification email sent.");
    } catch (err) {
      setRegError(mapFirebaseAuthError(err));
    }
  }

  async function handleCompleteRegistration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api) return;
    setRegError("");
    if (!regAccepted) {
      setRegError("Accept the current terms version to complete registration.");
      return;
    }
    setRegBusy(true);
    try {
      await api.register({ terms_version: config.termsVersion, locale: regLocale });
      await loadAccount();
    } catch (err) {
      setRegError(mapCitizenApiError(err));
    } finally {
      setRegBusy(false);
    }
  }

  async function handleToggleFollow(item: CitizenInvestigationItem) {
    if (!api) return;
    setListError("");
    try {
      if (item.following) {
        await api.unfollowInvestigation(item.investigation_id);
      } else {
        await api.followInvestigation(item.investigation_id);
      }
      await loadLists();
    } catch (err) {
      setListError(mapCitizenApiError(err));
    }
  }

  async function handleAddContribution(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api) return;
    setContribError("");
    setContribResult("");
    if (!contribInvId.trim() || !/^https?:\/\//i.test(contribUrl.trim())) {
      setContribError("Select an investigation ID and enter a valid source URL.");
      return;
    }
    setContribBusy(true);
    try {
      const res = await api.addContribution(contribInvId.trim(), {
        submitted_url: contribUrl.trim(),
        evidence_request_id: contribReqId.trim() || null,
        note: contribNote.trim() || undefined,
      });
      setContribResult(`Contribution accepted (receipt ${res.receipt_id}, revision ${res.accepted_revision}).`);
      setContribUrl("");
      setContribNote("");
      await loadAccount();
      await loadLists();
    } catch (err) {
      setContribError(mapCitizenApiError(err));
    } finally {
      setContribBusy(false);
    }
  }

  async function inspectInvestigationById(investigationId: string) {
    const trimmed = investigationId.trim();
    if (!api || !trimmed) return;
    setInspectError("");
    setInspectBusy(true);
    try {
      const [detail, corr, comm] = await Promise.all([
        api.getInvestigation(trimmed),
        api.listCorrections(trimmed, true),
        api.listComments(trimmed, { limit: 20 }),
      ]);
      setInspectedInvestigation(detail);
      setCorrections(corr.items);
      setComments(comm.items);
      if (detail.current_version && !commentVersionId) {
        setCommentVersionId(detail.current_version.version_record_id);
      }
    } catch (err) {
      setInspectedInvestigation(null);
      setCorrections([]);
      setComments([]);
      setInspectError(mapCitizenApiError(err));
    } finally {
      setInspectBusy(false);
    }
  }

  async function handleInspectInvestigation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await inspectInvestigationById(inspectInvId);
  }

  function openModerationDispute(action: DisputableModerationAction) {
    setActiveDispute(action);
    setDisputeReason("other");
    setDisputeNote("");
    setDisputeKey(createIdempotencyKey("dsp"));
    setDisputeError("");
    setDisputeNotice("");
  }

  function closeModerationDispute() {
    setActiveDispute(null);
    setDisputeError("");
  }

  function openCorrectionModerationRequest(correction: CitizenCorrection, kind: "flag" | "dispute") {
    const options = correctionModerationOptions(correction);
    if (kind === "dispute" && !options.canDispute) return;
    setActiveCorrectionReq({
      correctionId: correction.correction_id,
      investigationId: correction.investigation_id,
      kind,
    });
    setCorrReqReason(kind === "dispute" ? "wrong_correction" : "other");
    setCorrReqNote("");
    setCorrReqKey(createIdempotencyKey("mod"));
    setCorrReqError("");
    setDisputeNotice("");
  }

  function closeCorrectionModerationRequest() {
    setActiveCorrectionReq(null);
    setCorrReqError("");
  }

  async function handleSubmitCorrectionModerationRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !activeCorrectionReq) return;
    setCorrReqError("");
    setDisputeNotice("");
    setCorrReqBusy(true);
    try {
      const target = activeCorrectionReq;
      const result = await submitCorrectionModerationRequest(api, {
        correctionId: target.correctionId,
        kind: target.kind,
        reasonCode: corrReqReason,
        note: corrReqNote,
        idempotencyKey: corrReqKey || createIdempotencyKey("mod"),
      });
      if (result.outcome === "submitted") {
        setActiveCorrectionReq(null);
        setCorrReqNote("");
        setDisputeNotice(result.message);
        await loadAccount();
        await loadLists();
        await inspectInvestigationById(target.investigationId);
      } else if (result.outcome === "stale") {
        setActiveCorrectionReq(null);
        setCorrReqNote("");
        setDisputeNotice(result.message);
        await loadLists();
        await inspectInvestigationById(target.investigationId);
      } else {
        setCorrReqError(result.message);
      }
    } finally {
      setCorrReqBusy(false);
    }
  }

  async function handleSubmitCorrectionLifecycle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !activeCorrLifecycle || !inspectedInvestigation?.current_version?.machine_version_id) return;
    const reason = corrLifeReason.trim();
    if (!reason) {
      setCorrLifeError("Enter a reason for this update.");
      return;
    }
    setCorrLifeBusy(true);
    setCorrLifeError("");
    setDisputeNotice("");
    try {
      const target = activeCorrLifecycle;
      const res = await api.submitCorrection(target.correction.investigation_id, {
        action: target.action,
        target_version_record_id: target.correction.target_version_record_id,
        relationship_id: target.correction.relationship_id,
        prior_correction_id: target.correction.correction_id,
        reason,
        expected_machine_version_id: inspectedInvestigation.current_version.machine_version_id,
        expected_revision: inspectedInvestigation.revision,
        idempotency_key: corrLifeKey || createIdempotencyKey("cor"),
      });
      setActiveCorrLifecycle(null);
      setCorrLifeReason("");
      setDisputeNotice(
        `Correction ${target.action === "withdraw" ? "withdrawn" : "superseded"} (${res.correction.correction_id.slice(0, 8)}).`,
      );
      await loadAccount();
      await loadLists();
      await inspectInvestigationById(target.correction.investigation_id);
    } catch (err) {
      setCorrLifeError(mapCitizenApiError(err));
    } finally {
      setCorrLifeBusy(false);
    }
  }

  async function handleRetractComment(commentId: string) {
    if (!api || !inspectInvId.trim()) return;
    setInspectError("");
    setCommentFeedback("");
    setRetractBusyId(commentId);
    try {
      await api.retractComment(commentId);
      setCommentFeedback("Comment retracted.");
      const comm = await api.listComments(inspectInvId.trim(), { limit: 20 });
      setComments(comm.items);
      await loadLists();
    } catch (err) {
      setInspectError(mapCitizenApiError(err));
    } finally {
      setRetractBusyId(null);
    }
  }

  async function handleSubmitModerationDispute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !activeDispute) return;
    setDisputeError("");
    setDisputeNotice("");
    setDisputeBusy(true);
    try {
      const result = await submitModerationActionDispute(api, activeDispute, {
        reasonCode: disputeReason,
        note: disputeNote,
        idempotencyKey: disputeKey || createIdempotencyKey("dsp"),
      });
      if (result.outcome === "submitted") {
        const target = activeDispute;
        setActiveDispute(null);
        setDisputeNote("");
        setDisputeNotice(result.message);
        await loadAccount();
        await loadLists();
        if (target.source === "investigation" && target.investigationId) {
          await inspectInvestigationById(target.investigationId);
        }
      } else if (result.outcome === "stale") {
        const target = activeDispute;
        setActiveDispute(null);
        setDisputeNote("");
        setDisputeNotice(result.message);
        await loadLists();
        if (target.source === "investigation" && target.investigationId) {
          await inspectInvestigationById(target.investigationId);
        }
      } else {
        setDisputeError(result.message);
      }
    } finally {
      setDisputeBusy(false);
    }
  }

  async function handlePostComment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api || !inspectInvId.trim() || !commentVersionId.trim() || !commentBody.trim()) return;
    setInspectError("");
    setCommentFeedback("");
    try {
      await api.createComment(inspectInvId.trim(), {
        target: { kind: "version", version_record_id: commentVersionId.trim() },
        reply_to: null,
        stance: commentStance,
        body: commentBody.trim(),
      });
      setCommentBody("");
      setCommentFeedback("Comment posted.");
      const comm = await api.listComments(inspectInvId.trim(), { limit: 20 });
      setComments(comm.items);
    } catch (err) {
      setInspectError(mapCitizenApiError(err));
    }
  }

  async function handleRevokeSessions() {
    if (!api) return;
    setSessionBusy(true);
    setSessionNotice("");
    try {
      await api.revokeSessions();
      await signOutCitizen(config);
      setSessionNotice("All sessions have been revoked. Sign in again to continue.");
    } catch (err) {
      setSessionNotice(mapCitizenApiError(err));
    } finally {
      setSessionBusy(false);
    }
  }

  async function handleCloseAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user || !api) return;
    setCloseError("");
    setCloseNotice("");
    if (closeConfirm.trim().toLowerCase() !== "close") {
      setCloseError('Type "close" to confirm account closure.');
      return;
    }
    setCloseBusy(true);
    try {
      const outcome = await executeAccountClosure(
        config,
        user,
        () => api.closeAccount(),
        closePassword || undefined,
      );
      setCloseConfirm("");
      setClosePassword("");
      setCloseNotice(outcome.message);
    } catch (err) {
      setCloseError(err instanceof CitizenApiError ? mapCitizenApiError(err) : mapFirebaseAuthError(err));
    } finally {
      setCloseBusy(false);
    }
  }

  if (!authReady) {
    return (
      <StatePanel
        kind="loading"
        title="Loading citizen dashboard"
        description="Checking your Firebase authentication session."
      />
    );
  }

  if (!user) {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="dashboard-gate-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">Citizen Portal</p>
            <h1 id="dashboard-gate-title">Sign in to open your citizen dashboard</h1>
          </div>
          {config.mode === "emulator" ? <StatusBadge label="Auth emulator" tone="info" /> : null}
        </div>
        <p className="hosted-subnote">
          Public investigations remain readable without an account. Sign in with{" "}
          {config.passwordAuthEnabled ? "Google or email and password" : "Google"} to access citizen participation:
        </p>
        <div className="grid gap-3 sm:grid-cols-2" data-section="portal-capabilities">
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">Explore investigations needing evidence</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">
              Filter active investigations by open evidence requests and see which claims still lack primary sources.
            </p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">Follow &amp; start investigations</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">
              Follow ongoing cases or start a public-web investigation from an article URL.
            </p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">Contribute sources &amp; track receipts</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">
              Submit primary documents for open evidence gaps and monitor private collection receipts as new versions publish.
            </p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">Review corrections &amp; activity</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">
              Inspect version history, challenge model suggestions with reasons, and review your recent processing status.
            </p>
          </div>
        </div>
        {config.registrationOpen ? null : (
          <p className="hosted-subnote">New citizen registrations are closed right now.</p>
        )}
        {closeNotice ? (
          <p role="status" className="hosted-panel">
            {closeNotice}
          </p>
        ) : null}
        {sessionNotice ? (
          <p role="status" className="hosted-panel">
            {sessionNotice}
          </p>
        ) : null}
        {providerNotice ? (
          <p role="status" className="hosted-panel">
            {providerNotice}
          </p>
        ) : null}
        <div className="workspace-toolbar">
          <Link href="/login" className="button-primary">
            Sign in
          </Link>
          {unifiedLiveEnabled ? (
            <Link href="/investigations/new" className="button-secondary">
              Start investigation
            </Link>
          ) : null}
          {config.registrationOpen ? (
            <Link href="/register" className="button-secondary">
              Create citizen account
            </Link>
          ) : null}
          <Link href="/cases" className="button-secondary">
            Explore public investigations
          </Link>
        </div>
      </section>
    );
  }

  if (accountState.kind === "loading") {
    return (
      <StatePanel
        kind="loading"
        title="Loading citizen account"
        description="Fetching your account profile, quotas, and platform controls."
      />
    );
  }

  if (accountState.kind === "unverified") {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="verify-gate-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">Email verification required</p>
            <h1 id="verify-gate-title">Verify your email address to continue</h1>
          </div>
          <StatusBadge label="Unverified" tone="warn" />
        </div>
        {config.passwordAuthEnabled ? (
          <p className="hosted-subnote">
            Signed in as <code>{user.email}</code>. Open the verification link sent to your inbox, then refresh your
            session below.
          </p>
        ) : (
          <p className="hosted-subnote">
            Signed in as <code>{user.email}</code>, but your Google Account reports this address as unverified.
            Civiscope doesn&apos;t send verification emails, so verify the address in your Google Account, then check
            again.
          </p>
        )}
        {verifyNotice ? <p role="status" className="hosted-subnote">{verifyNotice}</p> : null}
        {regError ? <p role="alert" className="form-alert">{regError}</p> : null}
        <div className="workspace-toolbar">
          <button type="button" className="button-primary" onClick={handleRefreshVerification}>
            {config.passwordAuthEnabled ? "I have verified my email" : "Check again"}
          </button>
          {config.passwordAuthEnabled ? (
            <button type="button" className="button-secondary" onClick={handleResendVerification}>
              Resend verification email
            </button>
          ) : null}
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            Sign out
          </button>
        </div>
      </section>
    );
  }

  if (accountState.kind === "registration_required" && !config.registrationOpen) {
    // Signed in to Firebase but no Civiscope account, and the deployment doesn't offer
    // registration. Nothing is sent: the API would refuse it anyway.
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="registration-closed-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">Registration closed</p>
            <h1 id="registration-closed-title">No Civiscope account for this sign-in</h1>
          </div>
          <StatusBadge label="Registration closed" tone="warn" />
        </div>
        <p role="status" className="hosted-subnote">
          {REGISTRATION_CLOSED_MESSAGE}
        </p>
        <p className="hosted-subnote">
          Signed in as <code>{user.email}</code>. If you registered with another account, sign out and sign in with
          that one.
        </p>
        <div className="workspace-toolbar">
          <button type="button" className="button-primary" onClick={() => void signOutCitizen(config)}>
            Sign out
          </button>
          <Link href="/cases" className="button-secondary">
            Browse public dossiers
          </Link>
        </div>
      </section>
    );
  }

  if (accountState.kind === "registration_required") {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="complete-reg-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">Finish registration</p>
            <h1 id="complete-reg-title">Complete your Civiscope citizen registration</h1>
          </div>
          <StatusBadge label="Verified email" tone="ok" />
        </div>
        <p className="hosted-subnote">
          Your email (<code>{user.email}</code>) is verified. Choose your preferred language and accept the current
          terms to receive your citizen handle.
        </p>
        <form className="auth-form" onSubmit={handleCompleteRegistration} noValidate>
          <div className="field-group">
            <label className="field-label" htmlFor="dash-reg-locale">
              Preferred language (set at registration)
            </label>
            <select
              id="dash-reg-locale"
              className="field-input"
              value={regLocale}
              onChange={(event) => setRegLocale(event.target.value === "fr" ? "fr" : "en")}
            >
              <option value="en">English (en)</option>
              <option value="fr">Français (fr)</option>
            </select>
          </div>
          <label className="auth-checkbox-row">
            <input
              type="checkbox"
              checked={regAccepted}
              onChange={(event) => setRegAccepted(event.target.checked)}
            />
            <span>I accept the Civiscope citizen participation terms (<code>{config.termsVersion}</code>).</span>
          </label>
          {regError ? <p role="alert" className="form-alert">{regError}</p> : null}
          <div className="workspace-toolbar">
            <button type="submit" className="button-primary" disabled={regBusy}>
              {regBusy ? "Registering..." : "Complete registration"}
            </button>
            <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
              Sign out
            </button>
          </div>
        </form>
      </section>
    );
  }

  if (accountState.kind === "needs_review" || accountState.kind === "closed") {
    return (
      <section className="hosted-panel citizen-card">
        <div className="citizen-card-head">
          <h1>Account action required</h1>
          <StatusBadge label="Blocked" tone="danger" />
        </div>
        <p role="alert">{accountState.message}</p>
        <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
          Sign out
        </button>
      </section>
    );
  }

  const me = accountState.kind === "ready" ? accountState.me : null;
  const backendAvailable = me !== null;
  const isSuspended = me?.status === "suspended";
  const isReadOnly = me?.access_mode === "read_only";
  const canWrite = backendAvailable && !isSuspended && !isReadOnly && config.writes;
  // Session cut and closure are writes too, so they follow the web switch and the API's mode.
  // A suspended account can still cut its sessions, so this one doesn't look at suspension.
  const accountWritesOpen = backendAvailable && !isReadOnly && config.writes;
  const provider = primarySignInProvider(user);

  const nonSyntheticInvestigations = unifiedLiveEnabled
    ? investigations.filter((inv) => inv.work !== "synthetic")
    : investigations;
  const liveOpenInvestigations = unifiedLiveEnabled
    ? livePublicInvestigations.filter(
        (inv) => inv.visibility === "public_open" && inv.openRequestCount > 0,
      )
    : [];
  const myRoleByJobId = new Map(myLiveInvestigations.map((item) => [item.id, item.role]));
  const titleByJobId = new Map<string, string>();
  for (const item of livePublicInvestigations) titleByJobId.set(item.id, item.title);
  for (const item of myLiveInvestigations) titleByJobId.set(item.id, item.title);

  const displayedLiveInvestigations: PortalLiveInvestigationItem[] =
    !unifiedLiveEnabled || onlyFollowing
      ? []
      : onlyMine
        ? myLiveInvestigations.filter((inv) => !onlyOpenRequests || inv.openRequestCount > 0)
        : livePublicInvestigations
            .filter(
              (inv) => inv.visibility !== "private" && (!onlyOpenRequests || inv.openRequestCount > 0),
            )
            .map((inv) => {
              const role = myRoleByJobId.get(inv.id);
              return role ? { ...inv, role } : inv;
            });

  const needsEvidenceCount =
    liveOpenInvestigations.length +
    nonSyntheticInvestigations.filter((inv) => inv.open_requests > 0).length;
  const myInvestigationsCount =
    (unifiedLiveEnabled ? myLiveInvestigations.length : 0) +
    (me ? nonSyntheticInvestigations.filter((inv) => inv.created_by.handle === me.handle).length : 0);
  const exploreTotalCount =
    (unifiedLiveEnabled ? livePublicInvestigations.length : 0) + nonSyntheticInvestigations.length;
  const displayedInvestigations =
    onlyMine && me
      ? nonSyntheticInvestigations.filter((inv) => inv.created_by.handle === me.handle)
      : nonSyntheticInvestigations;

  const NAV_ITEMS: { id: DashboardSection; label: string; count?: number; group: string }[] = [
    { id: "overview", label: "Overview", group: "Participate" },
    {
      id: "explore",
      label: "Explore investigations",
      count: exploreTotalCount || catalogInvestigations.length,
      group: "Participate",
    },
    {
      id: "requests",
      label: "Contribute & requests",
      count: needsEvidenceCount || catalogRequests.length,
      group: "Participate",
    },
    { id: "reviews", label: "Reviews & corrections", group: "History & account" },
    {
      id: "activity",
      label: "Activity & follows",
      count: (unifiedLiveEnabled ? myLiveContributions.length : 0) + activity.length,
      group: "History & account",
    },
    { id: "settings", label: "Account & sessions", group: "History & account" },
  ];

  const activeLiveExploreStatus = onlyMine ? liveMineStatus : livePublicStatus;
  const activeLiveExploreError = onlyMine ? liveMineError : livePublicError;

  return (
    <DashboardShell
      eyebrow="Citizen portal"
      tablistLabel="Citizen dashboard sections"
      sections={NAV_ITEMS}
      active={section}
      primaryAction={unifiedLiveEnabled ? { href: "/investigations/new", label: "Start investigation" } : undefined}
      onSelect={(id) => {
        setSection(id as DashboardSection);
        if (id === "activity" || id === "explore") void loadLists();
        if (id === "explore" || id === "requests" || id === "overview" || id === "activity") {
          void loadLiveDirectory();
        }
      }}
    >
      <header className="citizen-hero portal-welcome">
        <div className="citizen-hero-identity">
          <p className="hosted-kicker">Citizen portal</p>
          <h1>{me ? `@${me.handle}` : user.email ?? "Signed-in citizen"}</h1>
          <p className="portal-welcome-lead">
            Discover public investigations that need primary sources, follow your own dossiers, and check contribution outcomes.
          </p>
          <p className="citizen-hero-meta">
            {!user.emailVerified ? <StatusBadge label="Email not verified" tone="warn" /> : null}
            {me ? (
              <>
                {me.status === "suspended" ? <StatusBadge label="Suspended" tone="danger" /> : null}
                {me.access_mode === "read_only" ? <StatusBadge label="Read-only mode" tone="warn" /> : null}
              </>
            ) : (
              <StatusBadge label="Citizen service unavailable" tone="warn" />
            )}
            {config.mode === "emulator" ? <span>Local sign-in emulator</span> : null}
          </p>
        </div>
        <div className="citizen-hero-actions">
          {unifiedLiveEnabled ? (
            <Link href="/investigations/new" className="button-primary">
              Start investigation
            </Link>
          ) : null}
          {me?.account_type === "administrator" ? (
            <Link href="/admin" className="button-secondary">
              Administrator console
            </Link>
          ) : null}
          <Link href="/cases" className="button-secondary">
            Published cases
          </Link>
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            Sign out
          </button>
        </div>
      </header>

      {accountState.kind === "backend_unavailable" ? (
        <div className="hosted-banner-note" role="status">
          <strong>You are signed in, but the citizen service is unavailable:</strong>{" "}
          {accountState.message} Reading still works; actions that change a case stay off until the service is back.
        </div>
      ) : null}

      {isSuspended && me?.restriction ? (
        <div className="hosted-banner-note" role="alert">
          <strong>Account suspended:</strong> Reason <code>{me.restriction.reason_code}</code>.
          {me.restriction.ends_at ? ` Ends at ${formatUtc(me.restriction.ends_at)}.` : " No end date set."} You can
          still inspect your account state and revoke sessions under Account &amp; sessions.
        </div>
      ) : null}

      {isReadOnly ? (
        <div className="hosted-banner-note" role="status">
          <strong>Hosted access is read-only:</strong> Investigation reads and activity remain available; creating
          investigations, contributions, corrections, and comments is temporarily disabled.
        </div>
      ) : null}

        <div className="platform-content">
          {section === "overview" ? (
            <PortalOverview
              unifiedLiveEnabled={unifiedLiveEnabled}
              backendAvailable={backendAvailable}
              livePublicStatus={livePublicStatus}
              liveMineStatus={liveMineStatus}
              livePublicError={livePublicError}
              liveMineError={liveMineError}
              liveOpenInvestigations={liveOpenInvestigations}
              myLiveInvestigations={myLiveInvestigations}
              myLiveContributions={myLiveContributions}
              titleByJobId={titleByJobId}
              needsEvidenceCount={needsEvidenceCount}
              myInvestigationsCount={myInvestigationsCount}
              followsCount={follows.length}
              activityCount={activity.length}
              onRetryLive={() => void loadLiveDirectory()}
              onChangeVisibility={handleUpdateLiveVisibility}
              onExploreOpenRequests={() => {
                setOnlyOpenRequests(true);
                setOnlyFollowing(false);
                setOnlyMine(false);
                setSection("explore");
                void loadLiveDirectory();
              }}
              onViewMyInvestigations={() => {
                setOnlyOpenRequests(false);
                setOnlyFollowing(!unifiedLiveEnabled);
                setOnlyMine(unifiedLiveEnabled);
                setSection("explore");
                void loadLiveDirectory();
              }}
              onOpenRequests={() => {
                setSection("requests");
                void loadLiveDirectory();
              }}
              onOpenActivity={() => {
                setSection("activity");
                void loadLists();
                void loadLiveDirectory();
              }}
            />
          ) : null}

          {section === "explore" ? (
            <section className="citizen-stack" aria-labelledby="explore-heading">
              <div className="portal-section-head">
                <div>
                  <h2 id="explore-heading">Explore investigations</h2>
                  <p className="hosted-subnote">
                    {onlyMine
                      ? "Showing investigations you own or contributed to, including private drafts."
                      : onlyOpenRequests
                        ? "Showing public investigations with open evidence requests."
                        : "Discover public investigations across Civiscope, or filter to open evidence gaps and your own dossiers."}
                  </p>
                </div>
                <div className="portal-filter-chips" role="group" aria-label="Filter investigations">
                  <label className={`portal-filter-chip ${onlyOpenRequests ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyOpenRequests}
                      disabled={!backendAvailable && !unifiedLiveEnabled}
                      onChange={(event) => setOnlyOpenRequests(event.target.checked)}
                    />
                    <span>Needs evidence</span>
                  </label>
                  <label className={`portal-filter-chip ${onlyFollowing ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyFollowing}
                      disabled={!backendAvailable}
                      onChange={(event) => setOnlyFollowing(event.target.checked)}
                    />
                    <span>Following only</span>
                  </label>
                  <label className={`portal-filter-chip ${onlyMine ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyMine}
                      disabled={!backendAvailable && !unifiedLiveEnabled}
                      onChange={(event) => setOnlyMine(event.target.checked)}
                    />
                    <span>My investigations</span>
                  </label>
                </div>
              </div>
              {listError ? <p role="alert" className="form-alert">{listError}</p> : null}
              {unifiedLiveEnabled && activeLiveExploreStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>Live investigations are temporarily unavailable:</strong> {activeLiveExploreError}
                  </p>
                  <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                    Retry
                  </button>
                </div>
              ) : null}

              {unifiedLiveEnabled && activeLiveExploreStatus === "loading" && displayedLiveInvestigations.length === 0 ? (
                <div className="portal-loading-row" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading live investigations...</span>
                </div>
              ) : null}

              {displayedLiveInvestigations.length > 0 ? (
                <ul className="published-list" data-section="portal-live-explore">
                  {displayedLiveInvestigations.map((item) => (
                    <li key={item.id}>
                      <PortalInvestigationCard
                        item={item}
                        variant={onlyOpenRequests && item.visibility === "public_open" ? "opportunity" : "default"}
                        onChangeVisibility={item.role === "owner" ? handleUpdateLiveVisibility : undefined}
                      />
                    </li>
                  ))}
                </ul>
              ) : null}

              {backendAvailable ? (
                displayedInvestigations.length ? (
                  <ul className="published-list">
                    {displayedInvestigations.map((inv) => (
                      <li key={inv.investigation_id} className="hosted-panel citizen-card">
                        <div className="citizen-card-head">
                          <div className="citizen-hero-badges">
                            <StatusBadge label={collectionLabel(inv.collection_id)} tone="info" />
                            {inv.work === "synthetic" ? <StatusBadge label="Synthetic" tone="inferred" /> : null}
                            {inv.open_requests > 0 ? (
                              <StatusBadge label={`${inv.open_requests} open requests`} tone="warn" />
                            ) : null}
                            {inv.locked ? <StatusBadge label="Locked" tone="warn" /> : null}
                          </div>
                          <time dateTime={inv.created_at}>{formatUtc(inv.created_at)}</time>
                        </div>
                        <h3>{inv.title}</h3>
                        <p className="hosted-subnote">
                          Created by @{inv.created_by.handle} &middot;{" "}
                          {inv.current_version ? `Version ${inv.current_version.sequence}` : "Collecting first version"}{" "}
                          &middot; {inv.open_requests} open requests
                        </p>
                        <div className="workspace-toolbar">
                          {canWrite && me?.controls.contributions && !inv.locked && inv.open_requests > 0 ? (
                            <button
                              type="button"
                              className="button-primary"
                              onClick={() => {
                                setContribInvId(inv.investigation_id);
                                setContribReqId("");
                                setSection("requests");
                              }}
                            >
                              Contribute evidence
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={!canWrite}
                            onClick={() => void handleToggleFollow(inv)}
                          >
                            {inv.following ? "Unfollow" : "Follow"}
                          </button>
                          <button
                            type="button"
                            className="button-secondary"
                            onClick={() => {
                              setInspectInvId(inv.investigation_id);
                              setSection("reviews");
                              void inspectInvestigationById(inv.investigation_id);
                            }}
                          >
                            Inspect corrections &amp; comments
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : displayedLiveInvestigations.length === 0 && activeLiveExploreStatus !== "loading" && activeLiveExploreStatus !== "error" ? (
                  <div className="space-y-4">
                    <StatePanel
                      kind="empty"
                      title="No investigations match these filters"
                      description="Adjust the filters above or start a new public-web investigation."
                    />
                    {unifiedLiveEnabled ? (
                      <div className="workspace-toolbar">
                        <Link href="/investigations/new" className="button-primary">
                          Start investigation
                        </Link>
                      </div>
                    ) : null}
                  </div>
                ) : null
              ) : displayedLiveInvestigations.length === 0 && activeLiveExploreStatus !== "loading" && activeLiveExploreStatus !== "error" ? (
                unifiedLiveEnabled ? (
                  <div className="space-y-4">
                    <StatePanel
                      kind="empty"
                      title="No investigations match these filters"
                      description="Adjust the filters above or start a new public-web investigation."
                    />
                    <div className="workspace-toolbar">
                      <Link href="/investigations/new" className="button-primary">
                        Start investigation
                      </Link>
                    </div>
                  </div>
                ) : (
                <section className="citizen-stack">
                  <p className="hosted-subnote">
                    Showing reviewed public catalog dossiers (read-only) while the citizen backend API is unavailable.
                  </p>
                  <ul className="published-list">
                    {catalogInvestigations.map((item) => (
                      <li key={item.id} className="hosted-panel citizen-card">
                        <div className="citizen-card-head">
                          <strong>{item.title}</strong>
                          <StatusBadge label="Public catalog" tone="observed" />
                        </div>
                        <p className="hosted-subnote">{item.question}</p>
                        <Link href={`/cases/${item.slug}`} className="button-secondary">
                          Open public dossier
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
                )
              ) : null}
            </section>
          ) : null}

          {section === "reviews" ? (
            <section className="citizen-stack" aria-labelledby="reviews-heading">
              <div className="hosted-panel citizen-card">
                <div className="citizen-card-head">
                  <h2 id="reviews-heading">Citizen corrections &amp; comments</h2>
                  <StatusBadge label="Open to dispute" tone="inferred" />
                </div>
                <p className="hosted-subnote">
                  Every citizen correction is signed with a handle, shown next to the model suggestion it corrects and its
                  reason, and can be disputed or withdrawn. A correction is never presented as a verdict.
                </p>
                <form className="citizen-filter-bar" onSubmit={handleInspectInvestigation}>
                  <input
                    type="text"
                    className="field-input"
                    aria-label="Investigation ID"
                    placeholder="Investigation ID"
                    disabled={!backendAvailable}
                    value={inspectInvId}
                    onChange={(event) => setInspectInvId(event.target.value)}
                  />
                  <button type="submit" className="button-secondary" disabled={!backendAvailable || inspectBusy}>
                    {inspectBusy ? "Loading..." : "Load corrections & comments"}
                  </button>
                </form>
                {inspectError ? <p role="alert" className="form-alert">{inspectError}</p> : null}
                {disputeNotice && section === "reviews" ? (
                  <p role="status" className="hosted-subnote">{disputeNotice}</p>
                ) : null}
              </div>

              {inspectedInvestigation ? (
                <section className="hosted-panel citizen-card" aria-label="Investigation moderation status">
                  <div className="citizen-card-head">
                    <h3>{inspectedInvestigation.title ?? `Investigation ${inspectedInvestigation.investigation_id.slice(0, 8)}`}</h3>
                    <div className="citizen-hero-badges">
                      {inspectedInvestigation.locked ? (
                        <StatusBadge label="Locked" tone="warn" />
                      ) : (
                        <StatusBadge label="Open" tone="ok" />
                      )}
                      {inspectedInvestigation.current_version ? (
                        <StatusBadge label={`Version ${inspectedInvestigation.current_version.sequence}`} tone="neutral" />
                      ) : null}
                    </div>
                  </div>
                  <p className="hosted-subnote">
                    {inspectedInvestigation.created_by
                      ? `Created by @${inspectedInvestigation.created_by.handle}`
                      : "Investigation details loaded"}
                    {inspectedInvestigation.locked
                      ? " · Citizen writes are paused while this investigation is locked."
                      : ""}
                  </p>
                  {(() => {
                    const lockDisputable = investigationLockDisputableAction(inspectedInvestigation);
                    if (!lockDisputable) return null;
                    const isOpen =
                      activeDispute?.source === "investigation" &&
                      activeDispute.actionId === lockDisputable.actionId;
                    return (
                      <div className="citizen-stack">
                        <div className="workspace-toolbar">
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={!canWrite || disputeBusy}
                            onClick={() => openModerationDispute(lockDisputable)}
                          >
                            Dispute lock decision
                          </button>
                        </div>
                        {isOpen ? (
                          <form className="auth-form" onSubmit={handleSubmitModerationDispute}>
                            <div className="field-group">
                              <label className="field-label" htmlFor="inv-dispute-reason">
                                Dispute reason
                              </label>
                              <select
                                id="inv-dispute-reason"
                                className="field-input"
                                value={disputeReason}
                                disabled={disputeBusy}
                                onChange={(event) => {
                                  setDisputeReason(event.target.value as ModerationReasonCode);
                                  setDisputeKey(createIdempotencyKey("dsp"));
                                }}
                              >
                                <option value="other">Other</option>
                                <option value="misleading">Misleading</option>
                                <option value="wrong_correction">Wrong correction</option>
                                <option value="spam">Spam</option>
                                <option value="abuse">Abuse</option>
                                <option value="personal_data">Personal data</option>
                              </select>
                            </div>
                            <div className="field-group">
                              <label className="field-label" htmlFor="inv-dispute-note">
                                Explanation <span className="optional">(optional, max 1,000 chars)</span>
                              </label>
                              <textarea
                                id="inv-dispute-note"
                                className="field-input"
                                rows={3}
                                maxLength={1000}
                                value={disputeNote}
                                disabled={disputeBusy}
                                onChange={(event) => {
                                  setDisputeNote(event.target.value);
                                  setDisputeKey(createIdempotencyKey("dsp"));
                                }}
                              />
                            </div>
                            {disputeError ? <p role="alert" className="form-alert">{disputeError}</p> : null}
                            <div className="workspace-toolbar">
                              <button type="submit" className="button-primary" disabled={disputeBusy}>
                                {disputeBusy ? "Submitting..." : "Submit dispute"}
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={disputeBusy}
                                onClick={closeModerationDispute}
                              >
                                Cancel
                              </button>
                            </div>
                          </form>
                        ) : null}
                      </div>
                    );
                  })()}
                </section>
              ) : null}

              {api && inspectedInvestigation ? (
                <CitizenDossierView
                  key={`${inspectedInvestigation.investigation_id}:${inspectedInvestigation.current_version?.version_record_id ?? "none"}`}
                  api={api}
                  detail={inspectedInvestigation}
                  canReject={Boolean(canWrite && !inspectedInvestigation.locked && me?.controls.corrections)}
                  onCorrectionSaved={async () => {
                    await loadAccount();
                    await loadLists();
                    await inspectInvestigationById(inspectedInvestigation.investigation_id);
                  }}
                  onContributeToRequest={(investigationId, evidenceRequestId) => {
                    setContribInvId(investigationId);
                    setContribReqId(evidenceRequestId);
                    setSection("requests");
                  }}
                />
              ) : null}

              {corrections.length ? (
                <ul className="published-list">
                  {corrections.map((item) => {
                    const authorityBadge: { label: string; tone: BadgeTone } =
                      item.authority === "admin_upheld"
                        ? { label: "Kept after review", tone: "info" }
                        : { label: "Citizen correction", tone: "inferred" };
                    const modOptions = correctionModerationOptions(item);
                    const isCorrFormOpen = activeCorrectionReq?.correctionId === item.correction_id;
                    const canModifyOwnCorrection = Boolean(
                      canWrite &&
                        !inspectedInvestigation?.locked &&
                        !inspectedInvestigation?.update_pending &&
                        me?.controls.corrections &&
                        inspectedInvestigation?.current_version?.machine_version_id &&
                        item.active &&
                        item.author.handle === me?.handle &&
                        (item.action === "reject" || item.action === "supersede"),
                    );
                    const isLifeFormOpen = activeCorrLifecycle?.correction.correction_id === item.correction_id;
                    return (
                      <li key={item.correction_id} className="hosted-panel citizen-card">
                        <div className="citizen-card-head">
                          <div className="citizen-hero-badges">
                            <StatusBadge {...authorityBadge} />
                            <StatusBadge label={formatCorrectionAction(item.action)} tone="neutral" />
                            {item.disputed ? <StatusBadge label="Disputed" tone="warn" /> : null}
                            <StatusBadge label={item.active ? "Active" : "Inactive"} tone={item.active ? "ok" : "neutral"} />
                          </div>
                          <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time>
                        </div>
                        <p>
                          <strong>Model suggestion:</strong> <code>{item.relationship_id}</code> (version{" "}
                          <code>{item.target_version_record_id.slice(0, 8)}</code>)
                        </p>
                        <p>
                          <strong>Reason:</strong> {item.reason}
                        </p>
                        <p className="hosted-subnote">Submitted by @{item.author.handle}</p>
                        <div className="workspace-toolbar">
                          {canModifyOwnCorrection ? (
                            <>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={corrLifeBusy}
                                onClick={() => {
                                  setActiveCorrLifecycle({ correction: item, action: "withdraw" });
                                  setCorrLifeReason("");
                                  setCorrLifeKey(createIdempotencyKey("cor"));
                                  setCorrLifeError("");
                                }}
                              >
                                Withdraw correction
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={corrLifeBusy}
                                onClick={() => {
                                  setActiveCorrLifecycle({ correction: item, action: "supersede" });
                                  setCorrLifeReason("");
                                  setCorrLifeKey(createIdempotencyKey("cor"));
                                  setCorrLifeError("");
                                }}
                              >
                                Supersede correction
                              </button>
                            </>
                          ) : null}
                          {modOptions.canDispute ? (
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={!canWrite || corrReqBusy}
                              onClick={() => openCorrectionModerationRequest(item, "dispute")}
                            >
                              Dispute correction
                            </button>
                          ) : null}
                          {modOptions.canFlag ? (
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={!canWrite || corrReqBusy}
                              onClick={() => openCorrectionModerationRequest(item, "flag")}
                            >
                              Flag correction
                            </button>
                          ) : null}
                        </div>
                        {isCorrFormOpen && activeCorrectionReq ? (
                          <form className="auth-form" onSubmit={handleSubmitCorrectionModerationRequest}>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-mod-reason-${item.correction_id}`}>
                                {activeCorrectionReq.kind === "dispute" ? "Dispute reason" : "Flag reason"}
                              </label>
                              <select
                                id={`corr-mod-reason-${item.correction_id}`}
                                className="field-input"
                                value={corrReqReason}
                                disabled={corrReqBusy}
                                onChange={(event) => {
                                  setCorrReqReason(event.target.value as ModerationReasonCode);
                                  setCorrReqKey(createIdempotencyKey("mod"));
                                }}
                              >
                                <option value="wrong_correction">Wrong correction</option>
                                <option value="misleading">Misleading</option>
                                <option value="spam">Spam</option>
                                <option value="abuse">Abuse</option>
                                <option value="personal_data">Personal data</option>
                                <option value="other">Other</option>
                              </select>
                            </div>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-mod-note-${item.correction_id}`}>
                                Explanation <span className="optional">(optional, max 1,000 chars)</span>
                              </label>
                              <textarea
                                id={`corr-mod-note-${item.correction_id}`}
                                className="field-input"
                                rows={3}
                                maxLength={1000}
                                value={corrReqNote}
                                disabled={corrReqBusy}
                                onChange={(event) => {
                                  setCorrReqNote(event.target.value);
                                  setCorrReqKey(createIdempotencyKey("mod"));
                                }}
                              />
                            </div>
                            {corrReqError ? <p role="alert" className="form-alert">{corrReqError}</p> : null}
                            <div className="workspace-toolbar">
                              <button type="submit" className="button-primary" disabled={corrReqBusy}>
                                {corrReqBusy
                                  ? "Submitting..."
                                  : activeCorrectionReq.kind === "dispute"
                                    ? "Submit dispute"
                                    : "Submit flag"}
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={corrReqBusy}
                                onClick={closeCorrectionModerationRequest}
                              >
                                Cancel
                              </button>
                            </div>
                          </form>
                        ) : null}
                        {isLifeFormOpen && activeCorrLifecycle ? (
                          <form className="auth-form" onSubmit={handleSubmitCorrectionLifecycle}>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-life-reason-${item.correction_id}`}>
                                {activeCorrLifecycle.action === "withdraw"
                                  ? "Withdrawal reason"
                                  : "Updated correction reason"}
                              </label>
                              <textarea
                                id={`corr-life-reason-${item.correction_id}`}
                                className="field-input"
                                rows={3}
                                maxLength={1000}
                                value={corrLifeReason}
                                disabled={corrLifeBusy}
                                onChange={(event) => {
                                  setCorrLifeReason(event.target.value);
                                  setCorrLifeKey(createIdempotencyKey("cor"));
                                }}
                              />
                            </div>
                            {corrLifeError ? <p role="alert" className="form-alert">{corrLifeError}</p> : null}
                            <div className="workspace-toolbar">
                              <button type="submit" className="button-primary" disabled={corrLifeBusy}>
                                {corrLifeBusy
                                  ? "Submitting..."
                                  : activeCorrLifecycle.action === "withdraw"
                                    ? "Confirm withdrawal"
                                    : "Submit supersession"}
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={corrLifeBusy}
                                onClick={() => {
                                  setActiveCorrLifecycle(null);
                                  setCorrLifeError("");
                                }}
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
              ) : null}

              {backendAvailable && inspectInvId ? (
                <section className="hosted-panel citizen-card">
                  <h3>Comments ({comments.length})</h3>
                  <ul className="citizen-activity-list">
                    {comments.map((comment) => {
                      const canRetract = Boolean(
                        comment.state === "visible" &&
                          comment.author.handle === me?.handle &&
                          canWrite &&
                          !inspectedInvestigation?.locked,
                      );
                      return (
                        <li key={comment.comment_id} className="citizen-activity-item">
                          <div className="citizen-activity-meta">
                            <StatusBadge label={comment.stance} tone="neutral" />
                            <span>@{comment.author.handle}</span>
                            <time dateTime={comment.created_at}>{formatUtc(comment.created_at)}</time>
                          </div>
                          <p>{comment.state === "retracted" ? "Comment retracted by author." : comment.body}</p>
                          {canRetract ? (
                            <div className="workspace-toolbar">
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={retractBusyId === comment.comment_id}
                                onClick={() => void handleRetractComment(comment.comment_id)}
                              >
                                {retractBusyId === comment.comment_id ? "Retracting..." : "Retract comment"}
                              </button>
                            </div>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                  <form className="auth-form" onSubmit={handlePostComment}>
                    <div className="field-group">
                      <label className="field-label" htmlFor="comment-version-id">
                        Target version ID
                      </label>
                      <input
                        id="comment-version-id"
                        type="text"
                        className="field-input"
                        disabled={!canWrite || !me?.controls.comments || Boolean(inspectedInvestigation?.locked)}
                        value={commentVersionId}
                        onChange={(event) => setCommentVersionId(event.target.value)}
                      />
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="comment-stance">
                        Stance
                      </label>
                      <select
                        id="comment-stance"
                        className="field-input"
                        disabled={!canWrite || !me?.controls.comments}
                        value={commentStance}
                        onChange={(event) =>
                          setCommentStance(event.target.value as "supports" | "disputes" | "context" | "question")
                        }
                      >
                        <option value="context">Context</option>
                        <option value="supports">Supports</option>
                        <option value="disputes">Disputes</option>
                        <option value="question">Question</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="comment-body">
                        Comment (plain text, up to 2 links)
                      </label>
                      <textarea
                        id="comment-body"
                        className="field-input"
                        rows={3}
                        maxLength={2000}
                        disabled={!canWrite || !me?.controls.comments}
                        value={commentBody}
                        onChange={(event) => setCommentBody(event.target.value)}
                      />
                    </div>
                    {commentFeedback ? <p role="status" className="hosted-subnote">{commentFeedback}</p> : null}
                    <button
                      type="submit"
                      className="button-secondary"
                      disabled={!canWrite || !me?.controls.comments}
                    >
                      Post comment
                    </button>
                  </form>
                </section>
              ) : null}
            </section>
          ) : null}

          {section === "requests" ? (
            <section className="citizen-stack" aria-labelledby="requests-heading">
              {unifiedLiveEnabled ? (
                <div className="portal-section-block" data-section="portal-live-requests">
                  <div className="portal-section-head">
                    <div>
                      <h2 id="requests-heading">Open evidence requests</h2>
                      <p className="hosted-subnote">
                        These public investigations are open to citizen contributions. Pick an investigation to inspect its exact claim passages and submit a primary public source.
                      </p>
                    </div>
                    <StatusBadge
                      label={
                        livePublicStatus === "error"
                          ? "Unavailable"
                          : livePublicStatus === "loading"
                            ? "Loading"
                            : liveOpenInvestigations.length > 0
                              ? `${countOpenRequests(liveOpenInvestigations)} open ${
                                  countOpenRequests(liveOpenInvestigations) === 1 ? "request" : "requests"
                                }`
                              : "No open requests"
                      }
                      tone={
                        livePublicStatus === "error"
                          ? "warn"
                          : liveOpenInvestigations.length > 0
                            ? "ok"
                            : "neutral"
                      }
                    />
                  </div>

                  <ol className="portal-how-steps" aria-label="How evidence contributions work">
                    <li>
                      <strong>1. Check what is missing</strong>
                      <span>Each open investigation flags specific unverified claims and missing primary records.</span>
                    </li>
                    <li>
                      <strong>2. Submit a direct public source</strong>
                      <span>Link to an official report, dataset, or public record directly from the investigation page.</span>
                    </li>
                    <li>
                      <strong>3. Track the archived version</strong>
                      <span>Civiscope saves a dated copy and publishes a new version while preserving earlier versions for review.</span>
                    </li>
                  </ol>

                  {livePublicStatus === "loading" ? (
                    <div className="portal-loading-row" role="status">
                      <span className="spinner" aria-hidden="true" />
                      <span>Loading open evidence requests...</span>
                    </div>
                  ) : livePublicStatus === "error" ? (
                    <div className="portal-error-box" role="alert">
                      <p>
                        <strong>Open evidence requests are temporarily unavailable:</strong> {livePublicError}
                      </p>
                      <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                        Retry
                      </button>
                    </div>
                  ) : liveOpenInvestigations.length > 0 ? (
                    <ul className="published-list">
                      {liveOpenInvestigations.map((item) => (
                        <li key={item.id}>
                          <PortalInvestigationCard item={item} variant="opportunity" />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="space-y-4">
                      <StatePanel
                        kind="empty"
                        title="No open public evidence requests right now"
                        description="There are currently no public investigations waiting for citizen sources. You can start a new investigation or browse published dossiers."
                      />
                      <div className="workspace-toolbar">
                        <Link href="/investigations/new" className="button-primary">
                          Start investigation
                        </Link>
                        <Link href="/cases" className="button-secondary">
                          Published cases
                        </Link>
                      </div>
                    </div>
                  )}
                </div>
              ) : null}

              {(!unifiedLiveEnabled || nonSyntheticInvestigations.some((i) => i.open_requests > 0)) ? (
              <div className="hosted-panel citizen-card">
                <div className="citizen-card-head">
                  <h2 id={unifiedLiveEnabled ? "legacy-requests-heading" : "requests-heading"}>
                    {unifiedLiveEnabled ? "Historical dossier contributions" : "Contribute evidence"}
                  </h2>
                  <StatusBadge
                    label={canWrite && me?.controls.contributions ? "Open contributions" : "Unavailable"}
                    tone={canWrite && me?.controls.contributions ? "info" : "warn"}
                  />
                </div>
                <p className="hosted-subnote">
                  Submit a primary document or independent public report for an open evidence gap. Civiscope saves a
                  dated copy of the page, links it as candidate evidence, and publishes a new version while preserving
                  earlier versions. Receiving or incorporating a source never verifies a claim automatically —{" "}
                  <strong>Candidate received</strong> and <strong>Gap open</strong> remain visible together for human
                  review, and you can track collection status in your private receipts.
                </p>
                <form className="auth-form" onSubmit={handleAddContribution} noValidate>
                  {nonSyntheticInvestigations.length > 0 ? (
                    <div className="field-group">
                      <label className="field-label" htmlFor="contrib-inv-select">
                        Choose an investigation
                      </label>
                      <select
                        id="contrib-inv-select"
                        className="field-input"
                        disabled={!canWrite || !me?.controls.contributions}
                        value={nonSyntheticInvestigations.some((i) => i.investigation_id === contribInvId) ? contribInvId : ""}
                        onChange={(event) => {
                          if (event.target.value) setContribInvId(event.target.value);
                        }}
                      >
                        <option value="">Select from active investigations…</option>
                        {nonSyntheticInvestigations.map((inv) => (
                          <option key={inv.investigation_id} value={inv.investigation_id}>
                            {inv.title} ({inv.open_requests} open requests)
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-inv-id">
                      Investigation ID
                    </label>
                    <input
                      id="contrib-inv-id"
                      type="text"
                      className="field-input"
                      disabled={!canWrite || !me?.controls.contributions}
                      value={contribInvId}
                      onChange={(event) => setContribInvId(event.target.value)}
                    />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-req-id">
                      Evidence request ID <span className="optional">(optional, erq_...)</span>
                    </label>
                    <input
                      id="contrib-req-id"
                      type="text"
                      className="field-input"
                      disabled={!canWrite || !me?.controls.contributions}
                      value={contribReqId}
                      onChange={(event) => setContribReqId(event.target.value)}
                    />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-url">
                      Source URL
                    </label>
                    <input
                      id="contrib-url"
                      type="url"
                      className="field-input"
                      placeholder="https://..."
                      disabled={!canWrite || !me?.controls.contributions}
                      value={contribUrl}
                      onChange={(event) => setContribUrl(event.target.value)}
                    />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-note">
                      Private note <span className="optional">(owner only)</span>
                    </label>
                    <textarea
                      id="contrib-note"
                      className="field-input"
                      rows={2}
                      disabled={!canWrite || !me?.controls.contributions}
                      value={contribNote}
                      onChange={(event) => setContribNote(event.target.value)}
                    />
                  </div>
                  {contribError ? <p role="alert" className="form-alert">{contribError}</p> : null}
                  {contribResult ? <p role="status" className="hosted-subnote">{contribResult}</p> : null}
                  <button
                    type="submit"
                    className="button-primary"
                    disabled={!canWrite || !me?.controls.contributions || contribBusy}
                  >
                    {contribBusy ? "Submitting..." : "Submit evidence contribution"}
                  </button>
                </form>
              </div>
              ) : null}

              {catalogRequests.length ? (
                <div className="citizen-stack">
                  <h3>Public catalog evidence requests (read-only reference)</h3>
                  {catalogRequests.map((req) => (
                    <EvidenceRequestCard
                      key={req.id}
                      title={req.title}
                      gap={req.gap}
                      kind={req.kind}
                      requestId={req.id}
                    >
                      <p className="hosted-subnote">
                        <strong>Dossier:</strong> {req.investigationTitle}
                      </p>
                      <p>{req.whyNeeded}</p>
                    </EvidenceRequestCard>
                  ))}
                </div>
              ) : null}
            </section>
          ) : null}

          {section === "activity" ? (
            <div className="citizen-stack">
              {unifiedLiveEnabled ? (
                <section className="portal-section-block" aria-labelledby="activity-live-contrib-heading">
                  <div className="portal-section-head">
                    <div>
                      <h2 id="activity-live-contrib-heading">My live contributions &amp; outcomes</h2>
                      <p className="hosted-subnote">
                        Primary sources you submitted to live investigations, with archival status and resulting versions.
                      </p>
                    </div>
                    <button type="button" className="button-secondary" onClick={() => setSection("requests")}>
                      Browse evidence requests
                    </button>
                  </div>
                  {liveMineStatus === "loading" ? (
                    <div className="portal-loading-row" role="status">
                      <span className="spinner" aria-hidden="true" />
                      <span>Loading your contributions...</span>
                    </div>
                  ) : liveMineStatus === "error" ? (
                    <div className="portal-error-box" role="alert">
                      <p>
                        <strong>Your contributions could not be loaded:</strong> {liveMineError}
                      </p>
                      <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                        Retry
                      </button>
                    </div>
                  ) : myLiveContributions.length > 0 ? (
                    <ul className="published-list">
                      {myLiveContributions.map((item, idx) => (
                        <li key={`${item.jobId}-${item.submittedAt ?? idx}-${idx}`}>
                          <PortalContributionCard
                            item={item}
                            investigationTitle={titleByJobId.get(item.jobId)}
                          />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="hosted-subnote">You have not submitted any live evidence contributions yet.</p>
                  )}
                </section>
              ) : null}

              <section className="citizen-grid-2" aria-labelledby="activity-heading">
              <div className="hosted-panel citizen-card">
                <h2 id="activity-heading">Your activity</h2>
                {disputeNotice && section === "activity" ? (
                  <p role="status" className="hosted-subnote">{disputeNotice}</p>
                ) : null}
                {activity.length ? (
                  <ul className="citizen-activity-list">
                    {activity.map((item) => {
                      const disputable = activityDisputableAction(item);
                      const isOpen =
                        disputable !== null &&
                        activeDispute?.source === "activity" &&
                        activeDispute.actionId === disputable.actionId;
                      return (
                        <li key={item.id} className="citizen-activity-item">
                          <div className="citizen-activity-meta">
                            <StatusBadge label={item.kind} tone="info" />
                            {item.state ? <StatusBadge label={item.state} tone="neutral" /> : null}
                            <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time>
                          </div>
                          <strong>{item.title ?? `Hidden ${item.kind}`}</strong>
                          {item.receipt_id ? (
                            <p className="hosted-subnote">
                              Receipt <code>{item.receipt_id}</code>{" "}
                              <button
                                type="button"
                                className="button-secondary"
                                onClick={() => setOpenedReceiptId(item.receipt_id)}
                              >
                                View receipt
                              </button>
                            </p>
                          ) : null}
                          {disputable ? (
                            <div className="citizen-stack">
                              <div className="workspace-toolbar">
                                <button
                                  type="button"
                                  className="button-secondary"
                                  disabled={!canWrite || disputeBusy}
                                  onClick={() => openModerationDispute(disputable)}
                                >
                                  {disputable.decisionKind === "lock"
                                    ? "Dispute lock decision"
                                    : "Dispute hide decision"}
                                </button>
                              </div>
                              {isOpen ? (
                                <form className="auth-form" onSubmit={handleSubmitModerationDispute}>
                                  <div className="field-group">
                                    <label className="field-label" htmlFor={`act-dispute-reason-${item.id}`}>
                                      Dispute reason
                                    </label>
                                    <select
                                      id={`act-dispute-reason-${item.id}`}
                                      className="field-input"
                                      value={disputeReason}
                                      disabled={disputeBusy}
                                      onChange={(event) => {
                                        setDisputeReason(event.target.value as ModerationReasonCode);
                                        setDisputeKey(createIdempotencyKey("dsp"));
                                      }}
                                    >
                                      <option value="other">Other</option>
                                      <option value="misleading">Misleading</option>
                                      <option value="wrong_correction">Wrong correction</option>
                                      <option value="spam">Spam</option>
                                      <option value="abuse">Abuse</option>
                                      <option value="personal_data">Personal data</option>
                                    </select>
                                  </div>
                                  <div className="field-group">
                                    <label className="field-label" htmlFor={`act-dispute-note-${item.id}`}>
                                      Explanation <span className="optional">(optional, max 1,000 chars)</span>
                                    </label>
                                    <textarea
                                      id={`act-dispute-note-${item.id}`}
                                      className="field-input"
                                      rows={3}
                                      maxLength={1000}
                                      value={disputeNote}
                                      disabled={disputeBusy}
                                      onChange={(event) => {
                                        setDisputeNote(event.target.value);
                                        setDisputeKey(createIdempotencyKey("dsp"));
                                      }}
                                    />
                                  </div>
                                  {disputeError ? <p role="alert" className="form-alert">{disputeError}</p> : null}
                                  <div className="workspace-toolbar">
                                    <button type="submit" className="button-primary" disabled={disputeBusy}>
                                      {disputeBusy ? "Submitting..." : "Submit dispute"}
                                    </button>
                                    <button
                                      type="button"
                                      className="button-secondary"
                                      disabled={disputeBusy}
                                      onClick={closeModerationDispute}
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                </form>
                              ) : null}
                            </div>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="hosted-subnote">
                    {backendAvailable ? "No activity recorded yet." : "Unavailable while the citizen service is offline."}
                  </p>
                )}
              </div>

              <div className="hosted-panel citizen-card">
                <h2>Followed investigations</h2>
                {follows.length ? (
                  <ul className="citizen-activity-list">
                    {follows.map((item) => (
                      <li key={item.investigation_id} className="citizen-activity-item">
                        <strong>{item.title}</strong>
                        <p className="hosted-subnote">Followed {formatUtc(item.created_at)}</p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="hosted-subnote">
                    {backendAvailable ? "You are not following any investigations yet." : "Unavailable while the citizen service is offline."}
                  </p>
                )}

                <h3>Your moderation requests</h3>
                {myModerationRequests.length ? (
                  <ul className="citizen-activity-list">
                    {myModerationRequests.map((req) => (
                      <li key={req.request_id} className="citizen-activity-item">
                        <div className="citizen-activity-meta">
                          <StatusBadge label={req.kind} tone="info" />
                          <StatusBadge
                            label={req.state}
                            tone={req.state === "open" ? "warn" : "neutral"}
                          />
                          <StatusBadge label={req.reason_code} tone="neutral" />
                          <time dateTime={req.created_at}>{formatUtc(req.created_at)}</time>
                        </div>
                        <p className="hosted-subnote">
                          Target: {req.target.kind} <code>{req.target.id.slice(0, 8)}</code>
                        </p>
                        {req.resolution_note ? (
                          <p className="hosted-subnote">
                            Resolution: {req.resolution_note}
                            {req.resolved_at ? ` (${formatUtc(req.resolved_at)})` : ""}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="hosted-subnote">
                    {backendAvailable ? "No moderation requests filed yet." : "Unavailable while the citizen service is offline."}
                  </p>
                )}
              </div>

              <CitizenReceiptsPanel
                api={api}
                backendAvailable={backendAvailable}
                openedReceiptId={openedReceiptId}
                onOpenReceipt={setOpenedReceiptId}
                onInspectInvestigation={(investigationId) => {
                  setInspectInvId(investigationId);
                  setSection("reviews");
                  void inspectInvestigationById(investigationId);
                }}
                refreshToken={receiptRefreshToken}
              />
            </section>
            </div>
          ) : null}

          {section === "settings" ? (
            <div className="citizen-stack">
              {me ? (
                <section className="hosted-panel citizen-card" aria-labelledby="allowance-heading">
                  <div className="citizen-card-head">
                    <h2 id="allowance-heading">Daily participation allowance &amp; platform status</h2>
                    <StatusBadge label="Connected" tone="ok" />
                  </div>
                  <p className="hosted-subnote">
                    Rolling 24-hour limits protect archival infrastructure and keep public review sustainable.
                  </p>
                  <div className="grid gap-x-10 gap-y-6 pt-2 sm:grid-cols-2">
                    {(Object.keys(LIMIT_LABELS) as (keyof CitizenMe["limits"])[]).map((key, index) => {
                      const bucket = me.limits[key];
                      const tints = ["teal", "indigo", "violet", "amber", "rose"] as const;
                      return (
                        <Meter
                          key={key}
                          label={LIMIT_LABELS[key]}
                          used={bucket.used}
                          limit={bucket.limit}
                          tint={tints[index % tints.length]}
                          note={
                            bucket.resets_at
                              ? `Resets ${formatUtc(bucket.resets_at)}`
                              : "Nothing used in the last 24 hours"
                          }
                        />
                      );
                    })}
                  </div>
                  <div className="border-t border-line pt-4">
                    <h3 className="text-[15px] font-semibold text-fg">Platform features</h3>
                    {(() => {
                      const controls = Object.entries(me.controls) as [string, boolean][];
                      const paused = controls.filter(([, enabled]) => !enabled).map(([key]) => key);
                      return paused.length === 0 ? (
                        <p className="hosted-subnote mt-1">
                          All participation actions are open: {controls.map(([key]) => key.replace("_", " ")).join(", ")}.
                        </p>
                      ) : (
                        <p className="hosted-subnote mt-1">
                          <StatusBadge label="Paused by operators" tone="warn" />{" "}
                          {paused.map((key) => key.replace("_", " ")).join(", ")}. Everything else is open.
                        </p>
                      );
                    })()}
                  </div>
                </section>
              ) : null}

              <div className="citizen-grid-2">
              <section className="hosted-panel citizen-card" aria-labelledby="account-info-heading">
                <div className="citizen-card-head">
                  <h2 id="account-info-heading">Account details</h2>
                  <StatusBadge label="Read-only profile" tone="neutral" />
                </div>
                <dl className="citizen-kv">
                  <div>
                    <dt>Email (private)</dt>
                    <dd>{user.email ?? "Unknown"}</dd>
                  </div>
                  <div>
                    <dt>Sign-in method</dt>
                    <dd>{provider}</dd>
                  </div>
                  <div>
                    <dt>Citizen handle</dt>
                    <dd>{me ? `@${me.handle}` : "Pending backend"}</dd>
                  </div>
                  <div>
                    <dt>Trust tier</dt>
                    <dd>{me ? me.trust : "Pending backend"}</dd>
                  </div>
                  <div>
                    <dt>Preferred language</dt>
                    <dd>
                      {me ? resolveCitizenLocale(me.locale) : "Pending backend"} (
                      {me && me.locale === null ? "default" : "set at registration"}; editing is P1)
                    </dd>
                  </div>
                  <div>
                    <dt>Account type</dt>
                    <dd>{me ? me.account_type : "Pending backend"}</dd>
                  </div>
                </dl>
                <p className="hosted-subnote">
                  In-app notifications (<code>/me/notifications</code>) and profile editing (<code>/me/profile</code>)
                  are scheduled for P1.
                </p>
              </section>

              <section className="hosted-panel citizen-card" aria-labelledby="sessions-close-heading">
                <div className="citizen-card-head">
                  <h2 id="sessions-close-heading">Sessions &amp; account closure</h2>
                  <StatusBadge label="Real lifecycle" tone="observed" />
                </div>

                <div className="workspace-toolbar">
                  {config.passwordAuthEnabled ? (
                    <Link href="/recover" className="button-secondary">
                      Reset password
                    </Link>
                  ) : null}
                  {accountWritesOpen ? (
                    <button
                      type="button"
                      className="button-secondary"
                      disabled={sessionBusy}
                      onClick={handleRevokeSessions}
                    >
                      {sessionBusy ? "Revoking sessions..." : "Sign out everywhere"}
                    </button>
                  ) : null}
                </div>
                {sessionNotice ? (
                  <p role="status" className="hosted-subnote">
                    {sessionNotice}
                  </p>
                ) : null}

                {accountWritesOpen ? null : (
                  <p role="status" className="hosted-subnote">
                    Civiscope is read-only right now, so signing out your other devices and closing your account
                    are unavailable. The Sign out button at the top of the page ends the session in this browser.
                  </p>
                )}

                {accountWritesOpen ? (
                  <form className="auth-form" onSubmit={handleCloseAccount} noValidate>
                    <h3>Close citizen account</h3>
                    <p className="hosted-subnote">
                      Closing asks you to sign in again, deletes your sign-in account and signs you out. Your handle and past
                      contributions stay on the record, so what a case says remains traceable.
                    </p>
                    {provider === "password" ? (
                      <div className="field-group">
                        <label className="field-label" htmlFor="close-password">
                          Current password (for recent sign-in check)
                        </label>
                        <input
                          id="close-password"
                          type="password"
                          className="field-input"
                          autoComplete="current-password"
                          disabled={!canWrite || me?.account_type === "administrator"}
                          value={closePassword}
                          onChange={(event) => setClosePassword(event.target.value)}
                        />
                      </div>
                    ) : null}
                    <div className="field-group">
                      <label className="field-label" htmlFor="close-confirm">
                        Type <code>close</code> to confirm
                      </label>
                      <input
                        id="close-confirm"
                        type="text"
                        className="field-input"
                        placeholder="close"
                        disabled={!canWrite || me?.account_type === "administrator"}
                        value={closeConfirm}
                        onChange={(event) => setCloseConfirm(event.target.value)}
                      />
                    </div>
                    {closeError ? <p role="alert" className="form-alert">{closeError}</p> : null}
                    {closeNotice ? <p role="status" className="hosted-subnote">{closeNotice}</p> : null}
                    <button
                      type="submit"
                      className="button-secondary"
                      disabled={
                        !canWrite ||
                        me?.account_type === "administrator" ||
                        closeConfirm.trim().toLowerCase() !== "close" ||
                        closeBusy
                      }
                    >
                      {closeBusy ? "Closing account..." : "Reauthenticate & close account"}
                    </button>
                  </form>
                ) : null}
              </section>
              </div>
            </div>
          ) : null}
        </div>
    </DashboardShell>
  );
}
