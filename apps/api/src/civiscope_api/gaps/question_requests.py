"""Project actionable requests for a question without changing the comparison inputs."""

from civiscope_api.claim_comparison.semantic.pipeline import seed_artifact
from civiscope_api.contracts import InvestigationRunResult, MethodRef
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import (
    CandidateBasis,
    CandidateState,
    GapState,
    ReferenceRole,
    RequestKind,
)
from civiscope_api.investigation.question_findings import (
    QuestionContext,
    QuestionFindings,
    Scope,
    award_nomination,
)
from civiscope_api.review.requests import EvidenceRequestsResponse

RULES = MethodRef(name="civiscope-question-evidence-rules", version="1")

_TITLES = {
    "en": {
        "award": "Find the official result for this award category",
        "measure": "Find the original release for this measure and period",
        "event": "Find a source recording when or where this event took place",
        "unknown": "Find a primary source directly addressing this question",
    },
    "fr": {
        "award": "Trouver le résultat officiel pour cette catégorie",
        "measure": "Trouver la publication d’origine pour cet indicateur et cette période",
        "event": "Trouver une source établissant quand ou où l’événement a eu lieu",
        "unknown": "Trouver une source primaire répondant directement à cette question",
    },
}
_WORDING = {
    "en": (
        "The saved passages leave part of the question open or give incompatible answers.",
        "Submit a source that addresses the same subject and period as the question.",
        "The question still needs a directly relevant record.",
    ),
    "fr": (
        "Les passages conservés laissent une partie de la question ouverte "
        "ou donnent des réponses incompatibles.",
        "Proposez une source qui porte sur le même sujet et la même période que la question.",
        "Il manque une source qui réponde directement à la question.",
    ),
}


def project_question_requests(
    run: InvestigationRunResult,
    question: QuestionContext,
    findings: QuestionFindings,
    baseline: EvidenceRequestsResponse,
    previous: EvidenceRequestsResponse | None,
) -> EvidenceRequestsResponse:
    """Use the stable corroboration request as a route to submit a missing record."""
    requests = ()
    seed = seed_artifact(run, run.artifacts)
    if (
        seed is not None
        and findings.status != "sufficient"
        and findings.reason != "retrieval_unavailable"
    ):
        scope = Scope.from_question(question.question, seed)
        language = scope.focus.language
        title = _TITLES[language].get(scope.kind)
        # A match for reading does not close the question. Ask for a source only
        # when the saved material identifies a concrete gap, such as a shortlist
        # with no saved result.
        needs_record = not findings.passages or (
            scope.kind == "award"
            and all(award_nomination(passage.span.quote) for passage in findings.passages)
        )
        if title and needs_record:
            request = next(
                (
                    item
                    for item in baseline.requests
                    if item.kind is RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION
                    and item.gap.state is GapState.OPEN
                ),
                None,
            )
            if request:
                reason, action, detail = _WORDING[language]
                addressed = tuple(
                    item
                    for item in request.candidate.items
                    if item.basis is CandidateBasis.ADDRESSED
                )
                requests = (
                    request.model_copy(
                        update={
                            "title": title,
                            "reason": reason,
                            "action": action,
                            "gap": request.gap.model_copy(update={"detail": detail}),
                            "references": tuple(
                                ref
                                for ref in request.references
                                if ref.role is ReferenceRole.REPORTED_PAGE
                            ),
                            "candidate": CandidateState(
                                state="received" if addressed else "none", items=addressed
                            ),
                        }
                    ),
                )
    projected = baseline.model_copy(update={"rules": RULES, "requests": requests})
    return projected.model_copy(update={"comparison": compare_request_status(previous, projected)})
