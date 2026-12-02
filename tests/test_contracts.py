import asyncio
import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from reels_to_text.interpretation import (
    ContactSheet,
    InterpretationRequest,
    Interpreter,
    ResultValidationError,
    validate_result,
)
from reels_to_text.models import EvidenceBundle


@pytest.fixture
def bundle_payload():
    return {
        "schema_version": 1,
        "source": {"path": r"C:\videos\my reel.mp4", "sha256": "a" * 64},
        "duration_seconds": 10.0,
        "evidence": [
            {
                "kind": "speech",
                "id": "speech-1",
                "start_seconds": 0.0,
                "end_seconds": 4.0,
                "text": "I recommend Harbor Cafe.",
            },
            {
                "kind": "supplied_subtitle",
                "id": "subtitle-1",
                "start_seconds": 0.5,
                "end_seconds": 3.0,
                "text": "\u05de\u05d5\u05de\u05dc\u05e5",
            },
            {
                "kind": "frame",
                "id": "frame-1",
                "timestamp_seconds": 5.0,
                "path": r"frames\frame-1.jpg",
            },
        ],
    }


@pytest.fixture
def result_payload():
    return {
        "schema_version": 1,
        "recommendations": [
            {
                "name": "Harbor Cafe",
                "category": "restaurant",
                "description_he": (
                    "\u05d1\u05d9\u05ea \u05e7\u05e4\u05d4 \u05de\u05d5\u05de\u05dc\u05e5"
                ),
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 1.0}],
            }
        ],
    }


def test_evidence_and_result_round_trip(bundle_payload, result_payload):
    bundle = EvidenceBundle.model_validate(bundle_payload)
    assert EvidenceBundle.model_validate_json(bundle.model_dump_json()) == bundle
    result = validate_result(json.dumps(result_payload), bundle)
    assert validate_result(result.model_dump_json(), bundle) == result
    assert result.recommendations[0].name == "Harbor Cafe"
    assert result.recommendations[0].details == []


@pytest.mark.parametrize(
    "raw",
    [
        "not JSON",
        "{}",
        '{"schema_version": 2, "recommendations": []}',
        '{"schema_version": true, "recommendations": []}',
        '{"schema_version": 1.0, "recommendations": []}',
        '{"schema_version": "1", "recommendations": []}',
        '{"schema_version": 1}',
        '{"schema_version": 1, "recommendations": null}',
        '{"schema_version": 1, "recommendations": [], "unexpected": true}',
    ],
)
def test_rejects_malformed_results(raw, bundle_payload):
    with pytest.raises(ResultValidationError, match="schema validation"):
        validate_result(raw, EvidenceBundle.model_validate(bundle_payload))


def test_valid_empty_result_is_distinct_from_malformed_output(bundle_payload):
    result = validate_result(
        '{"schema_version": 1, "recommendations": []}',
        EvidenceBundle.model_validate(bundle_payload),
    )
    assert result.recommendations == []


@pytest.mark.parametrize("evidence_id", ["missing", "sheet-1"])
def test_rejects_unknown_evidence_identifiers(evidence_id, bundle_payload, result_payload):
    result_payload["recommendations"][0]["evidence_refs"][0]["evidence_id"] = evidence_id
    with pytest.raises(ResultValidationError, match="Unknown evidence"):
        validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


@pytest.mark.parametrize("timestamp", [-0.01, 10.01, float("nan"), float("inf"), -float("inf")])
def test_rejects_invalid_result_timestamps(timestamp, bundle_payload, result_payload):
    result_payload["recommendations"][0]["evidence_refs"][0]["timestamp_seconds"] = timestamp
    with pytest.raises(ResultValidationError):
        validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


def test_rejects_recommendation_without_evidence(bundle_payload, result_payload):
    result_payload["recommendations"][0]["evidence_refs"] = []
    with pytest.raises(ResultValidationError, match="schema validation"):
        validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


@pytest.mark.parametrize("timestamp", [0.0, 10.0])
def test_result_timestamps_accept_video_boundaries(timestamp, bundle_payload, result_payload):
    bundle_payload["evidence"][2]["timestamp_seconds"] = timestamp
    result_payload["recommendations"][0]["evidence_refs"][0] = {
        "evidence_id": "frame-1",
        "timestamp_seconds": timestamp,
    }
    result = validate_result(
        json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload)
    )
    assert result.recommendations[0].evidence_refs[0].timestamp_seconds == timestamp


