/*
 * View model for a published case. Pure functions over the public catalog contract, shared by every case
 * section (header, findings, charts, connections, pages, requests). No React, no I/O.
 */
import type { Investigation, Publication } from "./catalog-contract";

export type Source = Publication["sources"][number];
export type Relationship = Publication["relationships"][number];
export type EvidenceRequest = NonNullable<Publication["requests"]>["items"][number];

const DAY = 86_400_000;
const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];

export const numWord = (n: number) => WORDS[n] ?? String(n);
export const NumWord = (n: number) => { const w = numWord(n); return w.charAt(0).toUpperCase() + w.slice(1); };
export const plural = (n: number, one: string, many = `${one}s`) => (n === 1 ? one : many);

const DAY_FORMAT = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const TIME_FORMAT = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });

/** "2 Dec 2026" */
export const formatDay = (iso: string) => DAY_FORMAT.format(new Date(iso));
/** "2 Dec 2026, 08:00", or the day alone when the time is exactly midnight or noon UTC (date-only sources). */
export function formatStated(iso: string) {
  const date = new Date(iso);
  const minutes = date.getUTCHours() * 60 + date.getUTCMinutes();
  return minutes === 0 || minutes === 720 ? DAY_FORMAT.format(date) : `${DAY_FORMAT.format(date)}, ${TIME_FORMAT.format(date)}`;
}

export function hostOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export const isObserved = (relationship: Relationship) => relationship.basis === "observed";

/** The submitted page: the seed source, or the first saved page when none is marked. */
export function hubOf(version: Publication): Source {
  return version.sources.find((source) => source.discovery === "seed") ?? version.sources[0];
}

/** How a page reached the case, in the reader's words. */
export function howFound(source: Source, hub: Source) {
  switch (source.discovery) {
    case "seed": return "Submitted link";
    case "feed": return "From a news feed";
    case "search_index": return "From a search index";
    default: return source.id === hub.id ? "Submitted link" : `Linked from ${hub.publisher}`;
  }
}

const SUGGESTION_WORDS: Record<Relationship["kind"], string> = {
  explicit_hyperlink: "links",
  shared_text: "same passage",
  topical_similarity: "similar wording",
  same_assertion: "same claim",
  opposing_stance: "different account",
};

export const RELATIONSHIP_LABELS: Record<Relationship["kind"], string> = {
  explicit_hyperlink: "Link",
  shared_text: "Same passage, word for word",
  topical_similarity: "Similar wording",
  same_assertion: "Possibly the same claim",
  opposing_stance: "Possibly a different account",
};

/** Model suggestions in the order the analysis ranked them; the rank is an order, never a score. */
export function rankedSuggestions(version: Publication) {
  return version.relationships.filter((r) => !isObserved(r)).map((relationship, index) => ({ relationship, rank: index + 1 }));
}

/* ---------------- The same paragraph on several pages ---------------- */

export type SharedGroup = { quote: string; length: number; ids: Set<string> };

/** Pages joined by an identical passage, grouped by the passage. */
export function sharedGroups(version: Publication): SharedGroup[] {
  const groups = new Map<string, SharedGroup>();
  for (const relationship of version.relationships) {
    if (relationship.kind !== "shared_text") continue;
    const quote = relationship.citations[0]?.quote;
    if (!quote) continue;
    const group = groups.get(quote) ?? { quote, length: Array.from(quote).length, ids: new Set<string>() };
    group.ids.add(relationship.from);
    group.ids.add(relationship.to);
    groups.set(quote, group);
  }
  return [...groups.values()].sort((a, b) => b.ids.size - a.ids.size || b.length - a.length);
}

export type DatePair = { a: Source; b: Source; group: SharedGroup; gapDays: number; others: Source[] };

/**
 * The headline comparison: two pages that carry the same paragraph but state different days. `a` is the
 * submitted page when it carries the paragraph; `b` is the page whose stated date is furthest from it.
 */
export function datePair(version: Publication): DatePair | null {
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  const hub = hubOf(version);
  for (const group of sharedGroups(version)) {
    const dated = [...group.ids].map((id) => byId.get(id)).filter((s): s is Source => Boolean(s?.declared_at));
    if (dated.length < 2) continue;
    const a = dated.find((s) => s.id === hub.id) ?? dated[0];
    const t = (s: Source) => Date.parse(s.declared_at!);
    const b = dated.filter((s) => s.id !== a.id).sort((x, y) => Math.abs(t(y) - t(a)) - Math.abs(t(x) - t(a)))[0];
    const gapDays = Math.round(Math.abs(t(b) - t(a)) / DAY);
    if (gapDays < 1) continue;
    return { a, b, group, gapDays, others: dated.filter((s) => s.id !== a.id && s.id !== b.id) };
  }
  return null;
}

export function gapWords(days: number) {
  if (days >= 360) { const years = Math.round(days / 365); return `${numWord(years)} ${plural(years, "year")}`; }
  if (days >= 60) { const months = Math.round(days / 30); return `${numWord(months)} ${plural(months, "month")}`; }
  return `${numWord(days)} ${plural(days, "day")}`;
}

