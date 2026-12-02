// Builds view/styles.css from the hosted site's own stylesheet with the web app's Tailwind, so the
// Fire Drill console uses the same tokens, fonts and components as the administrator console.
//
//   node apps/api/evaluation/fire_drill/view/build_css.mjs [path/to/apps/web/hosted/app/styles.css]
//
// Needs `npm ci` in apps/web. Rebuild after changing the classes in index.html or app.js.
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const view = dirname(fileURLToPath(import.meta.url));
const web = resolve(view, "../../../../web");
const require = createRequire(join(web, "package.json"));
const tailwind = require("@tailwindcss/postcss");
// pnpm keeps postcss beside the plugin rather than at the top of node_modules.
const postcss = createRequire(require.resolve("@tailwindcss/postcss"))("postcss");

const sourcePath = process.argv[2] ?? join(web, "hosted/app/styles.css");
const scan = (file) => `@source "${join(view, file).replaceAll("\\", "/")}";`;
const hosted = readFileSync(sourcePath, "utf8")
  .replace('@import "tailwindcss";', '@import "tailwindcss" source(none);')
  .replace(/^@source .*$/gm, "");
// next/font sets these variables in the web app; here the same self-hosted files are declared directly.
const fonts = `
@font-face { font-family: "Inter"; src: url("fonts/Inter-latin-wght.woff2") format("woff2"); font-weight: 100 900; font-display: swap; }
@font-face { font-family: "Google Sans Flex"; src: url("fonts/GoogleSansFlex-latin-wght.woff2") format("woff2"); font-weight: 100 1000; font-display: swap; }
@font-face { font-family: "Newsreader"; src: url("fonts/Newsreader-400.woff2") format("woff2"); font-weight: 400; font-display: swap; }
:root { --font-inter: "Inter"; --font-google-sans-flex: "Google Sans Flex"; --font-newsreader: "Newsreader"; }
`;
// The few effects specific to the agent graph, on the hosted tokens. The hosted reduced-motion rule
// also stops these animations.
const consoleCss = `
.fd-canvas {
  background:
    radial-gradient(60% 55% at 50% 0%, rgb(69 237 224 / 0.10), transparent 70%),
    radial-gradient(circle at 1px 1px, rgb(11 13 16 / 0.10) 1px, transparent 0) 0 0 / 22px 22px,
    linear-gradient(180deg, #fbfcfd, #f4f6f8);
}
.fd-edge { fill: none; stroke: rgb(11 13 16 / 0.16); stroke-width: 1.5; }
.fd-edge--loop { stroke-dasharray: 3 6; }
.fd-edge--out { stroke: rgb(6 122 112 / 0.28); }
.fd-pulse { fill: none; stroke: #067a70; stroke-width: 2.75; stroke-linecap: round; opacity: 0; filter: drop-shadow(0 0 3px rgb(69 237 224 / 0.95)); }
.fd-pulse--warn { stroke: #b45309; filter: drop-shadow(0 0 3px rgb(245 158 11 / 0.9)); }
.fd-edge-label { font-size: 11.5px; fill: #60666f; }
.fd-node { transition: box-shadow 300ms, transform 300ms; }
.fd-node[data-active="true"] { box-shadow: 0 0 0 1px rgb(69 237 224 / 0.6), 0 14px 34px -14px rgb(6 122 112 / 0.5); transform: translateY(-2px); }
.fd-port { position: absolute; width: 9px; height: 9px; border-radius: 999px; background: #fff; border: 1.5px solid rgb(11 13 16 / 0.22); }
.fd-node[data-active="true"] .fd-port { border-color: #067a70; background: #45ede0; }
@keyframes fd-flash { from { box-shadow: 0 0 0 0 rgb(69 237 224 / 0.75); } to { box-shadow: 0 0 0 9px rgb(69 237 224 / 0); } }
.fd-flash { animation: fd-flash 750ms var(--ease-out-quart); }
@keyframes fd-pop { from { opacity: 0.35; transform: translateY(4px); } to { opacity: 1; transform: none; } }
.fd-pop { animation: fd-pop 380ms var(--ease-out-expo); }
`;
// The input sits in apps/web so that "tailwindcss" and "tw-animate-css" resolve from its node_modules.
const input = join(web, ".fire-drill-view.css");
writeFileSync(input, `${hosted}\n${scan("index.html")}\n${scan("app.js")}\n${fonts}\n${consoleCss}`);
try {
  const result = await postcss([tailwind({ optimize: { minify: true } })]).process(
    readFileSync(input, "utf8"),
    { from: input },
  );
  writeFileSync(join(view, "styles.css"), `/* Built by build_css.mjs from apps/web/hosted/app/styles.css. */
${result.css}`);
  console.log(`styles.css: ${result.css.length} bytes`);
} finally {
  rmSync(input, { force: true });
}
