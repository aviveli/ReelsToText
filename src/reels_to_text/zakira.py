"""Host-only, local frame execution. No Zakira MCP or provider surface is exposed."""

import hashlib
import json
import math
import os
import re
import signal
import stat
import subprocess
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Literal, Self

from pydantic import Field, model_validator

from reels_to_text.media import MediaStageError, MediaTools, ProbedVideo, decoded_video_timestamps
from reels_to_text.models import Contract, FrameEvidence, SourceIdentity
from reels_to_text.workspace import source_identity

STAGED_VIDEO = "temporary-media/zakira-input/source.mkv"
ARTIFACT_ROOT = "zakira"
ADAPTER_VERSION = "1"
MAX_JSON_BYTES = 1_048_576
MAX_IMAGE_BYTES = 20_000_000
MAX_IMAGE_PIXELS = 40_000_000


class ZakiraSettings(Contract):
    executable: str
    ffmpeg: str
    ffprobe: str
    max_frames: int = Field(default=40, ge=2, le=40)
    max_edge: int = Field(default=1280, ge=2, le=4096)
    scene_threshold: Literal[0.35] = 0.35
    anchors: Literal["first-last-decoded"] = "first-last-decoded"
    grouping: Literal["off"] = "off"
    sharpness: Literal["off"] = "off"
    crop: Literal["off"] = "off"
    jpeg_quality: Literal[90] = 90

    @classmethod
    def project_local(cls, root: Path) -> "ZakiraSettings":
        base = root / ".tools" / "zakira"
        media = base / "media" / "ffmpeg-8.0.1-essentials_build" / "bin"
        return cls(
            executable=str(base / "bin" / "zakira-replay.exe"),
            ffmpeg=str(media / "ffmpeg.exe"),
            ffprobe=str(media / "ffprobe.exe"),
        )


class ExecutableIdentity(Contract):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: str


class ZakiraBinding(Contract):
    adapter_version: Literal["1"] = ADAPTER_VERSION
    artifact_schema: Literal["frame-capture/0.1"] = "frame-capture/0.1"
    settings: ZakiraSettings
    executable: ExecutableIdentity
    ffmpeg: ExecutableIdentity
    ffprobe: ExecutableIdentity
    managed_payload: SourceIdentity
    configuration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FrameMapping(Contract):
    application_id: str
    external_id: str
    role: Literal["scene", "first", "last"]
    decoded_index: int = Field(ge=0)
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    external_timestamp_seconds: float | None = Field(default=None, allow_inf_nan=False)
    requested_timestamp_seconds: float | None = Field(default=None, allow_inf_nan=False)
    path: str


class VisualProvenance(Contract):
    provenance_version: Literal[1] = 1
    backend: ZakiraBinding
    source: SourceIdentity
    staged_source: SourceIdentity
    staged_path: Literal["temporary-media/zakira-input/source.mkv"] = STAGED_VIDEO
    original_artifacts: list[str] = Field(min_length=1, max_length=4)
    mappings: list[FrameMapping] = Field(min_length=1, max_length=42)
    warnings: list[str] = Field(max_length=32)
    elapsed_seconds: float = Field(ge=0, allow_inf_nan=False)


