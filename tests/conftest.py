import shutil

import pytest

from reels_to_text.media import MediaTools


@pytest.fixture(scope="session")
def real_tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Real-media checks require ffmpeg and ffprobe on PATH.")
    return MediaTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


@pytest.fixture
def fake_zakira_binding(tmp_path):
    import hashlib

    from reels_to_text.workspace import source_identity
    from reels_to_text.zakira import (
        ExecutableIdentity,
        ZakiraBinding,
        ZakiraSettings,
        _config_text,
    )

    paths = {}
    for name in ("executable", "ffmpeg", "ffprobe", "payload"):
        path = tmp_path / f"synthetic-{name}"
        path.write_bytes(f"synthetic {name}".encode())
        paths[name] = path
    settings = ZakiraSettings(
        **{key: str(paths[key]) for key in ("executable", "ffmpeg", "ffprobe")}
    )
    return ZakiraBinding(
        settings=settings,
        **{
            key: ExecutableIdentity(
                path=str(paths[key]),
                sha256=source_identity(paths[key]).sha256,
                version="0.17.2" if key == "executable" else "8.0.1",
            )
            for key in ("executable", "ffmpeg", "ffprobe")
        },
        managed_payload=source_identity(paths["payload"]),
        configuration_sha256=hashlib.sha256(_config_text(settings).encode()).hexdigest(),
        policy_sha256=hashlib.sha256(settings.model_dump_json().encode()).hexdigest(),
    )


@pytest.fixture
def fake_visual_provenance():
    from reels_to_text.zakira import FrameMapping, VisualProvenance

    def create(bound, frames):
        return VisualProvenance(
            backend=bound.zakira,
            source=bound.source.model_copy(update={"url": None}),
            staged_source=bound.source.model_copy(update={"url": None}),
            original_artifacts=["zakira/runs/scenes/frame-capture.json"],
            mappings=[
                FrameMapping(
                    application_id=frame.id,
                    external_id=f"synthetic-{index}",
                    role="first" if index == 0 else "last",
                    decoded_index=index,
                    timestamp_seconds=frame.timestamp_seconds,
                    path=frame.path,
                )
                for index, frame in enumerate(frames)
            ],
            warnings=[],
            elapsed_seconds=0.1,
        )

    return create


@pytest.fixture
def assert_owned_processes_stopped():
    import subprocess
    import sys

    def check(pids):
        for pid in pids:
            if sys.platform == "win32":
                import ctypes
                from ctypes import wintypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.GetExitCodeProcess.argtypes = [
                    wintypes.HANDLE,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x1000, False, pid)
                if handle:
                    try:
                        status = wintypes.DWORD()
                        assert kernel.GetExitCodeProcess(handle, ctypes.byref(status))
                        assert status.value != 259, f"Owned process {pid} is still running."
                    finally:
                        kernel.CloseHandle(handle)
                else:
                    assert ctypes.get_last_error() == 87
            else:
                status = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "stat="],
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
                assert not status or status.startswith("Z"), (
                    f"Owned process {pid} is still running."
                )

    return check
