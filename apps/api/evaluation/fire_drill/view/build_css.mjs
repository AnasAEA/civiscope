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
// The input sits in apps/web so that "tailwindcss" and "tw-animate-css" resolve from its node_modules.
const input = join(web, ".fire-drill-view.css");
writeFileSync(input, `${hosted}\n${scan("index.html")}\n${scan("app.js")}\n${fonts}`);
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
