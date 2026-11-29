# Captured pages

Real responses captured once on 2026-11-29 for the acquisition reliability tests. Each URL got
one plain GET after its robots.txt was read, with no cookies, no JavaScript and a generic
user agent. Nothing here was obtained by solving or passing an access check.

`manifest.json` lists, for every file: the URL, HTTP status, the headers we kept, the licence
or reuse note, and what was redacted.

What was changed from the capture:

- the client IP shown on the Gcore page is replaced by a documentation address (`2001:db8::1`);
- reference IDs, cookie values and challenge tokens are removed;
- script and style bodies are emptied, except JSON-LD, which the date tests read;
- the GOV.UK mask-icon hash is dropped from its file name, because the repository safety
  check reads it as a key.

The CrowdSec pages are the vendor's MIT templates with dummy values in the placeholders, not
captures from a site. The CNIL PDF used by the PDF tests is not committed (the repository does
not accept PDF files); the PDF tests build their documents in code.

Reuse terms for linc.cnil.fr, justice.gouv.fr, elysee.fr and cnil.fr still need to be
confirmed before these files are published outside the test suite.
