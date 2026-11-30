import localFont from "next/font/local";

/*
 * Self-hosted variable fonts (SIL Open Font License, see ./fonts/OFL.txt). Both builds use them:
 * Inter for the interface and data, Google Sans Flex for display headings, Newsreader for quoted sources.
 * Latin subsets only: they cover English and French, including œ, typographic quotes and the euro sign.
 */
export const inter = localFont({
  src: [
    { path: "./fonts/Inter-latin-wght.woff2", weight: "100 900", style: "normal" },
  ],
  variable: "--font-inter",
  display: "swap",
});

export const googleSansFlex = localFont({
  src: [
    { path: "./fonts/GoogleSansFlex-latin-wght.woff2", weight: "100 1000", style: "normal" },
  ],
  variable: "--font-google-sans-flex",
  display: "swap",
});

export const newsreader = localFont({
  src: [
    { path: "./fonts/Newsreader-400.woff2", weight: "400", style: "normal" },
    { path: "./fonts/Newsreader-400-italic.woff2", weight: "400", style: "italic" },
    { path: "./fonts/Newsreader-600.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-newsreader",
  display: "swap",
  // Quotes sit below the fold; the metric-matched fallback holds their place until the face arrives.
  preload: false,
});

/** Class names that expose the three font variables on <html>. */
export const fontVariables = `${inter.variable} ${googleSansFlex.variable} ${newsreader.variable}`;
