import { parsePublicInvestigationsResponse, type PublicLiveInvestigation } from "@/lib/live-participation";
import { hostOf } from "../../lib/case-view";

export type FeedItem = {
  href: string;
  evidenceHref?: string;
  participation: "open" | "read-only" | "invitation" | "demo";
  title: string;
  context?: string;
  publisher?: string;
  searchText: string;
  publishedAt?: string;
  updatedAt?: string;
  status: string;
  version: number | null;
  savedPages: number;
  openRequests: number;
};

export async function readPublicDirectory(response: Response) {
  if (!response.ok) throw new Error("Public directory request failed");
  const data: unknown = await response.json();
  if (!data || typeof data !== "object" || !("investigations" in data) || !Array.isArray(data.investigations)) {
    throw new Error("Invalid public directory response");
  }
  return parsePublicInvestigationsResponse(data);
}

function liveDate(value: number | null) {
  if (!value || value < 0) return undefined;
  const date = new Date(value > 1e12 ? value : value * 1000);
  return Number.isFinite(date.getTime()) ? date.toISOString() : undefined;
}

export function liveFeedItems(items: PublicLiveInvestigation[], legacyHref?: string): FeedItem[] {
  return items.filter(({ visibility }) => visibility === "public_open" || visibility === "public_read").map((item) => {
    const version = item.latestVersion;
    const href = legacyHref
      ? `${legacyHref}?job=${item.id}${version ? `&v=${version}` : ""}`
      : `/investigations/${item.id}${version ? `?v=${version}` : ""}`;
    const publisher = item.publisher.trim() || hostOf(item.seedUrl);
    const open = item.visibility === "public_open";
    const busy = item.status === "running" || item.status === "cancelling";
    return {
      href,
      evidenceHref: open && version && item.openRequestCount > 0 && !busy
        ? legacyHref
          ? `${href}#evidence-needed`
          : `${href}${href.includes("?") ? "&" : "?"}tab=evidence#evidence-requests`
        : undefined,
      participation: open ? "open" : "read-only",
      // An empty title is shown as "Untitled investigation" in the reader's language.
      title: item.title === item.id ? "" : item.title,
      context: item.question ?? undefined,
      publisher,
      searchText: [item.title, item.question, publisher, item.seedUrl].join(" "),
      publishedAt: liveDate(item.publishedAt),
      updatedAt: liveDate(item.updatedAt),
      status: item.status,
      version,
      savedPages: item.storedArticles,
      openRequests: item.openRequestCount,
    };
  });
}
