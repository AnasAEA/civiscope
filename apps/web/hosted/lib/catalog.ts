import "server-only";

import { open } from "node:fs/promises";
import { cache } from "react";
import { catalogSchema, fictionalShowcaseSchema, MAX_CATALOG_BYTES, type Investigation } from "./catalog-contract";

async function readCatalogFile(path: string): Promise<unknown> {
  const file = await open(path, "r");
  try {
    const buffer = Buffer.alloc(MAX_CATALOG_BYTES + 1);
    let size = 0;
    while (size < buffer.length) {
      const { bytesRead } = await file.read(buffer, size, buffer.length - size, size);
      if (bytesRead === 0) break;
      size += bytesRead;
    }
    if (size > MAX_CATALOG_BYTES) throw new Error("Publication file is too large");
    const value = new TextDecoder("utf-8", { fatal: true }).decode(buffer.subarray(0, size));
    return JSON.parse(value) as unknown;
  } finally {
    await file.close();
  }
}

export const getCatalog = cache(async (): Promise<{ investigations: Investigation[] } | null> => {
  const path = process.env.CIVISCOPE_PUBLICATION_FILE;
  if (!path) return null;

  try {
    const live = catalogSchema.parse(await readCatalogFile(path));
    const investigations: Investigation[] = live.investigations.map((item) => ({ ...item, material: "live" }));
    const showcasePath = process.env.CIVISCOPE_FICTIONAL_SHOWCASE_FILE;
    if (showcasePath) {
      const showcase = fictionalShowcaseSchema.parse(await readCatalogFile(showcasePath));
      for (const item of showcase.investigations) {
        if (investigations.some(({ slug }) => slug === item.slug)) return null;
        investigations.push({ ...item, material: "fictional" });
      }
    }
    return { investigations };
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
