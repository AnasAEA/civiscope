import { createHash } from "node:crypto";
import { lstat, open } from "node:fs/promises";
import type { Investigation } from "./catalog-contract";

export interface CatalogData {
  readonly investigations: readonly Investigation[];
}

export interface CatalogLoaderIO {
  readBytes: (path: string, maxBytes: number) => Promise<Uint8Array>;
  assertReadOnlyRegularFile: (path: string) => Promise<void>;
}

export interface CatalogSchemas {
  readonly maxBytes: number;
  readonly parseLive: (raw: unknown) => { investigations: readonly Omit<Investigation, "material">[] };
  readonly parseShowcase: (raw: unknown) => {
    investigations: readonly Omit<Investigation, "material">[];
  };
}

const SHA256_HEX = /^[a-f0-9]{64}$/;
const IMMUTABLE_SOURCE_IMAGE_PIN = "image-pin";

let cachedEntry: { key: string; value: CatalogData } | null = null;
let inflightEntry: { key: string; promise: Promise<CatalogData | null> } | null = null;

export async function assertReadOnlyRegularFile(path: string): Promise<void> {
  const info = await lstat(path);
  if (info.isSymbolicLink() || !info.isFile()) {
    throw new Error("Cached catalog input must be a regular non-symlink file");
  }
  if ((info.mode & 0o222) !== 0) {
    throw new Error("Cached catalog input must be read-only (no write bits)");
  }
}

export async function readBoundedBytes(path: string, maxBytes: number): Promise<Uint8Array> {
  const file = await open(path, "r");
  try {
    const buffer = Buffer.alloc(maxBytes + 1);
    let size = 0;
    while (size < buffer.length) {
      const { bytesRead } = await file.read(buffer, size, buffer.length - size, size);
      if (bytesRead === 0) break;
      size += bytesRead;
    }
    if (size > maxBytes) {
      throw new Error("Publication file is too large");
    }
    return buffer.subarray(0, size);
  } finally {
    await file.close();
  }
}

const defaultIO: CatalogLoaderIO = {
  readBytes: readBoundedBytes,
  assertReadOnlyRegularFile,
};

function parseVerifiedJson(bytes: Uint8Array, expectedSha256?: string): unknown {
  if (expectedSha256 !== undefined) {
    const actual = createHash("sha256").update(bytes).digest("hex");
    if (actual !== expectedSha256) {
      throw new Error("Catalog digest mismatch");
    }
  }
  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  return JSON.parse(text) as unknown;
}

function deepFreeze<T>(value: T): T {
  if (value === null || typeof value !== "object" || Object.isFrozen(value)) {
    return value;
  }
  Object.freeze(value);
  for (const child of Object.values(value as Record<string, unknown>)) {
    deepFreeze(child);
  }
  return value;
}

async function readAndValidateCatalog(
  publicationPath: string,
  publicationSha256: string | undefined,
  showcasePath: string | undefined,
  showcaseSha256: string | undefined,
  requireImmutableFile: boolean,
  schemas: CatalogSchemas,
  io: CatalogLoaderIO,
): Promise<CatalogData | null> {
  try {
    if (requireImmutableFile) {
      await io.assertReadOnlyRegularFile(publicationPath);
    }
    const liveRaw = parseVerifiedJson(
      await io.readBytes(publicationPath, schemas.maxBytes),
      publicationSha256,
    );
    const live = schemas.parseLive(liveRaw);
    const investigations: Investigation[] = live.investigations.map((item) => ({
      ...item,
      material: "live",
    }));

    if (showcasePath) {
      if (requireImmutableFile) {
        await io.assertReadOnlyRegularFile(showcasePath);
      }
      const showcaseRaw = parseVerifiedJson(
        await io.readBytes(showcasePath, schemas.maxBytes),
        showcaseSha256,
      );
      const showcase = schemas.parseShowcase(showcaseRaw);
      for (const item of showcase.investigations) {
        if (investigations.some(({ slug }) => slug === item.slug)) return null;
        investigations.push({ ...item, material: "fictional" });
      }
    }
    return { investigations };
  } catch {
    return null;
  }
}

export function resetCatalogProcessCache(): void {
  cachedEntry = null;
  inflightEntry = null;
}

export async function loadCatalog(
  schemas: CatalogSchemas,
  env: Record<string, string | undefined> = process.env,
  io: CatalogLoaderIO = defaultIO,
): Promise<CatalogData | null> {
  const publicationPath = env.CIVISCOPE_PUBLICATION_FILE;
  if (!publicationPath) return null;

  const showcasePath = env.CIVISCOPE_FICTIONAL_SHOWCASE_FILE || undefined;
  const cacheEnabled = env.CIVISCOPE_CATALOG_PROCESS_CACHE === "true";

  // Preserve original per-request mutable catalog behavior outside experimental config.
  if (!cacheEnabled) {
    return readAndValidateCatalog(
      publicationPath,
      undefined,
      showcasePath,
      undefined,
      false,
      schemas,
      io,
    );
  }

  // Persistent caching is allowed only for verified image-pinned immutable inputs.
  if (env.CIVISCOPE_CATALOG_IMMUTABLE_SOURCE !== IMMUTABLE_SOURCE_IMAGE_PIN) {
    return null;
  }
  const publicationSha = env.CIVISCOPE_PUBLICATION_SHA256;
  if (!publicationSha || !SHA256_HEX.test(publicationSha)) {
    return null;
  }
  const showcaseSha = env.CIVISCOPE_FICTIONAL_SHOWCASE_SHA256;
  if (showcasePath && (!showcaseSha || !SHA256_HEX.test(showcaseSha))) {
    return null;
  }

  const key = JSON.stringify([publicationPath, publicationSha, showcasePath ?? "", showcaseSha ?? ""]);
  if (cachedEntry?.key === key) {
    return cachedEntry.value;
  }
  if (inflightEntry?.key === key) {
    return inflightEntry.promise;
  }

  const promise = (async (): Promise<CatalogData | null> => {
    const validated = await readAndValidateCatalog(
      publicationPath,
      publicationSha,
      showcasePath,
      showcasePath ? showcaseSha : undefined,
      true,
      schemas,
      io,
    );
    if (validated === null) {
      if (cachedEntry && cachedEntry.key !== key) {
        cachedEntry = null;
      }
      return null;
    }
    const frozen = deepFreeze(validated);
    cachedEntry = { key, value: frozen };
    return frozen;
  })().finally(() => {
    if (inflightEntry?.key === key) {
      inflightEntry = null;
    }
  });

  inflightEntry = { key, promise };
  return promise;
}
