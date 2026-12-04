"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useEffect, useState } from "react";

import { StatusBadge } from "@/hosted/components/status-badge";
import {
  formatEpochSeconds,
  visibilityMeta,
  type MyLiveContribution,
  type MyLiveInvestigation,
} from "@/lib/live-participation";
import { citizenIdToken, syncUnifiedLiveSession } from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import { fetchMyContributions, fetchMyInvestigations } from "../../lib/live-api-client";
import { errorText, visibilityText } from "../../lib/live-i18n";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";

function describeFailure(tr: Translator, err: unknown): string {
  return errorText(tr, err, "portal.citizenlivehistorypanel.2");
}

export function CitizenLiveHistoryPanel({
  config,
  user,
  enabled,
}: {
  config: CitizenClientConfig;
  user: User;
  enabled: boolean;
}) {
  const tr = useI18n();
  const { t } = tr;
  const [loading, setLoading] = useState(enabled);
  // The failure is kept, not its text, so the message follows the language switch.
  const [failure, setFailure] = useState<{ err: unknown } | null>(null);
  const error = failure ? describeFailure(tr, failure.err) : "";
  const [investigations, setInvestigations] = useState<MyLiveInvestigation[]>([]);
  const [contributions, setContributions] = useState<MyLiveContribution[]>([]);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void citizenIdToken(config, user)
      .then(async (token) => {
        void syncUnifiedLiveSession(token);
        const [invs, contribs] = await Promise.all([
          fetchMyInvestigations(token),
          fetchMyContributions(token),
        ]);
        if (!cancelled) {
          setInvestigations(invs);
          setContributions(contribs);
          setFailure(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setFailure({ err });
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [config, enabled, user]);

  if (!enabled) return null;

  return (
    <section
      className="hosted-panel citizen-card space-y-5"
      aria-labelledby="citizen-live-history-heading"
      data-section="citizen-live-history"
    >
      <div className="citizen-card-head">
        <div>
          <p className="hosted-kicker">{t("portal.citizenlivehistorypanel.3")}</p>
          <h3 id="citizen-live-history-heading">{t("portal.citizenlivehistorypanel.4")}</h3>
        </div>
        <Link href="/investigations/new" className="button-primary">
          {t("portal.citizenlivehistorypanel.5")}
        </Link>
      </div>

      {loading ? (
        <p className="hosted-subnote">{t("portal.citizenlivehistorypanel.6")}</p>
      ) : error ? (
        <p role="alert" className="form-alert">
          {error}
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-3">
            <h4 className="text-[15px] font-semibold text-fg">
              {t("portal.history.mine", { count: investigations.length })}
            </h4>
            {investigations.length === 0 ? (
              <p className="hosted-subnote">
                {t("portal.citizenlivehistorypanel.7")}
              </p>
            ) : (
              <ul className="space-y-3">
                {investigations.map((item) => {
                  const vis = { ...visibilityMeta(item.visibility), ...visibilityText(tr, item.visibility) };
                  return (
                    <li
                      key={item.id}
                      className="rounded-lg border border-line bg-surface p-3.5 space-y-2"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge label={vis.shortLabel} tone={vis.tone} />
                        <StatusBadge
                          label={item.role === "owner" ? t("portal.citizenlivehistorypanel.8") : t("portal.citizenlivehistorypanel.9")}
                          tone="info"
                        />
                        {item.openRequestCount > 0 ? (
                          <StatusBadge
                            label={`${item.openRequestCount} open`}
                            tone="warn"
                          />
                        ) : null}
                      </div>
                      <p className="font-medium text-fg">{item.title}</p>
                      <p className="text-[13px] text-fg-3">
                        <code>{item.publisher}</code>
                        {item.latestVersion ? ` · V${item.latestVersion}` : ""}
                        {item.updatedAt ? ` · ${formatEpochSeconds(item.updatedAt)}` : ""}
                      </p>
                      <Link
                        href={`/investigations/${item.id}${item.latestVersion ? `?v=${item.latestVersion}` : ""}`}
                        className="link inline-block text-[14px] font-medium"
                      >
                        {t("portal.citizenlivehistorypanel.10")}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="space-y-3">
            <h4 className="text-[15px] font-semibold text-fg">
              {t("portal.history.contributions", { count: contributions.length })}
            </h4>
            {contributions.length === 0 ? (
              <p className="hosted-subnote">
                {t("portal.history.none")}{" "}
                <Link href="/cases?material=needs-evidence" className="link">
                  {t("portal.citizenlivehistorypanel.11")}
                </Link>
                .
              </p>
            ) : (
              <ul className="space-y-3">
                {contributions.map((entry, idx) => (
                  <li
                    key={`${entry.jobId}-${entry.evidenceRequestId}-${idx}`}
                    className="rounded-lg border border-line bg-surface p-3.5 space-y-2"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge
                        label={entry.outcome}
                        tone={entry.outcome === "published" ? "ok" : entry.outcome === "failed" ? "danger" : "info"}
                      />
                      {entry.version ? <StatusBadge label={`V${entry.version}`} tone="info" /> : null}
                    </div>
                    <p className="break-all text-[13.5px] font-medium text-fg">
                      <code>{entry.submittedUrl}</code>
                    </p>
                    <p className="text-[13px] text-fg-3">
                      Request <code>{entry.evidenceRequestId}</code>
                      {entry.submittedAt ? ` · ${formatEpochSeconds(entry.submittedAt)}` : ""}
                    </p>
                    {entry.accessible ? (
                      <Link
                        href={`/investigations/${entry.jobId}${entry.version ? `?v=${entry.version}` : ""}`}
                        className="link inline-block text-[14px] font-medium"
                      >
                        {t("portal.citizenlivehistorypanel.12")}
                      </Link>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
