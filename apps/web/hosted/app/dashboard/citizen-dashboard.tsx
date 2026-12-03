"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";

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
import { citizenErrorText, errorText } from "../../lib/live-i18n";
import { collectionLabel } from "../../lib/workspace-client";
import { useI18n } from "@/lib/i18n/react";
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

const LIMIT_LABELS = {
  investigations: "portal.limit.investigations",
  contributions: "portal.limit.contributions",
  corrections: "portal.limit.corrections",
  comments: "portal.limit.comments",
  moderation_requests: "portal.limit.moderation",
} as const satisfies Record<keyof CitizenMe["limits"], string>;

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
  const tr = useI18n();
  const { t } = tr;
  // Handlers and loaders read the current language through a ref, so switching language does not reload data.
  const trRef = useRef(tr);
  useEffect(() => {
    trRef.current = tr;
  }, [tr]);
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [accountState, setAccountState] = useState<AccountLoadState>({ kind: "loading" });
  const [section, setSection] = useState<DashboardSection>("overview");

  // Registration completion state
  const [regLocale, setRegLocale] = useState<CitizenLocale>(tr.locale);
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
        message: trRef.current.t("portal.err.notConnected"),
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
          setAccountState({ kind: "closed", message: citizenErrorText(trRef.current, err) });
          return;
        }
        if (err.status === 403 && err.detail === "Sign-in methods need review") {
          setAccountState({ kind: "needs_review", message: citizenErrorText(trRef.current, err) });
          return;
        }
        setAccountState({ kind: "backend_unavailable", message: citizenErrorText(trRef.current, err) });
        return;
      }
      setAccountState({
        kind: "backend_unavailable",
        message: trRef.current.t("portal.err.unavailable"),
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
      setListError(citizenErrorText(trRef.current, err));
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
      const msg = err instanceof Error && trRef.current.locale === "en" ? err.message : trRef.current.t("portal.err.liveAuth");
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
        errorText(trRef.current, pubRes.reason, "portal.err.livePublic"),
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
        errorText(trRef.current, reason, "portal.err.liveMine"),
      );
    }
  }, [config, unifiedLiveEnabled, user]);

  const handleUpdateLiveVisibility = useCallback(
    async (jobId: string, nextVisibility: LiveVisibility) => {
      if (!user) throw new Error(trRef.current.t("portal.err.signInVisibility"));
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
            ? trRef.current.t("portal.err.stillUnverified")
            : GOOGLE_UNVERIFIED_MESSAGE,
        );
        return;
      }
      await loadAccount();
    } catch (err) {
      setRegError(mapFirebaseAuthError(err, trRef.current));
    }
  }

  async function handleResendVerification() {
    if (!user) return;
    setVerifyNotice("");
    setRegError("");
    try {
      await resendCitizenVerification(user);
      setVerifyNotice(trRef.current.t("portal.notice.verificationSent"));
    } catch (err) {
      setRegError(mapFirebaseAuthError(err, trRef.current));
    }
  }

  async function handleCompleteRegistration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api) return;
    setRegError("");
    if (!regAccepted) {
      setRegError(trRef.current.t("portal.err.acceptTerms"));
      return;
    }
    setRegBusy(true);
    try {
      await api.register({ terms_version: config.termsVersion, locale: regLocale });
      await loadAccount();
    } catch (err) {
      setRegError(citizenErrorText(trRef.current, err));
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
      setListError(citizenErrorText(trRef.current, err));
    }
  }

  async function handleAddContribution(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!api) return;
    setContribError("");
    setContribResult("");
    if (!contribInvId.trim() || !/^https?:\/\//i.test(contribUrl.trim())) {
      setContribError(trRef.current.t("portal.err.selectInvestigation"));
      return;
    }
    setContribBusy(true);
    try {
      const res = await api.addContribution(contribInvId.trim(), {
        submitted_url: contribUrl.trim(),
        evidence_request_id: contribReqId.trim() || null,
        note: contribNote.trim() || undefined,
      });
      setContribResult(trRef.current.t("portal.notice.contributionAccepted", { receipt: res.receipt_id, revision: res.accepted_revision }));
      setContribUrl("");
      setContribNote("");
      await loadAccount();
      await loadLists();
    } catch (err) {
      setContribError(citizenErrorText(trRef.current, err));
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
      setInspectError(citizenErrorText(trRef.current, err));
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
      setCorrLifeError(trRef.current.t("portal.err.reason"));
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
        trRef.current.t(target.action === "withdraw" ? "portal.notice.withdrawn" : "portal.notice.superseded", {
          id: res.correction.correction_id.slice(0, 8),
        }),
      );
      await loadAccount();
      await loadLists();
      await inspectInvestigationById(target.correction.investigation_id);
    } catch (err) {
      setCorrLifeError(citizenErrorText(trRef.current, err));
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
      setCommentFeedback(trRef.current.t("portal.notice.retracted"));
      const comm = await api.listComments(inspectInvId.trim(), { limit: 20 });
      setComments(comm.items);
      await loadLists();
    } catch (err) {
      setInspectError(citizenErrorText(trRef.current, err));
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
      setCommentFeedback(trRef.current.t("portal.notice.posted"));
      const comm = await api.listComments(inspectInvId.trim(), { limit: 20 });
      setComments(comm.items);
    } catch (err) {
      setInspectError(citizenErrorText(trRef.current, err));
    }
  }

  async function handleRevokeSessions() {
    if (!api) return;
    setSessionBusy(true);
    setSessionNotice("");
    try {
      await api.revokeSessions();
      await signOutCitizen(config);
      setSessionNotice(trRef.current.t("portal.notice.revoked"));
    } catch (err) {
      setSessionNotice(citizenErrorText(trRef.current, err));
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
      setCloseError(err instanceof CitizenApiError ? citizenErrorText(trRef.current, err) : mapFirebaseAuthError(err, trRef.current));
    } finally {
      setCloseBusy(false);
    }
  }

  if (!authReady) {
    return (
      <StatePanel
        kind="loading"
        title={t("portal.loading")}
        description={t("portal.loadingSession")}
      />
    );
  }

  if (!user) {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="dashboard-gate-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">{t("nav.citizenPortal")}</p>
            <h1 id="dashboard-gate-title">{t("portal.gate.title")}</h1>
          </div>
          {config.mode === "emulator" ? <StatusBadge label={t("portal.gate.emulator")} tone="info" /> : null}
        </div>
        <p className="hosted-subnote">
          {t(config.passwordAuthEnabled ? "portal.gate.leadPassword" : "portal.gate.leadGoogle")}
        </p>
        <div className="grid gap-3 sm:grid-cols-2" data-section="portal-capabilities">
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">{t("portal.cap.explore.title")}</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">{t("portal.cap.explore.body")}</p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">{t("portal.cap.follow.title")}</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">{t("portal.cap.follow.body")}</p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">{t("portal.cap.contribute.title")}</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">{t("portal.cap.contribute.body")}</p>
          </div>
          <div className="rounded-lg border border-line bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-fg">{t("portal.cap.review.title")}</h2>
            <p className="mt-1 text-[14px] leading-relaxed text-fg-2">{t("portal.cap.review.body")}</p>
          </div>
        </div>
        {config.registrationOpen ? null : (
          <p className="hosted-subnote">{t("portal.gate.closed")}</p>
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
            {t("nav.signIn")}
          </Link>
          {unifiedLiveEnabled ? (
            <Link href="/investigations/new" className="button-secondary">
              {t("nav.startInvestigation")}
            </Link>
          ) : null}
          {config.registrationOpen ? (
            <Link href="/register" className="button-secondary">
              {t("login.createAccount")}
            </Link>
          ) : null}
          <Link href="/cases" className="button-secondary">
            {t("live.explorePublic")}
          </Link>
        </div>
      </section>
    );
  }

  if (accountState.kind === "loading") {
    return (
      <StatePanel
        kind="loading"
        title={t("portal.loadingAccount")}
        description={t("portal.loadingAccountBody")}
      />
    );
  }

  if (accountState.kind === "unverified") {
    return (
      <section className="hosted-panel citizen-card" aria-labelledby="verify-gate-title">
        <div className="citizen-card-head">
          <div>
            <p className="hosted-kicker">{t("register.verifyBadge")}</p>
            <h1 id="verify-gate-title">{t("portal.verify.title")}</h1>
          </div>
          <StatusBadge label={t("portal.verify.badge")} tone="warn" />
        </div>
        <p className="hosted-subnote">
          {t("submit.form.signedInAs")} <code>{user.email}</code>
          {t(config.passwordAuthEnabled ? "portal.verify.password" : "portal.verify.google")}
        </p>
        {verifyNotice ? <p role="status" className="hosted-subnote">{verifyNotice}</p> : null}
        {regError ? <p role="alert" className="form-alert">{regError}</p> : null}
        <div className="workspace-toolbar">
          <button type="button" className="button-primary" onClick={handleRefreshVerification}>
            {t(config.passwordAuthEnabled ? "register.verified" : "submit.form.checkAgain")}
          </button>
          {config.passwordAuthEnabled ? (
            <button type="button" className="button-secondary" onClick={handleResendVerification}>
              {t("register.resend")}
            </button>
          ) : null}
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            {t("nav.signOut")}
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
            <p className="hosted-kicker">{t("register.closedBadge")}</p>
            <h1 id="registration-closed-title">{t("portal.noAccount.title")}</h1>
          </div>
          <StatusBadge label={t("register.closedBadge")} tone="warn" />
        </div>
        <p role="status" className="hosted-subnote">
          {t("citizenError.closed")}
        </p>
        <p className="hosted-subnote">
          {t("submit.form.signedInAs")} <code>{user.email}</code>. {t("portal.noAccount.other")}
        </p>
        <div className="workspace-toolbar">
          <button type="button" className="button-primary" onClick={() => void signOutCitizen(config)}>
            {t("nav.signOut")}
          </button>
          <Link href="/cases" className="button-secondary">
            {t("login.browse")}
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
            <p className="hosted-kicker">{t("portal.finish.kicker")}</p>
            <h1 id="complete-reg-title">{t("portal.finish.title")}</h1>
          </div>
          <StatusBadge label={t("portal.finish.badge")} tone="ok" />
        </div>
        <p className="hosted-subnote">
          {t("portal.finish.before")} (<code>{user.email}</code>) {t("portal.finish.after")}
        </p>
        <form className="auth-form" onSubmit={handleCompleteRegistration} noValidate>
          <div className="field-group">
            <label className="field-label" htmlFor="dash-reg-locale">
              {t("register.language")}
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
            <span>{t("register.termsBefore")} (<code>{config.termsVersion}</code>).</span>
          </label>
          {regError ? <p role="alert" className="form-alert">{regError}</p> : null}
          <div className="workspace-toolbar">
            <button type="submit" className="button-primary" disabled={regBusy}>
              {t(regBusy ? "portal.finish.registering" : "portal.finish.complete")}
            </button>
            <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
              {t("nav.signOut")}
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
          <h1>{t("portal.blocked.title")}</h1>
          <StatusBadge label={t("portal.blocked.badge")} tone="danger" />
        </div>
        <p role="alert">{accountState.message}</p>
        <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
          {t("nav.signOut")}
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
    { id: "overview", label: t("caseHeader.tab.overview"), group: t("portal.nav.participate") },
    {
      id: "explore",
      label: t("home.exploreInvestigations"),
      count: exploreTotalCount || catalogInvestigations.length,
      group: t("portal.nav.participate"),
    },
    {
      id: "requests",
      label: t("portal.nav.requests"),
      count: needsEvidenceCount || catalogRequests.length,
      group: t("portal.nav.participate"),
    },
    { id: "reviews", label: t("portal.nav.reviews"), group: t("portal.nav.history") },
    {
      id: "activity",
      label: t("portal.nav.activity"),
      count: (unifiedLiveEnabled ? myLiveContributions.length : 0) + activity.length,
      group: t("portal.nav.history"),
    },
    { id: "settings", label: t("portal.nav.settings"), group: t("portal.nav.history") },
  ];

  const activeLiveExploreStatus = onlyMine ? liveMineStatus : livePublicStatus;
  const activeLiveExploreError = onlyMine ? liveMineError : livePublicError;

  return (
    <DashboardShell
      eyebrow={t("nav.citizenPortal")}
      tablistLabel={t("portal.nav.label")}
      sections={NAV_ITEMS}
      active={section}
      primaryAction={unifiedLiveEnabled ? { href: "/investigations/new", label: t("nav.startInvestigation") } : undefined}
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
          <p className="hosted-kicker">{t("nav.citizenPortal")}</p>
          <h1>{me ? `@${me.handle}` : user.email ?? t("portal.hero.signedIn")}</h1>
          <p className="portal-welcome-lead">{t("portal.hero.lead")}</p>
          <p className="citizen-hero-meta">
            {!user.emailVerified ? <StatusBadge label={t("portal.hero.notVerified")} tone="warn" /> : null}
            {me ? (
              <>
                {me.status === "suspended" ? <StatusBadge label={t("portal.hero.suspended")} tone="danger" /> : null}
                {me.access_mode === "read_only" ? <StatusBadge label={t("portal.hero.readOnly")} tone="warn" /> : null}
              </>
            ) : (
              <StatusBadge label={t("portal.hero.unavailable")} tone="warn" />
            )}
            {config.mode === "emulator" ? <span>{t("portal.hero.emulator")}</span> : null}
          </p>
        </div>
        <div className="citizen-hero-actions">
          {unifiedLiveEnabled ? (
            <Link href="/investigations/new" className="button-primary">
              {t("nav.startInvestigation")}
            </Link>
          ) : null}
          {me?.account_type === "administrator" ? (
            <Link href="/admin" className="button-secondary">
              {t("portal.hero.admin")}
            </Link>
          ) : null}
          <Link href="/cases" className="button-secondary">
            {t("home.cases.title")}
          </Link>
          <button type="button" className="button-secondary" onClick={() => void signOutCitizen(config)}>
            {t("nav.signOut")}
          </button>
        </div>
      </header>

      {accountState.kind === "backend_unavailable" ? (
        <div className="hosted-banner-note" role="status">
          <strong>{t("portal.banner.unavailable")}</strong>{" "}
          {accountState.message} {t("portal.banner.unavailableBody")}
        </div>
      ) : null}

      {isSuspended && me?.restriction ? (
        <div className="hosted-banner-note" role="alert">
          <strong>{t("portal.banner.suspended")}</strong> {t("portal.banner.reason")} <code>{me.restriction.reason_code}</code>.
          {me.restriction.ends_at ? ` ${t("portal.banner.endsAt", { date: formatUtc(me.restriction.ends_at) })}` : ` ${t("portal.banner.noEnd")}`}{" "}
          {t("portal.banner.suspendedBody")}
        </div>
      ) : null}

      {isReadOnly ? (
        <div className="hosted-banner-note" role="status">
          <strong>{t("portal.banner.readOnly")}</strong> {t("portal.banner.readOnlyBody")}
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
                  <h2 id="explore-heading">{t("home.exploreInvestigations")}</h2>
                  <p className="hosted-subnote">
                    {t(onlyMine
                      ? "portal.explore.mine"
                      : onlyOpenRequests
                        ? "portal.explore.open"
                        : "portal.explore.all")}
                  </p>
                </div>
                <div className="portal-filter-chips" role="group" aria-label={t("feed.filterLabel")}>
                  <label className={`portal-filter-chip ${onlyOpenRequests ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyOpenRequests}
                      disabled={!backendAvailable && !unifiedLiveEnabled}
                      onChange={(event) => setOnlyOpenRequests(event.target.checked)}
                    />
                    <span>{t("cases.filter.needsEvidence")}</span>
                  </label>
                  <label className={`portal-filter-chip ${onlyFollowing ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyFollowing}
                      disabled={!backendAvailable}
                      onChange={(event) => setOnlyFollowing(event.target.checked)}
                    />
                    <span>{t("portal.explore.following")}</span>
                  </label>
                  <label className={`portal-filter-chip ${onlyMine ? "portal-filter-chip--active" : ""}`}>
                    <input
                      type="checkbox"
                      checked={onlyMine}
                      disabled={!backendAvailable && !unifiedLiveEnabled}
                      onChange={(event) => setOnlyMine(event.target.checked)}
                    />
                    <span>{t("portal.explore.my")}</span>
                  </label>
                </div>
              </div>
              {listError ? <p role="alert" className="form-alert">{listError}</p> : null}
              {unifiedLiveEnabled && activeLiveExploreStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>{t("portal.explore.liveDown")}</strong> {activeLiveExploreError}
                  </p>
                  <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                    {t("error.retry")}
                  </button>
                </div>
              ) : null}

              {unifiedLiveEnabled && activeLiveExploreStatus === "loading" && displayedLiveInvestigations.length === 0 ? (
                <div className="portal-loading-row" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>{t("feed.loadingLive")}</span>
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
                            {inv.work === "synthetic" ? <StatusBadge label={t("portal.inv.synthetic")} tone="inferred" /> : null}
                            {inv.open_requests > 0 ? (
                              <StatusBadge label={tr.plural("cases.openRequests", inv.open_requests)} tone="warn" />
                            ) : null}
                            {inv.locked ? <StatusBadge label={t("portal.inv.locked")} tone="warn" /> : null}
                          </div>
                          <time dateTime={inv.created_at}>{formatUtc(inv.created_at)}</time>
                        </div>
                        <h3>{inv.title}</h3>
                        <p className="hosted-subnote">
                          {t("portal.inv.createdBy", { handle: inv.created_by.handle })} &middot;{" "}
                          {inv.current_version ? t("live.version", { version: inv.current_version.sequence }) : t("portal.inv.collectingFirst")}{" "}
                          &middot; {tr.plural("cases.openRequests", inv.open_requests)}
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
                              {t("feed.contribute")}
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={!canWrite}
                            onClick={() => void handleToggleFollow(inv)}
                          >
                            {t(inv.following ? "portal.inv.unfollow" : "portal.inv.follow")}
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
                            {t("portal.inv.inspect")}
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : displayedLiveInvestigations.length === 0 && activeLiveExploreStatus !== "loading" && activeLiveExploreStatus !== "error" ? (
                  <div className="space-y-4">
                    <StatePanel
                      kind="empty"
                      title={t("portal.explore.noMatch")}
                      description={t("portal.explore.noMatchBody")}
                    />
                    {unifiedLiveEnabled ? (
                      <div className="workspace-toolbar">
                        <Link href="/investigations/new" className="button-primary">
                          {t("nav.startInvestigation")}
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
                      title={t("portal.explore.noMatch")}
                      description={t("portal.explore.noMatchBody")}
                    />
                    <div className="workspace-toolbar">
                      <Link href="/investigations/new" className="button-primary">
                        {t("nav.startInvestigation")}
                      </Link>
                    </div>
                  </div>
                ) : (
                <section className="citizen-stack">
                  <p className="hosted-subnote">
                    {t("portal.explore.catalogFallback")}
                  </p>
                  <ul className="published-list">
                    {catalogInvestigations.map((item) => (
                      <li key={item.id} className="hosted-panel citizen-card">
                        <div className="citizen-card-head">
                          <strong>{item.title}</strong>
                          <StatusBadge label={t("portal.explore.publicCatalog")} tone="observed" />
                        </div>
                        <p className="hosted-subnote">{item.question}</p>
                        <Link href={`/cases/${item.slug}`} className="button-secondary">
                          {t("portal.explore.openDossier")}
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
                  <h2 id="reviews-heading">{t("portal.reviews.title")}</h2>
                  <StatusBadge label={t("portal.reviews.badge")} tone="inferred" />
                </div>
                <p className="hosted-subnote">{t("portal.reviews.intro")}</p>
                <form className="citizen-filter-bar" onSubmit={handleInspectInvestigation}>
                  <input
                    type="text"
                    className="field-input"
                    aria-label={t("portal.reviews.idLabel")}
                    placeholder={t("portal.reviews.idLabel")}
                    disabled={!backendAvailable}
                    value={inspectInvId}
                    onChange={(event) => setInspectInvId(event.target.value)}
                  />
                  <button type="submit" className="button-secondary" disabled={!backendAvailable || inspectBusy}>
                    {t(inspectBusy ? "portal.loadingShort" : "portal.reviews.load")}
                  </button>
                </form>
                {inspectError ? <p role="alert" className="form-alert">{inspectError}</p> : null}
                {disputeNotice && section === "reviews" ? (
                  <p role="status" className="hosted-subnote">{disputeNotice}</p>
                ) : null}
              </div>

              {inspectedInvestigation ? (
                <section className="hosted-panel citizen-card" aria-label={t("portal.reviews.statusLabel")}>
                  <div className="citizen-card-head">
                    <h3>{inspectedInvestigation.title ?? t("portal.reviews.untitled", { id: inspectedInvestigation.investigation_id.slice(0, 8) })}</h3>
                    <div className="citizen-hero-badges">
                      {inspectedInvestigation.locked ? (
                        <StatusBadge label={t("portal.inv.locked")} tone="warn" />
                      ) : (
                        <StatusBadge label={t("home.bento.open")} tone="ok" />
                      )}
                      {inspectedInvestigation.current_version ? (
                        <StatusBadge label={t("live.version", { version: inspectedInvestigation.current_version.sequence })} tone="neutral" />
                      ) : null}
                    </div>
                  </div>
                  <p className="hosted-subnote">
                    {inspectedInvestigation.created_by
                      ? t("portal.inv.createdBy", { handle: inspectedInvestigation.created_by.handle })
                      : t("portal.reviews.loaded")}
                    {inspectedInvestigation.locked ? ` · ${t("portal.reviews.lockedPaused")}` : ""}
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
                            {t("portal.reviews.disputeLock")}
                          </button>
                        </div>
                        {isOpen ? (
                          <form className="auth-form" onSubmit={handleSubmitModerationDispute}>
                            <div className="field-group">
                              <label className="field-label" htmlFor="inv-dispute-reason">
                                {t("portal.mod.1")}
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
                                <option value="other">{t("portal.mod.2")}</option>
                                <option value="misleading">{t("portal.mod.3")}</option>
                                <option value="wrong_correction">{t("portal.mod.4")}</option>
                                <option value="spam">{t("portal.mod.5")}</option>
                                <option value="abuse">{t("portal.mod.6")}</option>
                                <option value="personal_data">{t("portal.mod.7")}</option>
                              </select>
                            </div>
                            <div className="field-group">
                              <label className="field-label" htmlFor="inv-dispute-note">
                                {t("portal.mod.explanation")} <span className="optional">{t("portal.mod.8")}</span>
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
                                {disputeBusy ? t("portal.mod.9") : t("portal.mod.10")}
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={disputeBusy}
                                onClick={closeModerationDispute}
                              >
                                {t("portal.mod.cancel")}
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
                        ? { label: t("portal.mod.11"), tone: "info" }
                        : { label: t("portal.mod.12"), tone: "inferred" };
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
                            {item.disputed ? <StatusBadge label={t("portal.mod.13")} tone="warn" /> : null}
                            <StatusBadge label={item.active ? t("portal.mod.14") : t("portal.mod.15")} tone={item.active ? "ok" : "neutral"} />
                          </div>
                          <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time>
                        </div>
                        <p>
                          <strong>{t("portal.mod.16")}</strong> <code>{item.relationship_id}</code> ({t("portal.mod.version")}{" "}
                          <code>{item.target_version_record_id.slice(0, 8)}</code>)
                        </p>
                        <p>
                          <strong>{t("portal.mod.17")}</strong> {item.reason}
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
                                {t("portal.mod.18")}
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
                                {t("portal.mod.19")}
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
                              {t("portal.mod.20")}
                            </button>
                          ) : null}
                          {modOptions.canFlag ? (
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={!canWrite || corrReqBusy}
                              onClick={() => openCorrectionModerationRequest(item, "flag")}
                            >
                              {t("portal.mod.21")}
                            </button>
                          ) : null}
                        </div>
                        {isCorrFormOpen && activeCorrectionReq ? (
                          <form className="auth-form" onSubmit={handleSubmitCorrectionModerationRequest}>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-mod-reason-${item.correction_id}`}>
                                {activeCorrectionReq.kind === "dispute" ? t("portal.mod.1") : t("portal.mod.22")}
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
                                <option value="wrong_correction">{t("portal.mod.4")}</option>
                                <option value="misleading">{t("portal.mod.3")}</option>
                                <option value="spam">{t("portal.mod.5")}</option>
                                <option value="abuse">{t("portal.mod.6")}</option>
                                <option value="personal_data">{t("portal.mod.7")}</option>
                                <option value="other">{t("portal.mod.2")}</option>
                              </select>
                            </div>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-mod-note-${item.correction_id}`}>
                                {t("portal.mod.explanation")} <span className="optional">{t("portal.mod.8")}</span>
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
                                  ? t("portal.mod.9")
                                  : activeCorrectionReq.kind === "dispute"
                                    ? t("portal.mod.10")
                                    : t("portal.mod.23")}
                              </button>
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={corrReqBusy}
                                onClick={closeCorrectionModerationRequest}
                              >
                                {t("portal.mod.cancel")}
                              </button>
                            </div>
                          </form>
                        ) : null}
                        {isLifeFormOpen && activeCorrLifecycle ? (
                          <form className="auth-form" onSubmit={handleSubmitCorrectionLifecycle}>
                            <div className="field-group">
                              <label className="field-label" htmlFor={`corr-life-reason-${item.correction_id}`}>
                                {activeCorrLifecycle.action === "withdraw"
                                  ? t("portal.mod.24")
                                  : t("portal.mod.25")}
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
                                  ? t("portal.mod.9")
                                  : activeCorrLifecycle.action === "withdraw"
                                    ? t("portal.mod.26")
                                    : t("portal.mod.27")}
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
                                {t("portal.mod.cancel")}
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
                          <p>{comment.state === "retracted" ? t("portal.mod.28") : comment.body}</p>
                          {canRetract ? (
                            <div className="workspace-toolbar">
                              <button
                                type="button"
                                className="button-secondary"
                                disabled={retractBusyId === comment.comment_id}
                                onClick={() => void handleRetractComment(comment.comment_id)}
                              >
                                {retractBusyId === comment.comment_id ? t("portal.mod.29") : t("portal.mod.30")}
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
                        {t("portal.mod.31")}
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
                        {t("portal.mod.stance")}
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
                        <option value="context">{t("portal.mod.33")}</option>
                        <option value="supports">{t("portal.mod.34")}</option>
                        <option value="disputes">{t("portal.mod.35")}</option>
                        <option value="question">{t("portal.mod.36")}</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label" htmlFor="comment-body">
                        {t("portal.mod.37")}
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
                      {t("portal.mod.38")}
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
                      <h2 id="requests-heading">{t("portal.r.1")}</h2>
                      <p className="hosted-subnote">
                        {t("portal.r.2")}
                      </p>
                    </div>
                    <StatusBadge
                      label={
                        livePublicStatus === "error"
                          ? t("portal.r.3")
                          : livePublicStatus === "loading"
                            ? t("portal.r.4")
                            : liveOpenInvestigations.length > 0
                              ? tr.plural("cases.openRequests", countOpenRequests(liveOpenInvestigations))
                              : t("portal.r.5")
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

                  <ol className="portal-how-steps" aria-label={t("portal.r.6")}>
                    <li>
                      <strong>{t("portal.r.7")}</strong>
                      <span>{t("portal.r.8")}</span>
                    </li>
                    <li>
                      <strong>{t("portal.r.9")}</strong>
                      <span>{t("portal.r.10")}</span>
                    </li>
                    <li>
                      <strong>{t("portal.r.11")}</strong>
                      <span>{t("portal.r.12")}</span>
                    </li>
                  </ol>

                  {livePublicStatus === "loading" ? (
                    <div className="portal-loading-row" role="status">
                      <span className="spinner" aria-hidden="true" />
                      <span>{t("portal.r.13")}</span>
                    </div>
                  ) : livePublicStatus === "error" ? (
                    <div className="portal-error-box" role="alert">
                      <p>
                        <strong>{t("portal.r.14")}</strong> {livePublicError}
                      </p>
                      <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                        {t("error.retry")}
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
                        title={t("portal.r.15")}
                        description={t("portal.r.16")}
                      />
                      <div className="workspace-toolbar">
                        <Link href="/investigations/new" className="button-primary">
                          {t("nav.startInvestigation")}
                        </Link>
                        <Link href="/cases" className="button-secondary">
                          {t("portal.r.17")}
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
                    {unifiedLiveEnabled ? t("portal.r.18") : t("portal.r.19")}
                  </h2>
                  <StatusBadge
                    label={canWrite && me?.controls.contributions ? t("portal.r.20") : t("portal.r.3")}
                    tone={canWrite && me?.controls.contributions ? "info" : "warn"}
                  />
                </div>
                <p className="hosted-subnote">
                  {t("portal.r.contribIntro")}{" "}
                  <strong>{t("portal.r.23")}</strong> {t("portal.r.24")} <strong>{t("portal.r.25")}</strong>{" "}
                  {t("portal.r.contribIntroEnd")}
                </p>
                <form className="auth-form" onSubmit={handleAddContribution} noValidate>
                  {nonSyntheticInvestigations.length > 0 ? (
                    <div className="field-group">
                      <label className="field-label" htmlFor="contrib-inv-select">
                        {t("portal.r.27")}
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
                        <option value="">{t("portal.r.28")}</option>
                        {nonSyntheticInvestigations.map((inv) => (
                          <option key={inv.investigation_id} value={inv.investigation_id}>
                            {inv.title} ({tr.plural("cases.openRequests", inv.open_requests)})
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-inv-id">
                      {t("portal.r.29")}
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
                      Evidence request ID <span className="optional">{t("portal.r.30")}</span>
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
                      {t("portal.r.31")}
                    </label>
                    <input
                      id="contrib-url"
                      type="url"
                      className="field-input"
                      placeholder={t("portal.r.32")}
                      disabled={!canWrite || !me?.controls.contributions}
                      value={contribUrl}
                      onChange={(event) => setContribUrl(event.target.value)}
                    />
                  </div>
                  <div className="field-group">
                    <label className="field-label" htmlFor="contrib-note">
                      Private note <span className="optional">{t("portal.r.33")}</span>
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
                    {contribBusy ? t("portal.r.34") : t("portal.r.35")}
                  </button>
                </form>
              </div>
              ) : null}

              {catalogRequests.length ? (
                <div className="citizen-stack">
                  <h3>{t("portal.r.36")}</h3>
                  {catalogRequests.map((req) => (
                    <EvidenceRequestCard
                      key={req.id}
                      title={req.title}
                      gap={req.gap}
                      kind={req.kind}
                      requestId={req.id}
                      tr={tr}
                    >
                      <p className="hosted-subnote">
                        <strong>{t("portal.r.37")}</strong> {req.investigationTitle}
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
                      <h2 id="activity-live-contrib-heading">{t("portal.r.38")}</h2>
                      <p className="hosted-subnote">
                        {t("portal.r.39")}
                      </p>
                    </div>
                    <button type="button" className="button-secondary" onClick={() => setSection("requests")}>
                      {t("portal.r.40")}
                    </button>
                  </div>
                  {liveMineStatus === "loading" ? (
                    <div className="portal-loading-row" role="status">
                      <span className="spinner" aria-hidden="true" />
                      <span>{t("portal.r.41")}</span>
                    </div>
                  ) : liveMineStatus === "error" ? (
                    <div className="portal-error-box" role="alert">
                      <p>
                        <strong>{t("portal.r.42")}</strong> {liveMineError}
                      </p>
                      <button type="button" className="button-secondary" onClick={() => void loadLiveDirectory()}>
                        {t("error.retry")}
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
                    <p className="hosted-subnote">{t("portal.r.43")}</p>
                  )}
                </section>
              ) : null}

              <section className="citizen-grid-2" aria-labelledby="activity-heading">
              <div className="hosted-panel citizen-card">
                <h2 id="activity-heading">{t("portal.r.44")}</h2>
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
                          <strong>{item.title ?? t("portal.r.hidden", { kind: item.kind })}</strong>
                          {item.receipt_id ? (
                            <p className="hosted-subnote">
                              Receipt <code>{item.receipt_id}</code>{" "}
                              <button
                                type="button"
                                className="button-secondary"
                                onClick={() => setOpenedReceiptId(item.receipt_id)}
                              >
                                {t("portal.r.45")}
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
                                    ? t("portal.r.46")
                                    : t("portal.r.47")}
                                </button>
                              </div>
                              {isOpen ? (
                                <form className="auth-form" onSubmit={handleSubmitModerationDispute}>
                                  <div className="field-group">
                                    <label className="field-label" htmlFor={`act-dispute-reason-${item.id}`}>
                                      {t("portal.r.48")}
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
                                      <option value="other">{t("portal.r.49")}</option>
                                      <option value="misleading">{t("portal.r.50")}</option>
                                      <option value="wrong_correction">{t("portal.r.51")}</option>
                                      <option value="spam">{t("portal.r.52")}</option>
                                      <option value="abuse">{t("portal.r.53")}</option>
                                      <option value="personal_data">{t("portal.r.54")}</option>
                                    </select>
                                  </div>
                                  <div className="field-group">
                                    <label className="field-label" htmlFor={`act-dispute-note-${item.id}`}>
                                      Explanation <span className="optional">{t("portal.r.55")}</span>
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
                                      {disputeBusy ? t("portal.r.34") : t("portal.r.56")}
                                    </button>
                                    <button
                                      type="button"
                                      className="button-secondary"
                                      disabled={disputeBusy}
                                      onClick={closeModerationDispute}
                                    >
                                      {t("portal.mod.cancel")}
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
                    {backendAvailable ? t("portal.r.57") : t("portal.r.58")}
                  </p>
                )}
              </div>

              <div className="hosted-panel citizen-card">
                <h2>{t("portal.r.59")}</h2>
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
                    {backendAvailable ? t("portal.r.60") : t("portal.r.58")}
                  </p>
                )}

                <h3>{t("portal.r.61")}</h3>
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
                    {backendAvailable ? t("portal.r.62") : t("portal.r.58")}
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
                    <h2 id="allowance-heading">{t("portal.r.63")}</h2>
                    <StatusBadge label={t("portal.r.64")} tone="ok" />
                  </div>
                  <p className="hosted-subnote">
                    {t("portal.r.65")}
                  </p>
                  <div className="grid gap-x-10 gap-y-6 pt-2 sm:grid-cols-2">
                    {(Object.keys(LIMIT_LABELS) as (keyof CitizenMe["limits"])[]).map((key, index) => {
                      const bucket = me.limits[key];
                      const tints = ["teal", "indigo", "violet", "amber", "rose"] as const;
                      return (
                        <Meter
                          key={key}
                          label={t(LIMIT_LABELS[key])}
                          used={bucket.used}
                          limit={bucket.limit}
                          tint={tints[index % tints.length]}
                          note={
                            bucket.resets_at
                              ? t("portal.r.resets", { date: formatUtc(bucket.resets_at) })
                              : t("portal.r.66")
                          }
                        />
                      );
                    })}
                  </div>
                  <div className="border-t border-line pt-4">
                    <h3 className="text-[15px] font-semibold text-fg">{t("portal.r.67")}</h3>
                    {(() => {
                      const controls = Object.entries(me.controls) as [string, boolean][];
                      const paused = controls.filter(([, enabled]) => !enabled).map(([key]) => key);
                      return paused.length === 0 ? (
                        <p className="hosted-subnote mt-1">
                          All participation actions are open: {controls.map(([key]) => key.replace("_", " ")).join(", ")}.
                        </p>
                      ) : (
                        <p className="hosted-subnote mt-1">
                          <StatusBadge label={t("portal.r.68")} tone="warn" />{" "}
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
                  <h2 id="account-info-heading">{t("portal.r.69")}</h2>
                  <StatusBadge label={t("portal.r.70")} tone="neutral" />
                </div>
                <dl className="citizen-kv">
                  <div>
                    <dt>{t("portal.r.71")}</dt>
                    <dd>{user.email ?? t("portal.r.72")}</dd>
                  </div>
                  <div>
                    <dt>{t("portal.r.73")}</dt>
                    <dd>{provider}</dd>
                  </div>
                  <div>
                    <dt>{t("portal.r.74")}</dt>
                    <dd>{me ? `@${me.handle}` : t("portal.r.75")}</dd>
                  </div>
                  <div>
                    <dt>{t("portal.r.76")}</dt>
                    <dd>{me ? me.trust : t("portal.r.75")}</dd>
                  </div>
                  <div>
                    <dt>{t("portal.r.77")}</dt>
                    <dd>
                      {me ? resolveCitizenLocale(me.locale) : t("portal.r.75")} (
                      {me && me.locale === null ? "default" : "set at registration"}; editing is P1)
                    </dd>
                  </div>
                  <div>
                    <dt>{t("portal.r.78")}</dt>
                    <dd>{me ? me.account_type : t("portal.r.75")}</dd>
                  </div>
                </dl>
                <p className="hosted-subnote">
                  {t("portal.r.notifBefore")} (<code>/me/notifications</code>{t("portal.r.80")}<code>/me/profile</code>){" "}
                  {t("portal.r.82")}
                </p>
              </section>

              <section className="hosted-panel citizen-card" aria-labelledby="sessions-close-heading">
                <div className="citizen-card-head">
                  <h2 id="sessions-close-heading">{t("portal.r.83")}</h2>
                  <StatusBadge label={t("portal.r.84")} tone="observed" />
                </div>

                <div className="workspace-toolbar">
                  {config.passwordAuthEnabled ? (
                    <Link href="/recover" className="button-secondary">
                      {t("portal.r.85")}
                    </Link>
                  ) : null}
                  {accountWritesOpen ? (
                    <button
                      type="button"
                      className="button-secondary"
                      disabled={sessionBusy}
                      onClick={handleRevokeSessions}
                    >
                      {sessionBusy ? t("portal.r.86") : t("portal.r.87")}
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
                    {t("portal.r.readOnlyClose")}
                  </p>
                )}

                {accountWritesOpen ? (
                  <form className="auth-form" onSubmit={handleCloseAccount} noValidate>
                    <h3>{t("portal.r.90")}</h3>
                    <p className="hosted-subnote">
                      {t("portal.r.closeBody")}
                    </p>
                    {provider === "password" ? (
                      <div className="field-group">
                        <label className="field-label" htmlFor="close-password">
                          {t("portal.r.93")}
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
                        {t("portal.r.typeBefore")} <code>close</code> {t("portal.r.typeAfter")}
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
                      {closeBusy ? t("portal.r.95") : t("portal.r.96")}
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