def test_validates_detail_evidence_too(bundle_payload, result_payload):
    detail = {
        "label_he": "\u05de\u05d7\u05d9\u05e8",
        "value": "20",
        "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
    }
    result_payload["recommendations"][0]["details"] = [detail]
    bundle = EvidenceBundle.model_validate(bundle_payload)
    result = validate_result(json.dumps(result_payload), bundle)
    assert result.recommendations[0].details[0].attribution == "creator_claim"
    detail["evidence_refs"][0]["evidence_id"] = "missing"
    with pytest.raises(ResultValidationError, match="Unknown evidence"):
        validate_result(json.dumps(result_payload), bundle)
    detail["evidence_refs"][0] = {"evidence_id": "speech-1", "timestamp_seconds": 11.0}
    with pytest.raises(ResultValidationError, match="duration"):
        validate_result(json.dumps(result_payload), bundle)
    detail["evidence_refs"] = []
    with pytest.raises(ResultValidationError, match="schema validation"):
        validate_result(json.dumps(result_payload), bundle)


def test_unnamed_recommendation_requires_uncertainty(bundle_payload, result_payload):
    item = result_payload["recommendations"][0]
    item["name"] = None
    bundle = EvidenceBundle.model_validate(bundle_payload)
    with pytest.raises(ResultValidationError, match="uncertainty"):
        validate_result(json.dumps(result_payload), bundle)
    item["uncertainty_notes"] = ["Name is unreadable."]
    assert validate_result(json.dumps(result_payload), bundle).recommendations[0].name is None


@pytest.mark.parametrize("timestamp", [-0.1, 10.1, float("nan"), float("inf")])
@pytest.mark.parametrize("field", ["frame", "start", "end"])
def test_rejects_invalid_evidence_timestamps(timestamp, field, bundle_payload):
    if field == "frame":
        bundle_payload["evidence"][2]["timestamp_seconds"] = timestamp
    else:
        bundle_payload["evidence"][0][f"{field}_seconds"] = timestamp
    with pytest.raises(ValidationError):
        EvidenceBundle.model_validate(bundle_payload)


def test_rejects_duplicate_evidence_identifiers(bundle_payload):
    bundle_payload["evidence"][2]["id"] = "speech-1"
    with pytest.raises(ValidationError, match="Duplicate evidence"):
        EvidenceBundle.model_validate(bundle_payload)


@pytest.mark.parametrize("path", [r"C:\private\frame.jpg", r"..\frame.jpg", r"\frame.jpg", "."])
def test_rejects_frame_paths_outside_bundle(path, bundle_payload):
    bundle_payload["evidence"][2]["path"] = path
    with pytest.raises(ValidationError, match="relative"):
        EvidenceBundle.model_validate(bundle_payload)


@pytest.mark.parametrize("duration", [0.0, -1.0, 180.01, float("nan"), float("inf")])
def test_rejects_invalid_bundle_duration(duration, bundle_payload):
    bundle_payload["duration_seconds"] = duration
    with pytest.raises(ValidationError):
        EvidenceBundle.model_validate(bundle_payload)


def test_rejects_unknown_evidence_schema(bundle_payload):
    bundle_payload["schema_version"] = 2
    with pytest.raises(ValidationError):
        EvidenceBundle.model_validate(bundle_payload)
    bundle_payload["schema_version"] = 1
    bundle_payload["evidence"][0]["kind"] = "unrecognized"
    with pytest.raises(ValidationError):
        EvidenceBundle.model_validate(bundle_payload)


def test_narrow_interpretation_request_and_fake_provider(bundle_payload, result_payload):
    bundle = EvidenceBundle.model_validate(bundle_payload)
    request_payload = {
        "duration_seconds": bundle.duration_seconds,
        "text_evidence": bundle_payload["evidence"][:2],
        "contact_sheets": [
            {
                "content": b"synthetic-image",
                "media_type": "image/jpeg",
                "frame_refs": [{"evidence_id": "frame-1", "timestamp_seconds": 5.0}],
            }
        ],
        "profile_instructions": "Travel recommendations.",
    }
    request = InterpretationRequest.model_validate(request_payload)

    class FakeInterpreter:
        async def interpret(self, supplied: InterpretationRequest) -> str:
            assert supplied == request
            assert "source" not in supplied.model_dump()
            return json.dumps(result_payload)

    provider: Interpreter = FakeInterpreter()
    result = validate_result(asyncio.run(provider.interpret(request)), bundle)
    assert result.recommendations[0].name == "Harbor Cafe"
    with pytest.raises(ValidationError, match="Extra inputs"):
        InterpretationRequest.model_validate(
            {**request_payload, "source": bundle_payload["source"]}
        )
    bad_request = deepcopy(request_payload)
    bad_request["contact_sheets"][0]["frame_refs"][0]["timestamp_seconds"] = 11.0
    with pytest.raises(ValidationError, match="duration"):
        InterpretationRequest.model_validate(bad_request)


def test_contact_sheets_require_content_and_frame_mapping():
    with pytest.raises(ValidationError):
        ContactSheet(content=b"", media_type="image/jpeg", frame_refs=[])