class ZakiraFrameCollection(Contract):
    evidence: list[FrameEvidence] = Field(min_length=1, max_length=40)
    provenance: VisualProvenance

    @model_validator(mode="after")
    def check_mapping(self) -> Self:
        frames = {frame.id: frame for frame in self.evidence}
        mappings = self.provenance.mappings
        if (
            len(frames) != len(self.evidence)
            or {item.application_id for item in mappings} != frames.keys()
            or not {"first", "last"} <= {item.role for item in mappings}
            or any(
                item.timestamp_seconds != frames[item.application_id].timestamp_seconds
                for item in mappings
            )
        ):
            raise ValueError("Frames require complete, timestamp-consistent scene/anchor mappings.")
        return self


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contained_file(root: Path, relative: str, *, limit: int) -> Path:
    """Reject Windows aliases/reparse points as well as ordinary path traversal."""
    parts = PureWindowsPath(relative)
    if (
        not relative
        or parts.drive
        or parts.root
        or any(
            part in {"", ".", ".."} or ":" in part or part.endswith((" ", "."))
            for part in relative.replace("\\", "/").split("/")
        )
    ):
        raise ValueError("Artifact must be an unambiguous relative path.")
    root_info = root.lstat()
    if stat.S_ISLNK(root_info.st_mode) or getattr(root_info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Artifact workspace must not be linked.")
    root = root.resolve(strict=True)
    path = root
    for part in parts.parts:
        path /= part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked artifacts are not supported.")
    info = path.stat()
    if (
        not path.is_file()
        or info.st_nlink != 1
        or not 0 < info.st_size <= limit
        or not path.resolve(strict=True).is_relative_to(root)
    ):
        raise ValueError("Artifact is missing, linked, oversized, or outside its workspace.")
    return path


def _configuration(settings: ZakiraSettings) -> dict:
    return {
        "dependencies": {
            "autoDownload": False,
            "ffmpegPath": settings.ffmpeg,
            "ffprobePath": settings.ffprobe,
            "ytDlpPath": "disabled-acquisition",
        },
        "capture": {
            "allowMediaDownload": False,
            "autoDownloadMaxDurationSeconds": 0,
            "browser": {"captureCaptions": False, "edgeUserDataDir": "disabled-browser"},
        },
        "search": {"onnx": {"autoDownload": False}},
        "llm": {"localWhisper": {"autoDownload": False}},
        "ocr": {"local": {"autoDownload": False}},
        "vision": {"local": {"autoDownload": False}},
        "diarization": {"autoDownload": False},
        "slides": {"enabled": False},
        "crop": {"enabled": False},
        "frames": {
            "sharpness": "off",
            "sceneSafetyCap": settings.max_frames + 1,
        },
    }


def _config_text(settings: ZakiraSettings) -> str:
    return json.dumps(_configuration(settings), sort_keys=True, ensure_ascii=True)


def _environment(workspace: Path, config: Path) -> dict[str, str]:
    # Do not inherit provider tokens, browser settings, or a user's Zakira configuration.
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        in {"SYSTEMROOT", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "DOTNET_ROOT"}
    }
    environment.update(
        {
            "PATH": os.pathsep.join(
                filter(None, [str(Path(os.environ.get("SYSTEMROOT", "/")) / "System32")])
            ),
            "HOME": str(workspace),
            "USERPROFILE": str(workspace),
            "LOCALAPPDATA": str(workspace),
            "APPDATA": str(workspace),
            "TEMP": str(workspace),
            "TMP": str(workspace),
            "ZAKIRA_REPLAY_CONFIG_PATH": str(config),
            "ZAKIRA_REPLAY_RUNS_DIRECTORY": str(workspace / "runs"),
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        }
    )
    return environment


