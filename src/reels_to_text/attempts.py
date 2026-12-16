"""Per-attempt provenance and durable result/reply publication."""

import os
import tempfile
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from reels_to_text.interpretation import InterpretationError
from reels_to_text.models import Contract, Text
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
    evidence_mode: Literal["text-supported", "multimodal"] | None = None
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


class SavedRecommendationReply(RecommendationReply):
    attempt_directory: Path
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
        evidence_mode: Literal["text-supported", "multimodal"] | None = None,
    ) -> Self:
        record = AttemptRecord(
            model=model,
            profile=profile.model_copy(deep=True) if profile is not None else None,
            profile_instructions=profile_instructions,
            system_instructions=system_instructions,
            evidence_mode=evidence_mode,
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
            (self.directory / name).exists() for name in ("result.json", "reply.txt")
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
            self._save_record(self.record.model_copy(update={"status": "succeeded"}))
        except (OSError, AttemptStorageError) as error:
            self.fail("storage", error)
            raise AttemptStorageError(
                f"Cannot commit result/reply success; partial attempt remains at {self.directory}."
            ) from error
        return SavedRecommendationReply(
            result=reply.result, reply_he=reply.reply_he, attempt_directory=self.directory
        )
