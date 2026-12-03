import hashlib
import json
import socket
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.bundles import collect_evidence, load_bundle, load_manifest, save_bundle
from reels_to_text.cli import main
from reels_to_text.descriptions import collect_description
from reels_to_text.media import MediaStageError, MediaTools, ProbedVideo
from reels_to_text.models import EvidenceBundle, FrameEvidence, SourceIdentity, TextEvidence
from reels_to_text.speech import TranscriptionSettings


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
def test_real_silent_collection_retains_stages_settings_and_optional_text(
    real_tools, tmp_path, monkeypatch, capsys, with_description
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
    assert manifest.collection.embedded_subtitles.status == "absent"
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
    for path in originals:
        path.unlink()
    assert load_bundle(run) == manifest.bundle
    assert any(item.kind == "frame" for item in manifest.bundle.evidence)
    assert (
        any(item.kind == "post_description" for item in manifest.bundle.evidence)
        == with_description
    )
    network.assert_not_called()
