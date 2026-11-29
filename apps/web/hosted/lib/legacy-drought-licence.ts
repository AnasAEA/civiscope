import type { Investigation, Publication } from "./catalog-contract";

const indexUrl = "https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports";

// The four source records approved for England drought V1 before licence fields existed.
const approvedSources = new Map([
  ["av_fce212ee3e7938b8ff51812b0d325c15", {
    url: indexUrl,
    digest: "sha256:9f050f3d57f7fb8ca5f3796bea0e7b2c162d138c357843a1cca1515fa2aa8414",
  }],
  ["av_d64bd918e1501752ce578a5114faa272", {
    url: indexUrl + "/dry-weather-and-drought-in-england-30-october-to-5-november-2026",
    digest: "sha256:17984879cb8da3b794985ed76dc6abfc7a8b2b88316490ef08d043b84fa1115c",
  }],
  ["av_9698b056189ed88bce4ae41c30e57c64", {
    url: indexUrl + "/dry-weather-and-drought-in-england-13-to-19-november-2026",
    digest: "sha256:7fbecb1e97db77acd4343ca8d06584f6e88a4f7f90a0c154532f782c37209253",
  }],
  ["av_f4f988b6513a6f87865df490d2316682", {
    url: indexUrl + "/dry-weather-and-drought-in-england-6-to-13-november-2026",
    digest: "sha256:8321471e5303f024c25017468b7b2d04d62bb8e2e8551f79f31af485c64f5acf",
  }],
]);

export function hasLegacyDroughtLicence(
  investigation: Investigation,
  version: Publication,
  source: Publication["sources"][number],
): boolean {
  const approved = approvedSources.get(source.id);
  return investigation.material === "live" &&
    investigation.slug === "england-drought" &&
    version.number === 1 &&
    version.machine_id === "mv_9951e83b4cfa18cd93e519ff9d2bf283" &&
    source.policy === "govuk-drought-demo@2026-11-23-r2" &&
    source.publisher === "Environment Agency" &&
    source.license_name === undefined &&
    source.license_url === undefined &&
    source.redistribution === undefined &&
    approved?.url === source.url &&
    approved.digest === source.text_digest;
}
