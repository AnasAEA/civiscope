import json
from uuid import uuid4

import pytest

from civiscope_api.publication_export import (
    MAX_CATALOG_BYTES,
    PublicationRefusal,
    request_projection,
    write_catalog,
)


@pytest.fixture
def request_response():
    row = {"id": uuid4(), "investigation_id": uuid4(), "machine_version_id": "mv_fixture"}
    request_id = "erq_" + "1" * 32
    request = {
        "request_id": request_id,
        "kind": "missing_primary_source",
        "target": {"url": "https://example.com/withheld-path"},
        "gap": {"state": "open", "detail": "Internal reason"},
        "references": [{"role": "citing_page", "artifact_version_id": "released-source"}],
        "candidate": {
            "items": [
                {
                    "collection": "stored",
                    "artifact_version_id": "released-candidate",
                    "contributor": "Private identity",
                },
                {"collection": "stored", "artifact_version_id": "unreleased-source"},
                {"collection": "pending", "artifact_version_id": "pending-source"},
            ]
        },
    }
    return (
        {
            "contract": "evidence-request-1",
            "generated_by": "machine",
            "rules": {"name": "civiscope-evidence-rules", "version": "1"},
            "state": "available",
            "version_record_id": str(row["id"]),
            "investigation_id": str(row["investigation_id"]),
            "machine_version_id": row["machine_version_id"],
            "requests": [request],
        },
        row,
        request,
    )


def test_evidence_requests_publish_only_the_approved_stored_references(request_response):
    response, row, request = request_response
    allowed = {"released-source", "released-candidate", "pending-source"}
    assert request_projection(response, row, allowed, [request["request_id"]]) == {
        "contract": "evidence-request-1",
        "items": [
            {
                "kind": "missing_primary_source",
                "gap": "open",
                "sources": ["released-source"],
                "candidates": ["released-candidate"],
            }
        ],
    }


def test_only_approved_requests_carry_their_public_reference(request_response):
    response, row, request = request_response
    ref = "prq_" + "a" * 26
    refs = {request["request_id"]: ref, "erq_" + "2" * 32: "prq_" + "b" * 26}
    allowed = {"released-source", "released-candidate"}
    items = request_projection(response, row, allowed, [request["request_id"]], refs)["items"]
    assert [item.get("ref") for item in items] == [ref]
    # Not approved for this version: no item at all, so no reference either.
    assert request_projection(response, row, allowed, [], refs) is None
    # Approved but never published by the operator: the item has no ref key.
    assert (
        "ref" not in request_projection(response, row, allowed, [request["request_id"]])["items"][0]
    )


def test_resolving_page_must_be_released(request_response):
    response, row, request = request_response
    request["gap"]["state"] = "resolved"
    request["references"].append(
        {"role": "resolving_page", "artifact_version_id": "unreleased-source"}
    )
    with pytest.raises(PublicationRefusal, match="published resolving source"):
        request_projection(response, row, {"released-source"}, [request["request_id"]])


@pytest.mark.parametrize("version, role", [("1", "dated_copy"), ("2", "dated_page")])
def test_responses_reviewed_under_either_rules_version_keep_their_public_ref(
    request_response, version, role
):
    response, row, request = request_response
    response["rules"]["version"] = version
    request.update(kind="conflicting_publication_date", target=None)
    request["references"][0]["role"] = role
    request_id = request["request_id"]
    public_ref = "prq_" + "a" * 26
    assert request_projection(
        response, row, {"released-source"}, [request_id], {request_id: public_ref}
    ) == {
        "contract": "evidence-request-1",
        "items": [
            {
                "kind": "conflicting_publication_date",
                "gap": "open",
                "sources": ["released-source"],
                "candidates": [],
                "ref": public_ref,
            }
        ],
    }


def test_an_unknown_rules_version_is_refused(request_response):
    response, row, request = request_response
    response["rules"]["version"] = "3"
    with pytest.raises(PublicationRefusal, match="matching evidence-request-1"):
        request_projection(response, row, {"released-source"}, [request["request_id"]])


def test_withheld_requests_and_wrong_versions_cannot_be_published(request_response):
    response, row, request = request_response
    selection = [request["request_id"]]
    request["target"]["url"] = None
    with pytest.raises(PublicationRefusal, match="target is withheld"):
        request_projection(response, row, {"released-source"}, selection)
    response["version_record_id"] = str(uuid4())
    with pytest.raises(PublicationRefusal, match="matching evidence-request-1"):
        request_projection(response, row, {"released-source"}, selection)


def test_catalog_size_refusal_leaves_the_previous_file_intact(tmp_path):
    output = tmp_path / "catalog.json"
    catalog = {"contract": "civiscope-publication-1", "investigations": []}
    write_catalog(output, catalog)
    with pytest.raises(PublicationRefusal, match="size limit"):
        write_catalog(output, {"oversized": "a" * MAX_CATALOG_BYTES})
    assert json.loads(output.read_text()) == catalog
    assert list(tmp_path.iterdir()) == [output]
