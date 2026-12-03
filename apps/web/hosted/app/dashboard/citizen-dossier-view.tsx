"use client";

import { useEffect, useState, type FormEvent, useRef } from "react";

import { EvidenceNeeded } from "@/components/evidence-needed";
import { useI18n } from "@/lib/i18n/react";
import { StatusBadge } from "@/hosted/components/status-badge";
import {
  parseEvidenceRequests,
  type EvidenceRequestsView,
  type EvidenceSourceView,
} from "@/lib/evidence-requests";
import {
  buildHighlightedPassages,
  classifyDeclaredDate,
  formatUtc,
  sourceFieldLabel,
  type SpanRange,
} from "@/lib/investigation";
import { parseArtifact } from "@/lib/receipt-parse";
import type { ArtifactVersion, DeclaredField } from "@/lib/receipt-types";
import { parseHistory, parseVersion, type VersionRecord } from "@/lib/version-record";
import { classifyAnalysisStatus } from "../../lib/analysis-transparency";
import {
  createIdempotencyKey,
  mapCitizenApiError,
  type CitizenApiClient,
  type CitizenInvestigationDetail,
} from "../../lib/citizen-api";
import { citizenEvidenceSource } from "../../lib/citizen-evidence";

const UNAVAILABLE: EvidenceRequestsView = { kind: "unavailable" };

