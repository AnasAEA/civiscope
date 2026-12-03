import type { MessageKey } from "@/lib/i18n/en";
import type { Translator } from "@/lib/i18n/translator";
import type { Investigation } from "./catalog-contract";

/**
 * The fictional demo case is written by the team, so it gets French wording. A published case keeps its own
 * title, summary and question. Each entry matches the exact English, so a changed catalog text falls back
 * to the catalog as it is.
 */
const DEMO_CASE_TEXT: Readonly<Record<string, Partial<Record<"title" | "summary" | "question", [string, MessageKey]>>>> = {
  "fictional-blue-sludge": {
    title: ["The blue sludge story (fictional)", "demoCase.blueSludge.title"],
    summary: [
      "A training scenario showing a report, a citizen contribution and a reviewer correction.",
      "demoCase.blueSludge.summary",
    ],
    question: [
      "How did a fictional story about blue sludge spread across publications?",
      "demoCase.blueSludge.question",
    ],
  },
};

/** A case's title, summary and question in the reader's language where the case is the team's own demo. */
export function caseText(tr: Translator, investigation: Pick<Investigation, "slug" | "material" | "title" | "summary" | "question">) {
  const entry = investigation.material === "fictional" ? DEMO_CASE_TEXT[investigation.slug] : undefined;
  const pick = (field: "title" | "summary" | "question") => {
    const original = investigation[field];
    const known = entry?.[field];
    return known && known[0] === original ? tr.t(known[1]) : original;
  };
  return { title: pick("title"), summary: pick("summary"), question: pick("question") };
}
