import { readFileSync, statSync } from "node:fs";
import { catalogSchema, MAX_CATALOG_BYTES } from "../../apps/web/hosted/lib/catalog-contract.ts";

const path = process.argv[2];
function readCatalog(file) {
  if (!file || !statSync(file).isFile() || statSync(file).size > MAX_CATALOG_BYTES) {
    throw new Error("Invalid catalog size");
  }
  const text = new TextDecoder("utf-8", { fatal: true }).decode(readFileSync(file));
  return catalogSchema.parse(JSON.parse(text));
}

try {
  const catalog = readCatalog(path);
  if (process.argv[3] === "--require-publication") {
    if (!catalog.investigations.length) throw new Error("Empty public catalog");
  } else if (process.argv[3]) {
    const previous = readCatalog(process.argv[3]);
    for (const current of catalog.investigations) {
      const old = previous.investigations.find(({ slug }) => slug === current.slug);
      if (!old) continue;
      for (const version of current.versions) {
        const before = old.versions.find(({ number }) => number === version.number);
        if (before && JSON.stringify(version) !== JSON.stringify(before)) {
          throw new Error("An existing public version changed");
        }
      }
    }
  }
} catch {
  console.error("Catalog validation failed or an existing public version changed.");
  process.exitCode = 1;
}
