import hashlib
import json
import socket
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.bundles import collect_evidence, load_bundle, load_manifest, save_bundle
from reels_to_text.cli import main
from reels_to_text.descriptions import collect_description
from reels_to_text.media import MediaStageError, MediaStream, MediaTools, ProbedVideo
from reels_to_text.models import (
    EvidenceBundle,
    FrameEvidence,
    SourceIdentity,
    TextEvidence,
)
from reels_to_text.speech import TranscriptionResult, TranscriptionSettings
from reels_to_text.subtitles import SubtitleCollection, SubtitleTrackResult
from reels_to_text.workspace import source_identity
from reels_to_text.zakira import (
    FrameMapping,
    VisualProvenance,
    ZakiraFrameCollection,
)


@pytest.fixture
def collected(tmp_path):
    source = tmp_path / "input \u05e1\u05e8\u05d8.mp4"
    source.write_bytes(b"untouched user video")
    description = tmp_path / "post \u05ea\u05d9\u05d0\u05d5\u05e8.description"
    description.write_bytes(
        b"\xef\xbb\xbf"
        + " \u05de\u05d5\u05de\u05dc\u05e5 Bangkok\r\nhttps://example.invalid/ \n".encode("utf-8")
    )
    subtitles = tmp_path / "input.srt"
    subtitles.write_bytes(b"1\n00:00:00,000 --> 00:00:01,000\nBangkok\n")
    frames = tmp_path / "sampled"
    frame = frames / "frames" / "frame-001.jpg"
    frame.parent.mkdir(parents=True)
    frame.write_bytes(b"retained original sampled frame bytes")
    bundle = EvidenceBundle(
        schema_version=2,
        source=SourceIdentity(
            path=str(source),
            sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            url="https://example.invalid/reel/provenance",
        ),
        duration_seconds=2.0,
        evidence=[
            TextEvidence(
                id="speech-001",
                kind="speech",
                start_seconds=0.0,
                end_seconds=1.0,
                text="\u05d4\u05de\u05dc\u05e6\u05d4 Bangkok",
            ),
            FrameEvidence(
                id="frame-001",
                kind="frame",
                timestamp_seconds=0.0,
                path=str(Path("frames") / "frame-001.jpg"),
            ),
            *collect_description(description, source_url="https://example.invalid/post").evidence,
        ],
    )
    return bundle, frames, [source, description, subtitles, frame]


def test_round_trip_retains_text_provenance_and_frame_bytes_without_originals(
    collected, tmp_path, monkeypatch
):
    bundle, frames, inputs = collected
    originals = {path: path.read_bytes() for path in inputs}
    network = Mock(side_effect=AssertionError("URLs and instructions are data only."))
    monkeypatch.setattr(socket.socket, "connect", network)
    run = save_bundle(bundle, tmp_path / "runs \u05e8\u05d9\u05e6\u05d5\u05ea", frame_root=frames)
    assert load_bundle(run) == bundle
    assert (run / bundle.evidence[1].path).read_bytes() == originals[inputs[-1]]
    assert all(path.read_bytes() == raw for path, raw in originals.items())
    for path in inputs:
        path.unlink()
    monkeypatch.setattr(
        MediaTools, "run", Mock(side_effect=AssertionError("Inspection is offline."))
    )
    relocated = run.rename(run.parent / "moved retained run")
    assert load_bundle(relocated) == bundle
    assert load_manifest(relocated).collection is None
    network.assert_not_called()


