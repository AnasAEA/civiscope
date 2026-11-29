# Acquisition reliability: compatibility contract

**Draft, November 29, 2026.** This page is for whoever owns source policies, profiles and
publication (G at the time of writing). It lists what the acquisition reliability change does to
every run, what stays off until a profile asks for it, and which decisions are yours.

## Who owns what

| Area | Owner | In this change |
|---|---|---|
| Fetching, retries, pacing, interstitial detection | acquisition | changed |
| Text extraction (HTML, PDF), passages, declarations side-car | acquisition | changed |
| `SourcePolicy`, profiles in `hosted/sources.py`, which profile enables what | source policy | not touched |
| Publication, export, catalog schema, what readers are shown | publication | not touched |

No `SourcePolicy` field was added and no profile was changed. Everything opt-in is passed to
`collect(..., options=AcquisitionOptions(...))` by whoever builds the run for a profile.

## What changes for every run

These need no opt-in. The full API suite passes against Postgres with them. We also generated
the fictional training export (`experiments/fictional_showcase.py`) on main and on this branch:
the two differ only in the fields that also differ between two runs on main (timestamps and the
machine version IDs built from them), so no artifact ID, source or catalog value moved.

1. **Access checks are an outcome, not a document.** A response that links almost nowhere (at
   most 2 links), shows almost no text (at most 1,000 characters once hidden blocks are left out),
   has none of the publisher's own metadata (`rel=canonical`, `og:*`, JSON-LD) and asks the
   client to act (a script, a form or a refresh) is recorded as `FetchStatus.ACCESS_CHECK`.
   Nothing about it is stored: no artifact, passage, relationship or receipt title.
   - The test never looks at wording or vendor names, so an article about CAPTCHAs is not a check.
     Two real CNIL articles on bot blocking are in the negative controls.
   - It runs on 200 HTML answers, and on 403, 429 and 503 HTML answers up to 256 KB, so a
     Cloudflare 403 is no longer reported as "requires sign-in".
   - After one check, the run sends no more requests to that host. Those URLs are still recorded
     as `access_check`, with the message "not requested: this host answered an earlier request in
     this run with an access check".
   - A `robots.txt` answered with a check keeps the collector out of that origin. Before this
     change it read as "no rules".
   - A 200 page with a password form is recorded as `LOGIN_REQUIRED` ("sign-in page instead of the
     document").
   - A 200 page with no visible text and only a script stays `fetched` and `empty`. It could be a
     check or a page built by JavaScript, and we cannot tell which. The failure message now says
     "it may be an access check".
   - Gap rules: `AttemptOutcome.ACCESS_CHECK` is new, counts as a tried attempt (so it makes an
     `inaccessible_document` request) and reads "the site answered with an access check instead
     of the document".
2. **Retries follow the server.**
   - `Retry-After` on 429 and 503 is honoured, given either in seconds or as an HTTP date measured
     against the server's `Date` header. A pause longer than 30 s, or one that would pass the run's
     time budget, is not waited for, and the message says so.
   - Without `Retry-After` the backoff is 1 s, then 2 s, capped at 8 s.
   - After a slow-down, the whole host is held back and its request interval doubles (capped at
     30 s).
   - `max_retries_per_url` and the page budget still bound everything. Pacing is per run, not
     shared between runs.
3. **Partial documents are explicit.** `ExtractionStatus.PARTIAL` is new. It means text was
   stored but not all of it, and `failure` says what is missing. Today that is text cut at
   400,000 characters, a PDF past its page cap, or PDF pages without a text layer. Use the new
   `STORED_EXTRACTIONS` (`extracted` or `partial`) wherever you meant "has an artifact". A partial
   document makes the run `partial` and adds an `extraction_failures` limitation ("stored only in
   part").
4. **Character sets.** When the HTTP header gives no charset, the collector now uses a byte order
   mark, then a `<meta charset>` anywhere in the first 16 KB, then UTF-8 if the bytes are valid
   UTF-8. The parser alone only looked near the very start: service-public.gouv.fr declares UTF-8
   3 KB into its head and came out as "PubliÃ©".
5. **Duplicates.** The same text at two URLs of one host gives `duplicate_of` in the side-car and
   no `shared_text` relationship between the two. Identical text on two hosts is still
   `shared_text`. A page's same-origin, in-policy canonical URL is not fetched again in that run.
6. **A new side-car on the run.** `InvestigationRunResult.document_metadata` holds one
   `DocumentMetadata` per stored version, keyed by `(version_id, content_digest, meta_version)`
   like `passage_structure`. It never changes an artifact or its ID, and reassembly keeps it.
   Read it with `run.document_metadata_for(artifact)`.

| Field | What it is |
|---|---|
| `canonical_url` | the page's `rel=canonical`, resolved, not followed |
| `duplicate_of` | an earlier version in the run with the same text on the same host |
| `language`, `language_evidence` | normalised BCP 47 tags with their source: `html:lang`, `http:content-language`, `meta:og:locale`, `pdf:lang` |
| `alternates` | hreflang translations, with `in_policy`; nothing is fetched because of them |
| `date_candidates` | every date the page declares, with `kind` (published or modified), `source_field`, the day as written and the UTC instant when there is one |
| `published_confidence` | `high`, `medium` or `low`, about the existing `declared_published_at` |
| `notes` | disagreements, for example a midnight `+02:00` that moves the day in UTC |
| `pages` | PDF only: one span per page; `page_for(offset)` gives the page of a quote |

`declared_published_at` is chosen exactly as before. Confidence only describes it:

- `high`: another field of the page gives the same day;
- `medium`: one structured field and nothing disagrees;
- `low`: a date without a time and nothing confirms it, visible text only, or fields more than a
  day apart.

Visible dates are read in French and English, near the top of the text, and only the first one
under each label ("Publié le", "Published", "Mis à jour le", "Last updated").

## What stays off until a profile asks

```python
from civiscope_api.acquisition import AcquisitionOptions, collect
from civiscope_api.acquisition.extract import EXTRACTION_METHOD_V2
from civiscope_api.acquisition.pdf import PdfLimits

options = AcquisitionOptions(
    html_method=EXTRACTION_METHOD_V2,              # default: EXTRACTION_METHOD (v1)
    pdf=True,                                      # default: False
    pdf_limits=PdfLimits(max_pages=50, timeout_seconds=20.0),
)
result = await collect(request, sources=..., boundary=..., options=options)
```

- **HTML text v2** (`civiscope-html-text` version 2) leaves out what v1 keeps:
  - hidden blocks (`hidden`, `aria-hidden="true"`, inline `display: none`);
  - screen-reader-only labels;
  - share bars, skip links, back-to-top links, breadcrumbs and cookie banners.

  On our captures it removes "Partager la page", "Haut de page" and "Typologie de contenus" from
  justice.gouv.fr, and a full hidden second copy of the article from elysee.fr. The method is
  part of the version ID, so turning v2 on for a profile gives every page a new version ID: pins
  for that profile have to be refreshed. Responsive classes (`hidden-xs`) and Drupal's
  `field--label-hidden` are deliberately kept.
- **PDF** (`civiscope-pdf-text` version 1) accepts `application/pdf` or a body starting with
  `%PDF-`. Without the option a PDF stays `unsupported_content`, as today.
  - pypdf 7.1.0 (BSD-3) parses the file in a separate `python -I` process with a CPU limit and a
    wall-clock timeout, and is killed when it runs over.
  - Outcomes:
    - no text layer: `empty`, "OCR was not attempted";
    - fonts without a Unicode mapping: `empty`, "glyph codes with no Unicode mapping" (the real
      CNIL flyer we captured is like this);
    - encrypted: `failed`, "not decrypted";
    - past the page cap or with blank pages: `partial`.
  - A PDF gives no links and no `declared_published_at`. `/CreationDate` is a candidate only,
    because a file's creation is not its publication.

## Decisions that are yours

1. Which profiles turn on v2 and PDF, and when to refresh their pins.
2. Whether publication shows `published_confidence`, date candidates or the date notes.
3. Whether hreflang alternates should count as one source when you judge independent
   corroboration. Today two translations on one site are two artifacts.
4. Whether a per-source positive template test is worth adding to `SourcePolicy`, for example an
   XPath that every real article of that site matches. The classifier takes no policy input
   today, so this would be a policy field plus a small hook, and I can add the hook if you want
   it.
5. Encrypted PDFs that only carry an owner password open in any viewer. We do not decrypt them at
   all, to stay on the side of "never work around an access control". Say if you want that
   relaxed.

## Living with #118

Draft #118 (external evidence) adds its own `detect_access_challenge` in `acquisition/external.py`,
called in the collector after extraction. It matches known titles, phrases and two Cloudflare
markers on pages under 1,500 characters, and records a hit as `fetched` plus extraction `failed`.
The two detectors do not exclude each other:

| Page | This branch | #118 | Both merged |
|---|---|---|---|
| Real check with a script, form or refresh (our 6 captures) | `access_check`, host held back | 1 of 6 (Gcore, by title) | `access_check`, caught at fetch, before #118's check |
| Short page with check wording but no action (#118's fixtures) | not caught (known limit) | `failed` | `failed`, #118's tests keep passing |
| Genuine pages (our 7 captures, citizen corpus) | not flagged | not flagged | not flagged |
| Short genuine article quoting a check page (our `anti-bot-article` control) | stored | `failed` | `failed`: our control test fails |

We merged the two heads (`89f15e9` and `66a3772`) in a scratch copy. `git merge-tree` reports one
conflict in `collector.py` (an import and the block after the empty-text check). With the plain
resolution, 430 tests pass and one fails: the control above, a 700-character article that quotes
"Nous vérifions que votre navigateur…", which is one of #118's phrases. Long articles pass only
because of the 1,500-character limit.

Applying #118's title and phrase rules only to pages without publisher metadata (no canonical,
`og:*` or JSON-LD, as in our classifier) fixes it: with that guard, #118's test file, our
acquisition suite and the persistence test all pass (398). It was a trial in the scratch copy
only, not part of either branch.

After both are in, I would like to:

1. guard #118's rules with the publisher-metadata test, as above;
2. record its hits as `FetchStatus.ACCESS_CHECK` too, so the gap wording and the host pause
   apply to them;
3. drop the bare title `"accès"`, which would also refuse a short genuine page called "Accès" (a
   directions page, for example);
4. keep its phrase list as the second signal for checks that ask for nothing.

That would be a follow-up PR, after your OK, since the list is in your file.

## Rollback

Contracts use `extra="forbid"`. Code from before this change cannot read a run row written after
it: the `document_metadata` key, `access_check` and `partial` are unknown to it. Rolling back after
such rows exist means re-running those jobs or stripping the field and mapping the two values. No
database migration is involved. Job rows for runs that met checks now end `partial` where they
used to end `succeeded`.

Two existing tests changed: `test_evidence_requests_integration.py` and
`test_public_request_refs.py` "unlocked" the login wall by serving the wall's own password page
with HTTP 200 as the readable copy. That page is now correctly a sign-in page, so both tests serve
a readable article from the same family instead.

## Known limits

- A check with no script, no form and no refresh, served with 200, reads as a short page. Nobody
  could pass such a check, so we have not seen one, but the classifier would not catch it.
- A genuine page with at most 2 links, no publisher metadata, a script and under 1,000 visible
  characters would be reported as an access check. None of the 40 corpus pages or our real
  captures is like that.
- v2 drops `aria-hidden` content. On elysee.fr it was a duplicate. A site that hides unique text
  that way would lose it under v2.
- PDF paragraphs come from layout lines, so passage boundaries are approximate and exact
  `shared_text` with an HTML page only works when a paragraph survives intact. No OCR.
- Pacing does not carry over between runs or between workers.

## Evidence

Real captures are in `apps/api/tests/acquisition/captured/`, with provenance and redactions in
its README. The interstitials come from sgdsn.gouv.fr (Gcore), defense.gouv.fr, cyber.gouv.fr
(Incapsula) and interieur.gouv.fr (Cloudflare 403), plus the CrowdSec templates. The genuine pages
come from justice.gouv.fr, service-public.gouv.fr, elysee.fr, linc.cnil.fr (French and English)
and gov.uk.

```sh
cd apps/api
uv run pytest tests/acquisition                     # 388 tests, no network
CIVISCOPE_TEST_DATABASE_URL=... uv run pytest        # full suite with Postgres
```
