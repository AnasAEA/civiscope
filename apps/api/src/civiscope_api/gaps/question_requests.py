"""Project actionable requests for a question without changing the comparison inputs.

A question has one request, routed through the stable ID of the reported page's corroboration
request, so contributions made against an earlier version still land on it. Context passages
never close it: only a direct answer does, and direct answers are off. What changes with the
saved material is the wording, which says which part of the question is still uncovered.

Every sentence below is fixed. The question's own words never go into a request, because the
published bundle must not reveal the question once its owner changes the public wording.
"""

from urllib.parse import urlsplit

from civiscope_api.claim_comparison.semantic.pipeline import seed_artifact
from civiscope_api.contracts import InvestigationRunResult, MethodRef
from civiscope_api.contracts.acquisition import TextSpan
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import (
    ROLE_ORDER,
    CandidateBasis,
    CandidateState,
    EvidenceRef,
    GapState,
    ReferenceRole,
    RequestKind,
)
from civiscope_api.gaps.rules import REPORTED_PAGE_LABEL
from civiscope_api.investigation.question_findings import (
    QuestionContext,
    QuestionFindings,
    Scope,
    award_nomination,
)
from civiscope_api.investigation.question_retrieval import NAMES, OUTCOME, PERIOD
from civiscope_api.review.requests import EvidenceRequestsResponse

RULES = MethodRef(name="civiscope-question-evidence-rules", version="2")
"""Version 1 (G2, up to 4ac0b1f) removed the request as soon as any passage was shown. Version 2
keeps it open until a direct answer, says what is uncovered, and cites the saved passages so
they are not sent again. The request ID is unchanged."""

NO_PASSAGE = "no_passage"
UNAVAILABLE = "unavailable"
UNCHECKED = "unchecked"
# The most specific uncovered part decides the action.
_ORDER = (OUTCOME, PERIOD, NAMES)

_TITLES = {
    "en": {
        "award": "Find the official result for this award category",
        "measure": "Find the original release for this measure and period",
        "event": "Find a source recording when or where this event took place",
        "unknown": "Find a source that answers this question",
    },
    "fr": {
        "award": "Trouver le résultat officiel pour cette catégorie",
        "measure": "Trouver la publication d’origine pour cet indicateur et cette période",
        "event": "Trouver une source établissant quand ou où l’événement a eu lieu",
        "unknown": "Trouver une source qui réponde à cette question",
    },
}
_REASONS = {
    "en": {
        NO_PASSAGE: "No saved passage matches the question.",
        UNAVAILABLE: "The saved pages could not be searched for this question in this version.",
        OUTCOME: "The saved passages describe nominations or expectations, not an outcome.",
        PERIOD: "None of the saved passages states the year, month or period the question asks "
        "about.",
        NAMES: "None of the saved passages mentions every name in the question.",
        UNCHECKED: "The saved passages are shown as context. None of them was checked as an "
        "answer to the question.",
    },
    "fr": {
        NO_PASSAGE: "Aucun passage conservé ne correspond à la question.",
        UNAVAILABLE: "Les pages conservées n’ont pas pu être examinées pour cette question dans "
        "cette version.",
        OUTCOME: "Les passages conservés décrivent des nominations ou des prévisions, "
        "pas un résultat.",
        PERIOD: "Aucun des passages conservés n’indique l’année, le mois ou la période de la "
        "question.",
        NAMES: "Aucun des passages conservés ne mentionne tous les noms cités dans la question.",
        UNCHECKED: "Les passages conservés sont présentés comme contexte. Aucun n’a été vérifié "
        "comme réponse à la question.",
    },
}
_ACTIONS = {
    "en": {
        NO_PASSAGE: "Submit a source that answers the question directly.",
        UNAVAILABLE: "Submit a source that answers the question directly. Pages already saved "
        "here don't need to be sent again.",
        OUTCOME: "Submit the official outcome, such as the published result or decision.",
        # G2's sentence, which the deployed reader already translates.
        PERIOD: "Submit a source that addresses the same subject and period as the question.",
        NAMES: "Submit a source that mentions every name in the question.",
        UNCHECKED: "If you know the original record that answers the question, submit it. Pages "
        "already saved here don't need to be sent again.",
    },
    "fr": {
        NO_PASSAGE: "Proposez une source qui réponde directement à la question.",
        UNAVAILABLE: "Proposez une source qui réponde directement à la question. Inutile de "
        "renvoyer les pages déjà conservées.",
        OUTCOME: "Proposez le résultat officiel, par exemple la décision ou le palmarès publié.",
        PERIOD: "Proposez une source qui porte sur le même sujet et la même période que la "
        "question.",
        NAMES: "Proposez une source qui mentionne tous les noms cités dans la question.",
        UNCHECKED: "Si vous connaissez la source d’origine qui répond à la question, proposez-la. "
        "Inutile de renvoyer les pages déjà conservées.",
    },
}
_DETAIL = {
    "en": "The question still needs a directly relevant record.",
    "fr": "Il manque une source qui réponde directement à la question.",
}


