import pytest
from pydantic import ValidationError

from reels_to_text.agent import AgentSettings
from reels_to_text.agent_tools import (
    TOOL_DEFINITIONS,
    BoundToolCatalog,
    DescriptionArguments,
    EvidenceArguments,
    EvidencePage,
    InterpretationArguments,
    RunResources,
    ToolRequestError,
    VideoArguments,
)


@pytest.fixture
def catalog():
    return BoundToolCatalog(RunResources.issue(has_audio=True, description_supplied=True))


@pytest.mark.parametrize(
    ("name", "arguments", "reason"),
    [
        ("shell", {}, "unknown_tool"),
        ("extract_subtitles", {"video_id": r"C:\private\video.mp4"}, "invalid_arguments"),
        ("speech_to_text", {"video_id": "https://example.invalid/video"}, "invalid_arguments"),
        ("read_description", {"description_id": "..\\secret.txt"}, "invalid_arguments"),
        ("sample_frames", {"video_id": "video_" + "a" * 32}, "unknown_resource"),
        ("interpret_evidence", {"run_id": "run_" + "b" * 32}, "unknown_resource"),
        ("read_description", {"description_id": "description_" + "c" * 32}, "unknown_resource"),
        ("read_evidence", {"evidence_set_id": "evidence_" + "d" * 32}, "unknown_resource"),
        (
            "read_evidence",
            {"evidence_set_id": "evidence_" + "d" * 32, "page": -1},
            "invalid_arguments",
        ),
        (
            "read_evidence",
            {"evidence_set_id": "evidence_" + "d" * 32, "page_size": 101},
            "invalid_arguments",
        ),
        (
            "read_evidence",
            {"evidence_set_id": "evidence_" + "d" * 32, "page": True},
            "invalid_arguments",
        ),
        ("extract_subtitles", [], "invalid_arguments"),
    ],
)
def test_rejects_unbound_or_invalid_requests(catalog, name, arguments, reason):
    with pytest.raises(ToolRequestError) as error:
        catalog.validate_request(name, arguments)
    assert error.value.reason == reason
    assert "private" not in str(error.value)


def test_all_tools_validate_bound_arguments_and_forbid_extra_authority(catalog):
    for definition in TOOL_DEFINITIONS:
        if definition.arguments is VideoArguments:
            arguments = {"video_id": catalog.resources.video_id}
        elif definition.arguments is DescriptionArguments:
            arguments = {"description_id": catalog.resources.description_id}
        elif definition.arguments is InterpretationArguments:
            arguments = {"run_id": catalog.resources.run_id}
        else:
            arguments = {"evidence_set_id": catalog.issue_evidence_set()}
        assert isinstance(
            catalog.validate_request(definition.name, arguments), definition.arguments
        )
        with pytest.raises(ToolRequestError, match="invalid_arguments"):
            catalog.validate_request(definition.name, {**arguments, "path": r"C:\secret"})
        schema = definition.parameters_schema()
        assert schema["additionalProperties"] is False
        assert all(
            item.get("pattern", "").startswith("^")
            for key, item in schema["properties"].items()
            if key.endswith("_id")
        )


def test_resources_and_evidence_sets_cannot_cross_runs(catalog):
    other = BoundToolCatalog(RunResources.issue(has_audio=True, description_supplied=True))
    for name, arguments in [
        ("speech_to_text", {"video_id": other.resources.video_id}),
        ("read_evidence", {"evidence_set_id": other.issue_evidence_set()}),
    ]:
        with pytest.raises(ToolRequestError, match="unknown_resource"):
            catalog.validate_request(name, arguments)


@pytest.mark.parametrize(
    "override",
    [
        {"max_tool_invocations": 0},
        {"max_tool_invocations": True},
        {"max_interpretation_calls": 2},
        {"max_interpretation_calls": True},
        {"run_timeout_seconds": float("inf")},
        {"media_timeout_seconds": float("nan")},
        {"transcription_timeout_seconds": 0.0},
        {"timeout_seconds": -1.0},
        {"max_tool_reply_bytes": 100_000},
        {"evidence_mode": "automatic"},
        {"shell": True},
    ],
)
def test_invalid_agent_limits_fail_before_execution(override):
    values = {"home": "unused", "evidence_mode": "text-supported", **override}
    with pytest.raises(ValidationError):
        AgentSettings.model_validate(values)


def test_evidence_pages_cannot_skip_continuations_or_accept_paths(catalog):
    identifier = catalog.issue_evidence_set()
    with pytest.raises(ValidationError, match="next page"):
        EvidencePage(evidence_set_id=identifier, page=0, next_page=2)
    with pytest.raises(ValidationError):
        EvidencePage(
            evidence_set_id=identifier,
            page=0,
            items=[{"id": "frame-1", "kind": "frame", "timestamp_seconds": 0.0, "path": "x.jpg"}],
        )
    with pytest.raises(ValidationError):
        EvidenceArguments(evidence_set_id=identifier, page_size="20")
