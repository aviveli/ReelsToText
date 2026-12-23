import asyncio
import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from reels_to_text.interpretation import (
    TARGETED_MISSING_NAME_NOTE,
    ContactSheet,
    InterpretationRequest,
    Interpreter,
    ResultValidationError,
    validate_result,
    validate_targeted_resolutions,
    validate_targeted_response,
)
from reels_to_text.models import (
    EvidenceBundle,
    ExtractionResult,
    UntimedEvidenceReference,
)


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
        '{"schema_version": 3, "recommendations": []}',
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


def test_version_three_requires_cited_summary_and_validates_cautions(bundle_payload):
    bundle = EvidenceBundle.model_validate(bundle_payload)
    missing_summary = {
        "schema_version": 3,
        "recommendations": [],
        "cautions": [],
    }
    with pytest.raises(ResultValidationError, match="schema validation"):
        validate_result(json.dumps(missing_summary), bundle)

    valid = {
        **missing_summary,
        "summary_he": "\u05d4\u05de\u05dc\u05e6\u05d4 \u05de\u05e1\u05d5\u05db\u05de\u05ea.",
        "summary_evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 1.0}],
        "cautions": [
            {
                "description_he": "\u05d0\u05d6\u05d4\u05e8\u05d4.",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
            }
        ],
    }
    result = validate_result(json.dumps(valid), bundle)
    assert result.schema_version == 3
    valid["cautions"][0]["evidence_refs"][0]["evidence_id"] = "missing"
    with pytest.raises(ResultValidationError, match="Unknown evidence"):
        validate_result(json.dumps(valid), bundle)


def test_targeted_gap_validation_requires_specific_question_and_timed_text_cue(bundle_payload):
    bundle_payload["schema_version"] = 2
    bundle_payload["evidence"][0]["text"] = "this direction is not named"
    bundle = EvidenceBundle.model_validate(bundle_payload)
    response = {
        "draft": {
            "schema_version": 2,
            "recommendations": [
                {
                    "name": "Taxi",
                    "category": "transport",
                    "description_he": "\u05de\u05d5\u05de\u05dc\u05e5",
                    "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
                }
            ],
        },
        "gap_candidates": [
            {
                "candidate_id": "gap-001",
                "subject_hint": "this direction",
                "recommendation_index": 1,
                "missing_detail_label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
                "question": "Which exit sign names this direction?",
                "cue_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
            },
            {
                "candidate_id": "gap-002",
                "subject_hint": "this direction",
                "recommendation_index": 1,
                "missing_detail_label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
                "question": "Find recommendations near me?",
                "cue_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
            },
            {
                "candidate_id": "gap-003",
                "subject_hint": "this direction",
                "recommendation_index": 1,
                "missing_detail_label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
                "question": "Which exit sign names this direction?",
                "cue_refs": [{"evidence_id": "description-1"}],
            },
            {
                "candidate_id": "gap-004",
                "subject_hint": "this direction",
                "recommendation_index": 1,
                "missing_detail_label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
                "question": "Which exit sign names this direction?",
                "cue_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 4.1}],
            },
        ],
    }
    valid = validate_targeted_response(json.dumps(response), bundle)
    assert len(valid.gap_candidates) == 1
    assert valid.gap_candidates[0].subject_hint == "this direction"
    assert valid.rejected_candidate_count == 3

    response["gap_candidates"] = []
    complete = validate_targeted_response(json.dumps(response), bundle)
    assert complete.gap_candidates == []
    assert complete.rejected_candidate_count == 0

    response["gap_candidates"] = [
        {
            "candidate_id": "gap-005",
            "subject_hint": "this direction",
            "recommendation_index": 1,
            "missing_detail_label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
            "question": "Which exit sign names this direction?",
            "cue_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
        }
    ]
    response["draft"]["recommendations"][0]["details"] = [
        {
            "label_he": "\u05d9\u05e6\u05d9\u05d0\u05d4",
            "value": "Exit A",
            "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
        }
    ]
    already_answered = validate_targeted_response(json.dumps(response), bundle)
    assert already_answered.gap_candidates == []
    assert already_answered.rejected_candidate_count == 1