def _terminate_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        result = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if result.returncode and process.poll() is None:
            raise MediaStageError("frames", "Cannot terminate owned Zakira process tree.")
    else:
        # Stay in the collection worker's process group so its cancellation owns us too.
        try:
            os.kill(process.pid, signal.SIGSTOP)
            rows = subprocess.run(
                ["ps", "-eo", "pid=,ppid="], capture_output=True, text=True, check=True, timeout=5
            ).stdout.splitlines()
            parents = [(int(pid), int(parent)) for pid, parent in map(str.split, rows)]
            owned = {process.pid}
            while additions := {pid for pid, parent in parents if parent in owned} - owned:
                owned.update(additions)
            for pid in sorted(owned - {process.pid}, reverse=True):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            os.kill(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


def run_local(executable: str, arguments: list[str], workspace: Path, *, timeout: float) -> str:
    if not math.isfinite(timeout) or timeout <= 0:
        raise MediaStageError("frames", "Frame collection deadline exceeded.")
    if len(arguments) > 64 or any(len(argument) > 32768 for argument in arguments):
        raise MediaStageError("frames", "Frame command exceeds its bounded argument contract.")
    try:
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                [executable, *arguments],
                cwd=workspace,
                env=_environment(workspace, workspace / "config.json"),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                shell=False,
            )
            try:
                code = process.wait(timeout=timeout)
            finally:
                if process.poll() is None:
                    try:
                        _terminate_tree(process)
                    except (OSError, subprocess.SubprocessError) as error:
                        raise MediaStageError(
                            "frames", "Owned frame-process termination could not be confirmed."
                        ) from error
            if code:
                raise MediaStageError(
                    "frames",
                    f"Local frame dependency exited with code {code}; no frames published.",
                )
            if output.tell() > MAX_JSON_BYTES:
                raise ValueError("Frame command output exceeds the JSON byte limit.")
            output.seek(0)
            return output.read().decode("utf-8-sig")
    except subprocess.TimeoutExpired as error:
        raise MediaStageError(
            "frames", "Local frame operation timed out; owned tree stopped."
        ) from error
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "frames", "Cannot execute the bound local frame dependency."
        ) from error


def _identity(path: str, version: str) -> ExecutableIdentity:
    resolved = Path(path).resolve(strict=True)
    if not resolved.is_file():
        raise ValueError("A frame dependency is not a regular file.")
    return ExecutableIdentity(path=str(resolved), sha256=_digest(resolved), version=version)


def verify_binding(binding: ZakiraBinding) -> None:
    try:
        for identity in (binding.executable, binding.ffmpeg, binding.ffprobe):
            if _digest(Path(identity.path)) != identity.sha256:
                raise ValueError("A bound executable changed.")
        if source_identity(Path(binding.managed_payload.path)) != binding.managed_payload:
            raise ValueError("The bound managed executable changed.")
        if hashlib.sha256(_config_text(binding.settings).encode()).hexdigest() != (
            binding.configuration_sha256
        ) or hashlib.sha256(binding.settings.model_dump_json().encode()).hexdigest() != (
            binding.policy_sha256
        ):
            raise ValueError("Bound frame configuration changed.")
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "frames", "Zakira dependencies/configuration changed after preflight."
        ) from error


