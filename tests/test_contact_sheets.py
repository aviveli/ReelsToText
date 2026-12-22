import hashlib
import io

import pytest
from PIL import Image, ImageChops

from reels_to_text.contact_sheets import ImageLimits, PreparationError, build_contact_sheets
from reels_to_text.models import FrameEvidence


@pytest.fixture
def selected_frames(tmp_path):
    root = tmp_path / "retained frames"
    root.mkdir()
    frames = []
    for index in range(40):
        relative = f"frame-{index:03d}.png"
        Image.new("RGB", (800, 600), (index * 5, 80, 120)).save(root / relative)
        frames.append(
            FrameEvidence(
                id=f"frame-{index:03d}",
                kind="frame",
                timestamp_seconds=index * 4.1234567,
                path=relative,
            )
        )
    return root, frames


@pytest.mark.parametrize("max_images", [1, 5, 10])
def test_all_40_frames_are_labeled_mapped_and_originals_unchanged(selected_frames, max_images):
    root, frames = selected_frames
    before = {path: hashlib.sha256(path.read_bytes()).digest() for path in root.iterdir()}
    sheets = build_contact_sheets(
        frames, root, ImageLimits(max_images=max_images, max_bytes_per_image=3_145_728)
    )
    assert 0 < len(sheets) <= max_images
    refs = [ref for sheet in sheets for ref in sheet.frame_refs]
    assert [(ref.evidence_id, ref.timestamp_seconds) for ref in refs] == [
        (frame.id, frame.timestamp_seconds) for frame in frames
    ]
    for sheet in sheets:
        assert len(sheet.content) <= 3_145_728
        image = Image.open(io.BytesIO(sheet.content))
        assert image.format == "JPEG"
        # The first label is drawn on the formerly white top strip.
        strip = image.crop((0, 0, 640, 48))
        assert ImageChops.difference(strip, Image.new("RGB", strip.size, "white")).getbbox()
        columns = image.width // 640
        for tile, ref in enumerate(sheet.frame_refs):
            pixel = image.getpixel(((tile % columns) * 640 + 320, (tile // columns) * 480 + 264))
            frame_index = int(ref.evidence_id.removeprefix("frame-"))
            assert all(
                abs(actual - expected) < 6
                for actual, expected in zip(pixel, (frame_index * 5, 80, 120), strict=True)
            )
    assert before == {path: hashlib.sha256(path.read_bytes()).digest() for path in root.iterdir()}


def test_too_small_byte_limit_fails_without_omitting_frames(selected_frames):
    root, frames = selected_frames
    with pytest.raises(PreparationError, match="cannot fit"):
        build_contact_sheets(frames, root, ImageLimits(max_images=5, max_bytes_per_image=1))


@pytest.mark.parametrize("problem", ["missing", "corrupt", "outside", "long_label", "duplicates"])
def test_unusable_selected_frame_is_an_explicit_failure(selected_frames, problem):
    root, frames = selected_frames
    if problem == "missing":
        (root / frames[-1].path).unlink()
    elif problem == "corrupt":
        (root / frames[-1].path).write_bytes(b"not an image")
    elif problem == "outside":
        root = root / "not-the-frame-root"
        root.mkdir()
    elif problem == "long_label":
        frames[-1] = frames[-1].model_copy(update={"id": "frame-" + "x" * 100})
    else:
        frames[-1] = frames[0]
    with pytest.raises(PreparationError):
        build_contact_sheets(frames, root, ImageLimits(max_images=5, max_bytes_per_image=3_145_728))


def test_no_visual_evidence_requires_no_images(tmp_path):
    assert (
        build_contact_sheets([], tmp_path, ImageLimits(max_images=1, max_bytes_per_image=1)) == []
    )


def test_targeted_name_lookup_gives_portrait_frames_more_tile_area(tmp_path):
    frames = []
    for index in range(3):
        relative = f"portrait-{index}.png"
        Image.new("RGB", (720, 1280), "green").save(tmp_path / relative)
        frames.append(
            FrameEvidence(
                id=f"portrait-{index}",
                kind="frame",
                timestamp_seconds=index,
                path=relative,
            )
        )
    limits = ImageLimits(max_images=1, max_bytes_per_image=3_145_728)
    (standard,) = build_contact_sheets(frames, tmp_path, limits)
    (prioritized,) = build_contact_sheets(frames, tmp_path, limits, prioritize_text=True)

    assert prioritized.frame_refs == standard.frame_refs
    with (
        Image.open(io.BytesIO(prioritized.content)) as large,
        Image.open(io.BytesIO(standard.content)) as small,
    ):
        assert large.width < small.width
        assert large.height > small.height


def test_each_tile_label_identifies_its_original_frame_and_time(selected_frames, monkeypatch):
    from PIL import ImageDraw

    labels = []
    original_text = ImageDraw.ImageDraw.text

    def capture(self, xy, text, *args, **kwargs):
        labels.append(text)
        return original_text(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", capture)
    root, frames = selected_frames
    build_contact_sheets(frames, root, ImageLimits(max_images=5, max_bytes_per_image=3_145_728))
    assert len(labels) == 40
    for label, frame in zip(labels, frames, strict=True):
        identifier, seconds = label.split(" | ")
        assert identifier == frame.id
        assert float(seconds.removesuffix("s")) == pytest.approx(
            frame.timestamp_seconds, abs=0.000001
        )
