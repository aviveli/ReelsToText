"""Per-attempt provenance and durable result/reply publication."""

import os
import tempfile
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from reels_to_text.final_reply import (
    FINAL_REPLY_FILENAME,
    FINAL_REPLY_HTML_FILENAME,
    render_final_reply,
    render_final_reply_html,
)
from reels_to_text.frames import TargetedFrameMapping
from reels_to_text.interpretation import InterpretationError, TargetedVisualGap
from reels_to_text.models import (
    TARGETED_CUE_LIMIT,
    TARGETED_FRAME_LIMIT,
    Contract,
    EvidenceScope,
    FrameEvidence,
    Text,
    VisualLookupStatus,
)
from reels_to_text.ocr import TargetedOcrRecord
from reels_to_text.profiles import ExtractionProfile
from reels_to_text.rendering import RecommendationReply

FailureStage = Literal[
    "preparation", "interpretation", "validation", "formatting", "storage", "cancelled"
]


class AttemptStorageError(InterpretationError):
    """Attempt storage failed; no durable success is being returned."""


class AttemptRecord(Contract):
    attempt_version: int = Field(default=1, ge=1, le=1)
    status: Literal["pending", "unvalidated", "succeeded", "failed"] = "pending"
    model: Text
    profile: ExtractionProfile | None
    profile_instructions: Text
    system_instructions: Text
    evidence_mode: EvidenceScope | None = None
    visual_lookup_status: VisualLookupStatus = "not_applicable"
    failure_stage: FailureStage | None = None
    failure_type: Text | None = None

    @model_validator(mode="after")
    def check_failure(self) -> Self:
        if self.status == "failed":
            if self.failure_stage is None or self.failure_type is None:
                raise ValueError("A failed attempt requires a failure stage and type.")
        elif self.failure_stage is not None or self.failure_type is not None:
            raise ValueError("Only failed attempts can have failure diagnostics.")
        return self


class TargetedLookupRecord(Contract):
    status: VisualLookupStatus
    candidates: list[TargetedVisualGap] = Field(default_factory=list, max_length=TARGETED_CUE_LIMIT)
    rejected_candidate_count: int = Field(default=0, ge=0)
    rejected_resolution_ids: list[Text] = Field(default_factory=list, max_length=TARGETED_CUE_LIMIT)
    ocr: TargetedOcrRecord | None = None
    submitted_frame_ids: list[Text] = Field(default_factory=list, max_length=TARGETED_FRAME_LIMIT)
    frames: list[FrameEvidence] = Field(default_factory=list, max_length=TARGETED_FRAME_LIMIT)
    mappings: list[TargetedFrameMapping] = Field(
        default_factory=list, max_length=TARGETED_FRAME_LIMIT
    )
    failure_reason: Text | None = None


class SavedRecommendationReply(RecommendationReply):
    attempt_directory: Path
    final_reply_md: Text
    final_reply_html: Text
    cleanup_errors: list[str] = Field(default_factory=list)
    operational_errors: list[str] = Field(default_factory=list)


def _write_atomic(directory: Path, filename: str, content: bytes) -> None:
    with tempfile.NamedTemporaryFile(
        mode="wb", prefix=f".{filename}.", suffix=".pending", dir=directory, delete=False
    ) as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    Path(stream.name).replace(directory / filename)


