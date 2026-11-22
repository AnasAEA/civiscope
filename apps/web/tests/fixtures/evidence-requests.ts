import type { DemoVersion } from "@/lib/demo-api";
import type { EvidenceRequestsView } from "@/lib/evidence-requests";

const SEED = "http://eco-lanceur.example/scandale_boue_bleue.html";
const ARCHIVE = "http://archives.eco-lanceur.example/date_contradictoire.html";
const STATEMENT = "http://chem-industrie.example/dementi_officiel.html";
const ENGLISH = "http://global-eco.example/english_paraphrase.html";

export function readEvidenceRequests(record: DemoVersion): EvidenceRequestsView {
  const source = (url: string, label: string) => record.dossier.version.artifacts
    .filter((artifact) => artifact.source_url === url)
    .map((artifact) => ({ label, recordId: record.id, versionId: artifact.version_id }));
  const seed = source(SEED, "Eco-Lanceur report");
  const archive = source(ARCHIVE, "Archived copy");
  const statement = source(STATEMENT, "Chem-Industrie statement");
  const candidate = source(ENGLISH, "Global Eco News article");

  return {
    kind: "available",
    fixture: true,
    requests: [
      {
        id: "fixture-original-date",
        typeLabel: "Conflicting publication date",
        title: "Find the original publication date",
        reason: "The 2026 report and a copy dated 2024 share the same account. A dated original or a publisher’s archive could establish when it appeared.",
        sources: [...seed, ...archive],
        gap: "open",
      },
      {
        id: "fixture-sample-report",
        typeLabel: "Missing primary source",
        title: "Find the original sample analysis",
        reason: "The Eco-Lanceur report refers to preliminary tests for lead and cadmium. The underlying lab report would show who collected the samples and what was measured.",
        sources: seed,
        gap: "open",
      },
      {
        id: "fixture-independent-report",
        typeLabel: "Independent corroboration",
        title: "Find an independently sourced account",
        reason: "An account based on its own records or reporting could help check the details repeated in the collected pages.",
        sources: seed,
        candidate: candidate.length > 0 ? { sources: candidate } : undefined,
        gap: "open",
        statusDetail: candidate.length > 0
          ? "The new article recounts the same incident. Its basis is unclear, so independent corroboration is still needed."
          : undefined,
      },
      {
        id: "fixture-inaccessible-page",
        typeLabel: "Inaccessible document",
        title: "Find a public copy of the premium article",
        reason: "The registered URL requires sign-in. A public copy could allow the article to be compared with the other coverage.",
        sources: [],
        limitations: ["The collection run could not read the article."],
        gap: "unknown",
      },
      {
        id: "fixture-company-response",
        typeLabel: "Missing primary source",
        title: "Find the company’s published response",
        reason: "The report refers to a company statement. The original statement gives the company’s own wording.",
        sources: [...seed, ...statement],
        gap: "resolved",
        statusDetail: "The company’s published statement is available in the stored sources.",
      },
    ],
  };
}
