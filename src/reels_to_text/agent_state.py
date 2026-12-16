"""Versioned private agent checkpoints; no provider payloads or authentication data."""

import os
import stat
from pathlib import Path, PureWindowsPath
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import Field, TypeAdapter, field_validator, model_validator

from reels_to_text.agent import ToolTrace
from reels_to_text.agent_tools import EvidenceMode, RunResources, ToolName
from reels_to_text.bundles import RunManifest, SpeechMetadata, SubtitleMetadata
from reels_to_text.frames import FrameSamplingSettings
from reels_to_text.media import MediaStageError
from reels_to_text.models import Contract, EvidenceBundle, SourceIdentity, Text
from reels_to_text.profiles import ExtractionProfile
from reels_to_text.speech import TranscriptionSettings
from reels_to_text.zakira import STAGED_VIDEO, VisualProvenance, ZakiraBinding

StageStatus = Literal[
    "not_run",
    "running",
    "absent",
    "unsupported",
    "empty",
    "collected",
    "no_audio",
    "no_speech",
    "transcribed",
    "failed",
    "cancelled",
]


class StageRecord(Contract):
    status: StageStatus = "not_run"
    elapsed_seconds: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class CollectionStages(Contract):
    extract_subtitles: StageRecord = Field(default_factory=StageRecord)
    speech_to_text: StageRecord = Field(default_factory=StageRecord)
    read_description: StageRecord = Field(default_factory=StageRecord)
    sample_frames: StageRecord = Field(default_factory=StageRecord)


class OwnedMedia(Contract):
    kind: Literal["audio", "video"]
    path: Text

    @field_validator("path")
    @classmethod
    def check_target(cls, value: str) -> str:
        path = PureWindowsPath(value)
        if (
            path.drive
            or path.root
            or not (len(path.parts) == 2 or value.replace("\\", "/") == STAGED_VIDEO)
            or path.parts[0] != "temporary-media"
            or ":" in path.name
            or path.name.endswith((" ", "."))
            or path.suffix.lower()
            not in {
                ".wav",
                ".mp3",
                ".m4a",
                ".flac",
                ".aac",
                ".ogg",
                ".opus",
                ".aiff",
                ".mp4",
                ".mkv",
                ".webm",
                ".mov",
                ".avi",
                ".m4v",
                ".ts",
            }
        ):
            raise ValueError("Owned media must be an authorized relative temporary-media target.")
        return value


class Omission(Contract):
    tool: ToolName
    reason: Literal[
        "text_scope", "optional_not_requested", "input_omitted", "required_not_collected"
    ]


class UsageSummary(Contract):
    admitted_requests: int = Field(default=0, ge=0)
    submitted_requests: int | None = Field(default=None, ge=0)
    inference_rounds: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    provider_units: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class AgentRunConfiguration(Contract):
    model: Text
    evidence_mode: EvidenceMode
    max_tool_invocations: int = Field(ge=1, le=1000)
    max_interpretation_calls: int = Field(ge=1, le=1)
    run_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    media_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    transcription_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    interpretation_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_tool_reply_bytes: int = Field(ge=1024, le=65536)
    evidence_matching: bool
    speech: TranscriptionSettings
    frames: FrameSamplingSettings
    profile: ExtractionProfile


class AgentRunRecord(Contract):
    sidecar_version: Literal[1] = 1
    resources: RunResources
    binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration: AgentRunConfiguration
    state: Literal["gathering", "interpreting", "succeeded", "failed", "cancelled"]
    termination_reason: Literal["succeeded", "failed", "cancelled"] | None = None
    stages: CollectionStages
    effective_scope: EvidenceMode
    visual_analysis: Literal["not_collected", "sampled"]
    omissions: list[Omission]
    limitations: list[Text]
    bundle: EvidenceBundle
    speech: SpeechMetadata | None = None
    embedded_subtitles: SubtitleMetadata | None = None
    supplied_subtitles: SubtitleMetadata | None = None
    protected_inputs: list[SourceIdentity]
    owned_media: list[OwnedMedia]
    invocation_count: int = Field(ge=0)
    trace: list[ToolTrace]
    controller_usage: UsageSummary
    interpreter_usage: UsageSummary

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        sampled = any(item.kind == "frame" for item in self.bundle.evidence)
        if sampled != (self.visual_analysis == "sampled"):
            raise ValueError("Visual analysis must describe actual retained frames.")
        if self.effective_scope != self.configuration.evidence_mode:
            raise ValueError("Effective scope must remain run-bound.")
        if sampled and self.effective_scope == "text-supported":
            raise ValueError("Text-supported checkpoints cannot contain frames.")
        return self


