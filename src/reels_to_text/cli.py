"""Local command-line entry point."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from importlib.metadata import version
from io import TextIOWrapper
from pathlib import Path

from pydantic import ValidationError

from reels_to_text.bundles import collect_evidence, load_manifest
from reels_to_text.copilot_adapter import DEFAULT_COPILOT_MODEL, CopilotSettings
from reels_to_text.descriptions import collect_description
from reels_to_text.extraction import reinterpret_bundle
from reels_to_text.frames import FrameSamplingSettings, sample_frames
from reels_to_text.interpretation import InterpretationError
from reels_to_text.media import MediaStageError, MediaTools, probe_video
from reels_to_text.models import FrameEvidence, PostDescriptionEvidence
from reels_to_text.profiles import ExtractionProfile, load_profile
from reels_to_text.speech import TranscriptionSettings, transcribe_video
from reels_to_text.subtitles import collect_subtitles


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
        MediaTools(timeout_seconds=timeout)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Timeout must be finite and positive.") from error
    return timeout


def _interpret_run(run: Path, settings: CopilotSettings, profile: ExtractionProfile) -> int:
    print(
        "Remote interpretation: selected text and frame images, including retained "
        "post descriptions, will be sent to Copilot and consume provider usage. "
        "Source URLs and links are not fetched.",
        file=sys.stderr,
        flush=True,
    )
    try:
        output = asyncio.run(reinterpret_bundle(run, settings=settings, profile=profile))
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
    print(output.reply_he)
    print(f"Result and reply saved at {output.attempt_directory}.", file=sys.stderr)
    print("Sampling/resizing may hide brief or small text.", file=sys.stderr)
    if output.cleanup_errors:
        print("Extraction succeeded; temporary-media cleanup is incomplete.", file=sys.stderr)
        for error in output.cleanup_errors:
            print(error, file=sys.stderr)
        return 2
    print(
        "Temporary-media cleanup complete; inputs and retained evidence preserved.", file=sys.stderr
    )
    return 0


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
        "extract", help="Collect local evidence, then send it to Copilot for a saved Hebrew reply."
    )
    reinterpret = commands.add_parser(
        "reinterpret", help="Send retained evidence to Copilot without re-running media collection."
    )
    reinterpret.add_argument("run_directory", type=Path)
    for command in (speech, collect, extract, reinterpret):
        command.add_argument(
            "--evidence-matching",
            action="store_true",
            help="Experimental short speech passages and frame/text matching; off by default.",
        )
    for command in (extract, reinterpret):
        command.add_argument(
            "--copilot-home", type=Path, required=True, help="Existing authenticated Copilot home."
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
    inspect = commands.add_parser(
        "inspect-bundle", help="Inspect retained evidence without original inputs or model calls."
    )
    inspect.add_argument("run_directory", type=Path)
    inspect.add_argument("--json", action="store_true", help="Print the retained manifest.")
    for command in (probe, frames, speech, subtitles, description, collect, extract):
        command.add_argument("video", type=Path)
        command.add_argument("--ffmpeg", type=Path, default="ffmpeg")
        command.add_argument("--ffprobe", type=Path, default="ffprobe")
        command.add_argument(
            "--media-timeout", type=_positive_timeout, default=120, metavar="SECONDS"
        )
    for command in (frames, collect, extract):
        command.add_argument("--output", type=Path, required=True, help="Parent of new output.")
        command.add_argument("--interval", type=float, default=5.0, metavar="SECONDS")
        command.add_argument("--max-frames", type=int, default=40)
        command.add_argument("--max-edge", type=int, default=1280, metavar="PIXELS")
    speech.add_argument("--output", type=Path, required=True, help="Parent of new temporary-media.")
    for command in (speech, collect, extract):
        command.add_argument(
            "--model", required=True, help="Downloaded multilingual model directory."
        )
        command.add_argument(
            "--language", help="Language code (e.g. he or en); omit for detection."
        )
        command.add_argument("--cpu-threads", type=int, default=4)
        command.add_argument("--transcription-timeout", type=_positive_timeout, default=1200.0)
    speech.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    for command in (subtitles, collect, extract):
        command.add_argument(
            "--subtitles", type=Path, help="Optional supplied UTF-8 SRT/WebVTT file."
        )
    subtitles.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    for command in (description, collect, extract):
        command.add_argument(
            "--description-file", type=Path, help="Optional UTF-8 description file."
        )
        command.add_argument("--source-url", help="Optional provenance only; never fetched.")
    description.add_argument("--json", action="store_true", help="Print stage data as UTF-8 JSON.")
    args = parser.parse_args(argv)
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
        return _interpret_run(args.run_directory, copilot_settings, profile)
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
                    print(f"{item.id}: untimed user-supplied description (not live-post verified).")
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
        if args.command in ("sample-frames", "collect-evidence", "extract"):
            try:
                settings = FrameSamplingSettings(
                    interval_seconds=args.interval,
                    max_frames=args.max_frames,
                    max_edge=args.max_edge,
                )
            except ValidationError as error:
                parser.error(f"Invalid frame sampling settings: {error}")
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
                    source_url=args.source_url,
                )
                if args.command == "extract":
                    assert copilot_settings is not None and profile is not None
                    print(f"Evidence bundle saved at {run}.", file=sys.stderr)
                    return _interpret_run(run, copilot_settings, profile)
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
