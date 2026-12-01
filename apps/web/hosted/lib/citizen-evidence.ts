const OPEN_GOVERNMENT_LICENCE = {
  name: "Open Government Licence v3.0",
  href: "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
};

type Licence = { name: string; href: string | null };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function httpUrl(value: unknown): URL | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password
      ? url : null;
  } catch {
    return null;
  }
}

export function citizenEvidenceSource(body: unknown, artifactId: string) {
  if (!isRecord(body) || body.version_id !== artifactId || typeof body.source_url !== "string") return null;

  const { source_url: address, redistribution } = body;
  const provenance = isRecord(body.provenance) ? body.provenance : null;
  const policy = isRecord(provenance?.source_policy) ? provenance.source_policy : null;
  const source = httpUrl(address);
  const host = source?.hostname.replace(/\.$/, "");
  const fictional = provenance?.connector === "fixture" || /(?:^|\.)(?:example|test|invalid)$/.test(host ?? "");
  if (redistribution !== undefined && redistribution !== "excerpts_allowed" && redistribution !== "link_only") {
    return { kind: "restricted" } as const;
  }

  let licence: Licence | null = null;
  let govukAttribution = false;
  if (!fictional) {
    if ("license_name" in body || "license_url" in body) {
      const name = typeof body.license_name === "string" ? body.license_name.trim() : "";
      const url = httpUrl(body.license_url);
      if (name) licence = { name, href: url?.protocol === "https:" ? url.href : null };
    } else if (
      redistribution === undefined && provenance?.connector === "public" &&
      policy?.policy_id === "govuk-news-hosted" && typeof policy.version === "string" && policy.version.length > 0 &&
      source?.origin === "https://www.gov.uk" &&
      /^\/government\/(?:news|speeches)\/[^/]/.test(source.pathname)
    ) {
      licence = OPEN_GOVERNMENT_LICENCE;
      govukAttribution = true;
    }
  }

  return {
    kind: redistribution === "link_only" ? "link_only" as const : "stored" as const,
    address,
    href: fictional ? null : source?.href ?? null,
    fictional,
    licence,
    govukAttribution,
  };
}
