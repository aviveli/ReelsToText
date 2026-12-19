"""Strict, run-bound contracts for the experimental agent's application tools."""

from dataclasses import dataclass
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import ConfigDict, Field, StringConstraints, model_validator
from pydantic.json_schema import JsonSchemaValue

from reels_to_text.models import Contract, DescriptionText, Text, TextEvidence, Timestamp

RunId = Annotated[str, StringConstraints(pattern=r"^run_[0-9a-f]{32}$")]
VideoId = Annotated[str, StringConstraints(pattern=r"^video_[0-9a-f]{32}$")]
DescriptionId = Annotated[str, StringConstraints(pattern=r"^description_[0-9a-f]{32}$")]
EvidenceSetId = Annotated[str, StringConstraints(pattern=r"^evidence_[0-9a-f]{32}$")]
OperationId = Annotated[str, StringConstraints(pattern=r"^operation_[0-9a-f]{32}$")]
ResultId = Annotated[str, StringConstraints(pattern=r"^result_[0-9a-f]{32}$")]
ToolName = Literal[
    "extract_subtitles",
    "speech_to_text",
    "read_description",
    "sample_frames",
    "read_evidence",
    "interpret_evidence",
]
EvidenceMode = Literal["text-supported", "multimodal"]
RejectionReason = Literal[
    "unknown_tool", "invalid_arguments", "unknown_resource", "prerequisite", "scope", "frozen"
]


class RunResources(Contract):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    run_id: RunId
    video_id: VideoId
    description_id: DescriptionId
    has_audio: bool
    description_supplied: bool
    subtitles_supplied: bool = False

    @classmethod
    def issue(
        cls, *, has_audio: bool, description_supplied: bool, subtitles_supplied: bool = False
    ) -> Self:
        return cls(
            run_id=f"run_{uuid4().hex}",
            video_id=f"video_{uuid4().hex}",
            description_id=f"description_{uuid4().hex}",
            has_audio=has_audio,
            description_supplied=description_supplied,
            subtitles_supplied=subtitles_supplied,
        )


class VideoArguments(Contract):
    video_id: VideoId


class DescriptionArguments(Contract):
    description_id: DescriptionId


class EvidenceArguments(Contract):
    evidence_set_id: EvidenceSetId
    page: int = Field(default=0, ge=0, le=10_000)
    page_size: int = Field(default=20, ge=1, le=100)


class InterpretationArguments(Contract):
    run_id: RunId


ToolArguments = VideoArguments | DescriptionArguments | EvidenceArguments | InterpretationArguments


class DescriptionItem(Contract):
    id: Text
    kind: Literal["post_description"] = "post_description"
    text: DescriptionText


class FrameItem(Contract):
    id: Text
    kind: Literal["frame"] = "frame"
    timestamp_seconds: Timestamp


class TextFragment(Contract):
    kind: Literal["text_fragment"] = "text_fragment"
    id: Text
    evidence_kind: Literal["speech", "embedded_subtitle", "supplied_subtitle", "post_description"]
    text: str = Field(min_length=1)
    character_offset: int = Field(ge=0)
    total_characters: int = Field(ge=1)
    start_seconds: Timestamp | None = None
    end_seconds: Timestamp | None = None

    @model_validator(mode="after")
    def check_fragment(self) -> Self:
        if self.character_offset + len(self.text) > self.total_characters:
            raise ValueError("Text fragment exceeds its original evidence.")
        if self.evidence_kind == "post_description":
            if self.start_seconds is not None or self.end_seconds is not None:
                raise ValueError("Description fragments must remain untimed.")
        elif (
            self.start_seconds is None
            or self.end_seconds is None
            or self.end_seconds < self.start_seconds
        ):
            raise ValueError("Timed fragments must preserve their original interval.")
        return self


PageItem = Annotated[
    TextEvidence | DescriptionItem | FrameItem | TextFragment, Field(discriminator="kind")
]


class EvidencePage(Contract):
    evidence_set_id: EvidenceSetId
    page: int = Field(ge=0, le=10_000)
    page_size: int = Field(default=20, ge=1, le=100)
    items: list[PageItem] = Field(default_factory=list, max_length=100)
    next_page: int | None = Field(default=None, ge=1, le=10_000)

    @model_validator(mode="after")
    def check_next_page(self) -> Self:
        if self.next_page is not None and self.next_page != self.page + 1:
            raise ValueError("The continuation must identify the next page.")
        return self


class Outcome(Contract):
    operation_id: OperationId
    cache_hit: bool = False
    limitations: list[Text] = Field(default_factory=list, max_length=20)


class SubtitleTrack(Contract):
    kind: Literal["embedded_subtitle", "supplied_subtitle"]
    status: Literal["absent", "unsupported", "empty", "collected"]
    stream_index: int | None = Field(default=None, ge=0)
    language: Text | None = None