def test_targeted_validation_schedules_name_lookup_for_unnamed_timed_recommendation(
    bundle_payload,
):
    bundle_payload["schema_version"] = 2
    bundle_payload["evidence"][0]["text"] = "Cafe on this street"
    bundle = EvidenceBundle.model_validate(bundle_payload)
    validated = validate_targeted_response(
        json.dumps(
            {
                "draft": {
                    "schema_version": 2,
                    "recommendations": [
                        {
                            "name": None,
                            "category": "food",
                            "description_he": "\u05de\u05d5\u05de\u05dc\u05e5",
                            "evidence_refs": [
                                {"evidence_id": "speech-1", "timestamp_seconds": 2.0}
                            ],
                            "uncertainty_notes": [
                                "\u05d4\u05e9\u05dd \u05dc\u05d0 \u05d1\u05e8\u05d5\u05e8."
                            ],
                        }
                    ],
                },
                "gap_candidates": [],
            }
        ),
        bundle,
    )
    assert len(validated.gap_candidates) == 1
    candidate = validated.gap_candidates[0]
    assert candidate.gap_kind == "name"
    assert candidate.recommendation_index == 1
    assert candidate.cue_refs[0].evidence_id == "speech-1"
    assert TARGETED_MISSING_NAME_NOTE in validated.draft.recommendations[0].uncertainty_notes
    general_draft = validated.draft.model_dump()
    general_draft["recommendations"][0].update(
        is_general=True,
        title_he="\u05d0\u05d5\u05db\u05dc \u05e8\u05d7\u05d5\u05d1",
        uncertainty_notes=[],
    )
    general = validate_targeted_response(
        json.dumps({"draft": general_draft, "gap_candidates": [candidate.model_dump()]}), bundle
    )
    assert general.gap_candidates == []
    assert general.rejected_candidate_count == 1
    assert general.draft.recommendations[0].uncertainty_notes == []


