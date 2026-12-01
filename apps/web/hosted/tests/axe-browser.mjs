// axe-core WCAG 2.1 AA scan of the public pages, at desktop and phone width, against a running hosted build.
// Usage: node hosted/tests/axe-browser.mjs http://127.0.0.1:3300 (the catalog must hold the demo and drought cases).
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright";

const origin = process.argv[2] ?? "http://127.0.0.1:3300";
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const pages = ["/", "/cases", "/cases/boue-bleue-toxique", "/cases/boue-bleue-toxique?tab=pages", "/cases/boue-bleue-toxique?tab=connections",
  "/cases/boue-bleue-toxique?tab=evidence", "/cases/england-drought", "/mission", "/method", "/nope"];
const browser = await chromium.launch();
const found = new Map();
for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
  const page = await browser.newPage({ viewport, reducedMotion: "reduce" });
  for (const path of pages) {
    await page.goto(origin + path, { waitUntil: "load" });
    await page.addScriptTag({ content: axe });
    const result = await page.evaluate(() => window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] }));
    for (const v of result.violations) {
      const key = `${v.id} (${v.impact})`;
      const entry = found.get(key) ?? { help: v.help, where: new Set() };
      for (const node of v.nodes.slice(0, 3)) entry.where.add(`${viewport.width} ${path} :: ${node.target.join(" ")} :: ${(node.failureSummary ?? "").split("\n")[1]?.trim().slice(0, 110)}`);
      found.set(key, entry);
    }
  }
  await page.close();
}
await browser.close();
if (!found.size) console.log("AXE: no WCAG 2.1 AA violations");
process.exitCode = found.size ? 1 : 0;
for (const [key, { help, where }] of found) {
  console.log(`\n${key}: ${help}`);
  for (const line of [...where].slice(0, 6)) console.log("  " + line);
}
