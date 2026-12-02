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

export function CitizenLiveHistoryPanel({
  config,
  user,
  enabled,
}: {
  config: CitizenClientConfig;
  user: User;
  enabled: boolean;
}) {
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState("");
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
          setError("");
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load live investigation history.");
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
          <p className="hosted-kicker">Open public-web investigations</p>
          <h3 id="citizen-live-history-heading">My live investigations &amp; contributions</h3>
        </div>
        <Link href="/investigations/new" className="button-primary">
          Start investigation
        </Link>
      </div>

      {loading ? (
        <p className="hosted-subnote">Loading your live investigations and contributions…</p>
      ) : error ? (
        <p role="alert" className="form-alert">
          {error}
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-3">
            <h4 className="text-[15px] font-semibold text-fg">
              My investigations ({investigations.length})
            </h4>
            {investigations.length === 0 ? (
              <p className="hosted-subnote">
                You have not started or contributed to any live public-web investigations yet.
              </p>
            ) : (
              <ul className="space-y-3">
                {investigations.map((item) => {
                  const vis = visibilityMeta(item.visibility);
                  return (
                    <li
                      key={item.id}
                      className="rounded-lg border border-line bg-surface p-3.5 space-y-2"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge label={vis.shortLabel} tone={vis.tone} />
                        <StatusBadge
                          label={item.role === "owner" ? "Owner" : "Contributor"}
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
                        Open investigation
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="space-y-3">
            <h4 className="text-[15px] font-semibold text-fg">
              My contributions ({contributions.length})
            </h4>
            {contributions.length === 0 ? (
              <p className="hosted-subnote">
                No primary-source contributions submitted yet. Explore{" "}
                <Link href="/cases?material=needs-evidence" className="link">
                  investigations needing evidence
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
                        View in investigation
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
