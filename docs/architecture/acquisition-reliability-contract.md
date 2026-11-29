# Acquisition reliability: compatibility contract

**Draft, November 29, 2026.** This page is for whoever owns source policies, profiles and
publication (G at the time of writing). It lists what the acquisition reliability change does to
every run, what stays off until a profile asks for it, what was agreed with G, and how stored
run results move from one format to the next.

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
     Two articles about blocking scrapers that quote a check page are in the negative controls.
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
   Read it with `run.document_metadata_for(artifact)`. It is stored only once the worker
   writes run result format 2; until then the new values and the side-car stay out of stored
   rows (see "Stored run results: rollout and rollback").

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

  On the real pages we captured it removed "Partager la page", "Haut de page" and "Typologie de
  contenus" from a justice.gouv.fr news item, and a full hidden second copy of the article from an
  elysee.fr report. The tests check the same on `structural/` copies of those pages. The method
  is part of the version ID, so turning v2 on for a profile gives every page a new version ID:
  pins for that profile have to be refreshed. Responsive classes (`hidden-xs`) and Drupal's
  `field--label-hidden` are deliberately kept.
- **PDF** (`civiscope-pdf-text` version 1) accepts `application/pdf` or a body starting with
  `%PDF-`. Without the option a PDF stays `unsupported_content`, as today.
  - pypdf 7.1.0 (BSD-3) parses the file in a separate `python -I` process with a CPU limit and a
    wall-clock timeout, and is killed when it runs over.
  - The parent reads the worker's answer in 64 KB chunks and stops it as soon as the answer passes
    8 MB ("wrote more than 8000000 bytes; it was stopped"), so a broken or hostile file cannot
    make the parent buffer an unbounded answer.
  - Outcomes:
    - no text layer: `empty`, "OCR was not attempted";
    - fonts without a Unicode mapping: `empty`, "glyph codes with no Unicode mapping" (the real
      CNIL flyer we captured is like this);
    - encrypted: `failed`, "not decrypted";
    - past the page cap or with blank pages: `partial`.
  - A PDF gives no links and no `declared_published_at`. `/CreationDate` is a candidate only,
    because a file's creation is not its publication.
  - Page spans live in the side-car, which only run result format 2 stores. A worker writing
    format 1 refuses a PDF run instead of dropping its page provenance, so PDF can only be turned
    on after stage 2 below.

## Agreed decisions

G answered the five open questions on #119 (comment 7257339070, with #118 at `e7ab079`):

1. **Profiles.** `govuk-news` and `rehearsal-fixture` stay on HTML v1 with `pdf=False`, so their
   pins do not move. `external-public-web` may opt into `EXTRACTION_METHOD_V2` and `pdf=True`
   (with bounded `PdfLimits`) once #118 and #119 are both merged, before it is approved for hosted
   release. Because of the PDF page spans, that opt-in comes after stage 2 of the rollout.
2. **Publication.** `declared_at` in `civiscope-publication-1` stays as it is, so existing
   catalogs and the web reader keep working. `published_confidence` or the date notes may come
   later as optional additive fields, if editorial review wants them shown.
3. **Translations.** Translations on the same host are not independent corroboration in editorial
   review. Both artifacts stay distinct in storage; `alternates` in the side-car gives reviewers
   the signal without changing artifact identity.
4. **Template rules.** No per-source positive template rules (XPath) in `SourcePolicy` for now.
   They would need per-domain upkeep; revisit only if one important publisher keeps being
   misclassified.
5. **Encrypted PDFs.** No decryption, even with an owner password only: `failed`, "the PDF is
   encrypted; it was not decrypted".

## #118

#118 was merged into main as `16a5241` on 2026-11-29. From `e7ab079` on it no longer has its own
keyword detector: `detect_access_challenge` is gone from `acquisition/external.py`, and main at
`16a5241` has no diff against `e2427b8` in `collector.py`, `extract.py`, `fetch.py`,
`reassembly.py` or `contracts/`. `acquisition/interstitial.py` (`FetchStatus.ACCESS_CHECK`) is the only
interstitial detector, so the earlier problem (a short genuine article quoting a check page being
refused) cannot happen any more, and the follow-up proposed for it is dropped. This branch merges
into main at `16a5241` without conflict; the combined check is in "Evidence".

## Stored run results: rollout and rollback

Run results are stored as JSON in `investigation_jobs.result`. `checkpoint_store.finish` writes
them; the receipt, gap, review-request and publication export code reads them back, always through
`InvestigationRunResult.model_validate`. Every contract model forbids unknown fields, so a reader
fails on any field or enum value it does not know.

- **Format 1** is what e2427b8 reads, and main at `16a5241` too: `contracts/` did not change
  between them.
- **Format 2** adds the `document_metadata` side-car and the values `access_check` (fetch) and
  `partial` (extraction).

This change reads both. It writes what `RUN_RESULT_FORMAT` says, and the default is 1
(`contracts/run_format.py`). An empty side-car is never written as a key, so a run with nothing
new is the same row in both formats. What format 1 records instead:

| In format 2 | In format 1 | Kept in format 1 |
|---|---|---|
| `fetch_status: access_check` | `login_required` | the failure detail ("HTTP 200 access check instead of the document (...)"); nothing stored, host still held back |
| `extraction_status: partial` | `extracted` | the failure detail saying what is missing, and the `extraction_failures` limitation |
| `document_metadata` | not written | nothing: the side-car is new, older rows never had it |
| PDF page spans | refused, the job fails with "PDF page spans need run result format 2" | n/a |

