# General-Purpose External Evidence Architecture

This document records the generalization of Civiscope's acquisition and public-catalog export
pipeline away from GOV.UK-only hardcoding toward a general real-world investigation platform.

## 1. Separation of Acquisition Eligibility and Publication Eligibility

Previously, `publication_export.py` hardcoded `policy_id in ("govuk-news", "govuk-drought-demo")`
and `govuk_source(url)` (`https://www.gov.uk/government/...`), and the hosted reader contract
(`apps/web/hosted/lib/catalog-contract.ts`) rejected any non-GOV.UK public URL.

The generalized architecture separates two distinct gates:

1. **Acquisition eligibility (`civiscope_api.acquisition.external` & `hosted/sources.py`):**
   - Any normalized public `https://` URL (no IP literals, no credentials, no query/fragment
     parameters, no reserved/private TLDs such as `.example`, `.local`, `.internal`, `.localhost`)
     can be acquired under a bounded single-origin `SourcePolicy` (`external_url_policy`) with:
     - `public_boundary()` SSRF and private-network isolation;
     - strict `robots.txt` compliance (`respect_robots_txt=True`);
     - polite per-host pacing (`min_request_interval_seconds=2.5`) and HTTP 429 retry handling;
     - bounded page fetches (`max_page_fetches=6`, contributions `1`), depth (`max_depth=1`),
       response size (`1 MB`), and concurrency (`1`);
     - HTTP 200 anti-bot / human-verification interstitial detection (`detect_access_challenge` in
       `acquisition/external.py`), which refuses challenge pages (Gcore, CrowdSec, Cloudflare
       Turnstile, and French/English JS/human-verification walls) cleanly without bypassing them.
       Keeping this helper in `acquisition/external.py` avoids touching `acquisition/extract.py`
       so it stays merge-compatible with C's `feat/acquisition-reliability` (`interstitial.py`).
   - `HostedProfile` adds `external-public-web` (`dynamic_external=True`, `approval=None` so it
     stays off in release stage until explicitly reviewed and enabled by an operator).
   - Collecting a page for private investigation analysis never grants publication or
     redistribution rights.

2. **Publication eligibility & redistribution rights (`publication_export.py`):**
   - `export_catalog(..., fictional=False)` accepts any stored `public` run whose
     `MachineInvestigationVersion` has status `complete` or `partial` and passes hash/lineage
     integrity checks, without hardcoding `govuk-news` or `www.gov.uk`.
   - `VersionApproval` remains backward-compatible with existing GOV.UK `source_urls` approvals
     (automatically applying GOV.UK / Environment Agency Open Government Licence v3.0 defaults),
     and adds explicit `sources: list[SourceApproval]` metadata:
     - `publisher`, `source_type` (`institutional`, `journalistic`, `scientific`, `open_data`,
       `civil_society`, `legal_record`, `other`), `jurisdiction`, `license_name`, `license_url`,
       and explicit `redistribution` (`"excerpts_allowed"` | `"link_only"`).
   - **Non-GOV.UK external sources require an explicit `SourceApproval`:** bare `source_urls`
     alone are refused with an actionable `PublicationRefusal`.
   - **`excerpts_allowed` requires `license_name`:** verbatim quotes cannot be exported without
     declaring the rights/license basis, and every exported quote is verified against the stored
     artifact's exact Unicode character offsets (`artifact.text[start:end] == quote`).
   - **`link_only` prohibits verbatim redistribution across exported surfaces:** exporting any
     relationship citation pointing to a `link_only` source is refused in both
     `publication_export.py` and the web reader's `catalog-contract.ts`, and `publication_export.py`
     also rejects an `InvestigationApproval.summary` that copies a verbatim excerpt (>= 60 chars)
     from a `link_only` source. Evidence requests (`request_projection`) never emit quotes. The
     source remains citeable with full provenance (`url`, `title`, `publisher`, `collected_at`,
     `declared_at`, `text_digest`).

## 2. Coordination Notes for C and F

- **Contract (`civiscope-publication-1`, for C):** all new fields on public `sources[]`
  (`source_type`, `jurisdiction`, `license_name`, `license_url`, `redistribution`) are optional
  and additive, so existing GOV.UK catalogs remain 100% valid with zero database migrations.
- **Hosted reader (`apps/web/hosted/`, for F):**
  - `lib/catalog-contract.ts` now validates any normalized public `https://` URL (still refusing
    `javascript:`, credentials, query/fragment tokens, IP literals, and `.example`/`.local` hosts)
    and enforces that no `citations[]` entry references a `link_only` source.
  - `app/cases/[slug]/versions/[version]/evidence/[source]/page.tsx` renders dynamic publisher,
    jurisdiction, source type, license attribution, and the link-only redistribution notice
    instead of hardcoded GOV.UK / OGL v3.0 strings.
