"""From a finished acquisition run to its machine investigation version."""

from civiscope_api.contracts import AnalysisResult, InvestigationRunResult, MethodRef
from civiscope_api.contracts.investigation import MachineInvestigationVersion
from civiscope_api.investigation.orchestration import (
    BASE_ANALYSIS_LIMITATION,
    RetrievalProvider,
    analyze_evidence,
    assemble_investigation,
)

RETRIEVAL_FAILED_LIMITATION = (
    "The retrieval method failed, so no related material is suggested for this version."
)
FALLBACK_METHOD = MethodRef(name="civiscope-retrieval-fallback", version="0")


def _safe_method(retrieval: RetrievalProvider) -> MethodRef:
    try:
        return MethodRef.model_validate(getattr(retrieval, "method", None))
    except Exception:
        return FALLBACK_METHOD


def analyze(run: InvestigationRunResult, retrieval: RetrievalProvider) -> AnalysisResult:
    """What the provider suggests about a run's artifacts. Never raises.

    A provider that raises does not lose the acquisition: the result is empty and states that
    retrieval failed. Provider-declared ``limitations`` are added to the result.
    """
    try:
        analysis = analyze_evidence(
            run.artifacts,
            retrieval,
            passage_structure=run.passage_structure,
        )
        declared = tuple(getattr(retrieval, "limitations", ()) or ())
        if declared:
            analysis = AnalysisResult(
                method=analysis.method,
                analysed_version_ids=analysis.analysed_version_ids,
                relationships=analysis.relationships,
                rejected_candidates=analysis.rejected_candidates,
                limitations=analysis.limitations + declared,
            )
    except Exception:  # the provider is a separate component; its failure is data, not a crash
        analysis = AnalysisResult(
            method=_safe_method(retrieval),
            analysed_version_ids=tuple(artifact.version_id for artifact in run.artifacts),
            limitations=(BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION),
        )
    return analysis


def investigate(
    run: InvestigationRunResult, retrieval: RetrievalProvider
) -> MachineInvestigationVersion | None:
    """Analyse what a run collected and assemble the version. None when nothing was collected."""
    if not run.artifacts:
        return None
    return assemble_investigation(run, analyze(run, retrieval))
