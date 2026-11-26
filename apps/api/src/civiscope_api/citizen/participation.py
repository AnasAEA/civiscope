"""Package 2: GET and POST /investigations, comments, follows, GET /me/activity.

Content-field inventory (principal IDs and private notes across read routes, for review):

1. Content read routes carrying internal principal IDs today -> handle projection in open mode:
   - GET /investigations/{id}/corrections (CorrectionEvent.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed; hidden filtered.
   - GET /investigations/{id}/corrections/{correction_id} (CorrectionEvent.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed; 404 if hidden.
   - POST /investigations/{id}/corrections (CorrectionAccepted.correction.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed.
   - GET /investigations/{id} (InvestigationState)
     -> adds title, created_by: {"handle": "citizen-..."}, locked, following; never exposes
        investigation_topics.created_by UUID; active_correction_ids excludes hidden corrections.
   - GET /investigations (new)
     -> exposes created_by: {"handle": "citizen-..."} only; hidden investigations omitted.
   - GET /investigations/{id}/comments and POST /investigations/{id}/comments (new)
     -> exposes author: {"handle": "citizen-..."} only; hidden comments omitted; retracted
        comments keep state="retracted" and empty body.

2. Invited-only routes carrying principal IDs -> not installed in open mode:
   - GET /investigations/{id}/recipients (Recipient.principal_id, label): skipped in hosted/routes.
   - POST /investigations/{id}/invitations, DELETE /investigations/{id}/invitations/{id}: skipped
     in review/api when hosted_participation == "open".
   - GET /me (invited Workspace): skipped in hosted/routes (replaced by citizen/accounts).

3. Content read routes verified free of principal IDs and private notes:
   - GET /investigations/{id}/versions
   - GET /investigations/{id}/versions/{version_record_id}
   - GET /investigations/{id}/versions/{version_record_id}/artifacts/{artifact_version_id}
   - GET /investigations/{id}/evidence-requests
   - GET /investigations/{id}/versions/{version_record_id}/evidence-requests
   - GET /public-requests/{ref}
   All return 404 Resource not found when the investigation is hidden.

4. Private notes and owner-only fields:
   - reports.submission->'contributor'->>'note' (from POST /investigations and
     POST /investigations/{id}/contributions): stored only in reports.submission, never copied
     into machine_versions, artifact_versions, audit_events or any content read response.
   - GET /me/receipts, GET /receipts/{id}, GET /receipts/{id}/artifacts/{version_id},
     GET /me/follows, GET /me/activity: keyed strictly by caller principal_id; never expose
     another account's receipts, notes, follows, activity or principal UUID.
"""

from fastapi import FastAPI

CONTENT_FIELD_INVENTORY: tuple[tuple[str, str, str], ...] = (
    (
        "GET /investigations/{id}/corrections",
        "author_id",
        "replace with author.handle; add authority and disputed; exclude hidden",
    ),
    (
        "GET /investigations/{id}/corrections/{correction_id}",
        "author_id",
        "replace with author.handle; add authority and disputed; 404 when hidden",
    ),
    (
        "POST /investigations/{id}/corrections",
        "correction.author_id",
        "replace with correction.author.handle; add authority and disputed",
    ),
    (
        "GET /investigations/{id}",
        "investigation_topics.created_by; active_correction_ids",
        "project created_by as handle; exclude hidden corrections from active_correction_ids",
    ),
    (
        "GET /investigations",
        "investigation_topics.created_by",
        "project created_by as handle; exclude hidden investigations",
    ),
    (
        "GET /investigations/{id}/comments",
        "comments.author_id",
        "project author as handle; exclude hidden comments; blank body when retracted",
    ),
    (
        "POST /investigations/{id}/comments",
        "comments.author_id",
        "project author as handle",
    ),
    (
        "reports.submission.contributor.note",
        "private note",
        "never returned on any content view, version, artifact, audit row or other user's receipt",
    ),
)


def install(app: FastAPI, settings, caller_dependency) -> None:
    """Install this package's routes. Called only with HOSTED_PARTICIPATION=open."""
