import "server-only";

import { open } from "node:fs/promises";
import { cache } from "react";
import { catalogSchema, MAX_CATALOG_BYTES, type Catalog } from "./catalog-contract";

export const getCatalog = cache(async (): Promise<Catalog | null> => {
  const path = process.env.CIVISCOPE_PUBLICATION_FILE;
  if (!path) return null;

  try {
    const file = await open(path, "r");
    try {
      const buffer = Buffer.alloc(MAX_CATALOG_BYTES + 1);
      let size = 0;
      while (size < buffer.length) {
        const { bytesRead } = await file.read(buffer, size, buffer.length - size, size);
        if (!bytesRead) break;
        size += bytesRead;
      }
      if (size > MAX_CATALOG_BYTES) return null;
      const value = new TextDecoder("utf-8", { fatal: true }).decode(buffer.subarray(0, size));
      const parsed = catalogSchema.safeParse(JSON.parse(value));
      return parsed.success ? parsed.data : null;
    } finally {
      await file.close();
    }
  } catch {
    return null;
  }
});

export function caseHref(slug: string) {
  return `/cases/${slug}`;
}

export function versionHref(slug: string, version: number) {
  return `${caseHref(slug)}/versions/${version}`;
}

export function evidenceHref(slug: string, version: number, source: string) {
  return `${versionHref(slug, version)}/evidence/${source}`;
}
