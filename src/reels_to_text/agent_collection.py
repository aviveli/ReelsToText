"""Host-authorized local evidence collection for the experimental controller."""

import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from reels_to_text.agent import AgentDispatcher, AgentError, AgentHandler, AgentSettings
from reels_to_text.agent_evidence import EvidenceRegistry
from reels_to_text.agent_state import (
    AgentRunConfigurationV2,
    AgentRunRecordV2,
    CollectionStages,
    Omission,
    OwnedMedia,
    StageRecord,
    UsageSummary,
    write_agent_state,
)
from reels_to_text.agent_tools import (
    DescriptionArguments,
    DescriptionOutcome,
    EvidenceArguments,
    EvidencePage,
    FramesOutcome,
    InterpretationArguments,
    RunResources,
    SpeechOutcome,
    SubtitlesOutcome,
    SubtitleTrack,
    ToolArguments,
    ToolName,
    ToolOutcome,
    VideoArguments,
)
from reels_to_text.agent_worker import CollectionRequest
from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import RunManifest, SpeechMetadata, SubtitleMetadata, write_manifest
from reels_to_text.cleanup import cleanup_owned_media
from reels_to_text.copilot_adapter import CopilotInterpreter, CopilotSettings
from reels_to_text.descriptions import DescriptionCollection, collect_description
from reels_to_text.frames import FrameSamplingSettings
from reels_to_text.media import MediaTools, ProbedVideo, probe_video
from reels_to_text.models import Evidence, EvidenceBundle, SourceIdentity
from reels_to_text.profiles import ExtractionProfile, load_profile
from reels_to_text.sdk_lifecycle import finish_shutdown
from reels_to_text.speech import TranscriptionResult, TranscriptionSettings
from reels_to_text.subtitles import (
    SubtitleCollection,
    SubtitleTrackResult,
    collect_supplied_subtitles,
)
from reels_to_text.workspace import new_run, source_identity
from reels_to_text.zakira import (
    STAGED_VIDEO,
    VisualProvenance,
    ZakiraBinding,
    ZakiraFrameCollection,
    ZakiraSettings,
    preflight_zakira,
    verify_binding,
)


@dataclass(frozen=True)
class AgentPreflight:
    settings: AgentSettings
    speech_settings: TranscriptionSettings
    frame_settings: FrameSamplingSettings
    tools: MediaTools
    video: ProbedVideo
    source: SourceIdentity
    description: DescriptionCollection
    supplied_subtitles: SubtitleTrackResult
    profile: ExtractionProfile
    resources: RunResources
    run_directory: Path
    zakira: ZakiraBinding | None = None


def preflight_agent(
    source: str | Path,
    output_directory: str | Path,
    *,
    settings: AgentSettings,
    speech_settings: TranscriptionSettings,
    frame_settings: FrameSamplingSettings | None = None,
    zakira_settings: ZakiraSettings | None = None,
    tools: MediaTools | None = None,
    supplied_subtitles: str | Path | None = None,
    description_file: str | Path | None = None,
    source_url: str | None = None,
    profile: str | Path = "travel",
) -> AgentPreflight:
    """Validate and snapshot all supplied text before any controller can be started."""
    settings = AgentSettings.model_validate(settings.model_dump())
    speech = TranscriptionSettings.model_validate(speech_settings.model_dump())
    frames = FrameSamplingSettings.model_validate(
        (frame_settings or FrameSamplingSettings()).model_dump()
    )
    selected_profile = load_profile(profile)
    media = tools or MediaTools(timeout_seconds=settings.media_timeout_seconds)
    if not Path(settings.home).is_dir():
        raise AgentError("Copilot home must be an existing authenticated directory.")
    video = probe_video(source, tools=media)
    identity = source_identity(video.path, source_url)
    description = collect_description(description_file, source_url=source_url)
    subtitles = collect_supplied_subtitles(video, supplied_subtitles)
    zakira = None
    if settings.evidence_mode == "multimodal":
        visual = zakira_settings or ZakiraSettings.project_local(Path.cwd()).model_copy(
            update={"max_frames": frames.max_frames, "max_edge": frames.max_edge}
        )
        if (visual.max_frames, visual.max_edge) != (frames.max_frames, frames.max_edge):
            raise AgentError("Zakira and application frame budgets/sizes must match.")
        zakira = preflight_zakira(visual, timeout=settings.media_timeout_seconds)
    resources = RunResources.issue(
        has_audio=video.has_audio,
        description_supplied=description_file is not None,
        subtitles_supplied=supplied_subtitles is not None,
    )
    return AgentPreflight(
        settings=settings,
        speech_settings=speech.model_copy(deep=True),
        frame_settings=frames.model_copy(deep=True),
        tools=media,
        video=video,
        source=identity,
        description=description,
        supplied_subtitles=subtitles,
        profile=selected_profile,
        resources=resources,
        run_directory=new_run(output_directory),
        zakira=zakira,
    )