def preflight_zakira(settings: ZakiraSettings, *, timeout: float = 120) -> ZakiraBinding:
    """Check the actual installed pair, not the unrelated source checkout."""
    from reels_to_text.zakira_import import validate_image

    settings = ZakiraSettings.model_validate(settings.model_dump())
    try:
        for name in ("executable", "ffmpeg", "ffprobe"):
            setattr(settings, name, str(Path(getattr(settings, name)).resolve(strict=True)))
        with tempfile.TemporaryDirectory(prefix="reels-zakira-preflight-") as directory:
            workspace = Path(directory)
            (workspace / "config.json").write_text(_config_text(settings), encoding="utf-8")
            version = run_local(
                settings.executable, ["version"], workspace, timeout=timeout
            ).strip()
            if not re.search(r"\b0\.17\.2\b", version):
                raise ValueError("Only the verified Zakira 0.17.2 package is supported.")
            media_versions = []
            for executable in (settings.ffmpeg, settings.ffprobe):
                result = run_local(executable, ["-version"], workspace, timeout=timeout)
                first = result.splitlines()[0]
                if not re.search(r"\bversion 8\.0\.1(?:\b|-)", first):
                    raise ValueError(
                        "Zakira 0.17.2 requires the verified FFmpeg/ffprobe 8.0.1 pair."
                    )
                media_versions.append(first)
            payloads = list(Path(settings.executable).parent.glob(".store/**/Zakira.Replay.dll"))
            if len(payloads) != 1:
                raise ValueError("Expected one installed project-local Zakira managed payload.")
            # Exercise the actual scene command before a controller submission.
            run_local(
                settings.ffmpeg,
                [
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=black:s=32x32:r=2:d=1",
                    "-c:v",
                    "ffv1",
                    str(workspace / "check.mkv"),
                ],
                workspace,
                timeout=timeout,
            )
            run_local(
                settings.executable,
                [
                    "frames",
                    str(workspace / "check.mkv"),
                    "--from",
                    "0",
                    "--to",
                    "1",
                    "--strategy",
                    "scene",
                    "--count",
                    "41",
                    "--scene-safety-cap",
                    "41",
                    "--run",
                    "compatibility",
                    "--output-format",
                    "json",
                ],
                workspace,
                timeout=timeout,
            )
            artifact = json.loads(
                contained_file(
                    workspace, "runs/compatibility/frame-capture.json", limit=MAX_JSON_BYTES
                ).read_text(encoding="utf-8")
            )
            if artifact.get("schemaVersion") != "0.1" or artifact.get("kind") != "frame-capture":
                raise ValueError("Unsupported Zakira frame-capture schema.")
            run_local(
                settings.ffmpeg,
                [
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(workspace / "check.mkv"),
                    "-vf",
                    "select=eq(n\\,0)",
                    "-fps_mode",
                    "passthrough",
                    "-frames:v",
                    "1",
                    str(workspace / "check.jpg"),
                ],
                workspace,
                timeout=timeout,
            )
            validate_image(workspace, "check.jpg")
        return ZakiraBinding(
            settings=settings,
            executable=_identity(settings.executable, "0.17.2"),
            ffmpeg=_identity(settings.ffmpeg, media_versions[0]),
            ffprobe=_identity(settings.ffprobe, media_versions[1]),
            managed_payload=source_identity(payloads[0]),
            configuration_sha256=hashlib.sha256(_config_text(settings).encode()).hexdigest(),
            policy_sha256=hashlib.sha256(settings.model_dump_json().encode()).hexdigest(),
        )
    except (OSError, ValueError, IndexError) as error:
        raise MediaStageError(
            "frames", "Zakira preflight failed: install the project-local 0.17.2/FFmpeg 8.0.1 pair."
        ) from error