Stages:

1. **Merge and deploy with `RUN_RESULT_FORMAT` unset.** The behaviour fixes apply at once
   (checks are not stored, retries follow the server, charsets are read correctly). Every row
   stays format 1. Rolling back to the previous revision needs nothing on the data side.
2. **Switch the worker to `RUN_RESULT_FORMAT=2`** once every service that reads run results (API,
   worker, publication export, review) runs stage 1 or later. From then on rows may be format 2.
   - Rolling back the setting: unset it. New rows are format 1 again; format-2 rows stay as they
     are and stage-1 code reads them.
   - Rolling back the code: to stage 1 or later only. Before going further back, run the check
     below. If it finds rows, the older revision cannot read them: stay on stage 1 or fix forward.
3. **Turn on opt-ins** (v2 and PDF for `external-public-web`), per decision 1.

Stored rows are never rewritten, stripped or mapped back to make an older reader work. They are
the record of what a run saw. Reassembly only merges stored runs, so it never adds format-2
content to an investigation whose runs are all format 1, and it keeps the format-2 content it is
given. Machine versions, receipts and catalogs gain no field in either format.

Pre-rollback check (read-only). It counts the rows only format 2 can read;
`stored_format()` makes the same decision in Python, and the Postgres test checks that both agree:

```sql
SELECT count(*) FROM investigation_jobs
WHERE result ? 'document_metadata'
   OR jsonb_path_exists(result, '$.acquisitions[*] ? (@.fetch_status == "access_check"
                                                    || @.extraction_status == "partial")');
```

How the formats are checked:

- `tests/contracts/run_result_format_1.schema.json` is e2427b8's own JSON Schema of
  `InvestigationRunResult`. Format-1 output passes it; format-2 output is refused on the unknown
  field and both new enum values, which shows the check would catch a regression.
- `tests/contracts/run_result_written_by_e2427b8.json` is a run that e2427b8 wrote. This code
  reads it and writes back the same JSON.
- `tests/test_interstitial_persistence.py` runs the access-check scenario against Postgres in both
  formats.
- Once, outside CI: e2427b8's own code (a worktree at that commit) read a format-1 payload of the
  same run and refused the format-2 one with 5 errors, all unknown field or enum value.

Job rows for runs that met checks end `partial` where they used to end `succeeded`. That status
already existed, so it needs no transition.

Two existing tests changed: `test_evidence_requests_integration.py` and
`test_public_request_refs.py` "unlocked" the login wall by serving the wall's own password page
with HTTP 200 as the readable copy. That page is now correctly a sign-in page, so both tests serve
a readable article from the same family instead.

## Fixture history

Eight captured pages whose reuse terms we could not confirm were committed in `01dc037` (the first
commit of #119, pushed on 2026-11-29) and removed in the next commit: the Gcore, script-redirect,
Incapsula and Cloudflare check pages, the two linc.cnil.fr articles, the justice.gouv.fr news item
and the elysee.fr report. `structural/` reproduces their structure with our own text.

They are still reachable through:

- the history of `feat/acquisition-reliability`, and GitHub's `refs/pull/119/head`, which GitHub
  keeps after a branch is deleted;
- any clone that fetched the branch, including CI checkouts.

The repository is private (checked on 2026-11-29), so only collaborators can see them. We did not
rewrite history: the branch is shared and has an open PR, and force-pushing is not allowed. A
squash merge keeps them out of main's history. If the repository is ever made public, or a
publisher asks, removing them from history is the owner's decision: it means rewriting the
branch and asking GitHub to drop the cached PR refs. The raw captures stay in the kit outside the
repository.

## Known limits

- A check with no script, no form and no refresh, served with 200, reads as a short page. Nobody
  could pass such a check, so we have not seen one, but the classifier would not catch it.
- A genuine page with at most 2 links, no publisher metadata, a script and under 1,000 visible
  characters would be reported as an access check. None of the 40 corpus pages or the real pages
  we captured is like that.
- v2 drops `aria-hidden` content. On the elysee.fr report it was a duplicate. A site that hides
  unique text that way would lose it under v2.
- PDF paragraphs come from layout lines, so passage boundaries are approximate and exact
  `shared_text` with an HTML page only works when a paragraph survives intact. No OCR.
- Pacing does not carry over between runs or between workers.
- Format 1 has no side-car, so runs written in stage 1 have no date candidates, languages or
  canonical URLs recorded. Collecting the page again in stage 2 records them.

## Evidence

Fixtures, in `apps/api/tests/acquisition/`:

- `captured/`: real pages whose terms allow reuse, with licence and attribution in its README:
  two gov.uk pages (Open Government Licence v3.0), a service-public.gouv.fr page (Licence Ouverte
  2.0) and the two CrowdSec templates (MIT).
- `structural/`: hand-written pages that reproduce the structure of the real pages we could not
  keep: four check pages (one served with 403) and four publisher pages, two of them articles
  about blocking scrapers that quote a check page.

On the 13 real pages before the swap, the classifier flagged 6 of 6 checks and 0 of 7 publisher
pages. The same verdicts hold on the licensed and structural set, 6 of 6 and 0 of 7.

```sh
cd apps/api
uv run pytest tests/acquisition tests/contracts      # no network
CIVISCOPE_TEST_DATABASE_URL=... uv run --extra hosted pytest   # full suite with Postgres
```
