"""Versioned contracts for retained evidence and extracted recommendations."""

from pathlib import PureWindowsPath
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Timestamp = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Duration = Annotated[float, Field(gt=0, le=180, allow_inf_nan=False)]
SchemaVersion = Annotated[int, Field(ge=1, le=1)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SourceIdentity(Contract):
    path: Text
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    url: Text | None = None


class TextEvidence(Contract):
    id: Text
    kind: Literal["speech", "embedded_subtitle", "supplied_subtitle"]
    start_seconds: Timestamp
    end_seconds: Timestamp
    text: Text

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.end_seconds < self.start_seconds:
            raise ValueError("Text evidence ends before it starts.")
        return self


class FrameEvidence(Contract):
    id: Text
    kind: Literal["frame"]
    timestamp_seconds: Timestamp
    path: Text

    @field_validator("path")
    @classmethod
    def check_relative_path(cls, value: str) -> str:
        path = PureWindowsPath(value)
        if path.drive or path.root or ".." in path.parts or not path.parts:
            raise ValueError("Frame paths must stay relative to the evidence bundle.")
        return value


Evidence = Annotated[TextEvidence | FrameEvidence, Field(discriminator="kind")]


class EvidenceBundle(Contract):
    schema_version: SchemaVersion
    source: SourceIdentity
    duration_seconds: Duration
    evidence: list[Evidence]

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        seen: set[str] = set()
        for item in self.evidence:
            if item.id in seen:
                raise ValueError(f"Duplicate evidence identifier: {item.id}")
            seen.add(item.id)
            end = item.timestamp_seconds if isinstance(item, FrameEvidence) else item.end_seconds
            if end > self.duration_seconds:
                raise ValueError(f"Evidence {item.id} exceeds the video duration.")
        return self


class EvidenceReference(Contract):
    evidence_id: Text
    timestamp_seconds: Timestamp


References = Annotated[list[EvidenceReference], Field(min_length=1)]


class RecommendationDetail(Contract):
    label_he: Text
    value: Text
    evidence_refs: References
    attribution: Literal["creator_claim"] = "creator_claim"


class Recommendation(Contract):
    name: Text | None
    category: Text
    description_he: Text
    evidence_refs: References
    details: list[RecommendationDetail] = Field(default_factory=list)
    uncertainty_notes: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_unnamed_uncertainty(self) -> Self:
        if self.name is None and not self.uncertainty_notes:
            raise ValueError("An unnamed recommendation must explain its uncertainty.")
        return self


class ExtractionResult(Contract):
    schema_version: SchemaVersion
    recommendations: list[Recommendation]