def _needs(findings: QuestionFindings, uncovered: frozenset[str], kind: str) -> tuple[str, ...]:
    if findings.reason == "retrieval_unavailable":
        return (UNAVAILABLE,)
    if not findings.passages:
        return (NO_PASSAGE,)
    parts = set(uncovered)
    if kind == "award" and all(award_nomination(p.span.quote) for p in findings.passages):
        parts.add(OUTCOME)
    return tuple(part for part in _ORDER if part in parts) or (UNCHECKED,)


def project_question_requests(
    run: InvestigationRunResult,
    question: QuestionContext,
    findings: QuestionFindings,
    baseline: EvidenceRequestsResponse,
    previous: EvidenceRequestsResponse | None,
    uncovered: frozenset[str] = frozenset(),
) -> EvidenceRequestsResponse:
    """Keep the question's request open, worded for what the shown passages leave uncovered."""
    requests = ()
    seed = seed_artifact(run, run.artifacts)
    request = next(
        (
            item
            for item in baseline.requests
            if item.kind is RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION
            and item.gap.state is GapState.OPEN
        ),
        None,
    )
    if seed is not None and request is not None and findings.status != "sufficient":
        scope = Scope.from_question(question.question, seed)
        language = scope.focus.language
        needs = _needs(findings, uncovered, scope.kind)
        kept = [ref for ref in request.references if ref.role is ReferenceRole.REPORTED_PAGE]
        reported = {ref.artifact_version_id for ref in kept}
        artifacts = {artifact.version_id: artifact for artifact in run.artifacts}

        def label(version_id: str) -> str:
            if version_id in reported:
                return REPORTED_PAGE_LABEL
            return urlsplit(artifacts[version_id].source_url).hostname or version_id

        # The passages already shown, so a contributor can see what not to send again.
        shown = [
            EvidenceRef(
                role=ReferenceRole.RELATED_PASSAGE,
                artifact_version_id=passage.span.artifact_version_id,
                label=label(passage.span.artifact_version_id),
                span=TextSpan(start=passage.span.start, end=passage.span.end),
            )
            for passage in findings.passages
        ]
        references = sorted([*kept, *shown], key=lambda ref: ROLE_ORDER[ref.role])
        addressed = tuple(
            item for item in request.candidate.items if item.basis is CandidateBasis.ADDRESSED
        )
        requests = (
            request.model_copy(
                update={
                    "title": _TITLES[language][scope.kind],
                    "reason": " ".join(_REASONS[language][need] for need in needs),
                    "action": _ACTIONS[language][needs[0]],
                    "gap": request.gap.model_copy(update={"detail": _DETAIL[language]}),
                    "references": tuple(references),
                    "candidate": CandidateState(
                        state="received" if addressed else "none", items=addressed
                    ),
                }
            ),
        )
    projected = baseline.model_copy(update={"rules": RULES, "requests": requests})
    return projected.model_copy(update={"comparison": compare_request_status(previous, projected)})
