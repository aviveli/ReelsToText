"""Versioned contracts for retained evidence and extracted recommendations."""

from collections.abc import Iterator
from pathlib import PureWindowsPath
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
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
SchemaVersion = Annotated[int, Field(ge=1, le=2)]
ResultSchemaVersion = Annotated[int, Field(ge=1, le=3)]
EvidenceScope = Literal["targeted", "text-only", "multimodal", "text-supported"]
DescriptionOrigin = Literal["user_supplied", "soclip"]
VisualLookupStatus = Literal[
    "not_applicable", "not_searched", "in_progress", "match", "no_match", "failed", "limited"
]
TARGETED_CUE_LIMIT = 8
TARGETED_DETAIL_LIMIT = 4
TARGETED_SAMPLES_PER_NAME = 9
TARGETED_WINDOW_CAPTURE_LIMIT = TARGETED_CUE_LIMIT * TARGETED_SAMPLES_PER_NAME
TARGETED_LABEL_SCAN_LIMIT = 120
TARGETED_CAPTURE_LIMIT = TARGETED_WINDOW_CAPTURE_LIMIT + TARGETED_LABEL_SCAN_LIMIT
TARGETED_FRAME_LIMIT = 40


def _check_description_text(value: str) -> str:
    if not value.strip():
        raise ValueError("Post-description text must not be blank.")
    return value


DescriptionText = Annotated[str, Field(min_length=1), AfterValidator(_check_description_text)]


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


class PostDescriptionEvidence(Contract):
    id: Text
    kind: Literal["post_description"]
    text: DescriptionText
    source: SourceIdentity
    origin: DescriptionOrigin = "user_supplied"


Evidence = Annotated[
    TextEvidence | FrameEvidence | PostDescriptionEvidence, Field(discriminator="kind")
]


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
            if isinstance(item, PostDescriptionEvidence):
                if self.schema_version == 1:
                    raise ValueError("Version-1 bundles cannot contain post-description evidence.")
                continue
            end = item.timestamp_seconds if isinstance(item, FrameEvidence) else item.end_seconds
            if end > self.duration_seconds:
                raise ValueError(f"Evidence {item.id} exceeds the video duration.")
        return self


class EvidenceReference(Contract):
    """A timed video citation, retaining the version-1 wire format."""

    evidence_id: Text
    timestamp_seconds: Timestamp


class UntimedEvidenceReference(Contract):
    evidence_id: Text


Citation = EvidenceReference | UntimedEvidenceReference
References = Annotated[list[Citation], Field(min_length=1)]


class RecommendationDetail(Contract):
    label_he: Text
    value: Text
    evidence_refs: References
    attribution: Literal["creator_claim"] = "creator_claim"


class RecommendationCaution(Contract):
    description_he: Text
    evidence_refs: References


class Recommendation(Contract):
    name: Text | None
    title_he: Text | None = None
    is_general: bool = False
    category: Text
    description_he: Text
    evidence_refs: References
    details: list[RecommendationDetail] = Field(default_factory=list)
    uncertainty_notes: list[Text] = Field(default_factory=list)
    reader_icon: (
        Literal[
            "waterfall",
            "mountain",
            "nature",
            "old_town",
            "nightlife",
            "water_park",
            "soup",
            "food",
            "coffee",
            "shopping",
            "hotel",
            "transport",
            "landmark",
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def check_unnamed_uncertainty(self) -> Self:
        if self.is_general:
            if self.name is not None or self.title_he is None:
                raise ValueError("A general recommendation needs a title, not a proper name.")
            return self
        if self.name is None and not self.uncertainty_notes:
            raise ValueError("An unnamed recommendation must explain its uncertainty.")
        return self


class BilingualName(Contract):
    hebrew: Text
    english: Text


class ExtractionResult(Contract):
    schema_version: ResultSchemaVersion
    recommendations: list[Recommendation]
    summary_he: Text | None = None
    summary_evidence_refs: References | None = None
    cautions: list[RecommendationCaution] = Field(default_factory=list)
    bilingual_names: list[BilingualName] = Field(default_factory=list)

    def iter_references(self) -> Iterator[Citation]:
        if self.summary_evidence_refs is not None:
            yield from self.summary_evidence_refs
        for recommendation in self.recommendations:
            yield from recommendation.evidence_refs
            for detail in recommendation.details:
                yield from detail.evidence_refs
        for caution in self.cautions:
            yield from caution.evidence_refs

    @model_validator(mode="after")
    def check_versioned_citations(self) -> Self:
        if self.schema_version < 3 and (
            self.summary_he is not None or self.summary_evidence_refs is not None or self.cautions
        ):
            raise ValueError("Summary and cautions require version-3 results.")
        if self.schema_version == 3 and (
            self.summary_he is None or self.summary_evidence_refs is None
        ):
            raise ValueError("Version-3 results require a cited Hebrew summary.")
        if self.schema_version == 1 and any(
            isinstance(ref, UntimedEvidenceReference) for ref in self.iter_references()
        ):
            raise ValueError("Version-1 results require timed citations.")
        return self