class InterpretationAttempt:
    def __init__(self, directory: Path, record: AttemptRecord):
        self.directory = directory
        self.record = record

    @classmethod
    def create(
        cls,
        output_directory: Path,
        *,
        model: str,
        profile: ExtractionProfile | None,
        profile_instructions: str,
        system_instructions: str,
        evidence_mode: EvidenceScope | None = None,
        visual_lookup_status: VisualLookupStatus = "not_applicable",
    ) -> Self:
        record = AttemptRecord(
            model=model,
            profile=profile.model_copy(deep=True) if profile is not None else None,
            profile_instructions=profile_instructions,
            system_instructions=system_instructions,
            evidence_mode=evidence_mode,
            visual_lookup_status=visual_lookup_status,
        )
        try:
            parent = output_directory.resolve()
            parent.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix="attempt-", dir=parent))
        except (OSError, ValueError, RuntimeError) as error:
            raise AttemptStorageError(
                f"Cannot create an interpretation attempt under {output_directory}."
            ) from error
        attempt = cls(directory, record)
        attempt._save_record(record)
        return attempt

    def _save_record(self, record: AttemptRecord) -> None:
        try:
            _write_atomic(
                self.directory, "attempt.json", record.model_dump_json(indent=2).encode("utf-8")
            )
        except OSError as error:
            raise AttemptStorageError(
                f"Cannot commit attempt status; no success was reported. "
                f"Partial attempt remains at {self.directory}."
            ) from error
        self.record = record

    def received_response(self) -> None:
        if self.record.status != "pending":
            raise AttemptStorageError(f"Attempt is not pending at {self.directory}.")
        self._save_record(self.record.model_copy(update={"status": "unvalidated"}))

    def set_visual_lookup_status(self, status: VisualLookupStatus) -> None:
        if self.record.status != "unvalidated" or self.record.evidence_mode != "targeted":
            raise AttemptStorageError(
                f"Visual lookup status cannot be changed for this attempt at {self.directory}."
            )
        self._save_record(self.record.model_copy(update={"visual_lookup_status": status}))

    def record_targeted_lookup(self, lookup: TargetedLookupRecord) -> None:
        if self.record.status != "unvalidated" or self.record.evidence_mode != "targeted":
            raise AttemptStorageError(
                f"Targeted lookup cannot be recorded for this attempt at {self.directory}."
            )
        if lookup.status != self.record.visual_lookup_status:
            raise AttemptStorageError("Targeted lookup status must match attempt metadata.")
        if (self.directory / "targeted-lookup.json").exists():
            raise AttemptStorageError(f"Existing targeted lookup is preserved at {self.directory}.")
        try:
            _write_atomic(
                self.directory,
                "targeted-lookup.json",
                lookup.model_dump_json(indent=2).encode("utf-8"),
            )
        except OSError as error:
            raise AttemptStorageError(
                f"Cannot retain targeted lookup; partial attempt remains at {self.directory}."
            ) from error

    def fail(self, stage: FailureStage, error: BaseException) -> None:
        if self.record.status in {"succeeded", "failed"}:
            raise AttemptStorageError(f"Completed attempt is preserved at {self.directory}.")
        self._save_record(
            self.record.model_copy(
                update={
                    "status": "failed",
                    "failure_stage": stage,
                    "failure_type": type(error).__name__,
                }
            )
        )

    def complete(self, reply: RecommendationReply) -> SavedRecommendationReply:
        if self.record.status != "unvalidated" or any(
            (self.directory / name).exists()
            for name in (
                "result.json",
                "reply.txt",
                FINAL_REPLY_FILENAME,
                FINAL_REPLY_HTML_FILENAME,
            )
        ):
            raise AttemptStorageError(
                f"Existing attempt outputs are preserved at {self.directory}."
            )
        try:
            _write_atomic(
                self.directory,
                "result.json",
                reply.result.model_dump_json(indent=2).encode("utf-8"),
            )
            _write_atomic(self.directory, "reply.txt", reply.reply_he.encode("utf-8"))
        except (OSError, AttemptStorageError) as error:
            self.fail("storage", error)
            raise AttemptStorageError(
                f"Cannot commit result/reply success; partial attempt remains at {self.directory}."
            ) from error
        try:
            final_reply = render_final_reply(reply.result, source_url=reply.source_url)
            final_reply_html = render_final_reply_html(reply.result, source_url=reply.source_url)
        except ValueError as error:
            self.fail("formatting", error)
            raise AttemptStorageError(
                f"Cannot format the saved result; attempt remains at {self.directory}."
            ) from error
        try:
            _write_atomic(self.directory, FINAL_REPLY_FILENAME, final_reply.encode("utf-8"))
            _write_atomic(
                self.directory, FINAL_REPLY_HTML_FILENAME, final_reply_html.encode("utf-8")
            )
            self._save_record(self.record.model_copy(update={"status": "succeeded"}))
        except (OSError, AttemptStorageError) as error:
            self.fail("storage", error)
            raise AttemptStorageError(
                f"Cannot commit result/reply success; partial attempt remains at {self.directory}."
            ) from error
        return SavedRecommendationReply(
            result=reply.result,
            reply_he=reply.reply_he,
            source_url=reply.source_url,
            attempt_directory=self.directory,
            final_reply_md=final_reply,
            final_reply_html=final_reply_html,
        )
