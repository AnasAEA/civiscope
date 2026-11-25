import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { chmod, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  catalogSchema,
  fictionalShowcaseSchema,
  MAX_CATALOG_BYTES,
} from "../lib/catalog-contract.ts";
import {
  assertReadOnlyRegularFile,
  loadCatalog,
  readBoundedBytes,
  resetCatalogProcessCache,
  type CatalogLoaderIO,
  type CatalogSchemas,
} from "../lib/catalog-loader.ts";

const schemas: CatalogSchemas = {
  maxBytes: MAX_CATALOG_BYTES,
  parseLive: (raw) => catalogSchema.parse(raw),
  parseShowcase: (raw) => fictionalShowcaseSchema.parse(raw),
};

const stamp = "2026-11-25T10:00:00Z";
const liveSourceId = "av_" + "1".repeat(30);
const showcaseSourceId = "av_" + "2".repeat(30);

function makeLiveCatalog(title = "England drought") {
  return {
    contract: "civiscope-publication-1",
    investigations: [
      {
        slug: "england-drought",
        title,
        question: "What do official notices record?",
        summary: "Synthetic test fixture for cache verification.",
        versions: [
          {
            number: 1,
            published_at: stamp,
            machine_id: "mv_" + "a".repeat(30),
            status: "complete",
            sources: [
              {
                id: liveSourceId,
                url: "https://www.gov.uk/government/publications/test-drought",
                title: "Official drought notice",
                publisher: "Environment Agency",
                collected_at: stamp,
                declared_at: null,
                discovery: "seed",
                policy: "govuk-pilot",
                text_digest: "sha256:" + "0".repeat(64),
              },
            ],
            relationships: [],
            limitations: ["Single source fixture."],
            corrections: [],
            requests: null,
          },
        ],
      },
    ],
  };
}

function makeShowcaseCatalog(slug = "boue-bleue-toxique") {
  return {
    contract: "civiscope-fictional-showcase-1",
    material: "fictional",
    investigations: [
      {
        slug,
        title: "Blue sludge fictional showcase",
        question: "What does the fictional river fixture show?",
        summary: "Fictional showcase fixture for cache verification.",
        versions: [
          {
            number: 1,
            published_at: stamp,
            machine_id: "mv_" + "b".repeat(30),
            status: "complete",
            sources: [
              {
                id: showcaseSourceId,
                url: "http://eco-lanceur.example/scandale_boue_bleue.html",
                title: "Fictional river report",
                publisher: "Eco-Lanceur",
                collected_at: stamp,
                declared_at: null,
                discovery: "seed",
                policy: "synthetic",
                text_digest: "sha256:" + "1".repeat(64),
              },
            ],
            relationships: [],
            limitations: ["Fictional fixture."],
            corrections: [],
            requests: null,
          },
        ],
      },
    ],
  };
}

function sha256(text: string): string {
  return createHash("sha256").update(Buffer.from(text, "utf-8")).digest("hex");
}

async function writeReadOnly(path: string, content: string): Promise<string> {
  await writeFile(path, content, "utf-8");
  await chmod(path, 0o444);
  return sha256(content);
}