class AgentRunConfigurationV2(AgentRunConfiguration):
    zakira: ZakiraBinding | None = None


class AgentRunRecordV2(AgentRunRecord):
    sidecar_version: Literal[2] = 2
    configuration: AgentRunConfigurationV2
    visual_frames: VisualProvenance | None = None
    cleanup_errors: list[Text] = Field(default_factory=list)
    operational_errors: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_visual_provenance(self) -> Self:
        backend = self.configuration.zakira
        if (backend is not None) != (self.effective_scope == "multimodal"):
            raise ValueError("Version 2 multimodal state requires a preflighted visual backend.")
        if (self.visual_frames is not None) != (self.visual_analysis == "sampled"):
            raise ValueError("Version 2 sampled frames require original visual provenance.")
        if self.visual_frames is not None:
            provenance = self.visual_frames
            frames = {item.id: item for item in self.bundle.evidence if item.kind == "frame"}
            mapped = {item.application_id for item in provenance.mappings}
            owned = {item.path.replace("\\", "/") for item in self.owned_media}
            if (
                provenance.backend != backend
                or mapped != frames.keys()
                or provenance.staged_path not in owned
                or provenance.source.sha256 != self.bundle.source.sha256
                or provenance.source.path != self.bundle.source.path
                or any(
                    item.timestamp_seconds != frames[item.application_id].timestamp_seconds
                    for item in provenance.mappings
                )
            ):
                raise ValueError(
                    "Visual provenance must match the bound source, frames, and ownership."
                )
        return self


VersionedAgentRun = Annotated[
    AgentRunRecord | AgentRunRecordV2, Field(discriminator="sidecar_version")
]
_STATE = TypeAdapter(VersionedAgentRun)


def write_agent_state(run: Path, record: AgentRunRecord | AgentRunRecordV2) -> None:
    pending = run / f"agent-run.{uuid4().hex}.pending.json"
    target = run / "agent-run.json"
    try:
        if target.is_symlink() or (target.exists() and target.resolve().parent != run.resolve()):
            raise ValueError("Agent checkpoint must remain inside its run.")
        with pending.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(record.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(target)
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "storage", "Cannot commit agent checkpoint; the previous checkpoint is preserved."
        ) from error


def load_agent_state(run_directory: str | Path) -> AgentRunRecord | AgentRunRecordV2:
    try:
        run = Path(run_directory).resolve(strict=True)
        path = run / "agent-run.json"
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or path.resolve(strict=True).parent != run
        ):
            raise ValueError("Agent checkpoint must remain inside its run.")
        return _STATE.validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "storage", "Cannot load a valid versioned agent checkpoint."
        ) from error


def recovery_agent_state(
    run: Path, manifest: RunManifest
) -> AgentRunRecord | AgentRunRecordV2 | None:
    """Validate optional agent metadata before any recovery interpretation request."""
    try:
        (run / "agent-run.json").lstat()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise MediaStageError("storage", "Cannot inspect retained agent checkpoint.") from error
    record = load_agent_state(run)
    required = [manifest.bundle.source]
    required.extend(
        item.source for item in manifest.bundle.evidence if item.kind == "post_description"
    )
    if record.supplied_subtitles is not None and record.supplied_subtitles.source is not None:
        required.append(record.supplied_subtitles.source)
    if (
        record.bundle != manifest.bundle
        or any(item not in record.protected_inputs for item in required)
        or (
            record.resources.subtitles_supplied
            and (record.supplied_subtitles is None or record.supplied_subtitles.source is None)
        )
    ):
        raise MediaStageError("storage", "Agent checkpoint does not match the retained bundle.")
    return record