def test_collection_can_retain_text_without_sampling_any_frames(collected, tmp_path, monkeypatch):
    _, _, inputs = collected
    source = inputs[0]
    video = ProbedVideo(source, 2.0, 0, ())
    subtitles = SubtitleCollection(
        embedded=SubtitleTrackResult(status="absent"),
        supplied=SubtitleTrackResult(status="absent"),
    )
    speech_settings = TranscriptionSettings(model="unused-local-model")
    monkeypatch.setattr("reels_to_text.bundles.probe_video", lambda *_args, **_kwargs: video)
    monkeypatch.setattr(
        "reels_to_text.bundles.collect_subtitles",
        lambda *_args, **_kwargs: subtitles,
    )
    monkeypatch.setattr(
        "reels_to_text.bundles.transcribe_video",
        lambda *_args, **_kwargs: TranscriptionResult(
            status="no_audio", evidence=[], settings=speech_settings, elapsed_seconds=0.0
        ),
    )
    monkeypatch.setattr(
        "reels_to_text.bundles.sample_frames",
        lambda *_args, **_kwargs: pytest.fail("No frame sampling is allowed in this mode."),
    )
    run = collect_evidence(
        source,
        tmp_path / "runs",
        speech_settings=speech_settings,
        frame_mode="none",
    )
    manifest = load_manifest(run)
    assert not any(isinstance(item, FrameEvidence) for item in manifest.bundle.evidence)
    assert manifest.collection.frame_mode == "none"


def test_unique_runs_never_replace_prior_evidence(collected, tmp_path):
    bundle, frames, _ = collected
    first = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    before = (first / "manifest.json").read_bytes()
    second = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    assert first != second
    assert (first / "manifest.json").read_bytes() == before
    assert load_bundle(first) == load_bundle(second) == bundle


def test_shared_frame_paths_are_retained_once_without_losing_identifiers(collected, tmp_path):
    bundle, frames, _ = collected
    other = bundle.evidence[1].model_copy(update={"id": "frame-002", "timestamp_seconds": 1.0})
    bundle = bundle.model_copy(update={"evidence": [*bundle.evidence, other]})
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    assert load_bundle(run) == bundle
    assert len(list((run / "frames").iterdir())) == 1


@pytest.mark.parametrize("version", [1, 2])
def test_legacy_bare_bundle_read_keeps_version_and_saved_input(collected, tmp_path, version):
    bundle, frames, _ = collected
    bundle = bundle.model_copy(
        update={
            "schema_version": version,
            "evidence": bundle.evidence[:2],
        }
    )
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    target = run / "manifest.json"
    target.write_text(bundle.model_dump_json(indent=4), encoding="utf-8")
    before = target.read_bytes()
    assert load_bundle(run) == bundle
    assert load_bundle(run).schema_version == version
    assert target.read_bytes() == before


@pytest.mark.parametrize("failure", ["copy", "fsync", "rename"])
def test_persistence_failure_never_commits_success_or_modifies_sources(
    collected, tmp_path, monkeypatch, failure
):
    bundle, frames, inputs = collected
    originals = {path: path.read_bytes() for path in inputs}
    fail = Mock(side_effect=OSError("Simulated storage failure"))
    if failure == "copy":
        monkeypatch.setattr("reels_to_text.bundles.shutil.copyfileobj", fail)
    elif failure == "fsync":
        monkeypatch.setattr("reels_to_text.bundles.os.fsync", fail)
    else:
        monkeypatch.setattr(Path, "replace", fail)
    output = tmp_path / "runs"
    with pytest.raises(MediaStageError) as exc:
        save_bundle(bundle, output, frame_root=frames)
    assert exc.value.stage == "storage"
    run = next(output.iterdir())
    assert str(run) in str(exc.value)
    assert not (run / "manifest.json").exists()
    assert all(path.read_bytes() == raw for path, raw in originals.items())
    with pytest.raises(MediaStageError, match="Cannot load"):
        load_bundle(run)


@pytest.mark.parametrize(
    "failure", ["missing", "empty", "escape", "unknown", "bad_json", "version"]
)
def test_invalid_or_incomplete_retained_data_fails_explicitly(collected, tmp_path, failure):
    bundle, frames, _ = collected
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    target = run / "manifest.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    if failure == "missing":
        (run / bundle.evidence[1].path).unlink()
    elif failure == "empty":
        (run / bundle.evidence[1].path).write_bytes(b"")
    elif failure == "escape":
        data["bundle"]["evidence"][1]["path"] = r"..\outside.jpg"
    elif failure == "unknown":
        data["bundle"]["schema_version"] = 3
    elif failure == "version":
        data["manifest_version"] = True
    target.write_text("not JSON" if failure == "bad_json" else json.dumps(data), encoding="utf-8")
    before = target.read_bytes()
    with pytest.raises(MediaStageError) as exc:
        load_bundle(run)
    assert exc.value.stage == "storage"
    assert target.read_bytes() == before


