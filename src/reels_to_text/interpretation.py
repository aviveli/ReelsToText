"""Provider-independent interpretation input and result validation."""

from typing import Literal, Protocol, Self

from pydantic import Field, ValidationError, model_validator

from reels_to_text.models import (
    Contract,
    Duration,
    EvidenceBundle,
    EvidenceReference,
    ExtractionResult,
    Text,
    TextEvidence,
)


class InterpretationError(RuntimeError):
    """Interpretation could not produce a usable result."""


class ResultValidationError(InterpretationError):
    """Model output failed schema or evidence validation."""


class ContactSheet(Contract):
    content: bytes = Field(min_length=1)
    media_type: Literal["image/jpeg", "image/png"]
    frame_refs: list[EvidenceReference] = Field(min_length=1)


class InterpretationRequest(Contract):
    duration_seconds: Duration
    text_evidence: list[TextEvidence]
    contact_sheets: list[ContactSheet]
    profile_instructions: Text

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        seen: set[str] = set()
        for item in self.text_evidence:
            if item.id in seen:
                raise ValueError(f"Duplicate evidence identifier: {item.id}")
            seen.add(item.id)
            if item.end_seconds > self.duration_seconds:
                raise ValueError(f"Evidence {item.id} exceeds the video duration.")
        for sheet in self.contact_sheets:
            for ref in sheet.frame_refs:
                if ref.evidence_id in seen:
                    raise ValueError(f"Duplicate evidence identifier: {ref.evidence_id}")
                seen.add(ref.evidence_id)
                if ref.timestamp_seconds > self.duration_seconds:
                    raise ValueError(f"Frame {ref.evidence_id} exceeds the video duration.")
        return self


class Interpreter(Protocol):
    async def interpret(self, request: InterpretationRequest, /) -> str:
        """Return structured JSON; callers must validate it against the evidence bundle."""
        ...


def validate_result(raw: str, bundle: EvidenceBundle) -> ExtractionResult:
    try:
        result = ExtractionResult.model_validate_json(raw)
    except ValidationError as error:
        problems = error.errors(include_input=False, include_context=False, include_url=False)
        raise ResultValidationError(f"Result schema validation failed: {problems}") from error

    evidence_ids = {item.id for item in bundle.evidence}
    for recommendation in result.recommendations:
        references = [
            *recommendation.evidence_refs,
            *(ref for detail in recommendation.details for ref in detail.evidence_refs),
        ]
        for ref in references:
            if ref.evidence_id not in evidence_ids:
                raise ResultValidationError(f"Unknown evidence identifier: {ref.evidence_id}")
            if ref.timestamp_seconds > bundle.duration_seconds:
                raise ResultValidationError(
                    f"Timestamp for {ref.evidence_id} exceeds the video duration."
                )
    return result
