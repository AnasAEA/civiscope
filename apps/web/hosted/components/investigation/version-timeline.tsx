"use client";

import { Clock, GitCommitHorizontal } from "lucide-react";

import { useI18n } from "@/lib/i18n/react";
import { formatEpochSeconds } from "@/lib/live-participation";
import type { LivePublishedVersion } from "../../lib/live-api-client";

function hostOf(rawUrl: string): string {
  try {
    return new URL(rawUrl).hostname;
  } catch {
    return rawUrl;
  }
}

export function VersionTimeline({
  versions,
  activeVersion,
  loadingVersion = null,
  onSelectVersion,
}: {
  versions: LivePublishedVersion[];
  // The version the dossier shows. A clicked version is only "pressed" once it has loaded.
  activeVersion: number | null;
  loadingVersion?: number | null;
  onSelectVersion: (version: number) => void;
}) {
  const { t } = useI18n();
  if (versions.length === 0) return null;
  const pendingVersion = loadingVersion !== null && loadingVersion !== activeVersion ? loadingVersion : null;

  return (
    <section
      aria-label={t("timeline.label")}
      data-section="version-timeline"
      className="rounded-xl border border-line bg-surface/60 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[13.5px] font-semibold text-fg">
          <GitCommitHorizontal aria-hidden className="size-4 text-accent-deep" />
          <span>{t("timeline.title", { count: versions.length })}</span>
        </div>
        <span className="text-[12.5px] text-fg-3" role="status">
          {pendingVersion !== null
            ? t("timeline.loading", { version: pendingVersion })
            : t("timeline.preserved")}
        </span>
      </div>

      <ol className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
        {versions.map((v) => {
          const active = activeVersion === v.version;
          const pending = pendingVersion === v.version;
          const isInitial = v.version === 1 && !v.submitted_url;
          const contributor =
            v.contributed_by === "owner"
              ? t("timeline.owner")
              : v.contributed_by
                ? v.contributed_by
                : t("timeline.citizen");
          return (
            <li key={v.version}>
              <button
                type="button"
                aria-pressed={active}
                aria-busy={pending || undefined}
                onClick={() => onSelectVersion(v.version)}
                className={`flex w-full flex-col gap-1.5 rounded-lg border p-3 text-left transition-colors ${
                  active
                    ? "border-accent-strong bg-band/55 shadow-xs"
                    : "border-line bg-card hover:border-line-2"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`inline-flex items-center rounded-md px-2 py-0.5 text-[12.5px] font-semibold tabular-nums ${
                      active ? "bg-accent-strong text-white" : "bg-muted text-fg"
                    }`}
                  >
                    V{v.version}
                  </span>
                  {v.created_at ? (
                    <span className="inline-flex items-center gap-1 text-[12px] text-fg-3">
                      <Clock aria-hidden className="size-3" />
                      {formatEpochSeconds(v.created_at)}
                    </span>
                  ) : null}
                  {pending ? <span className="spinner" aria-hidden="true" /> : null}
                </div>
                <p className="text-[13.5px] font-medium text-fg">
                  {isInitial
                    ? t("timeline.initial")
                    : v.submitted_url
                      ? t("timeline.sourceAdded", { host: hostOf(v.submitted_url) })
                      : t("timeline.updated")}
                </p>
                <p className="truncate text-[12.5px] text-fg-2">{t("timeline.by", { contributor })}</p>
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