export function CitizenDossierView({
  api,
  detail,
  canReject,
  onCorrectionSaved,
  onContributeToRequest,
}: {
  api: CitizenApiClient;
  detail: CitizenInvestigationDetail;
  canReject: boolean;
  onCorrectionSaved: () => Promise<void>;
  onContributeToRequest: (investigationId: string, evidenceRequestId: string) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  // Loaders read the language through a ref, so switching language does not refetch versions.
  const trRef = useRef(tr);
  useEffect(() => {
    trRef.current = tr;
  }, [tr]);
  const investigationId = detail.investigation_id;
  const currentRecord = detail.current_version ? parseVersion(detail.current_version) : null;

  const [history, setHistory] = useState<ReturnType<typeof parseHistory>>(null);
  const [after, setAfter] = useState(0);
  const [historyError, setHistoryError] = useState("");
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [historicalState, setHistoricalState] = useState<{
    id: string;
    record: VersionRecord | null;
    view: EvidenceRequestsView;
    error: string;
  } | null>(null);
  const [currentReqState, setCurrentReqState] = useState<{
    recordId: string;
    view: EvidenceRequestsView;
  } | null>(null);
  const [selectedSource, setSelectedSource] = useState<{
    recordId: string;
    artifactId: string;
    span: SpanRange | null;
    token: number;
  } | null>(null);

  // Reject machine_inferred relationship form
  const [rejectTargetRelId, setRejectTargetRelId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [rejectKey, setRejectKey] = useState("");
  const [rejectBusy, setRejectBusy] = useState(false);
  const [rejectNotice, setRejectNotice] = useState("");
  const [rejectError, setRejectError] = useState("");

  // Load version history
  useEffect(() => {
    if (!detail.current_version) return;
    const abort = new AbortController();
    api
      .listInvestigationVersions(investigationId, { after_sequence: after }, abort.signal)
      .then((body) => {
        if (abort.signal.aborted) return;
        const parsed = parseHistory(body);
        setHistory(parsed);
        setHistoryError(parsed ? "" : trRef.current.t("portal.dossier.2"));
      })
      .catch((err) => {
        if (!abort.signal.aborted) {
          setHistory(null);
          setHistoryError(mapCitizenApiError(err));
        }
      });
    return () => abort.abort();
  }, [after, api, detail.current_version, investigationId]);

  // Load live open evidence requests for current version
  useEffect(() => {
    if (!currentRecord) return;
    const abort = new AbortController();
    api
      .getInvestigationEvidenceRequests(investigationId, undefined, abort.signal)
      .then((body) => {
        if (abort.signal.aborted) return;
        const view = parseEvidenceRequests(body, {
          recordId: currentRecord.id,
          version: currentRecord.dossier.version,
        });
        setCurrentReqState({ recordId: currentRecord.id, view: view ?? UNAVAILABLE });
      })
      .catch(() => {
        if (!abort.signal.aborted) {
          setCurrentReqState({ recordId: currentRecord.id, view: UNAVAILABLE });
        }
      });
    return () => abort.abort();
  }, [api, currentRecord, detail.applied_revision, investigationId]);

  // Load historical version when selected
  useEffect(() => {
    if (!selectedVersionId) return;
    const abort = new AbortController();
    Promise.all([
      api.getInvestigationVersion(investigationId, selectedVersionId, abort.signal),
      api.getInvestigationEvidenceRequests(investigationId, selectedVersionId, abort.signal).catch(() => null),
    ])
      .then(([verBody, reqBody]) => {
        if (abort.signal.aborted) return;
        const parsed = parseVersion(verBody);
        if (!parsed) {
          setHistoricalState({
            id: selectedVersionId,
            record: null,
            view: UNAVAILABLE,
            error: trRef.current.t("portal.dossier.3"),
          });
          return;
        }
        const view = parseEvidenceRequests(reqBody, {
          recordId: parsed.id,
          version: parsed.dossier.version,
        });
        setHistoricalState({
          id: selectedVersionId,
          record: parsed,
          view: view ?? UNAVAILABLE,
          error: "",
        });
      })
      .catch((err) => {
        if (!abort.signal.aborted) {
          setHistoricalState({
            id: selectedVersionId,
            record: null,
            view: UNAVAILABLE,
            error: mapCitizenApiError(err),
          });
        }
      });
    return () => abort.abort();
  }, [api, investigationId, selectedVersionId]);

  const matchedHistorical =
    selectedVersionId && historicalState?.id === selectedVersionId ? historicalState : null;
  const currentRequests =
    currentRecord && currentReqState?.recordId === currentRecord.id
      ? currentReqState.view
      : UNAVAILABLE;
  const activeRecord = selectedVersionId ? matchedHistorical?.record ?? null : currentRecord;
  const activeView = selectedVersionId ? matchedHistorical?.view ?? UNAVAILABLE : currentRequests;
  const historicalError = selectedVersionId ? matchedHistorical?.error ?? "" : "";
  const viewingCurrent = !selectedVersionId;

  async function handleSubmitReject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rejectTargetRelId || !currentRecord) return;
    const reason = rejectReason.trim();
    if (!reason) {
      setRejectError("Enter a reason explaining why this machine suggestion does not hold.");
      return;
    }
    setRejectBusy(true);
    setRejectError("");
    setRejectNotice("");
    try {
      const res = await api.submitCorrection(investigationId, {
        action: "reject",
        target_version_record_id: currentRecord.id,
        relationship_id: rejectTargetRelId,
        reason,
        expected_machine_version_id: currentRecord.dossier.version.machine_version_id,
        expected_revision: detail.revision,
        idempotency_key: rejectKey || createIdempotencyKey("cor"),
      });
      setRejectTargetRelId(null);
      setRejectReason("");
      setRejectNotice(
        res.correction.accepted_revision !== undefined
          ? `Citizen correction recorded (${res.correction.correction_id.slice(0, 8)}, revision ${res.correction.accepted_revision}).`
          : `Citizen correction recorded (${res.correction.correction_id.slice(0, 8)}).`,
      );
      await onCorrectionSaved();
    } catch (err) {
      setRejectError(mapCitizenApiError(err));
    } finally {
      setRejectBusy(false);
    }
  }

  if (!detail.current_version) {
    return (
      <section className="hosted-panel citizen-card" aria-label={t("portal.dossier.4")}>
        <h3>{t("portal.dossier.4")}</h3>
        <p className="hosted-subnote">{t("portal.dossier.5")}</p>
      </section>
    );
  }

  const openRequests =
    activeView.kind === "available"
      ? activeView.requests.filter((item) => item.gap !== "resolved")
      : [];

  return (
    <section className="hosted-panel citizen-card citizen-stack" aria-label={t("portal.dossier.4")}>
      <div className="citizen-card-head">
        <h3>{t("portal.dossier.6")}</h3>
        <div className="citizen-hero-badges">
          <StatusBadge label={`Revision ${detail.revision}`} tone="neutral" />
          {detail.update_pending ? <StatusBadge label={t("portal.dossier.7")} tone="warn" /> : null}
        </div>
      </div>

      {historyError ? <p role="alert" className="form-alert">{historyError}</p> : null}
      {history?.items.length ? (
        <div className="workspace-toolbar" aria-label={t("portal.dossier.8")}>
          {history.items.map((record) => (
            <button
              key={record.id}
              type="button"
              className="button-secondary"
              aria-pressed={selectedVersionId === record.id || (!selectedVersionId && record.id === currentRecord?.id)}
              onClick={() => setSelectedVersionId(record.id === currentRecord?.id ? null : record.id)}
            >
              Open V{record.sequence}
            </button>
          ))}
          {selectedVersionId ? (
            <button type="button" className="button-secondary" onClick={() => setSelectedVersionId(null)}>
              {t("portal.dossier.9")}
            </button>
          ) : null}
          {after > 0 ? (
            <button type="button" className="button-secondary" onClick={() => setAfter(0)}>
              {t("portal.dossier.10")}
            </button>
          ) : null}
          {history.next !== null ? (
            <button type="button" className="button-secondary" onClick={() => setAfter(history.next ?? 0)}>
              {t("portal.dossier.11")}
            </button>
          ) : null}
        </div>
      ) : null}

      {historicalError ? <p role="alert" className="form-alert">{historicalError}</p> : null}
      {rejectNotice ? <p role="status" className="hosted-subnote">{rejectNotice}</p> : null}

      {activeRecord ? (() => {
        const inferredCount = activeRecord.dossier.version.relationships.filter(
          (rel) => rel.basis === "machine_inferred",
        ).length;
        const suppressedCount = activeRecord.dossier.version.suppressed_by_correction.length;
        const analysisStatus = classifyAnalysisStatus(
          activeRecord.dossier.version.analysis_limitations,
          inferredCount,
          suppressedCount,
        );
        return (
        <>
          <p className="hosted-subnote">
            Version {activeRecord.sequence} ·{" "}
            <time dateTime={activeRecord.publishedAt}>{formatUtc(activeRecord.publishedAt)}</time> ·{" "}
            {activeRecord.dossier.version.run_status} collection
          </p>

          {analysisStatus.kind !== "ok" || analysisStatus.limitations.length > 0 ? (
            <section
              aria-label={t("portal.dossier.12")}
              className={analysisStatus.degraded ? "hosted-panel form-alert" : "hosted-panel"}
              role={analysisStatus.degraded ? "alert" : "status"}
              data-analysis-status={analysisStatus.kind}
            >
              <div className="citizen-card-head">
                <strong>{analysisStatus.heading}</strong>
                <StatusBadge
                  label={analysisStatus.badge}
                  tone={analysisStatus.degraded ? "warn" : "neutral"}
                />
              </div>
              {analysisStatus.detail ? (
                <p className="hosted-subnote">{analysisStatus.detail}</p>
              ) : null}
              {analysisStatus.limitations.length > 0 ? (
                <ul className="hosted-notes">
                  {analysisStatus.limitations.map((limitation) => (
                    <li key={limitation}>{limitation}</li>
                  ))}
                </ul>
              ) : null}
            </section>
          ) : null}

          <section aria-label={t("portal.dossier.13")}>
            <h4>Relationships ({activeRecord.dossier.version.relationships.length})</h4>
            {activeRecord.dossier.version.relationships.length ? (
              <ul className="published-list">
                {activeRecord.dossier.version.relationships.map((rel, index) => {
                  const relationshipId = activeRecord.relationshipIds[index];
                  const isInferred = rel.basis === "machine_inferred";
                  const isRejectOpen = viewingCurrent && rejectTargetRelId === relationshipId;
                  return (
                    <li key={relationshipId} className="hosted-panel citizen-card">
                      <div className="citizen-card-head">
                        <div className="citizen-hero-badges">
                          <StatusBadge
                            label={isInferred ? t("portal.dossier.14") : t("portal.dossier.15")}
                            tone={isInferred ? "inferred" : "observed"}
                          />
                          <StatusBadge label={rel.relationship_type} tone="neutral" />
                          {isInferred ? <StatusBadge label={`score ${rel.score.toFixed(2)}`} tone="neutral" /> : null}
                        </div>
                        <code>{relationshipId}</code>
                      </div>
                      <p className="hosted-subnote">
                        Method: {rel.method.name} ({rel.method.version}) · {rel.source_version_id} → {rel.target_version_id}
                      </p>
                      {isInferred && viewingCurrent && canReject && !detail.update_pending ? (
                        <div className="workspace-toolbar">
                          <button
                            type="button"
                            className="button-secondary"
                            disabled={rejectBusy}
                            onClick={() => {
                              setRejectTargetRelId(relationshipId);
                              setRejectReason("");
                              setRejectKey(createIdempotencyKey("cor"));
                              setRejectError("");
                              setRejectNotice("");
                            }}
                          >
                            {t("portal.dossier.16")}
                          </button>
                        </div>
                      ) : null}
                      {isRejectOpen ? (
                        <form className="auth-form" onSubmit={handleSubmitReject}>
                          <div className="field-group">
                            <label className="field-label" htmlFor={`reject-reason-${relationshipId}`}>
                              {t("portal.dossier.17")}
                            </label>
                            <textarea
                              id={`reject-reason-${relationshipId}`}
                              className="field-input"
                              rows={3}
                              maxLength={1000}
                              value={rejectReason}
                              disabled={rejectBusy}
                              onChange={(event) => {
                                setRejectReason(event.target.value);
                                setRejectKey(createIdempotencyKey("cor"));
                              }}
                            />
                          </div>
                          {rejectError ? <p role="alert" className="form-alert">{rejectError}</p> : null}
                          <div className="workspace-toolbar">
                            <button type="submit" className="button-primary" disabled={rejectBusy}>
                              {rejectBusy ? t("portal.dossier.18") : t("portal.dossier.19")}
                            </button>
                            <button
                              type="button"
                              className="button-secondary"
                              disabled={rejectBusy}
                              onClick={() => {
                                setRejectTargetRelId(null);
                                setRejectError("");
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
            ) : (
              <p className="hosted-subnote">{t("portal.dossier.20")}</p>
            )}
          </section>

          <section aria-label={t("portal.dossier.21")}>
            <h4>{t("portal.dossier.21")}</h4>
            <EvidenceNeeded
              sequence={activeRecord.sequence}
              hasPreviousVersion={Boolean(activeRecord.previousId)}
              state={activeView}
              sourceHref={({ versionId }) => `#citizen-stored-${versionId}`}
              onSelectSource={(source: EvidenceSourceView) => {
                setSelectedSource((prev) => ({
                  recordId: source.recordId,
                  artifactId: source.versionId,
                  span: source.span ?? null,
                  token: (prev?.token ?? 0) + 1,
                }));
              }}
              onContribute={
                viewingCurrent
                  ? (requestId) => onContributeToRequest(investigationId, requestId)
                  : undefined
              }
            />
            {viewingCurrent && openRequests.length ? (
              <div className="workspace-toolbar">
                {openRequests.map((req) => (
                  <button
                    key={req.id}
                    type="button"
                    className="button-secondary"
                    onClick={() => onContributeToRequest(investigationId, req.id)}
                  >
                    Contribute to {req.id}
                  </button>
                ))}
              </div>
            ) : null}
          </section>

          <section aria-label={t("portal.dossier.22")}>
            <h4>Stored sources ({activeRecord.dossier.version.artifacts.length})</h4>
            <ul className="published-list">
              {activeRecord.dossier.version.artifacts.map(({ version_id, source_url }) => {
                const highlight =
                  selectedSource &&
                  selectedSource.recordId === activeRecord.id &&
                  selectedSource.artifactId === version_id
                    ? { span: selectedSource.span, token: selectedSource.token }
                    : null;
                return (
                  <li key={`${activeRecord.id}:${version_id}`} id={`citizen-stored-${version_id}`} className="hosted-panel">
                    <CitizenStoredSource
                      api={api}
                      investigationId={investigationId}
                      versionRecordId={activeRecord.id}
                      artifactId={version_id}
                      label={source_url}
                      requestedHighlight={highlight}
                    />
                  </li>
                );
              })}
            </ul>
          </section>
        </>
        );
      })() : (
        <p className="hosted-subnote">
          {t("portal.dossier.23")}
        </p>
      )}
    </section>
  );
}

function DeclaredPublicationDate({ declared }: { declared: DeclaredField }) {
  const tr = useI18n();
  const { t } = tr;
  if (declared.kind === "none") return t("reader.noDeclared");
  if (declared.kind === "unreadable") return t("reader.unreadable");
  const date = classifyDeclaredDate(declared.value);
  if (date.kind === "none") return t("reader.noDeclared");
  return (
    <>
      {date.kind === "exact" ? <time dateTime={date.iso}>{formatUtc(date.iso)}</time> : null}
      {date.kind === "exact" ? " " : null}
      <span>
        {t(date.kind === "notExact" ? "reader.notExactFrom" : "reader.exactFrom", {
          raw: date.raw,
          field: tr.maybe(`reader.field.${sourceFieldLabel(date.sourceField).replaceAll(" ", "_")}`) ?? sourceFieldLabel(date.sourceField),
        })}
      </span>
    </>
  );
}

function CitizenStoredSource({
  api,
  investigationId,
  versionRecordId,
  artifactId,
  label,
  requestedHighlight,
}: {
  api: CitizenApiClient;
  investigationId: string;
  versionRecordId: string;
  artifactId: string;
  label: string;
  requestedHighlight?: { span: SpanRange | null; token: number } | null;
}) {
  const { t } = useI18n();
  const [opened, setOpened] = useState<{
    source: NonNullable<ReturnType<typeof citizenEvidenceSource>>;
    artifact: ArtifactVersion | null;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [clearedToken, setClearedToken] = useState<number | null>(null);

  const activeSpan =
    requestedHighlight && clearedToken !== requestedHighlight.token
      ? requestedHighlight.span
      : null;

  async function openSource() {
    setBusy(true);
    setError("");
    try {
      const body = await api.getVersionArtifact(investigationId, versionRecordId, artifactId);
      const source = citizenEvidenceSource(body, artifactId);
      const artifact = source?.kind === "stored" ? parseArtifact(body) : null;
      if (!source || (source.kind === "stored" && !artifact)) {
        throw new Error("Stored source could not be parsed.");
      }
      setOpened({ source, artifact });
    } catch (err) {
      setError(mapCitizenApiError(err));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!requestedHighlight || opened) return;
    let cancelled = false;
    api
      .getVersionArtifact(investigationId, versionRecordId, artifactId)
      .then((body) => {
        if (cancelled) return;
        const source = citizenEvidenceSource(body, artifactId);
        const artifact = source?.kind === "stored" ? parseArtifact(body) : null;
        if (!source || (source.kind === "stored" && !artifact)) {
          throw new Error("Stored source could not be parsed.");
        }
        setOpened({ source, artifact });
        setError("");
      })
      .catch((err) => {
        if (!cancelled) setError(mapCitizenApiError(err));
      });
    return () => {
      cancelled = true;
    };
  }, [api, artifactId, investigationId, opened, requestedHighlight, versionRecordId]);

  if (!opened) return (
    <div>
      <p className="hosted-subnote">{label}</p>
      <button type="button" className="button-secondary" disabled={busy} onClick={() => void openSource()}>
        {busy ? t("portal.dossier.24") : t("portal.dossier.25")}
      </button>
      {error ? <p role="alert" className="form-alert">{error}</p> : null}
    </div>
  );

  const { source, artifact } = opened;
  const highlighted =
    artifact && activeSpan
      ? buildHighlightedPassages(artifact.text, artifact.passages, activeSpan)
      : null;

  return (
    <div className="citizen-card citizen-stored-source">
      {source.kind === "restricted" ? <p className="hosted-subnote">{t("portal.dossier.26")}</p> : (
        <>
          {artifact?.title ? <h5>{artifact.title}</h5> : null}
          <p className="hosted-subnote">
            {source.fictional ? t("portal.dossier.27") : t("portal.dossier.28")}{" "}
            {source.href ? <a href={source.href} rel="noreferrer">{source.address}</a> : <code>{source.address}</code>}
          </p>
          {artifact ? (
            <dl className="hosted-provenance citizen-source-provenance">
              <div>
                <dt>{t("portal.dossier.29")}</dt>
                <dd>{artifact.provenance.collected_at
                  ? <time dateTime={artifact.provenance.collected_at}>{formatUtc(artifact.provenance.collected_at)}</time>
                  : t("portal.dossier.30")}</dd>
              </div>
              <div>
                <dt>{t("portal.dossier.31")}</dt>
                <dd><DeclaredPublicationDate declared={artifact.declared} /></dd>
              </div>
            </dl>
          ) : null}
          {source.licence ? (
            <p className="hosted-subnote">
              {source.govukAttribution ? t("portal.dossier.32") : t("portal.dossier.33")}{" "}
              {source.licence.href
                ? <a href={source.licence.href} rel="noreferrer">{source.licence.name}</a>
                : source.licence.name}.
            </p>
          ) : null}
          {source.kind === "link_only" ? <p className="hosted-subnote">{t("portal.dossier.34")}</p> : null}
          {highlighted?.highlightApplied && activeSpan ? (
            <p className="field-hint" role="status">
              Highlighted exact stored span (offsets {activeSpan.start}–{activeSpan.end}).
            </p>
          ) : null}
          {artifact ? (
            highlighted?.highlightApplied ? (
              <div className="workspace-source-text" data-highlighted-span={`${activeSpan?.start}-${activeSpan?.end}`}>
                {highlighted.blocks.map((block, blockIndex) => (
                  <p key={block.passageId ?? `gap-${blockIndex}`} className="mb-3 last:mb-0">
                    {block.segments.map((segment, segIndex) =>
                      segment.highlighted ? (
                        <mark key={segIndex} className="evidence-highlight-mark">
                          {segment.text}
                        </mark>
                      ) : (
                        <span key={segIndex}>{segment.text}</span>
                      )
                    )}
                  </p>
                ))}
              </div>
            ) : (
              <p className="workspace-source-text">{artifact.text}</p>
            )
          ) : null}
        </>
      )}
      <div className="workspace-toolbar">
        {activeSpan && requestedHighlight ? (
          <button type="button" className="button-secondary" onClick={() => setClearedToken(requestedHighlight.token)}>
            {t("portal.dossier.35")}
          </button>
        ) : null}
        <button
          type="button"
          className="button-secondary"
          onClick={() => {
            setOpened(null);
            if (requestedHighlight) setClearedToken(requestedHighlight.token);
          }}
        >
          {t("portal.dossier.36")}
        </button>
      </div>
    </div>
  );
}
