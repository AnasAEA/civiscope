"""Which run-result format a worker writes, and how to tell the two apart in stored rows.

Run results are stored as JSON and every contract model forbids unknown fields, so code that does
not know a field or an enum value cannot read a row that carries it.

- Format 1 is what main at e2427b8 reads.
- Format 2 adds ``document_metadata`` and the values ``access_check`` (fetch) and ``partial``
  (extraction).

This code reads both. It writes format 1 until the deployment sets ``RUN_RESULT_FORMAT=2``,
which is safe only once every service that reads run results runs this version or later. Stored
rows are never rewritten or stripped; see docs/architecture/acquisition-reliability-contract.md.
"""

from collections.abc import Mapping
from enum import IntEnum

from civiscope_api.contracts.acquisition import AcquisitionResult, ExtractionStatus, FetchStatus
from civiscope_api.contracts.runs import InvestigationRunResult


class RunResultFormat(IntEnum):
    COMPATIBLE = 1
    """Readable by e2427b8: no side-car, no ``access_check`` or ``partial`` value."""
    CURRENT = 2


class IncompatibleRunResult(ValueError):
    """The run holds something format 1 cannot carry without losing provenance."""


def in_format(run: InvestigationRunResult, target: RunResultFormat) -> InvestigationRunResult:
    """The run as it will be stored in ``target``. Only for a run that has just been collected.

    In format 1 an access check is recorded as ``login_required`` and a partial document as
    ``extracted``; both keep their failure detail, which says what happened. The side-car is not
    recorded at all. A PDF run is refused instead: its page spans are citation provenance.
    """
    if target is RunResultFormat.CURRENT:
        return run
    if any(entry.pages for entry in run.document_metadata):
        raise IncompatibleRunResult(
            "PDF page spans need run result format 2 (RUN_RESULT_FORMAT=2); "
            "turn PDF extraction on only after that switch"
        )
    payload = run.model_dump()
    payload["document_metadata"] = ()
    payload["acquisitions"] = tuple(_compatible(item) for item in run.acquisitions)
    return InvestigationRunResult.model_validate(payload)


def _compatible(item: AcquisitionResult) -> dict:
    record = item.model_dump()
    if item.fetch_status is FetchStatus.ACCESS_CHECK:
        record["fetch_status"] = FetchStatus.LOGIN_REQUIRED
    if item.extraction_status is ExtractionStatus.PARTIAL:
        record["extraction_status"] = ExtractionStatus.EXTRACTED
    return record


def stored_payload(run: InvestigationRunResult) -> dict:
    """The JSON stored for ``run``. An empty side-car is left out, so the row stays format 1."""
    exclude = None if run.document_metadata else {"document_metadata"}
    return run.model_dump(mode="json", exclude=exclude)


def stored_format(payload: Mapping) -> RunResultFormat:
    """Which format a stored row needs to be read. Mirrors the SQL check in the contract doc."""
    if "document_metadata" in payload:
        return RunResultFormat.CURRENT
    for item in payload.get("acquisitions") or ():
        if item.get("fetch_status") == FetchStatus.ACCESS_CHECK.value:
            return RunResultFormat.CURRENT
        if item.get("extraction_status") == ExtractionStatus.PARTIAL.value:
            return RunResultFormat.CURRENT
    return RunResultFormat.COMPATIBLE
