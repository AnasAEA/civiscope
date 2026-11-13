"""From a finished acquisition run to its machine investigation version."""

from civiscope_api.contracts import AnalysisResult, InvestigationRunResult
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


def investigate(
    run: InvestigationRunResult, retrieval: RetrievalProvider
) -> MachineInvestigationVersion | None:
    """Analyse what a run collected and assemble the version. None when nothing was collected.

    A provider that raises does not lose the acquisition: the version is built from the observed
    relationships alone and states that retrieval failed. Provider-declared ``limitations`` are
    carried into the version.
    """
    if not run.artifacts:
        return None
    declared = tuple(getattr(retrieval, "limitations", ()))
    try:
        analysis = analyze_evidence(run.artifacts, retrieval)
    except Exception:  # the provider is a separate component; its failure is data, not a crash
        analysis = AnalysisResult(
            method=retrieval.method,
            analysed_version_ids=tuple(artifact.version_id for artifact in run.artifacts),
            limitations=(BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION),
        )
    if declared:
        analysis = analysis.model_copy(update={"limitations": analysis.limitations + declared})
    return assemble_investigation(run, analysis)