Worker = Callable[[CollectionRequest], Awaitable[str]]
WORKER_SHUTDOWN_SECONDS = 10.0


async def _stop_worker(process: asyncio.subprocess.Process) -> None:
    if os.name == "nt" and process.returncode is not None:
        return
    if os.name == "nt":
        killer = await asyncio.create_subprocess_exec(
            "taskkill",
            "/PID",
            str(process.pid),
            "/T",
            "/F",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(killer.wait(), timeout=WORKER_SHUTDOWN_SECONDS)
        finally:
            if killer.returncode is None:
                killer.kill()
                await asyncio.wait_for(killer.wait(), timeout=WORKER_SHUTDOWN_SECONDS)
        if killer.returncode and process.returncode is None:
            raise AgentError("Cannot terminate the owned collection process tree.")
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    await asyncio.wait_for(process.wait(), timeout=WORKER_SHUTDOWN_SECONDS)


async def run_collection_worker(request: CollectionRequest) -> str:
    """Own a process tree rather than abandon synchronous collectors in a thread."""
    started = time.monotonic()
    run = Path(request.run_directory)
    token = uuid4().hex
    request_path = run / f"{request.operation}-{token}.request.json"
    result_path = run / f"{request.operation}-{token}.result.json"
    request_path.write_text(request.model_dump_json(indent=2), encoding="utf-8")
    launch = asyncio.create_task(
        asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "reels_to_text.agent_worker",
            str(request_path),
            str(result_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **(
                {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                if os.name == "nt"
                else {"start_new_session": True}
            ),
        )
    )
    process = None
    try:
        process = await asyncio.shield(launch)
        timeout = request.operation_timeout_seconds or (
            request.speech_settings.timeout_seconds
            if request.operation == "speech_to_text"
            else request.media_timeout_seconds
        )
        timeout -= time.monotonic() - started
        if timeout <= 0:
            raise TimeoutError("Collection deadline exceeded during worker startup.")
        async with asyncio.timeout(timeout):
            code = await process.wait()
        if code:
            raise AgentError(f"Local {request.operation} worker failed (exit {code}).")
        return result_path.read_text(encoding="utf-8")
    except TimeoutError as error:
        raise AgentError(f"Local {request.operation} worker deadline exceeded.") from error
    finally:

        async def shutdown():
            if process is None:
                done, _ = await asyncio.wait({launch}, timeout=WORKER_SHUTDOWN_SECONDS)
                if not done:
                    launch.cancel()
                    done, _ = await asyncio.wait({launch}, timeout=WORKER_SHUTDOWN_SECONDS)
                    if not done or launch.cancelled():
                        raise AgentError(
                            "Owned collection startup did not complete before shutdown."
                        )
                owned = launch.result()
            else:
                owned = process
            await _stop_worker(owned)

        await finish_shutdown(asyncio.create_task(shutdown()))


class AgentCollection:
    """Bind concrete handlers to one preflight; interpretation is connected separately."""

    def __init__(
        self,
        preflight: AgentPreflight,
        *,
        worker: Worker = run_collection_worker,
        interpret: AgentHandler | None = None,
    ):
        self.preflight = preflight
        self._worker = worker
        self.evidence: list[Evidence] = []
        self.subtitles: SubtitleCollection | None = None
        self.speech: TranscriptionResult | None = None
        self._interpret = interpret
        self._frozen: EvidenceBundle | None = None
        self._binding = self._binding_identity()
        self._cache: dict[str, ToolOutcome] = {}
        self._cache_lock = asyncio.Lock()
        self._stages = CollectionStages()
        self._owned_media: list[OwnedMedia] = []
        self._visual_frames: VisualProvenance | None = None
        self._configuration = AgentRunConfigurationV2(
            **preflight.settings.model_dump(exclude={"home", "timeout_seconds"}),
            interpretation_timeout_seconds=preflight.settings.timeout_seconds,
            speech=preflight.speech_settings.model_copy(deep=True),
            frames=preflight.frame_settings.model_copy(deep=True),
            profile=preflight.profile.model_copy(deep=True),
            zakira=preflight.zakira.model_copy(deep=True) if preflight.zakira else None,
        )
        self.dispatcher = AgentDispatcher(
            preflight.settings,
            preflight.resources,
            {
                "extract_subtitles": self._cached_handler(
                    "extract_subtitles", self.extract_subtitles
                ),
                "speech_to_text": self._cached_handler("speech_to_text", self.speech_to_text),
                "read_description": self._cached_handler("read_description", self.read_description),
                "sample_frames": self._cached_handler("sample_frames", self.sample_frames),
                "read_evidence": self.read_evidence,
                "interpret_evidence": self.interpret_evidence,
            },
            run_directory=preflight.run_directory,
            checkpoint=self.checkpoint,
            validate_binding=self._check_binding,
            finalize=self.cleanup,
        )
        self.registry = EvidenceRegistry(
            self.dispatcher.catalog, preflight.settings.max_tool_reply_bytes
        )
        self.checkpoint()

    @property
    def bundle(self) -> EvidenceBundle:
        return EvidenceBundle(
            schema_version=2,
            source=self.preflight.source.model_copy(deep=True),
            duration_seconds=self.preflight.video.duration_seconds,
            evidence=[item.model_copy(deep=True) for item in self.evidence],
        )

    def checkpoint(self) -> None:
        bound = self.preflight
        protected = [bound.source]
        if bound.supplied_subtitles.source is not None:
            protected.append(bound.supplied_subtitles.source)
        protected.extend(item.source for item in bound.description.evidence)
        omissions = []
        for operation in (
            "extract_subtitles",
            "speech_to_text",
            "read_description",
            "sample_frames",
        ):
            stage = getattr(self._stages, operation)
            if stage.status != "not_run":
                continue
            if operation == "sample_frames":
                reason = (
                    "text_scope"
                    if self._configuration.evidence_mode == "text-supported"
                    else "optional_not_requested"
                )
            elif operation == "read_description" and not bound.resources.description_supplied:
                reason = "input_omitted"
            elif operation == "speech_to_text" and not bound.resources.has_audio:
                reason = "optional_not_requested"
            else:
                reason = "required_not_collected"
            omissions.append(Omission(tool=operation, reason=reason))
        audio = self.speech.temporary_audio_path if self.speech is not None else None
        speech = (
            SpeechMetadata(
                **self.speech.model_dump(exclude={"evidence", "temporary_audio_path"}),
                temporary_audio_path=(
                    str(audio.relative_to(bound.run_directory)) if audio is not None else None
                ),
            )
            if self.speech is not None
            else None
        )
        write_agent_state(
            bound.run_directory,
            AgentRunRecordV2(
                resources=bound.resources,
                binding_sha256=self._binding,
                configuration=self._configuration,
                state=self.dispatcher.state,
                termination_reason=(
                    self.dispatcher.state
                    if self.dispatcher.state in {"succeeded", "failed", "cancelled"}
                    else None
                ),
                stages=self._stages,
                effective_scope=self._configuration.evidence_mode,
                visual_analysis=(
                    "sampled"
                    if any(item.kind == "frame" for item in self.evidence)
                    else "not_collected"
                ),
                omissions=omissions,
                limitations=self.limitations,
                bundle=self.bundle,
                speech=speech,
                embedded_subtitles=(
                    SubtitleMetadata(**self.subtitles.embedded.model_dump(exclude={"evidence"}))
                    if self.subtitles is not None
                    else None
                ),
                supplied_subtitles=(
                    SubtitleMetadata(**self.subtitles.supplied.model_dump(exclude={"evidence"}))
                    if self.subtitles is not None
                    else None
                ),
                protected_inputs=protected,
                owned_media=self._owned_media,
                visual_frames=self._visual_frames,
                cleanup_errors=self.dispatcher.cleanup_errors,
                operational_errors=self.dispatcher.operational_errors,
                invocation_count=self.dispatcher.invocation_count,
                trace=self.dispatcher.trace,
                controller_usage=UsageSummary(
                    admitted_requests=self.dispatcher.controller_requests
                ),
                interpreter_usage=UsageSummary(
                    admitted_requests=self.dispatcher.interpretation_calls
                ),
            ),
        )

    def cleanup(self) -> list[str]:
        if self._frozen is None or self.dispatcher.state != "succeeded":
            raise AgentError("Temporary-media cleanup requires a saved interpretation.")
        protected = [self.preflight.source]
        if self.preflight.supplied_subtitles.source is not None:
            protected.append(self.preflight.supplied_subtitles.source)
        protected.extend(item.source for item in self.preflight.description.evidence)
        return cleanup_owned_media(
            self.preflight.run_directory,
            RunManifest(bundle=self._frozen),
            [item.path for item in self._owned_media],
            protected_inputs=protected,
        )

    def _binding_identity(self) -> str:
        bound = self.preflight
        payload = {
            "resources": bound.resources.model_dump(),
            "source": bound.source.model_dump(),
            "description": bound.description.model_dump(),
            "subtitles": bound.supplied_subtitles.model_dump(),
            "settings": bound.settings.model_dump(),
            "speech": bound.speech_settings.model_dump(),
            "frames": bound.frame_settings.model_dump(),
            "zakira": bound.zakira.model_dump() if bound.zakira else None,
            "profile": bound.profile.model_dump(),
            "media": [
                str(bound.tools.ffmpeg),
                str(bound.tools.ffprobe),
                bound.tools.timeout_seconds,
            ],
            "run_directory": str(bound.run_directory),
            "video": {
                "path": str(bound.video.path),
                "duration": bound.video.duration_seconds,
                "stream_index": bound.video.video_stream_index,
                "streams": [stream.model_dump() for stream in bound.video.streams],
            },
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
        ).hexdigest()

    def _check_binding(self) -> None:
        if self._binding_identity() != self._binding:
            raise AgentError("Run-bound inputs or settings changed after preflight.")
        if self.preflight.zakira is not None:
            verify_binding(self.preflight.zakira)
        if self.dispatcher.settings != self.preflight.settings:
            raise AgentError("Dispatcher settings no longer match the authorized run.")
        if self.dispatcher.catalog.resources != self.preflight.resources:
            raise AgentError("Dispatcher resources no longer match the authorized run.")
        if self._frozen is not None and self.bundle != self._frozen:
            raise AgentError("Evidence changed after freezing.")

    def _cached_handler(self, operation: ToolName, handler: AgentHandler) -> AgentHandler:
        async def cached(arguments: ToolArguments) -> ToolOutcome:
            async with self._cache_lock:
                self._check_binding()
                key = f"{operation}:{self._binding}"
                if key in self._cache:
                    return self._cache[key].model_copy(deep=True, update={"cache_hit": True})
                started = time.monotonic()
                stage = StageRecord(status="running")
                setattr(self._stages, operation, stage)
                if operation == "speech_to_text" and self.preflight.video.has_audio:
                    self._owned_media.append(
                        OwnedMedia(kind="audio", path="temporary-media\\audio.wav")
                    )
                if operation == "sample_frames":
                    self._owned_media.append(OwnedMedia(kind="video", path=STAGED_VIDEO))
                try:
                    self.checkpoint()
                    result = await handler(arguments)
                    if isinstance(result, SavedRecommendationReply):
                        raise AgentError("Collection cannot return an interpretation.")
                    self.dispatcher._validate_outcome(operation, result)
                except asyncio.CancelledError:
                    stage.status = "cancelled"
                    raise
                except (OSError, ValueError, RuntimeError, TypeError):
                    stage.status = "failed"
                    raise
                finally:
                    stage.elapsed_seconds = max(0.0, time.monotonic() - started)
                stage.status = result.status
                self._cache[key] = result.model_copy(deep=True)
                return result

        return cached

    @property
    def limitations(self) -> list[str]:
        if not any(item.kind == "frame" for item in self.evidence):
            return [
                "No visual analysis: no frames were collected; visual-only content is unanalysed."
            ]
        return ["Sampled frames are not OCR or proof that all visible text was read."]

    async def _collect(self, operation: ToolName) -> str:
        if operation not in {"extract_subtitles", "speech_to_text", "sample_frames"}:
            raise AgentError("Not a local collection operation.")
        bound = self.preflight
        # A run never silently follows a replaced input.
        if source_identity(bound.video.path, bound.source.url) != bound.source:
            raise AgentError("Authorized video identity changed after preflight.")
        remaining = self.dispatcher.remaining_seconds
        if remaining <= 0 or self.dispatcher.state in {"failed", "cancelled", "succeeded"}:
            raise AgentError("Agent run stopped or its whole-run deadline exceeded.")
        result = await self._worker(
            CollectionRequest(
                operation=operation,
                source=str(bound.video.path),
                duration_seconds=bound.video.duration_seconds,
                video_stream_index=bound.video.video_stream_index,
                streams=list(bound.video.streams),
                run_directory=str(bound.run_directory),
                ffmpeg=str(bound.tools.ffmpeg),
                ffprobe=str(bound.tools.ffprobe),
                media_timeout_seconds=min(
                    bound.tools.timeout_seconds,
                    bound.settings.media_timeout_seconds,
                    self.dispatcher.remaining_seconds,
                ),
                speech_settings=bound.speech_settings.model_copy(
                    update={
                        "timeout_seconds": min(
                            bound.speech_settings.timeout_seconds,
                            bound.settings.transcription_timeout_seconds,
                            self.dispatcher.remaining_seconds,
                        )
                    }
                ),
                zakira=bound.zakira,
                operation_timeout_seconds=min(
                    remaining,
                    bound.settings.transcription_timeout_seconds
                    if operation == "speech_to_text"
                    else bound.settings.media_timeout_seconds,
                ),
            )
        )
        if source_identity(bound.video.path, bound.source.url) != bound.source:
            raise AgentError("Authorized video identity changed during collection.")
        return result

    def _publish(self, outcome: ToolOutcome, evidence: list[Evidence]) -> ToolOutcome:
        # Validate the shared bundle contract before retaining or exposing new evidence.
        EvidenceBundle(
            schema_version=2,
            source=self.preflight.source,
            duration_seconds=self.preflight.video.duration_seconds,
            evidence=[*self.evidence, *evidence],
        )
        published = self.registry.publish(outcome, evidence)
        self.evidence.extend(evidence)
        return published

    async def extract_subtitles(self, arguments: ToolArguments) -> ToolOutcome:
        assert isinstance(arguments, VideoArguments)
        result = SubtitleCollection.model_validate_json(await self._collect("extract_subtitles"))
        result.supplied = self.preflight.supplied_subtitles.model_copy(deep=True)
        self.subtitles = result
        tracks = [result.embedded, result.supplied]
        status = next(
            status
            for status in ("collected", "empty", "unsupported", "absent")
            if any(track.status == status for track in tracks)
        )
        outcome = SubtitlesOutcome(
            operation_id=f"operation_{uuid4().hex}",
            status=status,
            tracks=[
                SubtitleTrack(kind=kind, status=track.status, stream_index=track.stream_index)
                for kind, track in zip(
                    ("embedded_subtitle", "supplied_subtitle"), tracks, strict=True
                )
            ],
            limitations=[
                "Caption coverage is unverified; audio still requires local recognition.",
                "Burned-in captions are not transcribed by subtitle discovery.",
            ],
        )
        return self._publish(outcome, [*result.embedded.evidence, *result.supplied.evidence])

    async def speech_to_text(self, arguments: ToolArguments) -> ToolOutcome:
        assert isinstance(arguments, VideoArguments)
        result = TranscriptionResult.model_validate_json(await self._collect("speech_to_text"))
        self.speech = result
        outcome = SpeechOutcome(
            operation_id=f"operation_{uuid4().hex}",
            status=result.status,
            language=result.language,
            limitations=["Recognition and subtitle disagreements are retained, not resolved."],
        )
        return self._publish(outcome, list(result.evidence))

    async def read_description(self, arguments: ToolArguments) -> ToolOutcome:
        assert isinstance(arguments, DescriptionArguments)
        result = self.preflight.description
        outcome = DescriptionOutcome(
            operation_id=f"operation_{uuid4().hex}",
            status=result.status,
            limitations=[
                "Supplied untimed text is not live-post verification; links are not fetched."
            ],
        )
        return self._publish(outcome, list(result.evidence))

    async def sample_frames(self, arguments: ToolArguments) -> ToolOutcome:
        assert isinstance(arguments, VideoArguments)
        result = ZakiraFrameCollection.model_validate_json(await self._collect("sample_frames"))
        if result.provenance.backend != self.preflight.zakira:
            raise AgentError("Frame worker changed the bound visual provenance.")
        if (
            result.provenance.source.path != self.preflight.source.path
            or result.provenance.source.sha256 != self.preflight.source.sha256
        ):
            raise AgentError("Frame worker changed the authorized source identity.")
        placeholder = EvidencePage(
            evidence_set_id=self.dispatcher.catalog.issue_evidence_set(), page=0
        )
        published = self._publish(
            FramesOutcome(
                operation_id=f"operation_{uuid4().hex}",
                evidence=placeholder,
                limitations=[
                    "Sampled images are not OCR or exhaustive visual coverage.",
                    *(
                        ["No scene cuts detected; only decoded boundary anchors were collected."]
                        if "FRAME_CAPTURE_NO_FRAMES" in result.provenance.warnings
                        else []
                    ),
                ],
            ),
            list(result.evidence),
        )
        self._visual_frames = result.provenance
        return published

    async def read_evidence(self, arguments: ToolArguments) -> ToolOutcome:
        assert isinstance(arguments, EvidenceArguments)
        self._check_binding()
        return self.registry.read(arguments.evidence_set_id, arguments.page, arguments.page_size)

    async def interpret_evidence(self, arguments: ToolArguments) -> SavedRecommendationReply:
        assert isinstance(arguments, InterpretationArguments)
        self._check_binding()
        required = ["extract_subtitles"]
        if self.preflight.resources.has_audio:
            required.append("speech_to_text")
        if self.preflight.resources.description_supplied:
            required.append("read_description")
        if any(
            getattr(self._stages, name).status in {"not_run", "running", "failed", "cancelled"}
            for name in required
        ) or any(
            stage.status in {"running", "failed", "cancelled"}
            for stage in (
                self._stages.extract_subtitles,
                self._stages.speech_to_text,
                self._stages.read_description,
                self._stages.sample_frames,
            )
        ):
            raise AgentError("Required or selected collection is incomplete or failed.")
        frozen = self.bundle
        if self.preflight.settings.evidence_mode == "text-supported" and any(
            item.kind == "frame" for item in frozen.evidence
        ):
            raise AgentError("Text-supported evidence cannot contain frames.")
        write_manifest(self.preflight.run_directory, RunManifest(bundle=frozen))
        self._frozen = frozen.model_copy(deep=True)
        self.checkpoint()
        if self._interpret is not None:
            result = await self._interpret(arguments)
        else:
            settings = CopilotSettings.model_validate(
                self.preflight.settings.model_dump(
                    include={"home", "model", "timeout_seconds", "evidence_matching"}
                )
            )
            remaining = self.dispatcher.remaining_seconds
            if remaining <= 0:
                raise AgentError("Agent whole-run deadline exceeded before interpretation.")
            settings.timeout_seconds = min(settings.timeout_seconds, remaining)
            adapter = CopilotInterpreter(
                settings,
                self.preflight.run_directory / "attempts",
                evidence_mode=self.preflight.settings.evidence_mode,
                transport_retries=0,
                before_submit=self.dispatcher.before_submit,
            )
            result = await adapter.extract_recommendations(
                self._frozen.model_copy(deep=True),
                frame_root=self.preflight.run_directory,
                profile=self.preflight.profile.model_copy(deep=True),
            )
        if not isinstance(result, SavedRecommendationReply):
            raise AgentError("Interpretation must return a durable saved reply.")
        return result