def test_unreadable_manifest_is_not_reported_as_empty(collected, tmp_path, monkeypatch):
    bundle, frames, _ = collected
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    monkeypatch.setattr(Path, "read_text", Mock(side_effect=PermissionError("Denied")))
    with pytest.raises(MediaStageError, match="Cannot load"):
        load_bundle(run)


@pytest.mark.parametrize("as_json", [True, False])
def test_inspection_cli_needs_no_original_inputs_or_media_tools(
    collected, tmp_path, monkeypatch, capsys, as_json
):
    bundle, frames, inputs = collected
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)
    for path in inputs:
        path.unlink()
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", Mock(side_effect=AssertionError("Do not probe."))
    )
    assert main(["inspect-bundle", str(run), *(["--json"] if as_json else [])]) == 0
    output = capsys.readouterr().out
    if as_json:
        wire = json.loads(output)
        assert wire["bundle"]["evidence"][-1]["text"] == bundle.evidence[-1].text
        assert wire["bundle"]["source"]["url"] == bundle.source.url
    else:
        assert "untimed user-supplied description" in output
        assert bundle.evidence[-1].text in output
        assert "frame-001" in output


def test_inspection_identifies_provider_supplied_post_title(collected, tmp_path, capsys):
    bundle, frames, _ = collected
    description = next(item for item in bundle.evidence if item.kind == "post_description")
    provider_description = description.model_copy(update={"origin": "soclip"})
    bundle = bundle.model_copy(
        update={
            "evidence": [
                provider_description if item.id == description.id else item
                for item in bundle.evidence
            ]
        }
    )
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frames)

    assert main(["inspect-bundle", str(run)]) == 0
    output = capsys.readouterr().out
    assert "untimed SoClip-provided post title" in output
    assert "untimed user-supplied description" not in output
    assert description.text in output