/** One row per page that states a date, for the stated-date chart. */
export function statedRows(version: Publication) {
  const shared = new Set(sharedGroups(version).flatMap((group) => [...group.ids]));
  const name = pageNamer(version);
  const unique = new Set(version.sources.map((source) => source.publisher)).size === version.sources.length;
  const short = (text: string) => (text.length > 60 ? `${text.slice(0, 58).trimEnd()}…` : text);
  return version.sources
    .filter((source) => source.declared_at)
    .map((source) => ({ name: short(name(source)), tag: unique ? source.publisher : "", t: Date.parse(source.declared_at!), same: shared.has(source.id) }));
}

/* ---------------- Connections around the submitted page ---------------- */

export type Lane = { kind: "observed" | "suggested"; label: string; relationship: Relationship };
export type ConnectionRow = { source: Source; lanes: Lane[] };
export type ConnectionGroup = { key: string; kind: "observed" | "suggested" | "none"; heading: string; rows: ConnectionRow[] };

const GROUP_ORDER = ["shared", "mutual", "linksTo", "linksFrom", "suggested", "none"] as const;

export function connectionGroups(version: Publication): { hub: Source; groups: ConnectionGroup[]; between: Relationship[] } {
  const hub = hubOf(version);
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  const rows = new Map<string, ConnectionRow & { group: (typeof GROUP_ORDER)[number] }>();
  const between: Relationship[] = [];
  const place = (source: Source, group: (typeof GROUP_ORDER)[number]) => {
    if (!rows.has(source.id)) rows.set(source.id, { source, lanes: [], group });
    return rows.get(source.id)!;
  };
  const otherEnd = (r: Relationship) => byId.get(r.from === hub.id ? r.to : r.from);
  const touchesHub = (r: Relationship) => r.from === hub.id || r.to === hub.id;
  const twoWay = (r: Relationship) =>
    version.relationships.some((x) => x.kind === "explicit_hyperlink" && x.from === r.to && x.to === r.from);

  for (const relationship of version.relationships.filter(isObserved)) {
    const other = otherEnd(relationship);
    if (!touchesHub(relationship) || !other) { between.push(relationship); continue; }
    const group = relationship.kind === "shared_text" ? "shared"
      : twoWay(relationship) ? "mutual" : relationship.from === hub.id ? "linksTo" : "linksFrom";
    const label = { shared: "Same passage", mutual: "Link each other", linksTo: "Linked from it", linksFrom: "Links to it" }[group];
    const row = place(other, group);
    if (!row.lanes.some((lane) => lane.label === label)) row.lanes.push({ kind: "observed", label, relationship });
  }
  for (const { relationship, rank } of rankedSuggestions(version)) {
    const other = otherEnd(relationship);
    if (!touchesHub(relationship) || !other) { between.push(relationship); continue; }
    place(other, "suggested").lanes.push({ kind: "suggested", label: `#${rank} ${SUGGESTION_WORDS[relationship.kind]}`, relationship });
  }
  for (const source of version.sources) if (source.id !== hub.id && !rows.has(source.id)) place(source, "none");

  const shared = sharedGroups(version)[0];
  const headings: Record<(typeof GROUP_ORDER)[number], string> = {
    shared: shared && shared.length > 200 ? "Repeat its paragraph word for word" : "Repeat a passage from it word for word",
    mutual: "Link to it, and it links back",
    linksTo: "It links to them",
    linksFrom: "They link to it",
    suggested: "Worth reading side by side",
    none: "No connection to it recorded",
  };
  const groups = GROUP_ORDER.map((key) => ({
    key,
    kind: key === "suggested" ? "suggested" as const : key === "none" ? "none" as const : "observed" as const,
    heading: headings[key],
    rows: [...rows.values()].filter((row) => row.group === key),
  })).filter((group) => group.rows.length > 0);
  return { hub, groups, between };
}

export function connectionsTitle(version: Publication) {
  const hub = hubOf(version);
  const observed = version.relationships.filter(isObserved);
  if (!observed.length) return "No observed connections between these pages";
  if (observed.every((r) => r.from === hub.id || r.to === hub.id)) {
    return observed.length === 1
      ? `The one observed connection leads back to ${hub.publisher}`
      : `All ${numWord(observed.length)} observed connections lead back to ${hub.publisher}`;
  }
  const pages = new Set(observed.flatMap((r) => [r.from, r.to])).size;
  return `${NumWord(observed.length)} observed ${plural(observed.length, "connection")} between ${numWord(pages)} pages`;
}

/* ---------------- Headline numbers and findings ---------------- */