def test_targeted_name_resolution_requires_its_selected_frame(bundle_payload):
    bundle_payload["schema_version"] = 2
    bundle_payload["evidence"].append(
        {
            "kind": "frame",
            "id": "label-frame",
            "timestamp_seconds": 3.0,
            "path": r"label-scan-frames\frame-001.jpg",
        }
    )
    bundle = EvidenceBundle.model_validate(bundle_payload)
    draft = ExtractionResult.model_validate(
        {
            "schema_version": 2,
            "recommendations": [
                {
                    "name": None,
                    "category": "food",
                    "description_he": "\u05de\u05d5\u05de\u05dc\u05e5",
                    "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
                    "uncertainty_notes": [TARGETED_MISSING_NAME_NOTE],
                }
            ],
        }
    )
    from reels_to_text.interpretation import TargetedVisualGap

    candidate = TargetedVisualGap(
        candidate_id="name-001",
        subject_hint="this direction",
        recommendation_index=1,
        missing_detail_label_he="\u05e9\u05dd \u05d4\u05de\u05e7\u05d5\u05dd",
        question="What exact name is clearly shown for this recommendation?",
        cue_refs=[{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
        gap_kind="name",
    )
    response = json.dumps(
        {
            "resolutions": [
                {
                    "candidate_id": "name-001",
                    "answer_he": "Cafe Kafe",
                    "bilingual_name": {
                        "hebrew": "\u05e7\u05e4\u05d4 \u05e7\u05e4\u05d4",
                        "english": "Cafe Kafe",
                    },
                    "evidence_refs": [{"evidence_id": "label-frame", "timestamp_seconds": 3.0}],
                }
            ]
        }
    )
    with pytest.raises(ResultValidationError, match="another cue"):
        validate_targeted_resolutions(
            response,
            draft,
            [candidate],
            bundle,
            [bundle.evidence[-1]],
            frame_ids_by_candidate={"name-001": ["other-frame"]},
        )

    result, matched = validate_targeted_resolutions(
        response,
        draft,
        [candidate],
        bundle,
        [bundle.evidence[-1]],
        frame_ids_by_candidate={"name-001": ["label-frame"]},
    )
    recommendation = result.recommendations[0]
    assert matched
    assert recommendation.name == "Cafe Kafe"
    assert result.bilingual_names[0].english == recommendation.name
    assert TARGETED_MISSING_NAME_NOTE not in recommendation.uncertainty_notes
    assert any(ref.evidence_id == "label-frame" for ref in recommendation.evidence_refs)
    unrelated = json.loads(response)
    unrelated["resolutions"][0]["bilingual_name"]["english"] = "Harbor Cafe"
    with pytest.raises(ResultValidationError, match="unrelated name"):
        validate_targeted_resolutions(
            json.dumps(unrelated),
            draft,
            [candidate],
            bundle,
            [bundle.evidence[-1]],
            frame_ids_by_candidate={"name-001": ["label-frame"]},
        )


def test_targeted_visual_resolution_merges_only_frame_supported_answers(bundle_payload):
    bundle_payload["schema_version"] = 2
    bundle_payload["evidence"].append(
        {
            "kind": "frame",
            "id": "targeted-frame-001",
            "timestamp_seconds": 2.0,
            "path": r"targeted-frames\frame-001.jpg",
        }
    )
    bundle = EvidenceBundle.model_validate(bundle_payload)
    draft = ExtractionResult.model_validate(
        {
            "schema_version": 2,
            "recommendations": [
                {
                    "name": "Taxi",
                    "category": "transport",
                    "description_he": "\u05de\u05d5\u05de\u05dc\u05e5",
                    "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
                }
            ],
        }
    )
    from reels_to_text.interpretation import TargetedVisualGap

    candidate = TargetedVisualGap(
        candidate_id="gap-001",
        subject_hint="this direction",
        recommendation_index=1,
        missing_detail_label_he="\u05d9\u05e6\u05d9\u05d0\u05d4",
        question="Which exit sign names this direction?",
        cue_refs=[{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
    )
    result, matched = validate_targeted_resolutions(
        json.dumps(
            {
                "resolutions": [
                    {
                        "candidate_id": "gap-001",
                        "answer_he": "Exit A",
                        "evidence_refs": [
                            {
                                "evidence_id": "targeted-frame-001",
                                "timestamp_seconds": 2.0,
                            }
                        ],
                    }
                ]
            }
        ),
        draft,
        [candidate],
        bundle,
        [bundle.evidence[-1]],
    )
    assert matched
    assert result.recommendations[0].details[-1].value == "Exit A"
    assert draft.recommendations[0].details == []
    unresolved, matched = validate_targeted_resolutions(
        json.dumps(
            {"resolutions": [{"candidate_id": "gap-001", "answer_he": None, "evidence_refs": []}]}
        ),
        draft,
        [candidate],
        bundle,
        [bundle.evidence[-1]],
    )
    assert not matched
    assert unresolved == draft
    with pytest.raises(ResultValidationError, match="selected visual pass"):
        validate_targeted_resolutions(
            json.dumps(
                {
                    "resolutions": [
                        {
                            "candidate_id": "gap-001",
                            "answer_he": "Exit A",
                            "evidence_refs": [{"evidence_id": "frame-1", "timestamp_seconds": 5.0}],
                        }
                    ]
                }
            ),
            draft,
            [candidate],
            bundle,
            [bundle.evidence[-1]],
        )


@pytest.mark.parametrize("evidence_id", ["missing", "sheet-1"])
def test_rejects_unknown_evidence_identifiers(evidence_id, bundle_payload, result_payload):
    result_payload["recommendations"][0]["evidence_refs"][0]["evidence_id"] = evidence_id
    with pytest.raises(ResultValidationError, match="Unknown evidence"):
        validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


@pytest.mark.parametrize("schema_version", [1, 2])
@pytest.mark.parametrize("timestamp", [-0.01, 10.01, float("nan"), float("inf"), -float("inf")])
def test_rejects_invalid_result_timestamps(
    schema_version, timestamp, bundle_payload, result_payload
):
    bundle_payload["schema_version"] = schema_version
    result_payload["schema_version"] = schema_version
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


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize(
    "evidence_id,timestamp,detail",
    [
        ("speech-1", 1.0, False),
        ("speech-1", 4.1, True),
        ("subtitle-1", 0.4, True),
        ("frame-1", 4.9, False),
    ],
)
def test_rejects_timestamps_from_the_wrong_source_position(
    version, evidence_id, timestamp, detail, bundle_payload, result_payload
):
    bundle_payload["schema_version"] = result_payload["schema_version"] = version
    bundle_payload["evidence"][0]["start_seconds"] = 2.0
    item = result_payload["recommendations"][0]
    item["evidence_refs"][0]["timestamp_seconds"] = 2.0
    ref = {"evidence_id": evidence_id, "timestamp_seconds": timestamp}
    if detail:
        item["details"] = [{"label_he": "Price", "value": "20", "evidence_refs": [ref]}]
    else:
        item["evidence_refs"] = [ref]
    with pytest.raises(ResultValidationError, match="cited source"):
        validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


@pytest.mark.parametrize("evidence_id,timestamp", [("speech-1", 0.0), ("subtitle-1", 3.0)])
def test_accepts_cited_segment_boundaries(evidence_id, timestamp, bundle_payload, result_payload):
    result_payload["recommendations"][0]["evidence_refs"] = [
        {"evidence_id": evidence_id, "timestamp_seconds": timestamp}
    ]
    validate_result(json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload))


def test_accepts_minor_frame_timestamp_rounding(bundle_payload, result_payload):
    bundle_payload["evidence"][2]["timestamp_seconds"] = 5.123456789
    result_payload["recommendations"][0]["evidence_refs"] = [
        {"evidence_id": "frame-1", "timestamp_seconds": 5.12346}
    ]
    result = validate_result(
        json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload)
    )
    assert result.recommendations[0].evidence_refs[0].timestamp_seconds == 5.12346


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
    bundle_payload["schema_version"] = 3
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


@pytest.fixture
def description_payload():
    return {
        "id": "description-1",
        "kind": "post_description",
        "text": "  I recommend Harbor Cafe.\n\u05de\u05d5\u05de\u05dc\u05e5  ",
        "source": {
            "path": r"C:\inputs\description.txt",
            "sha256": "b" * 64,
            "url": "https://example.invalid/reel",
        },
    }


@pytest.fixture
def v2_bundle_payload(bundle_payload, description_payload):
    bundle_payload["schema_version"] = 2
    bundle_payload["evidence"].append(description_payload)
    return bundle_payload


@pytest.fixture
def v2_result_payload(result_payload):
    result_payload["schema_version"] = 2
    result_payload["recommendations"][0]["evidence_refs"] = [{"evidence_id": "description-1"}]
    return result_payload


def test_v2_description_only_support_and_round_trip(v2_bundle_payload, v2_result_payload):
    v2_bundle_payload["evidence"] = [v2_bundle_payload["evidence"][-1]]
    item = v2_result_payload["recommendations"][0]
    item["details"] = [
        {
            "label_he": "\u05de\u05d9\u05e7\u05d5\u05dd",
            "value": "Harbor",
            "evidence_refs": [{"evidence_id": "description-1"}],
        }
    ]
    bundle = EvidenceBundle.model_validate(v2_bundle_payload)
    assert EvidenceBundle.model_validate_json(bundle.model_dump_json()) == bundle
    assert bundle.evidence[0].text == v2_bundle_payload["evidence"][0]["text"]
    result = validate_result(json.dumps(v2_result_payload), bundle)
    assert isinstance(result.recommendations[0].evidence_refs[0], UntimedEvidenceReference)
    assert result.model_dump()["recommendations"][0]["evidence_refs"] == [
        {"evidence_id": "description-1"}
    ]
    assert validate_result(result.model_dump_json(), bundle) == result


def test_v2_mixed_timed_and_untimed_support(v2_bundle_payload, v2_result_payload):
    v2_result_payload["recommendations"][0]["evidence_refs"].extend(
        [
            {"evidence_id": "speech-1", "timestamp_seconds": 1.0},
            {"evidence_id": "subtitle-1", "timestamp_seconds": 2.0},
            {"evidence_id": "frame-1", "timestamp_seconds": 5.0},
        ]
    )
    bundle = EvidenceBundle.model_validate(v2_bundle_payload)
    result = validate_result(json.dumps(v2_result_payload), bundle)
    assert len(result.recommendations[0].evidence_refs) == 4
    assert validate_result(result.model_dump_json(), bundle) == result


@pytest.mark.parametrize("in_detail", [False, True])
@pytest.mark.parametrize(
    "reference",
    [
        {"evidence_id": "description-1", "timestamp_seconds": 0.0},
        {"evidence_id": "description-1", "timestamp_seconds": None},
        {"evidence_id": "speech-1"},
        {"evidence_id": "subtitle-1"},
        {"evidence_id": "frame-1"},
    ],
)
def test_v2_rejects_mismatched_citation_timing(
    reference, in_detail, v2_bundle_payload, v2_result_payload
):
    item = v2_result_payload["recommendations"][0]
    if in_detail:
        item["details"] = [{"label_he": "Price", "value": "20", "evidence_refs": [reference]}]
    else:
        item["evidence_refs"] = [reference]
    with pytest.raises(ResultValidationError):
        validate_result(
            json.dumps(v2_result_payload), EvidenceBundle.model_validate(v2_bundle_payload)
        )


def test_v2_rejects_unknown_untimed_citation(v2_bundle_payload, v2_result_payload):
    v2_result_payload["recommendations"][0]["evidence_refs"] = [{"evidence_id": "missing"}]
    with pytest.raises(ResultValidationError, match="Unknown evidence"):
        validate_result(
            json.dumps(v2_result_payload), EvidenceBundle.model_validate(v2_bundle_payload)
        )


def test_version_1_rejects_description_evidence(v2_bundle_payload):
    v2_bundle_payload["schema_version"] = 1
    with pytest.raises(ValidationError, match="Version-1"):
        EvidenceBundle.model_validate(v2_bundle_payload)


@pytest.mark.parametrize("in_detail", [False, True])
def test_version_1_rejects_untimed_citations(in_detail, result_payload):
    item = result_payload["recommendations"][0]
    reference = {"evidence_id": "description-1"}
    if in_detail:
        item["details"] = [{"label_he": "Price", "value": "20", "evidence_refs": [reference]}]
    else:
        item["evidence_refs"] = [reference]
    with pytest.raises(ValidationError, match="Version-1"):
        ExtractionResult.model_validate_json(json.dumps(result_payload))


@pytest.mark.parametrize("version", [2.0, "2", False, None])
def test_versions_are_not_coerced(version, v2_bundle_payload, v2_result_payload):
    v2_bundle_payload["schema_version"] = version
    v2_result_payload["schema_version"] = version
    with pytest.raises(ValidationError):
        EvidenceBundle.model_validate_json(json.dumps(v2_bundle_payload))
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(json.dumps(v2_result_payload))


def test_v1_read_compatibility_without_saved_input_changes(
    tmp_path, bundle_payload, result_payload
):
    original_payloads = deepcopy((bundle_payload, result_payload))
    bundle_path, result_path = tmp_path / "evidence.json", tmp_path / "result.json"
    bundle_path.write_text(json.dumps(bundle_payload, indent=2) + "\n", encoding="utf-8")
    result_path.write_text(json.dumps(result_payload, indent=2) + "\n", encoding="utf-8")
    saved_bytes = (bundle_path.read_bytes(), result_path.read_bytes())

    bundle = EvidenceBundle.model_validate_json(bundle_path.read_bytes())
    result = validate_result(result_path.read_text(encoding="utf-8"), bundle)

    assert bundle.model_dump(exclude_unset=True) == bundle_payload
    assert result.model_dump(exclude_unset=True) == result_payload
    assert (bundle_path.read_bytes(), result_path.read_bytes()) == saved_bytes
    assert (bundle_payload, result_payload) == original_payloads


@pytest.mark.parametrize(("bundle_version", "result_version"), [(1, 2), (2, 1)])
def test_timed_citations_keep_their_meaning_across_supported_versions(
    bundle_version, result_version, bundle_payload, result_payload
):
    bundle_payload["schema_version"] = bundle_version
    result_payload["schema_version"] = result_version
    result = validate_result(
        json.dumps(result_payload), EvidenceBundle.model_validate(bundle_payload)
    )
    assert result.recommendations[0].evidence_refs[0].timestamp_seconds == 1.0


@pytest.mark.parametrize("field", ["timestamp_seconds", "start_seconds", "end_seconds"])
def test_description_evidence_cannot_have_video_timestamps(field, v2_bundle_payload):
    v2_bundle_payload["evidence"][-1][field] = 0.0
    with pytest.raises(ValidationError, match="Extra inputs"):
        EvidenceBundle.model_validate(v2_bundle_payload)


def test_description_cannot_reuse_a_video_evidence_identifier(v2_bundle_payload):
    v2_bundle_payload["evidence"][-1]["id"] = "speech-1"
    with pytest.raises(ValidationError, match="Duplicate evidence"):
        EvidenceBundle.model_validate(v2_bundle_payload)


def test_description_text_must_not_be_blank(v2_bundle_payload):
    v2_bundle_payload["evidence"][-1]["text"] = " \n\t "
    with pytest.raises(ValidationError, match="must not be blank"):
        EvidenceBundle.model_validate(v2_bundle_payload)


def test_description_only_interpretation_input(
    description_payload, v2_bundle_payload, v2_result_payload
):
    description_input = {key: description_payload[key] for key in ("id", "kind", "text")}
    request_payload = {
        "duration_seconds": 10.0,
        "text_evidence": [],
        "contact_sheets": [],
        "profile_instructions": "Travel recommendations.",
        "descriptions": [description_input],
    }
    request = InterpretationRequest.model_validate(request_payload)

    class FakeInterpreter:
        async def interpret(self, supplied: InterpretationRequest) -> str:
            assert supplied.model_dump()["descriptions"] == [
                {**description_input, "origin": "user_supplied"}
            ]
            assert "source" not in supplied.model_dump()["descriptions"][0]
            return json.dumps(v2_result_payload)

    provider: Interpreter = FakeInterpreter()
    result = validate_result(
        asyncio.run(provider.interpret(request)), EvidenceBundle.model_validate(v2_bundle_payload)
    )
    assert result.recommendations[0].name == "Harbor Cafe"
    request_payload["descriptions"][0]["source"] = description_payload["source"]
    with pytest.raises(ValidationError, match="Extra inputs"):
        InterpretationRequest.model_validate(request_payload)
    request_payload["descriptions"][0].pop("source")
    request_payload["descriptions"][0]["timestamp_seconds"] = 0.0
    with pytest.raises(ValidationError, match="Extra inputs"):
        InterpretationRequest.model_validate(request_payload)


def test_interpretation_description_identifiers_are_unique(description_payload, bundle_payload):
    request = {
        "duration_seconds": 10.0,
        "text_evidence": [bundle_payload["evidence"][0]],
        "contact_sheets": [],
        "profile_instructions": "Travel recommendations.",
        "descriptions": [
            {"id": "speech-1", "kind": "post_description", "text": description_payload["text"]}
        ],
    }
    with pytest.raises(ValidationError, match="Duplicate evidence"):
        InterpretationRequest.model_validate(request)
