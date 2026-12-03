"""Delete only recorded temporary media, after the caller commits extraction success."""

import stat
from pathlib import Path, PureWindowsPath

from reels_to_text.bundles import RunManifest
from reels_to_text.models import FrameEvidence, PostDescriptionEvidence


def cleanup_media(run: Path, manifest: RunManifest) -> list[str]:
    """Return explicit cleanup errors; never walk a directory or remove retained data."""
    collection = manifest.collection
    if collection is None:
        return []
    paths = [item.path for item in collection.temporary_media]
    # Older manifests recorded owned audio here, before the explicit media registry.
    if collection.speech.temporary_audio_path is not None:
        paths.append(collection.speech.temporary_audio_path)
    if not paths:
        return []
    errors: list[str] = []
    try:
        run = run.resolve(strict=True)
        protected = {Path(manifest.bundle.source.path).resolve()}
        for item in manifest.bundle.evidence:
            if isinstance(item, FrameEvidence):
                protected.add((run / Path(*PureWindowsPath(item.path).parts)).resolve())
            elif isinstance(item, PostDescriptionEvidence):
                protected.add(Path(item.source.path).resolve())
        if collection.supplied_subtitles.source is not None:
            protected.add(Path(collection.supplied_subtitles.source.path).resolve())
    except (OSError, ValueError, RuntimeError) as error:
        return [
            f"Cannot establish protected paths; media remains at {run} ({type(error).__name__})."
        ]
    for relative in dict.fromkeys(paths):
        try:
            parts = PureWindowsPath(relative)
            if (
                parts.drive
                or parts.root
                or ".." in parts.parts
                or len(parts.parts) != 2
                or parts.parts[0] != "temporary-media"
                or ":" in parts.parts[1]
                or parts.parts[1] in {"speech-request.json", "speech-response.json"}
            ):
                raise ValueError("Target is not an explicit temporary media file.")
            path = run / Path(*parts.parts)
            for component in (path.parent, path):
                try:
                    info = component.lstat()
                except FileNotFoundError:
                    break
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                ):
                    raise ValueError("Linked temporary media paths are not cleanup targets.")
            else:
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or path.resolve() in protected
                ):
                    raise ValueError("Protected or nonregular file is not a cleanup target.")
                path.unlink()
        except (OSError, ValueError, RuntimeError) as error:
            errors.append(
                f"Temporary media {relative!r} remains under {run}; "
                f"cleanup refused or failed ({type(error).__name__})."
            )
    return errors