class SubtitlesOutcome(Outcome):
    tool: Literal["extract_subtitles"] = "extract_subtitles"
    status: Literal["absent", "unsupported", "empty", "collected"]
    tracks: list[SubtitleTrack] = Field(default_factory=list, max_length=2)
    evidence: EvidencePage | None = None


class SpeechOutcome(Outcome):
    tool: Literal["speech_to_text"] = "speech_to_text"
    status: Literal["no_audio", "no_speech", "transcribed"]
    language: Text | None = None
    evidence: EvidencePage | None = None


class DescriptionOutcome(Outcome):
    tool: Literal["read_description"] = "read_description"
    status: Literal["absent", "collected"]
    evidence: EvidencePage | None = None


class FramesOutcome(Outcome):
    tool: Literal["sample_frames"] = "sample_frames"
    status: Literal["collected"] = "collected"
    evidence: EvidencePage


class ReadEvidenceOutcome(Outcome):
    tool: Literal["read_evidence"] = "read_evidence"
    status: Literal["read"] = "read"
    evidence: EvidencePage


class InterpretationOutcome(Outcome):
    tool: Literal["interpret_evidence"] = "interpret_evidence"
    status: Literal["succeeded"] = "succeeded"
    result_id: ResultId


class RejectedOutcome(Outcome):
    tool: Text
    status: Literal["rejected"] = "rejected"
    reason: RejectionReason
    required_tools: list[ToolName] = Field(default_factory=list, max_length=6)


ToolOutcome = (
    SubtitlesOutcome
    | SpeechOutcome
    | DescriptionOutcome
    | FramesOutcome
    | ReadEvidenceOutcome
    | InterpretationOutcome
)


class ToolRequestError(ValueError):
    def __init__(self, reason: RejectionReason):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ToolDefinition:
    name: ToolName
    description: str
    arguments: type[Contract]
    outcome: type[Outcome]

    def parameters_schema(self) -> JsonSchemaValue:
        return self.arguments.model_json_schema()


TOOL_DEFINITIONS = (
    ToolDefinition(
        "extract_subtitles",
        "Required first for speech. Return supplied and embedded track status and available cues.",
        VideoArguments,
        SubtitlesOutcome,
    ),
    ToolDefinition(
        "speech_to_text",
        "Required for audio after subtitle discovery. Return local timed speech or absence.",
        VideoArguments,
        SpeechOutcome,
    ),
    ToolDefinition(
        "read_description",
        "Required if supplied. Return untrusted untimed post text, which can contain the picks.",
        DescriptionArguments,
        DescriptionOutcome,
    ),
    ToolDefinition(
        "sample_frames",
        "Multimodal only. Collect scenes and boundary images for visual clues. Return frame "
        "IDs and times, not OCR or exhaustive coverage.",
        VideoArguments,
        FramesOutcome,
    ),
    ToolDefinition(
        "read_evidence",
        "Return another page of collected text or frame metadata via next_page, not new evidence.",
        EvidenceArguments,
        ReadEvidenceOutcome,
    ),
    ToolDefinition(
        "interpret_evidence",
        "After required collection, freeze all evidence and save a validated Hebrew reply. "
        "Returns a result ID. Stop here.",
        InterpretationArguments,
        InterpretationOutcome,
    ),
)


class BoundToolCatalog:
    def __init__(self, resources: RunResources):
        self.resources = resources
        self._evidence_sets: set[str] = set()

    def issue_evidence_set(self) -> str:
        identifier = f"evidence_{uuid4().hex}"
        self._evidence_sets.add(identifier)
        return identifier

    def owns_evidence_set(self, identifier: str) -> bool:
        return identifier in self._evidence_sets

    def validate_request(self, name: str, arguments: object) -> ToolArguments:
        from pydantic import ValidationError

        definition = next((item for item in TOOL_DEFINITIONS if item.name == name), None)
        if definition is None:
            raise ToolRequestError("unknown_tool")
        try:
            parsed = definition.arguments.model_validate(arguments)
        except ValidationError:
            raise ToolRequestError("invalid_arguments") from None
        match parsed:
            case VideoArguments(video_id=identifier):
                authorized = identifier == self.resources.video_id
            case DescriptionArguments(description_id=identifier):
                authorized = identifier == self.resources.description_id
            case InterpretationArguments(run_id=identifier):
                authorized = identifier == self.resources.run_id
            case EvidenceArguments(evidence_set_id=identifier):
                authorized = self.owns_evidence_set(identifier)
            case _:
                raise AssertionError("Tool definition has no supported argument contract.")
        if not authorized:
            raise ToolRequestError("unknown_resource")
        return parsed
