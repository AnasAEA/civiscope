import "server-only";

import { open } from "node:fs/promises";
import { createHash } from "node:crypto";
import { cache } from "react";
import { catalogSchema, MAX_CATALOG_BYTES, showcaseSchema, type Catalog } from "./catalog-contract";

async function readPublication(path?: string, digest?: string): Promise<unknown> {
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
      const bytes = buffer.subarray(0, size);
      if (digest && createHash("sha256").update(bytes).digest("hex") !== digest) return null;
      return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    } finally {
      await file.close();
    }
  } catch {
    return null;
  }
}

export const getCatalog = cache(async (): Promise<Catalog | null> => {
  const parsed = catalogSchema.safeParse(await readPublication(process.env.CIVISCOPE_PUBLICATION_FILE));
  return parsed.success ? parsed.data : null;
});

export const getShowcase = cache(async () => {
  const digest = process.env.CIVISCOPE_SHOWCASE_SHA256;
  if (!digest || !/^[a-f0-9]{64}$/.test(digest)) return null;
  const parsed = showcaseSchema.safeParse(
    await readPublication(process.env.CIVISCOPE_SHOWCASE_FILE, digest),
  );
  return parsed.success ? parsed.data.investigations[0] : null;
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
