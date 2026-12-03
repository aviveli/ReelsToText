"""Bounded visual request preparation, preserving original frame evidence."""

import io
import math
import warnings
from pathlib import Path, PureWindowsPath

from pydantic import Field

from reels_to_text.interpretation import ContactSheet, InterpretationError
from reels_to_text.models import Contract, EvidenceReference, FrameEvidence


class PreparationError(InterpretationError):
    """All intended evidence could not be prepared for one request."""


class ImageLimits(Contract):
    max_images: int = Field(gt=0)
    max_bytes_per_image: int = Field(gt=0)


def build_contact_sheets(
    frames: list[FrameEvidence], frame_root: Path, limits: ImageLimits
) -> list[ContactSheet]:
    """Represent every frame once; fail rather than drop frames or shrink indefinitely."""
    try:
        from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError
    except ImportError as error:
        raise PreparationError("Install the project's copilot extra to prepare images.") from error

    if not frames:
        return []
    if len(frames) > 40:
        raise PreparationError("Contact-sheet preparation supports at most 40 selected frames.")
    if len({frame.id for frame in frames}) != len(frames):
        raise PreparationError("Selected frame identifiers must be unique.")
    # Eight 640x480 cells per sheet at the observed five-image/40-frame boundary.
    per_sheet = math.ceil(len(frames) / min(len(frames), limits.max_images))
    columns = min(3, math.ceil(math.sqrt(per_sheet)))
    rows = math.ceil(per_sheet / columns)
    cell_width, cell_height, label_height = 640, 480, 48
    font = ImageFont.load_default(size=20)
    sheets: list[ContactSheet] = []
    try:
        root = frame_root.resolve(strict=True)
        for offset in range(0, len(frames), per_sheet):
            group = frames[offset : offset + per_sheet]
            canvas = Image.new("RGB", (columns * cell_width, rows * cell_height), "white")
            draw = ImageDraw.Draw(canvas)
            for tile, frame in enumerate(group):
                path = (root / Path(*PureWindowsPath(frame.path).parts)).resolve(strict=True)
                if not path.is_relative_to(root) or not path.is_file():
                    raise PreparationError("A selected frame is outside its retained bundle.")
                label = f"{frame.id} | {frame.timestamp_seconds:.6f}s"
                if not frame.id.isascii() or not frame.id.isprintable():
                    raise PreparationError("Contact-sheet frame labels must be printable ASCII.")
                if draw.textbbox((0, 0), label, font=font)[2] > cell_width - 16:
                    raise PreparationError("A frame identifier cannot fit its contact-sheet label.")
                x, y = (tile % columns) * cell_width, (tile // columns) * cell_height
                draw.text((x + 8, y + 12), label, fill="black", font=font)
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(path) as original:
                        if original.format not in {"JPEG", "PNG"}:
                            raise PreparationError("Selected frames must be JPEG or PNG images.")
                        image = original.convert("RGB")
                        image.thumbnail((cell_width, cell_height - label_height))
                canvas.paste(
                    image,
                    (x + (cell_width - image.width) // 2, y + label_height),
                )
            content = b""
            for quality in (90, 75, 60):
                encoded = io.BytesIO()
                canvas.save(encoded, format="JPEG", quality=quality, optimize=True)
                content = encoded.getvalue()
                if len(content) <= limits.max_bytes_per_image:
                    break
            else:
                raise PreparationError(
                    "All selected frames cannot fit the advertised image byte limit "
                    "at the supported contact-sheet size/quality; no request was sent."
                )
            sheets.append(
                ContactSheet(
                    content=content,
                    media_type="image/jpeg",
                    frame_refs=[
                        EvidenceReference(
                            evidence_id=frame.id, timestamp_seconds=frame.timestamp_seconds
                        )
                        for frame in group
                    ],
                )
            )
    except PreparationError:
        raise
    except (
        OSError,
        ValueError,
        RuntimeError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise PreparationError("Cannot decode all retained frames into contact sheets.") from error
    return sheets
