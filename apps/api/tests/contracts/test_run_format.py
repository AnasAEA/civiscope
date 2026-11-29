"""Run results stay readable by the previous release until the deployment switches format.

``run_result_format_1.schema.json`` is the JSON Schema of ``InvestigationRunResult`` generated
from e2427b8, the release before this change, and ``run_result_written_by_e2427b8.json`` is a
run that release wrote. Both are frozen: they are what a rollback target can read.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "acquisition"))
from acq_support import A, collect_once, default_routes  # noqa: E402
from challenge_pages import interstitial, js_check  # noqa: E402

from civiscope_api.acquisition import extract  # noqa: E402
from civiscope_api.contracts import (  # noqa: E402
    DocumentMetadata,
    ExtractionStatus,
    FetchStatus,
    IncompatibleRunResult,
    InvestigationRunResult,
    PageSpan,
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)

HERE = Path(__file__).parent
FORMAT_1 = json.loads((HERE / "run_result_format_1.schema.json").read_text())
WRITTEN_BY_E2427B8 = json.loads((HERE / "run_result_written_by_e2427b8.json").read_text())
TYPES = {
    "object": dict,
    "array": (list, tuple),
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


def violations(value, schema, path="$"):
    """Where ``value`` breaks ``schema``: unknown keys, enum values and JSON types only.

    That is what the previous release refuses on read (every model forbids extra fields). Format,
    length and cross-field rules are left to the round trip through the current models.
    """
    if "$ref" in schema:
        return violations(value, FORMAT_1["$defs"][schema["$ref"].split("/")[-1]], path)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            branches = [violations(value, branch, path) for branch in schema[key]]
            return [] if any(not found for found in branches) else min(branches, key=len)
    found = []
    expected = schema.get("type")
    if (
        expected
        and not isinstance(value, TYPES[expected])
        or (expected in ("integer", "number") and isinstance(value, bool))
    ):
        return [f"{path}: {type(value).__name__} where {expected} is expected"]
    if "enum" in schema and value not in schema["enum"]:
        found.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        found.append(f"{path}: {value!r} is not {schema['const']!r}")
    if isinstance(value, dict) and "properties" in schema:
        for key, item in value.items():
            if key not in schema["properties"]:
                if schema.get("additionalProperties") is False:
                    found.append(f"{path}.{key}: unknown field")
                continue
            found += violations(item, schema["properties"][key], f"{path}.{key}")
    if isinstance(value, (list, tuple)) and "items" in schema:
        for index, item in enumerate(value):
            found += violations(item, schema["items"], f"{path}[{index}]")
    return found


@pytest.fixture
def new_run(monkeypatch) -> InvestigationRunResult:
    """A run with all of format 2: an access check, a partial document and a side-car."""
    monkeypatch.setattr(extract, "MAX_TEXT_CHARS", 150)
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = interstitial(js_check)
    result, _ = collect_once(routes)
    statuses = {(a.fetch_status, a.extraction_status) for a in result.acquisitions}
    assert any(fetch is FetchStatus.ACCESS_CHECK for fetch, _ in statuses)
    assert any(extraction is ExtractionStatus.PARTIAL for _, extraction in statuses)
    assert result.document_metadata
    return result


def test_the_frozen_schema_accepts_what_the_previous_release_wrote() -> None:
    assert violations(WRITTEN_BY_E2427B8, FORMAT_1) == []
    assert stored_format(WRITTEN_BY_E2427B8) is RunResultFormat.COMPATIBLE


def test_rows_written_by_the_previous_release_are_read_unchanged() -> None:
    run = InvestigationRunResult.model_validate(WRITTEN_BY_E2427B8)
    assert run.document_metadata == ()
    assert stored_payload(run) == WRITTEN_BY_E2427B8


def test_format_2_is_refused_by_the_previous_release(new_run) -> None:
    payload = stored_payload(new_run)
    found = violations(payload, FORMAT_1)
    assert "$.document_metadata: unknown field" in found
    assert any("'access_check' is not one of" in item for item in found)
    assert any("'partial' is not one of" in item for item in found)
    assert stored_format(payload) is RunResultFormat.CURRENT


def test_format_1_is_readable_by_the_previous_release(new_run) -> None:
    payload = stored_payload(in_format(new_run, RunResultFormat.COMPATIBLE))
    assert violations(payload, FORMAT_1) == []
    assert stored_format(payload) is RunResultFormat.COMPATIBLE


def test_format_1_keeps_what_happened_in_the_failure_detail(new_run) -> None:
    stored = InvestigationRunResult.model_validate(
        stored_payload(in_format(new_run, RunResultFormat.COMPATIBLE))
    )
    for before, after in zip(new_run.acquisitions, stored.acquisitions, strict=True):
        assert after.failure == before.failure
        assert after.artifact_version_id == before.artifact_version_id
        if before.fetch_status is FetchStatus.ACCESS_CHECK:
            assert after.fetch_status is FetchStatus.LOGIN_REQUIRED
            assert "access check" in after.failure.message
        elif before.extraction_status is ExtractionStatus.PARTIAL:
            assert after.extraction_status is ExtractionStatus.EXTRACTED
            assert "not extracted" in after.failure.message
        else:
            assert after == before
    # Documents, relationships and limitations are the same records in both formats.
    assert stored.artifacts == new_run.artifacts
    assert stored.relationships == new_run.relationships
    assert stored.coverage_limitations == new_run.coverage_limitations
    assert stored.status is new_run.status


def test_format_2_is_stored_as_collected(new_run) -> None:
    assert in_format(new_run, RunResultFormat.CURRENT) is new_run
    stored = InvestigationRunResult.model_validate(stored_payload(new_run))
    assert stored == new_run


def test_a_pdf_run_is_never_written_in_format_1(new_run) -> None:
    artifact = new_run.artifacts[0]
    paged = DocumentMetadata(
        version_id=artifact.version_id,
        content_digest=artifact.content_digest,
        pages=(PageSpan(page_number=1, start=0, end=len(artifact.text)),),
    )
    run = new_run.model_copy(update={"document_metadata": (paged,)})
    with pytest.raises(IncompatibleRunResult, match="RUN_RESULT_FORMAT=2"):
        in_format(run, RunResultFormat.COMPATIBLE)


def test_an_empty_side_car_is_left_out_of_the_stored_row() -> None:
    run = InvestigationRunResult.model_validate(WRITTEN_BY_E2427B8)
    assert "document_metadata" not in stored_payload(run)