def test_inspection_failure_is_nonzero(tmp_path, capsys):
    assert main(["inspect-bundle", str(tmp_path / "missing")]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failed at storage" in output.err


def test_failed_collection_keeps_diagnostic_workspace_without_success(
    collected, tmp_path, monkeypatch
):
    bundle, _, _ = collected
    source = Path(bundle.source.path)
    monkeypatch.setattr(
        "reels_to_text.bundles.probe_video",
        lambda *args, **kwargs: ProbedVideo(source, 2.0, 0, ()),
    )

    def fail(*args, **kwargs):
        raise MediaStageError("subtitles", "Malformed supplied subtitle file.")

    monkeypatch.setattr("reels_to_text.bundles.collect_subtitles", fail)
    never = Mock(side_effect=AssertionError("Failed collection must stop."))
    monkeypatch.setattr("reels_to_text.bundles.transcribe_video", never)
    output = tmp_path / "runs"
    with pytest.raises(MediaStageError) as exc:
        collect_evidence(
            source,
            output,
            speech_settings=TranscriptionSettings(model="local-model"),
        )
    run = next(output.iterdir())
    assert str(run) in str(exc.value)
    assert exc.value.stage == "subtitles"
    assert not (run / "manifest.json").exists()
    assert source.read_bytes() == b"untouched user video"
    never.assert_not_called()


def test_collection_cli_failure_discloses_run_without_success(monkeypatch, tmp_path, capsys):
    def collect(*args, **kwargs):
        raise MediaStageError("transcription", f"Recognizer failed; run remains at {tmp_path}.")

    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
    assert (
        main(
            [
                "collect-evidence",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert not output.out
    assert "failed at transcription" in output.err
    assert str(tmp_path) in output.err


@pytest.mark.parametrize("with_description", [False, True])
@pytest.mark.parametrize("lookup_requested", [False, True])
def test_real_silent_collection_retains_stages_settings_and_optional_text(
    real_tools, tmp_path, monkeypatch, capsys, with_description, lookup_requested
):
    source = tmp_path / "video \u05e1\u05e8\u05d8.mkv"
    real_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x64:r=4",
            "-t",
            "2",
            "-c:v",
            "ffv1",
            "-an",
            str(source),
        ],
        stage="input",
    )
    description = tmp_path / "post.description"
    description.write_bytes(" \u05d4\u05de\u05dc\u05e6\u05d4 Bangkok\r\n".encode("utf-8"))
    subtitles = tmp_path / "input.srt"
    subtitles.write_bytes(b"1\n00:00:00,100 --> 00:00:01,000\nBangkok\n")
    originals = {path: path.read_bytes() for path in (source, description, subtitles)}
    network = Mock(side_effect=AssertionError("No URL requests."))
    monkeypatch.setattr(socket.socket, "connect", network)
    monkeypatch.setattr(
        "reels_to_text.speech._recognize", Mock(side_effect=AssertionError("No audio."))
    )
    output = tmp_path / "runs"
    assert (
        main(
            [
                "collect-evidence",
                str(source),
                "--output",
                str(output),
                "--model",
                "not-downloaded",
                "--subtitles",
                str(subtitles),
                "--source-url",
                "https://example.invalid/reel",
                *(["--lookup-subtitles"] if lookup_requested else []),
                "--ffmpeg",
                str(real_tools.ffmpeg),
                "--ffprobe",
                str(real_tools.ffprobe),
                *(["--description-file", str(description)] if with_description else []),
            ]
        )
        == 0
    )
    assert "Evidence bundle saved at" in capsys.readouterr().out
    run = next(output.iterdir())
    manifest = load_manifest(run)
    assert manifest.collection.speech.status == "no_audio"
    assert manifest.collection.speech.routing_reason == "no_audio"
    assert manifest.collection.speech.caption_coverage == "unknown"
    assert manifest.collection.embedded_subtitles.status == "absent"
    assert manifest.collection.subtitle_lookup.status == (
        "unsupported" if lookup_requested else "not_requested"
    )
    if lookup_requested:
        assert "No permitted route" in manifest.collection.subtitle_lookup.reason
    else:
        assert "not requested" in manifest.collection.subtitle_lookup.reason
    assert manifest.collection.subtitle_lookup.limits.max_attempts == 1
    assert manifest.collection.supplied_subtitles.status == "collected"
    assert (
        manifest.collection.supplied_subtitles.source.sha256
        == hashlib.sha256(originals[subtitles]).hexdigest()
    )
    assert manifest.collection.description_status == ("collected" if with_description else "absent")
    assert manifest.collection.frame_settings.max_frames == 40
    assert manifest.collection.speech.settings.model == "not-downloaded"
    assert all(value >= 0 for value in manifest.collection.stage_seconds.values())
    assert manifest.bundle.source.url == "https://example.invalid/reel"
    assert all(path.read_bytes() == raw for path, raw in originals.items())
    assert not (run / "temporary-media").exists()
    if manifest.collection is not None:
        persisted = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        del persisted["collection"]["subtitle_lookup"]
        (run / "manifest.json").write_text(json.dumps(persisted), encoding="utf-8")
        assert load_manifest(run).collection.subtitle_lookup.status == "legacy_unknown"
    for path in originals:
        path.unlink()
    assert load_bundle(run) == manifest.bundle
    assert any(item.kind == "frame" for item in manifest.bundle.evidence)
    assert (
        any(item.kind == "post_description" for item in manifest.bundle.evidence)
        == with_description
    )
    network.assert_not_called()


def test_remote_subtitle_lookup_requires_an_explicit_source(monkeypatch, tmp_path):
    collection = Mock(side_effect=AssertionError("Invalid lookup request must stop first."))
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collection)
    with pytest.raises(SystemExit):
        main(
            [
                "collect-evidence",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--lookup-subtitles",
            ]
        )
    collection.assert_not_called()


@pytest.mark.parametrize(
    ("track_status", "expected_availability", "expected_reason"),
    [
        ("absent", "absent", "captions_absent"),
        ("unsupported", "unusable", "captions_unusable"),
        ("empty", "unusable", "captions_unusable"),
        ("unusable", "unusable", "captions_unusable"),
        ("collected", "available", "supplement_unverified_coverage"),
    ],
)
def test_audio_routing_runs_asr_after_discovery_and_retains_both_sources(
    monkeypatch, tmp_path, track_status, expected_availability, expected_reason
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"untouched source")
    video = ProbedVideo(
        source,
        10.0,
        0,
        (
            MediaStream(index=0, codec_type="video", codec_name="h264"),
            MediaStream(index=1, codec_type="audio", codec_name="aac"),
        ),
    )
    cue = TextEvidence(
        id="embedded-subtitle-001",
        kind="embedded_subtitle",
        start_seconds=1.0,
        end_seconds=2.0,
        text="Caption text",
    )
    speech = TextEvidence(
        id="speech-001",
        kind="speech",
        start_seconds=1.0,
        end_seconds=2.0,
        text="Recognized speech",
    )
    events = []
    subtitles = SubtitleCollection(
        embedded=SubtitleTrackResult(
            status=track_status,
            evidence=[cue] if track_status == "collected" else [],
        ),
        supplied=SubtitleTrackResult(status="absent"),
    )
    monkeypatch.setattr("reels_to_text.bundles.probe_video", lambda *_args, **_kwargs: video)
    monkeypatch.setattr(
        "reels_to_text.bundles.collect_subtitles",
        lambda *_args, **_kwargs: (events.append("subtitles"), subtitles)[1],
    )
    monkeypatch.setattr("reels_to_text.bundles.sample_frames", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        "reels_to_text.bundles.transcribe_video",
        lambda *_args, **_kwargs: (
            events.append("asr"),
            TranscriptionResult(
                status="transcribed",
                evidence=[speech],
                settings=TranscriptionSettings(model="local-model"),
                elapsed_seconds=0.1,
            ),
        )[1],
    )

    run = collect_evidence(
        source,
        tmp_path / "runs",
        speech_settings=TranscriptionSettings(model="local-model"),
    )
    manifest = load_manifest(run)
    assert events.index("subtitles") < events.index("asr")
    assert manifest.collection.speech.status == "transcribed"
    assert manifest.collection.speech.caption_availability == expected_availability
    assert manifest.collection.speech.caption_coverage == "unknown"
    assert manifest.collection.speech.routing_reason == expected_reason
    assert any(item.kind == "speech" for item in manifest.bundle.evidence)
    assert any(item.kind == "embedded_subtitle" for item in manifest.bundle.evidence) == (
        track_status == "collected"
    )
    assert source.read_bytes() == b"untouched source"


def test_selected_recognizer_failure_remains_a_collection_failure(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"untouched source")
    video = ProbedVideo(
        source,
        10.0,
        0,
        (
            MediaStream(index=0, codec_type="video", codec_name="h264"),
            MediaStream(index=1, codec_type="audio", codec_name="aac"),
        ),
    )
    cue = TextEvidence(
        id="supplied-subtitle-001",
        kind="supplied_subtitle",
        start_seconds=1.0,
        end_seconds=2.0,
        text="Caption text",
    )
    subtitles = SubtitleCollection(
        embedded=SubtitleTrackResult(status="absent"),
        supplied=SubtitleTrackResult(status="collected", evidence=[cue]),
    )
    monkeypatch.setattr("reels_to_text.bundles.probe_video", lambda *_args, **_kwargs: video)
    monkeypatch.setattr(
        "reels_to_text.bundles.collect_subtitles", lambda *_args, **_kwargs: subtitles
    )
    monkeypatch.setattr("reels_to_text.bundles.sample_frames", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        "reels_to_text.bundles.transcribe_video",
        Mock(side_effect=MediaStageError("transcription", "Recognizer failed.")),
    )
    with pytest.raises(MediaStageError, match="Recognizer failed"):
        collect_evidence(
            source,
            tmp_path / "runs",
            speech_settings=TranscriptionSettings(model="local-model"),
        )
    run = next((tmp_path / "runs").iterdir())
    assert not (run / "manifest.json").exists()
    assert source.read_bytes() == b"untouched source"


def test_multimodal_collection_uses_zakira_and_retains_actual_frame_provenance(
    monkeypatch, tmp_path, fake_zakira_binding
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"untouched source")
    video = ProbedVideo(
        source,
        10.0,
        0,
        (MediaStream(index=0, codec_type="video", codec_name="h264"),),
    )
    frames = [
        FrameEvidence(
            id=f"frame-{index:03d}",
            kind="frame",
            timestamp_seconds=timestamp,
            path=f"zakira/runs/scenes/frames/frame-{index:03d}.jpg",
        )
        for index, timestamp in ((1, 0.125), (2, 9.875))
    ]
    binding = fake_zakira_binding
    identity = source_identity(source)
    provenance = VisualProvenance(
        backend=binding,
        source=identity,
        staged_source=identity,
        original_artifacts=["zakira/runs/scenes/frame-capture.json"],
        mappings=[
            FrameMapping(
                application_id=frame.id,
                external_id=f"scene-{index}",
                role="first" if index == 1 else "last",
                decoded_index=index - 1,
                timestamp_seconds=frame.timestamp_seconds,
                path=frame.path,
            )
            for index, frame in enumerate(frames, start=1)
        ],
        warnings=[],
        elapsed_seconds=0.1,
    )
    sampled = Mock(side_effect=AssertionError("Full multimodal mode cannot use intervals."))

    def collect_visual(probed, run, supplied_binding, *, timeout):
        assert probed is video
        assert supplied_binding == binding
        assert timeout == 120
        for frame in frames:
            path = run / frame.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic retained image")
        return ZakiraFrameCollection(evidence=frames, provenance=provenance)

    monkeypatch.setattr("reels_to_text.bundles.probe_video", lambda *_args, **_kwargs: video)
    monkeypatch.setattr("reels_to_text.bundles.sample_frames", sampled)
    monkeypatch.setattr("reels_to_text.bundles.preflight_zakira", Mock(return_value=binding))
    monkeypatch.setattr("reels_to_text.bundles.collect_zakira_frames", collect_visual)
    run = collect_evidence(
        source,
        tmp_path / "runs",
        speech_settings=TranscriptionSettings(model="local-model"),
        frame_mode="multimodal",
        zakira_settings=binding.settings,
    )
    manifest = load_manifest(run)
    retained = [item for item in manifest.bundle.evidence if isinstance(item, FrameEvidence)]
    assert [frame.timestamp_seconds for frame in retained] == [0.125, 9.875]
    assert manifest.collection.frame_mode == "multimodal"
    assert manifest.collection.visual_provenance == provenance
    assert [(item.kind, item.path) for item in manifest.collection.temporary_media] == [
        ("video", "temporary-media/zakira-input/source.mkv")
    ]
    assert all((run / frame.path).read_bytes() == b"synthetic retained image" for frame in frames)
    sampled.assert_not_called()
    assert source.read_bytes() == b"untouched source"


@pytest.mark.parametrize("failure", ["preflight", "timeout", "overflow"])
def test_multimodal_zakira_failure_does_not_fall_back_to_interval_sampling(
    failure, monkeypatch, tmp_path, fake_zakira_binding
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"untouched source")
    video = ProbedVideo(
        source,
        10.0,
        0,
        (MediaStream(index=0, codec_type="video", codec_name="h264"),),
    )
    sampled = Mock(side_effect=AssertionError("Zakira failure must not change capture mode."))
    monkeypatch.setattr("reels_to_text.bundles.probe_video", lambda *_args, **_kwargs: video)
    monkeypatch.setattr("reels_to_text.bundles.sample_frames", sampled)
    message = {
        "preflight": "Zakira preflight failed.",
        "timeout": "Zakira timed out.",
        "overflow": "Scenes plus anchors exceed the frame budget.",
    }[failure]
    preflight = Mock(return_value=fake_zakira_binding)
    if failure == "preflight":
        preflight.side_effect = MediaStageError("frames", message)
    monkeypatch.setattr("reels_to_text.bundles.preflight_zakira", preflight)
    collect_visual = Mock(side_effect=MediaStageError("frames", message))
    monkeypatch.setattr("reels_to_text.bundles.collect_zakira_frames", collect_visual)
    with pytest.raises(MediaStageError, match=message):
        collect_evidence(
            source,
            tmp_path / "runs",
            speech_settings=TranscriptionSettings(model="local-model"),
            frame_mode="multimodal",
            zakira_settings=fake_zakira_binding.settings,
        )
    sampled.assert_not_called()
    assert collect_visual.called is (failure != "preflight")