def collect_zakira_frames(
    video: ProbedVideo,
    run: Path,
    binding: ZakiraBinding,
    *,
    timeout: float,
) -> ZakiraFrameCollection:
    from reels_to_text.zakira_import import import_scene_frames, validate_image

    started = time.monotonic()
    deadline = started + timeout
    verify_binding(binding)
    settings = binding.settings
    workspace = run / ARTIFACT_ROOT
    try:
        workspace.mkdir(exist_ok=False)
        input_directory = run / "temporary-media" / "zakira-input"
        input_directory.mkdir(parents=True, exist_ok=False)
        staged = run / STAGED_VIDEO
        (workspace / "config.json").write_text(_config_text(settings), encoding="utf-8")
        original = source_identity(video.path)
        tools = MediaTools(
            settings.ffmpeg, settings.ffprobe, max(0.001, deadline - time.monotonic())
        )
        original_times = decoded_video_timestamps(video, tools, stage="frames")
        # A video-only lossless remux makes stream selection unambiguous, without sidecars.
        run_local(
            settings.ffmpeg,
            [
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video.path),
                "-map",
                f"0:{video.video_stream_index}",
                "-an",
                "-sn",
                "-dn",
                "-c:v",
                "copy",
                "-map_metadata",
                "-1",
                str(staged),
            ],
            workspace,
            timeout=deadline - time.monotonic(),
        )
        staged_video = ProbedVideo(staged, video.duration_seconds, 0, ())
        tools = MediaTools(
            settings.ffmpeg, settings.ffprobe, max(0.001, deadline - time.monotonic())
        )
        staged_times = decoded_video_timestamps(staged_video, tools, stage="frames")
        relative = [value - original_times[0] for value in original_times]
        if len(staged_times) != len(relative) or any(
            abs(actual - staged_times[0] - expected) > 0.002
            for actual, expected in zip(staged_times, relative, strict=True)
        ):
            raise ValueError("Staging changed the decoded frame timeline.")
        probe = json.loads(
            run_local(
                settings.ffprobe,
                [
                    "-v",
                    "error",
                    "-show_entries",
                    "format=start_time,duration",
                    "-of",
                    "json",
                    str(staged),
                ],
                workspace,
                timeout=deadline - time.monotonic(),
            )
        )
        stream_origin = float(probe["format"]["start_time"])
        range_end = float(probe["format"]["duration"])
        if (
            not math.isfinite(stream_origin)
            or not math.isfinite(range_end)
            or not 0 < range_end <= video.duration_seconds + 1
        ):
            raise ValueError("Missing finite staged media origin.")
        cap = settings.max_frames + 1
        run_local(
            settings.executable,
            [
                "frames",
                str(staged),
                "--from",
                "0",
                "--to",
                f"{range_end:.6f}",
                "--strategy",
                "scene",
                "--count",
                str(cap),
                "--scene-safety-cap",
                str(cap),
                "--max-edge",
                str(settings.max_edge),
                "--quality",
                str(settings.jpeg_quality),
                "--run",
                "scenes",
                "--output-format",
                "json",
            ],
            workspace,
            timeout=deadline - time.monotonic(),
        )
        evidence, mappings, warnings = import_scene_frames(
            workspace,
            staged,
            staged_times,
            relative,
            stream_origin,
            video.duration_seconds,
            settings,
            range_end=range_end,
        )
        anchors = workspace / "anchors"
        anchors.mkdir()
        indices = sorted({0, len(relative) - 1})
        expression = "+".join(f"eq(n\\,{index})" for index in indices)
        run_local(
            settings.ffmpeg,
            [
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video.path),
                "-map",
                f"0:{video.video_stream_index}",
                "-vf",
                f"select={expression},scale={settings.max_edge}:{settings.max_edge}:"
                "force_original_aspect_ratio=decrease",
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(len(indices)),
                "-q:v",
                "2",
                str(anchors / "anchor-%03d.jpg"),
            ],
            workspace,
            timeout=deadline - time.monotonic(),
        )
        by_index = {
            mapping.decoded_index: frame for mapping, frame in zip(mappings, evidence, strict=True)
        }
        for number, index in enumerate(indices, start=1):
            relative_path = f"zakira/anchors/anchor-{number:03d}.jpg"
            validate_image(run, relative_path)
            frame = by_index.get(index)
            if frame is None:
                frame = FrameEvidence(
                    id=f"frame-{index + 1:06d}",
                    kind="frame",
                    timestamp_seconds=relative[index],
                    path=relative_path,
                )
                by_index[index] = frame
            mappings.append(
                FrameMapping(
                    application_id=frame.id,
                    external_id=f"anchor-{number:03d}",
                    role="first" if index == 0 else "last",
                    decoded_index=index,
                    timestamp_seconds=relative[index],
                    path=relative_path,
                )
            )
        if len(relative) == 1:
            mappings.append(mappings[-1].model_copy(update={"role": "last"}))
        if len(by_index) > settings.max_frames:
            raise ValueError("Scenes plus boundary anchors exceed the frame budget; not truncated.")
        if source_identity(video.path) != original:
            raise ValueError("Authorized video changed during frame collection.")
        verify_binding(binding)
        if time.monotonic() >= deadline:
            raise ValueError("Frame collection deadline exceeded before publication.")
        return ZakiraFrameCollection(
            evidence=[by_index[index] for index in sorted(by_index)],
            provenance=VisualProvenance(
                backend=binding,
                source=original,
                staged_source=source_identity(staged),
                original_artifacts=["zakira/runs/scenes/frame-capture.json", "zakira/config.json"],
                mappings=mappings,
                warnings=warnings,
                elapsed_seconds=time.monotonic() - started,
            ),
        )
    except (OSError, ValueError, KeyError) as error:
        raise MediaStageError(
            "frames", f"Zakira scene/anchor validation failed; no frames published: {error}"
        ) from error