test("mutable catalog mode stays uncached when experimental flag is off", async () => {
  resetCatalogProcessCache();
  const dir = await mkdtemp(join(tmpdir(), "civiscope-cache-mutable-"));
  try {
    const file = join(dir, "catalog.json");
    await writeFile(file, JSON.stringify(makeLiveCatalog("Version A")), "utf-8");
    const env = { CIVISCOPE_PUBLICATION_FILE: file };

    const first = await loadCatalog(schemas, env);
    assert.equal(first?.investigations[0]?.title, "Version A");

    await writeFile(file, JSON.stringify(makeLiveCatalog("Version B")), "utf-8");
    const second = await loadCatalog(schemas, env);
    assert.equal(second?.investigations[0]?.title, "Version B");
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("process cache fails closed on mutable files, symlinks, missing image-pin declaration, bad pins, or malformed inputs", async () => {
  resetCatalogProcessCache();
  const dir = await mkdtemp(join(tmpdir(), "civiscope-cache-failclosed-"));
  try {
    const writableFile = join(dir, "writable.json");
    const liveJson = JSON.stringify(makeLiveCatalog());
    await writeFile(writableFile, liveJson, "utf-8");
    await chmod(writableFile, 0o644);
    const liveDigest = sha256(liveJson);

    // Matching hash on a writable file must still fail closed.
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: writableFile,
        CIVISCOPE_PUBLICATION_SHA256: liveDigest,
      }),
      null,
    );

    const roFile = join(dir, "catalog.json");
    await writeReadOnly(roFile, liveJson);

    // Symlink to a read-only file must fail closed.
    const linkFile = join(dir, "catalog-link.json");
    await symlink(roFile, linkFile);
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: linkFile,
        CIVISCOPE_PUBLICATION_SHA256: liveDigest,
      }),
      null,
    );

    // Missing CIVISCOPE_CATALOG_IMMUTABLE_SOURCE=image-pin must fail closed.
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_PUBLICATION_FILE: roFile,
        CIVISCOPE_PUBLICATION_SHA256: liveDigest,
      }),
      null,
    );

    // Wrong SHA-256 pin must fail closed.
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: roFile,
        CIVISCOPE_PUBLICATION_SHA256: "f".repeat(64),
      }),
      null,
    );

    // Showcase configured without showcase SHA-256 pin must fail closed.
    const showcaseFile = join(dir, "showcase.json");
    await writeReadOnly(showcaseFile, JSON.stringify(makeShowcaseCatalog()));
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: roFile,
        CIVISCOPE_PUBLICATION_SHA256: liveDigest,
        CIVISCOPE_FICTIONAL_SHOWCASE_FILE: showcaseFile,
      }),
      null,
    );

    // Malformed JSON matching its own SHA-256 must fail closed.
    const badFile = join(dir, "bad.json");
    const badDigest = await writeReadOnly(badFile, "{not valid json");
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: badFile,
        CIVISCOPE_PUBLICATION_SHA256: badDigest,
      }),
      null,
    );

    // Schema-invalid JSON matching its own SHA-256 must fail closed.
    const badSchemaFile = join(dir, "bad-schema.json");
    const badSchemaDigest = await writeReadOnly(
      badSchemaFile,
      JSON.stringify({ contract: "wrong", investigations: [] }),
    );
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: badSchemaFile,
        CIVISCOPE_PUBLICATION_SHA256: badSchemaDigest,
      }),
      null,
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("verified immutable cache deduplicates concurrent initialization and deep-freezes data", async () => {
  resetCatalogProcessCache();
  const dir = await mkdtemp(join(tmpdir(), "civiscope-cache-conc-"));
  try {
    const liveFile = join(dir, "catalog.json");
    const showcaseFile = join(dir, "showcase.json");
    const liveDigest = await writeReadOnly(liveFile, JSON.stringify(makeLiveCatalog()));
    const showcaseDigest = await writeReadOnly(showcaseFile, JSON.stringify(makeShowcaseCatalog()));

    let readCalls = 0;
    const countingIO: CatalogLoaderIO = {
      assertReadOnlyRegularFile,
      async readBytes(path: string, maxBytes: number) {
        readCalls += 1;
        await new Promise((resolve) => setTimeout(resolve, 15));
        return readBoundedBytes(path, maxBytes);
      },
    };

    const env = {
      CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
      CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
      CIVISCOPE_PUBLICATION_FILE: liveFile,
      CIVISCOPE_PUBLICATION_SHA256: liveDigest,
      CIVISCOPE_FICTIONAL_SHOWCASE_FILE: showcaseFile,
      CIVISCOPE_FICTIONAL_SHOWCASE_SHA256: showcaseDigest,
    };

    const results = await Promise.all(
      Array.from({ length: 25 }, () => loadCatalog(schemas, env, countingIO)),
    );
    assert.equal(readCalls, 2);
    const first = results[0];
    assert.ok(first);
    assert.equal(first.investigations.length, 2);
    for (const item of results) {
      assert.strictEqual(item, first);
    }

    const warm = await loadCatalog(schemas, env, countingIO);
    assert.strictEqual(warm, first);
    assert.equal(readCalls, 2);

    assert.equal(Object.isFrozen(first), true);
    assert.equal(Object.isFrozen(first.investigations), true);
    assert.equal(Object.isFrozen(first.investigations[0]), true);
    assert.equal(Object.isFrozen(first.investigations[0].versions[0].sources[0]), true);
    assert.throws(() => {
      (first.investigations[0] as { title: string }).title = "mutated";
    }, TypeError);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("revision replacement reloads on new SHA-256 pin and fails closed on tampered replacement", async () => {
  resetCatalogProcessCache();
  const dir = await mkdtemp(join(tmpdir(), "civiscope-cache-rev-"));
  try {
    const file1 = join(dir, "catalog-rev1.json");
    const digest1 = await writeReadOnly(file1, JSON.stringify(makeLiveCatalog("Revision 1")));

    const loaded1 = await loadCatalog(schemas, {
      CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
      CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
      CIVISCOPE_PUBLICATION_FILE: file1,
      CIVISCOPE_PUBLICATION_SHA256: digest1,
    });
    assert.equal(loaded1?.investigations[0]?.title, "Revision 1");

    const file2 = join(dir, "catalog-rev2.json");
    const digest2 = await writeReadOnly(file2, JSON.stringify(makeLiveCatalog("Revision 2")));
    const loaded2 = await loadCatalog(schemas, {
      CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
      CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
      CIVISCOPE_PUBLICATION_FILE: file2,
      CIVISCOPE_PUBLICATION_SHA256: digest2,
    });
    assert.equal(loaded2?.investigations[0]?.title, "Revision 2");
    assert.notStrictEqual(loaded2, loaded1);

    // Mismatched pin fails closed and does not return stale Revision 2.
    assert.equal(
      await loadCatalog(schemas, {
        CIVISCOPE_CATALOG_PROCESS_CACHE: "true",
        CIVISCOPE_CATALOG_IMMUTABLE_SOURCE: "image-pin",
        CIVISCOPE_PUBLICATION_FILE: file2,
        CIVISCOPE_PUBLICATION_SHA256: "e".repeat(64),
      }),
      null,
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
