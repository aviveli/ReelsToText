"""Shared local collection workspace and immutable source identities."""

import hashlib
import tempfile
from pathlib import Path

from pydantic import ValidationError

from reels_to_text.media import MediaStageError
from reels_to_text.models import SourceIdentity


def new_run(output_directory: str | Path) -> Path:
    try:
        parent = Path(output_directory).resolve()
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError("storage", f"Cannot create unique run directory: {error}") from error


def source_identity(path: Path, url: str | None = None) -> SourceIdentity:
    try:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return SourceIdentity(path=str(path), sha256=digest, url=url)
    except (OSError, ValidationError) as error:
        raise MediaStageError("input", f"Cannot record source identity: {error}") from error
