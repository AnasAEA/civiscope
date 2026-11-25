import "server-only";

import { cache } from "react";
import { catalogSchema, fictionalShowcaseSchema, MAX_CATALOG_BYTES } from "./catalog-contract";
import { loadCatalog, type CatalogData, type CatalogSchemas } from "./catalog-loader";

const catalogSchemas: CatalogSchemas = {
  maxBytes: MAX_CATALOG_BYTES,
  parseLive: (raw) => catalogSchema.parse(raw),
  parseShowcase: (raw) => fictionalShowcaseSchema.parse(raw),
};

export const getCatalog = cache(async (): Promise<CatalogData | null> => loadCatalog(catalogSchemas));

export function caseHref(slug: string) {
  return `/cases/${slug}`;
}

export function versionHref(slug: string, version: number) {
  return `${caseHref(slug)}/versions/${version}`;
}

export function evidenceHref(slug: string, version: number, source: string) {
  return `${versionHref(slug, version)}/evidence/${source}`;
}