export function caseStats(version: Publication) {
  const observed = version.relationships.filter(isObserved);
  const suggestions = version.relationships.length - observed.length;
  const openRequests = (version.requests?.items ?? []).filter((item) => item.gap === "open").length;
  const unreachable = (version.requests?.items ?? []).filter((item) => item.kind === "inaccessible_document" && item.gap === "open").length;
  const rejected = version.corrections.filter((c) => c.action === "reject" && c.state === "included").length;
  return { pages: version.sources.length, observed: observed.length, suggestions, openRequests, unreachable, rejected };
}

export type Finding = { finding: string; limit: string; anchor: string; cta: string };

/** What the case shows, each finding paired with the limit that qualifies it. */
export function caseFindings(version: Publication): Finding[] {
  const out: Finding[] = [];
  const limit = (pattern: RegExp) => version.limitations.find((text) => pattern.test(text));
  const hub = hubOf(version);
  const stats = caseStats(version);

  const pair = datePair(version);
  const dated = version.sources.filter((s) => s.declared_at).map((s) => Date.parse(s.declared_at!)).sort((a, b) => a - b);
  const dateRequest = (version.requests?.items ?? []).some((r) => r.kind === "conflicting_publication_date" && r.gap === "open");
  if (pair) {
    const days = [pair.a, pair.b, ...pair.others].map((s) => Date.parse(s.declared_at!)).sort((a, b) => a - b);
    out.push({
      finding: `The same ${pair.group.length}-character paragraph appears on ${numWord(pair.group.ids.size)} pages. The dates they state run from ${formatDay(new Date(days[0]).toISOString())} to ${formatDay(new Date(days[days.length - 1]).toISOString())}.`,
      limit: `Each date is the page's own claim. No automatic rule decides which one is right${dateRequest ? ", so a request for the earliest copy stays open" : ""}.`,
      anchor: "stated-dates",
      cta: "See the dates",
    });
  } else if (dated.length) {
    out.push({
      finding: `${NumWord(dated.length)} ${plural(dated.length, "page states a date", "pages state a date")}, from ${formatDay(new Date(dated[0]).toISOString())} to ${formatDay(new Date(dated[dated.length - 1]).toISOString())}.`,
      limit: "Each date is the one the page states about itself. Civiscope does not decide which is right.",
      anchor: "stated-dates",
      cta: "See the dates",
    });
  }

  const observed = version.relationships.filter(isObserved);
  if (observed.length) {
    const shared = observed.filter((r) => r.kind === "shared_text").length;
    const links = observed.filter((r) => r.kind === "explicit_hyperlink").length;
    const parts = [shared ? `${numWord(shared)} repeated ${plural(shared, "passage")}` : "", links ? `${numWord(links)} ${plural(links, "link")}` : ""].filter(Boolean).join(" and ");
    const allHub = observed.every((r) => r.from === hub.id || r.to === hub.id);
    out.push({
      finding: `${NumWord(observed.length)} observed ${plural(observed.length, "connection")}: ${parts}${allHub ? `, all touching ${hub.publisher}` : ""}.`,
      limit: limit(/vocabulary|overlap|filter/i) ?? "Only links and repeated passages found inside the saved copies count as observed.",
      anchor: "connections",
      cta: "See the connections",
    });
  }

  if (stats.suggestions || stats.rejected) {
    out.push({
      finding: `${NumWord(stats.suggestions)} model ${plural(stats.suggestions, "suggestion")} in use${stats.suggestions > 1 ? `, ranked #1 to #${stats.suggestions}` : ""}.${stats.rejected ? ` ${NumWord(stats.rejected)} more ${plural(stats.rejected, "was", "were")} rejected by a reviewer, with a reason.` : ""}`,
      limit: "A rank is an order, never a score. A suggestion says nothing about agreement or origin: read both pages before relying on it.",
      anchor: "connections",
      cta: "Read the suggestions",
    });
  }

  out.push({
    finding: `${NumWord(stats.pages)} ${plural(stats.pages, "page")} saved${stats.unreachable ? `. ${NumWord(stats.unreachable)} more could not be saved` : ""}.`,
    limit: [limit(/scope|approved|depth/i), limit(/could not be retrieved|not retrieved/i)].filter(Boolean).join(" ") || "Collection stayed within the approved sites.",
    anchor: "pages",
    cta: "See how they were found",
  });
  return out;
}

/** Published versions as dated updates, newest first. */
export function updates(investigation: Investigation) {
  return [...investigation.versions].reverse().map((version, index) => ({
    number: version.number,
    date: formatDay(version.published_at),
    pages: version.sources.length,
    latest: index === 0,
  }));
}

/** Anchor of one highlighted passage on the evidence page. */
export function excerptAnchor(start: number, end: number) {
  return `quote-${start}-${end}`;
}

/**
 * How to name a page in lists: by publisher when every page has its own, by title when several pages share
 * a publisher (a one-publisher case would otherwise show the same name on every row).
 */
export function pageNamer(version: Publication) {
  const publishers = new Set(version.sources.map((source) => source.publisher));
  const unique = publishers.size === version.sources.length;
  return (source: Source) => (unique ? source.publisher : source.title);
}
