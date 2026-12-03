"""Editable category profiles, separate from invariant interpretation rules."""

import json
from importlib.resources import files
from pathlib import Path

from pydantic import Field, ValidationError

from reels_to_text.interpretation import InterpretationError
from reels_to_text.models import Contract, Text


class ProfileError(InterpretationError):
    """A selected extraction profile could not be loaded or used."""


class ExtractionProfile(Contract):
    name: Text
    categories: list[Text] = Field(min_length=1)
    instructions: Text

    def to_instructions(self) -> str:
        return (
            f"Profile: {self.name}\n"
            f"Choose recommendation categories from: {json.dumps(self.categories)}\n"
            f"Category guidance:\n{self.instructions}"
        )


def load_profile(selection: str | Path = "travel") -> ExtractionProfile:
    """Load a bundled name or an explicit local JSON file; never fall back on failure."""
    try:
        if isinstance(selection, str) and selection in {"travel", "restaurants"}:
            raw = (
                files("reels_to_text")
                .joinpath(f"{selection}.profile.json")
                .read_text(encoding="utf-8-sig")
            )
        else:
            raw = Path(selection).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, ValueError) as error:
        raise ProfileError(
            f"Cannot read extraction profile {selection!s}; select travel, restaurants, "
            "or a readable local UTF-8 JSON file."
        ) from error
    try:
        return ExtractionProfile.model_validate_json(raw)
    except ValidationError as error:
        problems = error.errors(include_input=False, include_context=False, include_url=False)
        raise ProfileError(f"Extraction profile validation failed: {problems}") from error
