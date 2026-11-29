# General-Purpose External Evidence Architecture

This document describes how Civiscope separates bounded external acquisition from publication
eligibility and removes the hardcoded GOV.UK-only gate from the exporter and web reader.

## 1. Separation of Acquisition Eligibility and Publication Eligibility

Previously, `publication_export.py` hardcoded `policy_id in ("govuk-news", "govuk-drought-demo")`
and `govuk_source(url)` (`https://www.gov.uk/government/...`), and the hosted reader contract
(`apps/web/hosted/lib/catalog-contract.ts`) rejected any non-GOV.UK public URL.

The generalized architecture separates two distinct gates:

1. **Acquisition eligibility (`civiscope_api.acquisition.external` & `hosted/sources.py`):**
   - Any normalized public `https://` URL can be acquired under a bounded single-origin
     `SourcePolicy` (`external_url_policy`). Both Python (`is_public_external_url`) and TypeScript
     (`isPublicHttpsUrl`) reject:
     - non-`https` schemes, embedded credentials, non-standard ports, query strings, and fragments;
     - IP literals (including IPv6 and legacy IPv4 forms via `parse_ip_literal`);
     - trailing-dot FQDNs, empty labels, and invalid hyphen labels;
     - loopback, local, internal, and RFC 2606/6761 reserved domains and all of their subdomains
       (`localhost`, `local`, `internal`, `invalid`, `example`, `test`, `home.arpa`,
       `example.com`, `example.net`, `example.org`).
   - Bounded collection preserves `public_boundary()` SSRF isolation, strict `robots.txt`
     compliance (`respect_robots_txt=True`), polite per-host pacing
     (`min_request_interval_seconds=2.5`), and narrow budgets (`max_page_fetches=6`,
     contributions `1`, `max_depth=1`, `max_response_bytes=1_000_000`, `max_concurrency=1`).
   - `HostedProfile` registers `external-public-web` with `dynamic_external=True` and
     `approval=None`, so it stays disabled in hosted release stage until explicitly reviewed and
     approved.
   - Collecting a page for private investigation analysis never grants publication or
     redistribution rights.

2. **Publication eligibility and redistribution rights (`publication_export.py`):**
   - `export_catalog(..., fictional=False)` accepts any stored `public` run whose
     `MachineInvestigationVersion` has status `complete` or `partial` and passes hash/lineage
     integrity checks, without hardcoding `govuk-news` or `www.gov.uk`.
   - `VersionApproval` remains backward-compatible with existing GOV.UK `source_urls` approvals
     (applying GOV.UK / Environment Agency Open Government Licence v3.0 defaults), and adds
     explicit `sources: list[SourceApproval]` metadata:
     - `publisher`, `source_type` (`institutional`, `journalistic`, `scientific`, `open_data`,
       `civil_society`, `legal_record`, `other`), `jurisdiction`, `license_name`, `license_url`,
       and explicit `redistribution` (`"excerpts_allowed"` | `"link_only"`).
   - `license_url`, when provided, must pass the same normalized public `https://` URL validation
     as `source.url` in both Python and TypeScript.
   - Non-GOV.UK external sources require an explicit `SourceApproval`; bare `source_urls` are
     refused with an actionable `PublicationRefusal`.
   - `excerpts_allowed` requires `license_name`, and every exported quote is verified against the
     stored artifact's exact Unicode character offsets (`artifact.text[start:end] == quote`).
   - `link_only` enforcement:
     - Any relationship citation referencing a `link_only` source is refused in both
       `publication_export.py` and `apps/web/hosted/lib/catalog-contract.ts`.
     - `publication_export.py` checks all exported editorial fields (`investigation.title`,
       `investigation.question`, `investigation.summary`, and every `correction.note`) against
       every `link_only` source using deterministic normalized overlap detection (8-word
       normalized shingles and 45-character word-aligned normalized spans, ignoring case,
       punctuation, and whitespace).
     - This overlap check is an automated guardrail against accidental verbatim copying, backed
       by explicit editorial approval. Text matching is not a complete legal guarantee against
       close paraphrasing or other rights restrictions.
     - Evidence requests (`request_projection`) emit artifact IDs only and never emit quotes.

## 2. Coordination with Acquisition Reliability (`feat/acquisition-reliability`)

Per `docs/architecture/acquisition-reliability-contract.md`:

- HTTP 200/403/429/503 interstitial and anti-bot challenge detection is owned by the acquisition
  reliability layer (`acquisition/interstitial.py`, `FetchStatus.ACCESS_CHECK`).
- This branch does not duplicate challenge detection in `external.py` and leaves
  `acquisition/collector.py`, `acquisition/extract.py`, `acquisition/fetch.py`, and
  `reassembly.py` untouched so the two branches merge without conflict.
- All new fields on public `sources[]` (`source_type`, `jurisdiction`, `license_name`,
  `license_url`, `redistribution`) are optional and additive in `civiscope-publication-1`, with
  no database migration required.

## 3. Validation Tiers

Automated tests in `apps/api/tests/test_external_evidence_architecture.py` explicitly separate
evidence tiers so fixture tests are never mistaken for live internet runs:

1. **Unit / policy tests:** URL hygiene, reserved-domain suffix validation, and overlap checks.
2. **Controlled local HTTPS fixture test:** runs the real `collect()` HTTP/TLS/`robots.txt`/HTML
   extraction pipeline against a local `ThreadingHTTPServer` on `127.0.0.1` with two distinct
   contributors (`intake` + `contribute` -> `claim`/`finish` -> `union_for`/`finish`), verifying
   supplier attribution, self-review refusal (`review.store._check_input_authority`), and
   `export_catalog()`.
3. **Constructed-artifact PostgreSQL integration tests:** persist constructed `ArtifactVersion`
   fixtures through the normal `checkpoint_store` lifecycle for GOV.UK plus two external EU DSA
   cases and adversarial negative publication gates.
4. **Live-source internet runs:** excluded from automated unit/CI tests; executed only in isolated
   operator pilot runs with explicit request budgets and `robots.txt` compliance.
