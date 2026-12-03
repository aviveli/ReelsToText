import shutil

import pytest

from reels_to_text.media import MediaTools


@pytest.fixture(scope="session")
def real_tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Real-media checks require ffmpeg and ffprobe on PATH.")
    return MediaTools(ffmpeg=ffmpeg, ffprobe=ffprobe)
