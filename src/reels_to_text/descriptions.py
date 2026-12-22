"""Bounded local post-description collection, without acquisition or interpretation."""

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from reels_to_text.media import MediaStageError
from reels_to_text.models import (
    Contract,
    DescriptionOrigin,
    PostDescriptionEvidence,
    SourceIdentity,
)

MAX_DESCRIPTION_BYTES = 64 * 1024


class DescriptionCollection(Contract):
    status: Literal["absent", "collected"]
    evidence: list[PostDescriptionEvidence] = Field(default_factory=list, max_length=1)


def collect_description(
    source: str | Path | None = None,
    *,
    source_url: str | None = None,
    origin: DescriptionOrigin = "user_supplied",
) -> DescriptionCollection:
    """Associate supplied text with the video by caller choice, not live-post verification."""
    if source is None:
        return DescriptionCollection(status="absent")
    try:
        path = Path(source).resolve(strict=True)
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "description", f"Cannot resolve supplied description {source}: {error}"
        ) from error
    try:
        if not path.is_file():
            raise MediaStageError("description", f"Description is not a regular file: {path}")
        with path.open("rb") as stream:
            raw = stream.read(MAX_DESCRIPTION_BYTES + 1)
    except OSError as error:
        raise MediaStageError(
            "description", f"Cannot read supplied description {source}: {error}"
        ) from error
    if len(raw) > MAX_DESCRIPTION_BYTES:
        raise MediaStageError(
            "description", "Description exceeds the 64-KiB input limit; not truncated."
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise MediaStageError(
            "description", "Supplied description is not valid UTF-8 (an optional BOM is allowed)."
        ) from error
    if not text.strip():
        raise MediaStageError("description", "Supplied description is empty or whitespace-only.")
    try:
        evidence = PostDescriptionEvidence(
            id="description-001",
            kind="post_description",
            text=text,
            source=SourceIdentity(
                path=str(path), sha256=hashlib.sha256(raw).hexdigest(), url=source_url
            ),
            origin=origin,
        )
    except ValidationError as error:
        raise MediaStageError(
            "description", "Supplied description provenance is invalid."
        ) from error
    return DescriptionCollection(status="collected", evidence=[evidence])
