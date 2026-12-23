"""Local command-line entry point."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from importlib.metadata import version
from io import TextIOWrapper
from pathlib import Path

from pydantic import ValidationError

from reels_to_text.agent import AgentError, AgentSettings, run_controller
from reels_to_text.agent_collection import AgentCollection, preflight_agent
from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import collect_evidence, load_manifest
from reels_to_text.copilot_adapter import DEFAULT_COPILOT_MODEL, CopilotSettings
from reels_to_text.descriptions import collect_description
from reels_to_text.extraction import extract_bundle, reinterpret_bundle, resolve_reinterpret_scope
from reels_to_text.final_reply import FINAL_REPLY_FILENAME, FINAL_REPLY_HTML_FILENAME
from reels_to_text.frames import FrameSamplingSettings, sample_frames
from reels_to_text.interpretation import EvidenceScope, InterpretationError
from reels_to_text.link_extraction import DEFAULT_COPILOT_HOME as _DEFAULT_COPILOT_HOME
from reels_to_text.link_extraction import DEFAULT_OUTPUT as _DEFAULT_OUTPUT
from reels_to_text.link_extraction import DEFAULT_SPEECH_MODEL as _DEFAULT_SPEECH_MODEL
from reels_to_text.link_extraction import PORTABLE_FFMPEG_BIN as _PORTABLE_FFMPEG_BIN
from reels_to_text.media import MediaStageError, MediaTools, probe_video
from reels_to_text.models import (
    TARGETED_FRAME_LIMIT,
    DescriptionOrigin,
    FrameEvidence,
    PostDescriptionEvidence,
)
from reels_to_text.profiles import ExtractionProfile, load_profile
from reels_to_text.soclip import (
    download_social_video,
    parse_social_video_url,
    resolve_social_video_url,
)
from reels_to_text.speech import TranscriptionSettings, transcribe_video
from reels_to_text.subtitles import collect_subtitles
from reels_to_text.zakira import ZakiraSettings


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
        MediaTools(timeout_seconds=timeout)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Timeout must be finite and positive.") from error
    return timeout


def _interpret_run(
    run: Path,
    settings: CopilotSettings,
    profile: ExtractionProfile,
    evidence_scope: EvidenceScope | None = None,
) -> int:
    try:
        effective_scope = resolve_reinterpret_scope(run, evidence_scope)
    except MediaStageError as error:
        print(
            f"Evidence loading failed at {error} "
            f"Any temporary media remains under {run / 'temporary-media'}.",
            file=sys.stderr,
        )
        return 1
    visual_disclosure = (
        "Text-only and targeted retained-evidence interpretation send no images."
        if effective_scope in {"text-only", "text-supported", "targeted"}
        else "Multimodal retained-evidence interpretation can send contact sheets of retained "
        "frames within the model's image limits. No new frames are collected."
    )
    print(
        "Remote interpretation: retained speech, subtitles, and post descriptions "
        f"can be sent to Copilot and consume provider usage. {visual_disclosure} "
        "Source URLs and links are not fetched.",
        file=sys.stderr,
        flush=True,
    )
    try:
        output = asyncio.run(
            reinterpret_bundle(
                run, settings=settings, profile=profile, evidence_scope=effective_scope
            )
        )
    except MediaStageError as error:
        print(
            f"Evidence loading failed at {error} "
            f"Any temporary media remains under {run / 'temporary-media'}.",
            file=sys.stderr,
        )
        return 1
    except InterpretationError as error:
        print(
            f"Interpretation failed: {error} Evidence run remains at {run}; "
            f"any temporary media remains under {run / 'temporary-media'}.",
            file=sys.stderr,
        )
        return 1
    return _report_saved_reply(output)


def _extract_run(
    run: Path,
    source_video: Path,
    settings: CopilotSettings,
    profile: ExtractionProfile,
    evidence_scope: EvidenceScope,
    tools: MediaTools,
    *,
    downloaded_platform: str | None = None,
) -> int:
    visual_disclosure = {
        "targeted": (
            f"Targeted scope can send contact sheets of up to {TARGETED_FRAME_LIMIT} selected "
            "frames in one additional request."
        ),
        "text-only": "Text-only scope sends no images.",
        "multimodal": (
            "Full multimodal scope can send contact sheets of up to 40 selected frames."
        ),
    }[evidence_scope]
    source_disclosure = (
        f"The input {downloaded_platform} URL was sent to SoClip for download; "
        "other source URLs and links are not fetched."
        if downloaded_platform is not None
        else "Source URLs and links are not fetched."
    )
    print(
        f"Remote interpretation: scope={evidence_scope}. Selected speech, subtitles, and any "
        "supplied post descriptions can be sent to Copilot and consume provider usage. "
        f"{visual_disclosure} {source_disclosure}",
        file=sys.stderr,
        flush=True,
    )
    try:
        output = asyncio.run(
            extract_bundle(
                run,
                source_video,
                settings=settings,
                profile=profile,
                evidence_scope=evidence_scope,
                tools=tools,
            )
        )
    except MediaStageError as error:
        print(
            f"Evidence loading failed at {error} "
            f"Any temporary media remains under {run / 'temporary-media'}.",
            file=sys.stderr,
        )
        return 1
    except InterpretationError as error:
        print(
            f"Interpretation failed: {error} Evidence run remains at {run}; "
            f"any temporary media remains under {run / 'temporary-media'}.",
            file=sys.stderr,
        )
        return 1
    return _report_saved_reply(output)


def _report_saved_reply(
    output: SavedRecommendationReply,
    *,
    limitations: Sequence[str] = ("Sampling/resizing may hide brief or small text.",),
) -> int:
    print(output.reply_he)
    print(f"Result and replies saved at {output.attempt_directory}:", file=sys.stderr)
    for name in (FINAL_REPLY_FILENAME, FINAL_REPLY_HTML_FILENAME):
        # URIs percent-encode spaces so terminals render the whole path as one link.
        print(f"  {(output.attempt_directory / name).resolve().as_uri()}", file=sys.stderr)
    for limitation in limitations:
        print(limitation, file=sys.stderr)
    if output.cleanup_errors:
        print("Extraction succeeded; temporary-media cleanup is incomplete.", file=sys.stderr)
        for error in output.cleanup_errors:
            print(error, file=sys.stderr)
    else:
        print(
            "Temporary-media cleanup complete; inputs and retained evidence preserved.",
            file=sys.stderr,
        )
    if output.operational_errors:
        print("Extraction succeeded; agent operational issues remain.", file=sys.stderr)
        for error in output.operational_errors:
            print(error, file=sys.stderr)
    return 2 if output.cleanup_errors or output.operational_errors else 0


def _agent_extract(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    try:
        settings = AgentSettings(
            home=str(args.copilot_home),
            model=args.copilot_model,
            evidence_mode=args.evidence_mode,
            timeout_seconds=args.interpretation_timeout,
            evidence_matching=args.evidence_matching,
            run_timeout_seconds=args.run_timeout,
            media_timeout_seconds=args.media_timeout,
            transcription_timeout_seconds=args.transcription_timeout,
            max_tool_invocations=args.max_tool_invocations,
            max_interpretation_calls=args.max_interpretation_calls,
            max_tool_reply_bytes=args.max_tool_reply_bytes,
        )
        speech = TranscriptionSettings(
            model=args.model,
            language=args.language,
            cpu_threads=args.cpu_threads,
            timeout_seconds=args.transcription_timeout,
            evidence_matching=args.evidence_matching,
        )
        frames = FrameSamplingSettings(max_frames=args.max_frames, max_edge=args.max_edge)
        backend = None
        overrides = {
            key: str(value)
            for key, value in {
                "executable": args.zakira_executable,
                "ffmpeg": args.zakira_ffmpeg,
                "ffprobe": args.zakira_ffprobe,
            }.items()
            if value is not None
        }
        if settings.evidence_mode == "multimodal":
            defaults = ZakiraSettings.project_local(Path.cwd()).model_dump()
            backend = ZakiraSettings(
                **{
                    **defaults,
                    **overrides,
                    "max_frames": frames.max_frames,
                    "max_edge": frames.max_edge,
                }
            )
        elif overrides:
            parser.error("Zakira executable options require --evidence-mode multimodal.")
    except ValidationError as error:
        parser.error(f"Invalid agent settings: {error}")
    bound = None
    try:
        bound = preflight_agent(
            args.video,
            args.output,
            settings=settings,
            speech_settings=speech,
            frame_settings=frames,
            zakira_settings=backend,
            tools=MediaTools(args.ffmpeg, args.ffprobe, args.media_timeout),
            supplied_subtitles=args.subtitles,
            description_file=args.description_file,
            source_url=args.source_url,
            profile=args.profile,
        )
        collection = AgentCollection(bound)
    except (MediaStageError, AgentError, InterpretationError, OSError, ValueError) as error:
        stage = error.stage if isinstance(error, MediaStageError) else "configuration/storage"
        print(
            f"Agent preflight failed at {stage} ({type(error).__name__}); "
            "check local inputs, dependencies, profile, home, and output permissions. "
            "No model request started.",
            file=sys.stderr,
        )
        if bound is not None:
            print(f"Retained agent run: {bound.run_directory}.", file=sys.stderr)
        return 1
    print(
        "Remote agent extraction: speech, subtitles, supplied descriptions, and profile text "
        "may be sent to Copilot; multimodal scope may also send selected frame images. "
        "Controller and isolated interpreter requests consume provider usage. "
        "Source URLs/links are not fetched.",
        file=sys.stderr,
    )
    print(
        f"Scope={settings.evidence_mode}; limits: tools={settings.max_tool_invocations}, "
        f"interpretations={settings.max_interpretation_calls}, "
        f"run={settings.run_timeout_seconds:g}s, media={settings.media_timeout_seconds:g}s, "
        f"recognition={settings.transcription_timeout_seconds:g}s, "
        f"interpretation={settings.timeout_seconds:g}s, "
        f"tool replies={settings.max_tool_reply_bytes} UTF-8 bytes. "
        "At most one controller plus one interpreter top-level SDK request; "
        "internal inference/token/billing usage is not capped by this request count.",
        file=sys.stderr,
    )
    print(
        f"Private inputs/evidence, traces, attempts, and failed media are retained without "
        f"automatic expiry under {bound.run_directory}. Nothing is encrypted automatically.",
        file=sys.stderr,
        flush=True,
    )
    try:
        output = asyncio.run(run_controller(collection.dispatcher))
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("Agent extraction cancelled; no successful reply.", file=sys.stderr)
        return 130
    except (
        AgentError,
        MediaStageError,
        InterpretationError,
        OSError,
        ValueError,
        TypeError,
    ) as error:
        print(
            f"Agent extraction failed ({type(error).__name__}); no successful reply.",
            file=sys.stderr,
        )
        if collection.dispatcher.remaining_seconds <= 0:
            print("Agent whole-run deadline exhausted.", file=sys.stderr)
        if collection.dispatcher.invocation_count > settings.max_tool_invocations:
            print("Agent tool-invocation budget exhausted.", file=sys.stderr)
        return 1
    finally:
        for entry in collection.dispatcher.trace:
            print(
                f"Agent tool {entry.tool}: {entry.outcome}; "
                f"elapsed={entry.elapsed_seconds:.3f}s; cache_hit={entry.cache_hit}.",
                file=sys.stderr,
            )
        print(
            f"Agent state={collection.dispatcher.state}; private trace: "
            f"{bound.run_directory / 'agent-run.json'}. "
            f"Any remaining temporary media: {bound.run_directory / 'temporary-media'}.",
            file=sys.stderr,
        )
    return _report_saved_reply(output, limitations=collection.limitations)


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="reels-to-text",
        description="Extract evidence-backed recommendations from local short videos.",
    )
    parser.add_argument("--version", action="version", version=version("reels-to-text"))
    commands = parser.add_subparsers(dest="command")
    probe = commands.add_parser("probe", help="Validate a local video without calling any model.")
    frames = commands.add_parser(
        "sample-frames", help="Sample timestamped frames without any model."
    )
    speech = commands.add_parser(
        "transcribe", help="Collect timestamped speech using a downloaded local multilingual model."
    )
    subtitles = commands.add_parser(
        "collect-subtitles", help="Collect embedded text tracks and optional supplied SRT/WebVTT."
    )
    description = commands.add_parser(
        "collect-description", help="Collect an optional supplied post description as untimed text."
    )
    collect = commands.add_parser(
        "collect-evidence", help="Collect and retain local evidence without interpretation."
    )
    extract = commands.add_parser(
        "extract",
        help="Process a local video or supported public video URL for a saved Hebrew reply.",
        description=(
            "Process a local video directly, or download a public Instagram, TikTok, or "
            "Facebook video via SoClip before extraction."
        ),
    )
    extract.add_argument(
        "video",
        metavar="PATH_OR_URL",
        help=(
            "Local video path, or a supported public HTTPS Instagram, TikTok, or Facebook "
            "video URL."
        ),
    )
    agent = commands.add_parser(
        "agent-extract", help="Opt into bounded agent-led extraction of a local video."
    )
    agent.add_argument("--evidence-mode", required=True, choices=["text-supported", "multimodal"])
    agent.add_argument("--run-timeout", type=_positive_timeout, default=1800.0, metavar="SECONDS")
    agent.add_argument("--max-tool-invocations", type=int, default=12)
    agent.add_argument("--max-interpretation-calls", type=int, default=1, choices=[1])
    agent.add_argument("--max-tool-reply-bytes", type=int, default=65_536)
    agent.add_argument("--zakira-executable", type=Path)
    agent.add_argument("--zakira-ffmpeg", type=Path)
    agent.add_argument("--zakira-ffprobe", type=Path)
    reinterpret = commands.add_parser(
        "reinterpret", help="Send retained evidence to Copilot without re-running media collection."
    )
    reinterpret.add_argument("run_directory", type=Path)
    for command in (speech, collect, extract, reinterpret, agent):
        command.add_argument(
            "--evidence-matching",
            action="store_true",
            help="Experimental short speech passages and frame/text matching; off by default.",
        )
    for command in (extract, reinterpret, agent):
        command.add_argument(
            "--copilot-home",
            type=Path,
            required=command is not extract,
            default=_DEFAULT_COPILOT_HOME if command is extract else None,
            help="Existing authenticated Copilot home."
            + (" Default: %(default)s." if command is extract else ""),
        )
        command.add_argument("--copilot-model", default=DEFAULT_COPILOT_MODEL)
        command.add_argument(
            "--interpretation-timeout", type=_positive_timeout, default=180.0, metavar="SECONDS"
        )
        command.add_argument(
            "--profile",
            default="travel",
            help="travel, restaurants, or a local UTF-8 JSON profile.",
        )
    for command in (extract, reinterpret):
        command.add_argument(
            "--evidence-scope",
            choices=["targeted", "text-only", "multimodal"],
            default=None,
            help=(
                "targeted text-first lookup, text-only interpretation, or full multimodal "
                "interpretation; reinterpret defaults to the retained legacy scope."
            ),
        )
    inspect = commands.add_parser(
        "inspect-bundle", help="Inspect retained evidence without original inputs or model calls."
    )
    inspect.add_argument("run_directory", type=Path)
    inspect.add_argument("--json", action="store_true", help="Print the retained manifest.")
    portable_ffmpeg = _PORTABLE_FFMPEG_BIN / "ffmpeg.exe"
    portable_ffprobe = _PORTABLE_FFMPEG_BIN / "ffprobe.exe"
    has_portable_pair = portable_ffmpeg.is_file() and portable_ffprobe.is_file()
    for command in (probe, frames, speech, subtitles, description, collect, agent):
        command.add_argument("video", type=Path)
    for command in (probe, frames, speech, subtitles, description, collect, extract, agent):
        use_portable = command is extract and has_portable_pair
        command.add_argument(
            "--ffmpeg", type=Path, default=portable_ffmpeg if use_portable else "ffmpeg"
        )
        command.add_argument(
            "--ffprobe", type=Path, default=portable_ffprobe if use_portable else "ffprobe"
        )
        command.add_argument(
            "--media-timeout", type=_positive_timeout, default=120, metavar="SECONDS"
        )
    for command in (frames, collect, extract, agent):
        command.add_argument(
            "--output",
            type=Path,
            required=command is not extract,
            default=_DEFAULT_OUTPUT if command is extract else None,
            help="Parent of new output." + (" Default: %(default)s." if command is extract else ""),
        )
        command.add_argument("--max-frames", type=int, default=40)
        command.add_argument("--max-edge", type=int, default=1280, metavar="PIXELS")
    for command in (frames, collect, extract):
        command.add_argument("--interval", type=float, default=5.0, metavar="SECONDS")
    for command in (collect, extract):
        command.add_argument(
            "--frame-mode",
            choices=["none", "interval", "multimodal"],
            default="interval" if command is collect else None,
            help=(
                "Use no frames, interval sampling, or explicit Zakira scenes plus decoded "
                "boundary frames."
            ),
        )
        command.add_argument("--zakira-executable", type=Path)
        command.add_argument("--zakira-ffmpeg", type=Path)
        command.add_argument("--zakira-ffprobe", type=Path)
    speech.add_argument("--output", type=Path, required=True, help="Parent of new temporary-media.")
    for command in (speech, collect, extract, agent):
        command.add_argument(
            "--model",
            required=command is not extract,
            default=str(_DEFAULT_SPEECH_MODEL) if command is extract else None,
            help="Downloaded multilingual model directory."
            + (" Default: %(default)s." if command is extract else ""),
        )
        command.add_argument(
            "--language", help="Language code (e.g. he or en); omit for detection."
        )
        command.add_argument("--cpu-threads", type=int, default=4)
        command.add_argument("--transcription-timeout", type=_positive_timeout, default=1200.0)
    speech.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    for command in (subtitles, collect, extract, agent):
        command.add_argument(
            "--subtitles", type=Path, help="Optional supplied UTF-8 SRT/WebVTT file."
        )
    for command in (collect, extract):
        command.add_argument(
            "--lookup-subtitles",
            action="store_true",
            help=(
                "Explicitly request remote subtitle lookup for --source-url "
                "(currently unsupported)."
            ),
        )
    subtitles.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    for command in (description, collect, extract, agent):
        command.add_argument(
            "--description-file", type=Path, help="Optional UTF-8 description file."
        )
        command.add_argument(
            "--source-url", help="Optional provenance URL; does not authorize retrieval."
        )
    description.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    args = parser.parse_args(argv)
    social_link = None
    if args.command == "extract":
        if "://" in args.video:
            try:
                social_link = parse_social_video_url(args.video)
            except ValueError as error:
                parser.error(str(error))
            if args.source_url is not None:
                parser.error("URL input supplies its own provenance; omit --source-url.")
            args.source_url = social_link.url
        else:
            args.video = Path(args.video)
    if args.command == "extract" and args.evidence_scope is None:
        args.evidence_scope = "targeted"
    if args.command == "extract" and args.frame_mode is None:
        args.frame_mode = (
            "none"
            if args.evidence_scope in {"targeted", "text-only"}
            else "multimodal"
            if args.evidence_scope == "multimodal"
            else "interval"
        )
    if (
        args.command in ("collect-evidence", "extract")
        and args.lookup_subtitles
        and not args.source_url
    ):
        parser.error("--lookup-subtitles requires --source-url for the intended source.")
    if (
        args.command == "extract"
        and args.evidence_scope == "multimodal"
        and args.frame_mode != "multimodal"
    ):
        parser.error("Full multimodal extraction requires --frame-mode multimodal (Zakira).")
    if (
        args.command == "extract"
        and args.evidence_scope == "targeted"
        and args.frame_mode != "none"
    ):
        parser.error(
            "Targeted extraction cannot use full interval sampling; use the targeted pass."
        )
    if (
        args.command == "extract"
        and args.evidence_scope == "text-only"
        and args.frame_mode != "none"
    ):
        parser.error("Text-only extraction cannot collect frames; use --frame-mode none.")
    if args.command == "agent-extract":
        return _agent_extract(args, parser)
    copilot_settings = None
    profile = None
    if args.command in ("extract", "reinterpret"):
        try:
            copilot_settings = CopilotSettings(
                home=str(args.copilot_home),
                model=args.copilot_model,
                timeout_seconds=args.interpretation_timeout,
                evidence_matching=args.evidence_matching,
            )
        except ValidationError as error:
            parser.error(f"Invalid Copilot settings: {error}")
        try:
            profile = load_profile(args.profile)
        except InterpretationError as error:
            print(f"Profile selection failed: {error}", file=sys.stderr)
            return 1
    if args.command == "reinterpret":
        assert copilot_settings is not None and profile is not None
        return _interpret_run(args.run_directory, copilot_settings, profile, args.evidence_scope)
    downloaded_platform = None
    description_origin: DescriptionOrigin = "user_supplied"
    if social_link is not None:
        print(
            f"Remote download: resolving the supplied public {social_link.platform} link and "
            "sending its direct video URL to SoClip. This request can consume provider usage.",
            file=sys.stderr,
            flush=True,
        )
        try:
            resolved_url = resolve_social_video_url(social_link.url)
            args.source_url = resolved_url
            args.video, provider_description = download_social_video(
                resolved_url,
                args.output,
                use_provider_description=args.description_file is None,
            )
        except (MediaStageError, OSError) as error:
            print(f"Media acquisition failed: {error}", file=sys.stderr)
            return 1
        downloaded_platform = social_link.platform
        if provider_description is not None:
            args.description_file = provider_description
            description_origin = "soclip"
    if args.command == "inspect-bundle":
        try:
            manifest = load_manifest(args.run_directory)
        except MediaStageError as error:
            print(f"Evidence inspection failed at {error}", file=sys.stderr)
            return 1
        if args.json:
            print(manifest.model_dump_json(indent=2))
        else:
            bundle = manifest.bundle
            print(f"Retained evidence: {args.run_directory}; schema={bundle.schema_version}.")
            print(f"Source: {bundle.source.path}; SHA-256={bundle.source.sha256}.")
            print(f"Duration: {bundle.duration_seconds:g}s; URL provenance: {bundle.source.url}.")
            for item in bundle.evidence:
                if isinstance(item, FrameEvidence):
                    print(f"{item.id}: {item.timestamp_seconds:.6f}s; {item.path}")
                elif isinstance(item, PostDescriptionEvidence):
                    origin = (
                        "SoClip-provided post title"
                        if item.origin == "soclip"
                        else "user-supplied description"
                    )
                    print(f"{item.id}: untimed {origin} (not live-post verified).")
                    print(item.text)
                else:
                    print(
                        f"{item.id} ({item.kind}): "
                        f"{item.start_seconds:.3f}-{item.end_seconds:.3f}s; {item.text}"
                    )
            print("Retained evidence only; original inputs and source URLs were not accessed.")
        return 0
    if args.command in (
        "probe",
        "sample-frames",
        "transcribe",
        "collect-subtitles",
        "collect-description",
        "collect-evidence",
        "extract",
    ):
        tools = MediaTools(
            ffmpeg=args.ffmpeg, ffprobe=args.ffprobe, timeout_seconds=args.media_timeout
        )
        settings = None
        speech_settings = None
        zakira_settings = None
        if args.command in ("sample-frames", "collect-evidence", "extract"):
            try:
                settings = FrameSamplingSettings(
                    interval_seconds=args.interval,
                    max_frames=args.max_frames,
                    max_edge=args.max_edge,
                )
            except ValidationError as error:
                parser.error(f"Invalid frame sampling settings: {error}")
        if args.command in ("collect-evidence", "extract"):
            overrides = {
                key: str(value)
                for key, value in {
                    "executable": args.zakira_executable,
                    "ffmpeg": args.zakira_ffmpeg,
                    "ffprobe": args.zakira_ffprobe,
                }.items()
                if value is not None
            }
            if args.frame_mode == "multimodal":
                defaults = ZakiraSettings.project_local(Path.cwd()).model_dump()
                try:
                    zakira_settings = ZakiraSettings(
                        **{
                            **defaults,
                            **overrides,
                            "max_frames": settings.max_frames,
                            "max_edge": settings.max_edge,
                        }
                    )
                except ValidationError as error:
                    parser.error(f"Invalid Zakira settings: {error}")
            elif overrides:
                parser.error("Zakira executable options require --frame-mode multimodal.")
        if args.command in ("transcribe", "collect-evidence", "extract"):
            try:
                speech_settings = TranscriptionSettings(
                    model=args.model,
                    language=args.language,
                    cpu_threads=args.cpu_threads,
                    timeout_seconds=args.transcription_timeout,
                    evidence_matching=args.evidence_matching,
                )
            except ValidationError as error:
                parser.error(f"Invalid transcription settings: {error}")
        try:
            if args.command in ("collect-evidence", "extract"):
                assert speech_settings is not None
                run = collect_evidence(
                    args.video,
                    args.output,
                    speech_settings=speech_settings,
                    frame_settings=settings,
                    tools=tools,
                    supplied_subtitles=args.subtitles,
                    description_file=args.description_file,
                    description_origin=description_origin,
                    source_url=args.source_url,
                    request_subtitle_lookup=args.lookup_subtitles,
                    frame_mode=args.frame_mode,
                    zakira_settings=zakira_settings,
                )
                collection = load_manifest(run).collection
                if collection is not None and collection.embedded_subtitles.status == "unusable":
                    print(
                        "Embedded subtitles were unusable: "
                        f"{collection.embedded_subtitles.failure_reason}; "
                        f"speech routing={collection.speech.routing_reason}.",
                        file=sys.stderr,
                    )
                if args.lookup_subtitles:
                    print(
                        "Subtitle lookup outcome: unsupported; no permitted route currently "
                        "returns genuine timed cues. Local subtitle discovery still ran.",
                        file=sys.stderr,
                    )
                if args.command == "extract":
                    assert (
                        copilot_settings is not None
                        and profile is not None
                        and args.evidence_scope is not None
                    )
                    print(f"Evidence bundle saved at {run}.", file=sys.stderr)
                    return _extract_run(
                        run,
                        args.video,
                        copilot_settings,
                        profile,
                        args.evidence_scope,
                        tools,
                        downloaded_platform=downloaded_platform,
                    )
                print(f"Evidence bundle saved at {run}.")
                print(
                    "Evidence only: no interpretation was requested; use reinterpret to continue."
                )
                print("Sampling may miss brief content; resized frames may obscure small text.")
                print("Temporary audio is retained until a durable successful interpretation.")
                return 0
            video = probe_video(args.video, tools=tools)
            if args.command == "collect-description":
                collected = collect_description(args.description_file, source_url=args.source_url)
                if args.json:
                    print(collected.model_dump_json(indent=2))
                else:
                    print(f"Post description: {collected.status}.")
                    for item in collected.evidence:
                        print(f"{item.id}: untimed user-supplied text; {item.source.path}")
                        print(item.text)
                        print("Association is user-supplied, not verified against a live post.")
                        print("Source URLs and links are provenance/text only; not fetched.")
                return 0
            if args.command == "collect-subtitles":
                collection = collect_subtitles(video, supplied_path=args.subtitles, tools=tools)
                if args.json:
                    print(collection.model_dump_json(indent=2))
                else:
                    for label, track in (
                        ("Embedded", collection.embedded),
                        ("Supplied", collection.supplied),
                    ):
                        print(
                            f"{label} subtitles: {track.status}; "
                            f"stream={track.stream_index}; codec={track.codec}."
                        )
                        for item in track.evidence:
                            print(
                                f"{item.id}: {item.start_seconds:.3f}-{item.end_seconds:.3f}s; "
                                f"{item.text}"
                            )
                return 0
            if args.command == "transcribe":
                assert speech_settings is not None
                result = transcribe_video(video, args.output, settings=speech_settings, tools=tools)
                if args.json:
                    print(result.model_dump_json(indent=2))
                else:
                    print(f"Speech: {result.status}; elapsed={result.elapsed_seconds:.2f}s.")
                    for item in result.evidence:
                        print(
                            f"{item.id}: {item.start_seconds:.3f}-{item.end_seconds:.3f}s; "
                            f"{item.text}"
                        )
                    if result.temporary_audio_path is not None:
                        print(f"Application-owned audio retained at {result.temporary_audio_path}.")
                return 0
            if args.command == "sample-frames":
                evidence = sample_frames(video, args.output, tools=tools, settings=settings)
                print(f"Saved {len(evidence)} frames under the output directory.")
                for item in evidence:
                    print(f"{item.id}: {item.timestamp_seconds:.6f}s; {item.path}")
                print("Sampling can miss brief visual content; resizing can obscure small text.")
                return 0
        except MediaStageError as error:
            print(f"Video processing failed at {error}", file=sys.stderr)
            return 1
        audio = "present" if video.has_audio else "absent"
        print(f"Video accepted: duration={video.duration_seconds:g}s; audio={audio}.")
        print("Input validation only; no evidence or recommendations have been extracted.")
        return 0
    parser.print_help()
    return 0
