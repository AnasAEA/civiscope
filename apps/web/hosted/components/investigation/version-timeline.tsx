"use client";

import { Clock, GitCommitHorizontal } from "lucide-react";

import { useI18n } from "@/lib/i18n/react";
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
  const tr = useI18n();
  const { t } = tr;
  if (versions.length === 0) return null;
  const pendingVersion = loadingVersion !== null && loadingVersion !== activeVersion ? loadingVersion : null;

  return (
    <section
      aria-label={t("timeline.label")}
      data-section="version-timeline"
      className="space-y-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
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

      <ol className="flex flex-wrap gap-2">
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
          const what = isInitial
            ? t("timeline.initial")
            : v.submitted_url
              ? t("timeline.sourceAdded", { host: hostOf(v.submitted_url) })
              : t("timeline.updated");
          return (
            <li key={v.version} className="min-w-0 max-w-full">
              <button
                type="button"
                aria-pressed={active}
                aria-busy={pending || undefined}
                onClick={() => onSelectVersion(v.version)}
                title={t("timeline.credit", { action: what, contributor })}
                className={`flex max-w-full items-center gap-2 rounded-lg border px-2.5 py-1.5 text-left transition-colors ${
                  active ? "border-accent-strong bg-band/55 shadow-xs" : "border-line bg-card hover:border-line-2"
                }`}
              >
                <span
                  className={`inline-flex shrink-0 items-center rounded-md px-1.5 py-0.5 text-[12.5px] font-semibold tabular-nums ${
                    active ? "bg-accent-strong text-white" : "bg-muted text-fg"
                  }`}
                >
                  V{v.version}
                </span>
                <span className="min-w-0 truncate text-[13px] font-medium text-fg">{what}</span>
                {v.created_at ? (
                  <span className="hidden shrink-0 items-center gap-1 text-[12px] text-fg-3 sm:inline-flex">
                    <Clock aria-hidden className="size-3" />
                    {tr.dayTime(new Date(v.created_at * 1000))}
                  </span>
                ) : null}
                {pending ? <span className="spinner" aria-hidden="true" /> : null}
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
