/*
 * View model for a published case. Pure functions over the public catalog contract, shared by every case
 * section (header, findings, charts, connections, pages, requests). No React, no I/O.
 */
import { backendText } from "@/lib/i18n/backend";
import type { Translator } from "@/lib/i18n/translator";
import type { Investigation, Publication } from "./catalog-contract";

export type Source = Publication["sources"][number];
export type Relationship = Publication["relationships"][number];
export type EvidenceRequest = NonNullable<Publication["requests"]>["items"][number];

const DAY = 86_400_000;
const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];

/**
 * A count for running text: "two" in English, "2" in French, where number words would have to agree in
 * gender with the noun that follows.
 */
export const countWord = (tr: Translator, n: number) => (tr.locale === "en" ? WORDS[n] ?? String(n) : tr.number(n));
export const CountWord = (tr: Translator, n: number) => {
  const word = countWord(tr, n);
  return word.charAt(0).toUpperCase() + word.slice(1);
};

/** "2 Dec 2026, 08:00", or the day alone when the time is exactly midnight or noon UTC (date-only sources). */
export function formatStated(tr: Translator, iso: string) {
  const date = new Date(iso);
  const minutes = date.getUTCHours() * 60 + date.getUTCMinutes();
  return minutes === 0 || minutes === 720 ? tr.day(date) : tr.dayTime(date);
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
export function howFound(tr: Translator, source: Source, hub: Source) {
  switch (source.discovery) {
    case "seed": return tr.t("case.found.seed");
    case "feed": return tr.t("case.found.feed");
    case "search_index": return tr.t("case.found.search");
    default: return source.id === hub.id ? tr.t("case.found.seed") : tr.t("case.found.linkedFrom", { publisher: hub.publisher });
  }
}

const SUGGESTION_WORDS = {
  explicit_hyperlink: "case.suggestionWord.explicit_hyperlink",
  shared_text: "case.suggestionWord.shared_text",
  topical_similarity: "case.suggestionWord.topical_similarity",
  same_assertion: "case.suggestionWord.same_assertion",
  opposing_stance: "case.suggestionWord.opposing_stance",
} as const satisfies Record<Relationship["kind"], string>;

const RELATIONSHIP_LABELS = {
  explicit_hyperlink: "case.relationship.explicit_hyperlink",
  shared_text: "case.relationship.shared_text",
  topical_similarity: "case.relationship.topical_similarity",
  same_assertion: "case.relationship.same_assertion",
  opposing_stance: "case.relationship.opposing_stance",
} as const satisfies Record<Relationship["kind"], string>;

export const relationshipLabel = (tr: Translator, kind: Relationship["kind"]) => tr.t(RELATIONSHIP_LABELS[kind]);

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

export function gapWords(tr: Translator, days: number) {
  if (days >= 360) { const years = Math.round(days / 365); return tr.plural("case.gap.years", years, { n: countWord(tr, years) }); }
  if (days >= 60) { const months = Math.round(days / 30); return tr.plural("case.gap.months", months, { n: countWord(tr, months) }); }
  return tr.plural("case.gap.days", days, { n: countWord(tr, days) });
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

export function connectionGroups(version: Publication, tr: Translator): { hub: Source; groups: ConnectionGroup[]; between: Relationship[] } {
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
    const label = tr.t(`case.lane.${group}` as const);
    const row = place(other, group);
    if (!row.lanes.some((lane) => lane.label === label)) row.lanes.push({ kind: "observed", label, relationship });
  }
  for (const { relationship, rank } of rankedSuggestions(version)) {
    const other = otherEnd(relationship);
    if (!touchesHub(relationship) || !other) { between.push(relationship); continue; }
    place(other, "suggested").lanes.push({ kind: "suggested", label: tr.t("case.lane.suggested", { rank, kind: tr.t(SUGGESTION_WORDS[relationship.kind]) }), relationship });
  }
  for (const source of version.sources) if (source.id !== hub.id && !rows.has(source.id)) place(source, "none");

  const shared = sharedGroups(version)[0];
  const headings: Record<(typeof GROUP_ORDER)[number], string> = {
    shared: tr.t(shared && shared.length > 200 ? "case.group.sharedParagraph" : "case.group.sharedPassage"),
    mutual: tr.t("case.group.mutual"),
    linksTo: tr.t("case.group.linksTo"),
    linksFrom: tr.t("case.group.linksFrom"),
    suggested: tr.t("case.group.suggested"),
    none: tr.t("case.group.none"),
  };
  const groups = GROUP_ORDER.map((key) => ({
    key,
    kind: key === "suggested" ? "suggested" as const : key === "none" ? "none" as const : "observed" as const,
    heading: headings[key],
    rows: [...rows.values()].filter((row) => row.group === key),
  })).filter((group) => group.rows.length > 0);
  return { hub, groups, between };
}

export function connectionsTitle(version: Publication, tr: Translator) {
  const hub = hubOf(version);
  const observed = version.relationships.filter(isObserved);
  if (!observed.length) return tr.t("case.connections.none");
  if (observed.every((r) => r.from === hub.id || r.to === hub.id)) {
    return observed.length === 1
      ? tr.t("case.connections.oneToHub", { publisher: hub.publisher })
      : tr.t("case.connections.allToHub", { n: countWord(tr, observed.length), publisher: hub.publisher });
  }
  const pages = new Set(observed.flatMap((r) => [r.from, r.to])).size;
  return tr.plural("case.connections.between", observed.length, { n: CountWord(tr, observed.length), pages: countWord(tr, pages) });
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
export function caseFindings(version: Publication, tr: Translator): Finding[] {
  const out: Finding[] = [];
  // Matched on the backend's English, shown in the reader's language.
  const limit = (pattern: RegExp) => {
    const text = version.limitations.find((item) => pattern.test(item));
    return text === undefined ? undefined : backendText(tr, text);
  };
  const hub = hubOf(version);
  const stats = caseStats(version);

  const pair = datePair(version);
  const dated = version.sources.filter((s) => s.declared_at).map((s) => Date.parse(s.declared_at!)).sort((a, b) => a - b);
  const dateRequest = (version.requests?.items ?? []).some((r) => r.kind === "conflicting_publication_date" && r.gap === "open");
  if (pair) {
    const days = [pair.a, pair.b, ...pair.others].map((s) => Date.parse(s.declared_at!)).sort((a, b) => a - b);
    out.push({
      finding: tr.t("case.findings.pair", {
        length: pair.group.length,
        pages: countWord(tr, pair.group.ids.size),
        from: tr.day(new Date(days[0])),
        to: tr.day(new Date(days[days.length - 1])),
      }),
      limit: tr.t(dateRequest ? "case.findings.pairLimitOpen" : "case.findings.pairLimit"),
      anchor: "stated-dates",
      cta: tr.t("case.findings.seeDates"),
    });
  } else if (dated.length) {
    out.push({
      finding: tr.plural("case.findings.dated", dated.length, {
        n: CountWord(tr, dated.length),
        from: tr.day(new Date(dated[0])),
        to: tr.day(new Date(dated[dated.length - 1])),
      }),
      limit: tr.t("case.findings.datedLimit"),
      anchor: "stated-dates",
      cta: tr.t("case.findings.seeDates"),
    });
  }

  const observed = version.relationships.filter(isObserved);
  if (observed.length) {
    const shared = observed.filter((r) => r.kind === "shared_text").length;
    const links = observed.filter((r) => r.kind === "explicit_hyperlink").length;
    const parts = tr.list([
      shared ? tr.plural("case.findings.repeatedPassages", shared, { n: countWord(tr, shared) }) : "",
      links ? tr.plural("case.findings.links", links, { n: countWord(tr, links) }) : "",
    ].filter(Boolean));
    const allHub = observed.every((r) => r.from === hub.id || r.to === hub.id);
    out.push({
      finding: tr.plural(allHub ? "case.findings.observedHub" : "case.findings.observed", observed.length, {
        n: CountWord(tr, observed.length),
        parts,
        publisher: hub.publisher,
      }),
      limit: limit(/vocabulary|overlap|filter/i) ?? tr.t("case.findings.observedLimit"),
      anchor: "connections",
      cta: tr.t("case.findings.seeConnections"),
    });
  }

  if (stats.suggestions || stats.rejected) {
    const inUse = stats.suggestions === 0
      ? tr.t("case.findings.suggestionsNone")
      : stats.suggestions === 1
        ? tr.t("case.findings.suggestionsOne")
        : tr.t("case.findings.suggestionsRanked", { n: CountWord(tr, stats.suggestions), last: stats.suggestions });
    const rejected = stats.rejected ? ` ${tr.plural("case.findings.rejected", stats.rejected, { n: CountWord(tr, stats.rejected) })}` : "";
    out.push({
      finding: `${inUse}${rejected}`,
      limit: tr.t("case.findings.suggestionsLimit"),
      anchor: "connections",
      cta: tr.t("case.findings.readSuggestions"),
    });
  }

  out.push({
    finding: `${[
      tr.plural("case.findings.pages", stats.pages, { n: CountWord(tr, stats.pages) }),
      stats.unreachable ? tr.plural("case.findings.unreachable", stats.unreachable, { n: CountWord(tr, stats.unreachable) }) : "",
    ].filter(Boolean).join(". ")}.`,
    limit: [limit(/scope|approved|depth/i), limit(/could not be retrieved|not retrieved/i)].filter(Boolean).join(" ") || tr.t("case.findings.pagesLimit"),
    anchor: "pages",
    cta: tr.t("case.findings.seeHowFound"),
  });
  return out;
}

/** Published versions as dated updates, newest first. */
export function updates(investigation: Investigation, tr: Translator) {
  return [...investigation.versions].reverse().map((version, index) => ({
    number: version.number,
    date: tr.day(version.published_at),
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
