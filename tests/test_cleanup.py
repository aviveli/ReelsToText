import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from reels_to_text.attempts import InterpretationAttempt
from reels_to_text.bundles import (
    CollectionMetadata,
    RunManifest,
    SpeechMetadata,
    SubtitleMetadata,
    TemporaryMedia,
    load_manifest,
    save_bundle,
)
from reels_to_text.cleanup import cleanup_media, cleanup_owned_media
from reels_to_text.cli import main
from reels_to_text.descriptions import collect_description
from reels_to_text.frames import FrameSamplingSettings
from reels_to_text.interpretation import INTERPRETATION_INSTRUCTIONS, InterpretationError
from reels_to_text.models import EvidenceBundle
from reels_to_text.rendering import validate_and_render
from reels_to_text.speech import TranscriptionSettings


@pytest.fixture
def workspace(tmp_path):
    source = tmp_path / "source.mp4"
    subtitle = tmp_path / "supplied.srt"
    description = tmp_path / "description.txt"
    source.write_bytes(b"original video")
    subtitle.write_bytes(b"supplied subtitles")
    description.write_text("I recommend Harbor Cafe.", encoding="utf-8")
    frame_root = tmp_path / "sampled"
    frame_root.mkdir()
    (frame_root / "frame.jpg").write_bytes(b"retained frame")
    bundle = EvidenceBundle(
        schema_version=2,
        source={"path": str(source), "sha256": "a" * 64},
        duration_seconds=10.0,
        evidence=[
            {
                "id": "frame-1",
                "kind": "frame",
                "path": "frame.jpg",
                "timestamp_seconds": 0.0,
            },
            *collect_description(description).evidence,
        ],
    )
    metadata = CollectionMetadata(
        frame_settings=FrameSamplingSettings(),
        speech=SpeechMetadata(
            status="no_speech",
            settings=TranscriptionSettings(model="local-model"),
            elapsed_seconds=1.0,
            temporary_audio_path=r"temporary-media\audio.wav",
        ),
        embedded_subtitles=SubtitleMetadata(status="absent"),
        supplied_subtitles=SubtitleMetadata(
            status="collected", source={"path": str(subtitle), "sha256": "b" * 64}
        ),
        description_status="collected",
        media_timeout_seconds=120,
        stage_seconds={},
        temporary_media=[
            TemporaryMedia(kind="video", path=r"temporary-media\video.mp4"),
            TemporaryMedia(kind="audio", path=r"temporary-media\audio.wav"),
        ],
    )
    run = save_bundle(bundle, tmp_path / "runs", frame_root=frame_root, collection=metadata)
    temporary = run / "temporary-media"
    temporary.mkdir()
    for name in ("audio.wav", "video.mp4", "speech-request.json", "speech-response.json"):
        (temporary / name).write_bytes(b"owned temporary data")
    (temporary / "unregistered.mp4").write_bytes(b"not registered for deletion")
    protected = [source, subtitle, description, run / "frame.jpg", run / "manifest.json"]
    return run, {path: path.read_bytes() for path in protected}


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("command", ["extract", "reinterpret"])
def test_cleanup_only_after_durable_success_preserves_inputs_and_evidence(
    workspace, monkeypatch, capsys, empty, command
):
    run, protected = workspace
    bundle = load_manifest(run).bundle

    class Adapter:
        def __init__(self, settings, output, **_kwargs):
            self.output = output

        async def extract_recommendations(self, bundle, *, frame_root, profile):
            assert (run / "temporary-media" / "audio.wav").exists()
            attempt = InterpretationAttempt.create(
                self.output,
                model="test-model",
                profile=profile,
                profile_instructions=profile.to_instructions(),
                system_instructions=INTERPRETATION_INSTRUCTIONS,
            )
            attempt.received_response()
            recommendations = (
                []
                if empty
                else [
                    {
                        "name": "Harbor Cafe",
                        "category": "cafe",
                        "description_he": "\u05de\u05d5\u05de\u05dc\u05e5.",
                        "evidence_refs": [{"evidence_id": "description-001"}],
                    }
                ]
            )
            return attempt.complete(
                validate_and_render(
                    json.dumps({"schema_version": 2, "recommendations": recommendations}), bundle
                )
            )

    original_unlink = Path.unlink

    def unlink(path, *args, **kwargs):
        attempts = list((run / "attempts").iterdir())
        assert len(attempts) == 1
        attempt = attempts[0]
        assert json.loads((attempt / "attempt.json").read_text("utf-8"))["status"] == "succeeded"
        assert (attempt / "reply.txt").read_text("utf-8")
        assert json.loads((attempt / "result.json").read_text("utf-8"))["schema_version"] == 2
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr("reels_to_text.extraction.CopilotInterpreter", Adapter)
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", lambda *args, **kwargs: run)
    monkeypatch.setattr(Path, "unlink", unlink)
    arguments = ["reinterpret", str(run)]
    if command == "extract":
        arguments = [
            "extract",
            bundle.source.path,
            "--output",
            str(run.parent),
            "--model",
            "local-model",
            "--evidence-scope",
            "text-only",
            "--frame-mode",
            "none",
        ]
    assert main([*arguments, "--copilot-home", str(run.parent)]) == 0
    console = capsys.readouterr()
    assert console.out
    assert "cleanup complete" in console.err
    assert not (run / "temporary-media" / "audio.wav").exists()
    assert not (run / "temporary-media" / "video.mp4").exists()
    for name in ("speech-request.json", "speech-response.json", "unregistered.mp4"):
        assert (run / "temporary-media" / name).exists()
    assert all(
        path.read_bytes() == raw
        for path, raw in protected.items()
        if command != "extract" or path.name != "manifest.json"
    )
    if command == "extract":
        manifest = load_manifest(run)
        assert manifest.evidence_scope == "text-only"
        assert manifest.bundle == bundle
    assert load_manifest(run).bundle == bundle
    assert cleanup_media(run, load_manifest(run)) == []


@pytest.mark.parametrize("failure", ["interpretation", "reply_write"])
def test_failed_interpretation_or_storage_preserves_media_and_discloses_location(
    workspace, monkeypatch, capsys, failure
):
    run, protected = workspace
    import reels_to_text.attempts as storage

    class Adapter:
        def __init__(self, settings, output, **_kwargs):
            self.output = output

        async def extract_recommendations(self, bundle, *, frame_root, profile):
            if failure == "interpretation":
                raise InterpretationError("Model failed.")
            attempt = InterpretationAttempt.create(
                self.output,
                model="test-model",
                profile=profile,
                profile_instructions=profile.to_instructions(),
                system_instructions=INTERPRETATION_INSTRUCTIONS,
            )
            attempt.received_response()
            return attempt.complete(
                validate_and_render('{"schema_version":2,"recommendations":[]}', bundle)
            )

    write = storage._write_atomic

    def fail_reply(directory, filename, content):
        if filename == "reply.txt":
            raise OSError("Simulated storage failure")
        write(directory, filename, content)

    monkeypatch.setattr("reels_to_text.extraction.CopilotInterpreter", Adapter)
    monkeypatch.setattr(storage, "_write_atomic", fail_reply)
    assert main(["reinterpret", str(run), "--copilot-home", str(run.parent)]) == 1
    console = capsys.readouterr()
    assert not console.out
    assert "Result and replies saved" not in console.err
    assert str(run / "temporary-media") in console.err
    assert (run / "temporary-media" / "audio.wav").exists()
    assert (run / "temporary-media" / "video.mp4").exists()
    assert all(path.read_bytes() == raw for path, raw in protected.items())


def test_cleanup_failure_keeps_success_and_reports_separately(workspace, monkeypatch, capsys):
    run, protected = workspace

    class Adapter:
        def __init__(self, settings, output, **_kwargs):
            self.output = output

        async def extract_recommendations(self, bundle, *, frame_root, profile):
            attempt = InterpretationAttempt.create(
                self.output,
                model="test-model",
                profile=profile,
                profile_instructions=profile.to_instructions(),
                system_instructions=INTERPRETATION_INSTRUCTIONS,
            )
            attempt.received_response()
            return attempt.complete(
                validate_and_render('{"schema_version":2,"recommendations":[]}', bundle)
            )

    unlink = Path.unlink

    def fail_audio(path, *args, **kwargs):
        if path.name == "audio.wav":
            raise PermissionError("Locked audio")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr("reels_to_text.extraction.CopilotInterpreter", Adapter)
    monkeypatch.setattr(Path, "unlink", fail_audio)
    assert main(["reinterpret", str(run), "--copilot-home", str(run.parent)]) == 2
    console = capsys.readouterr()
    assert console.out
    assert "Result and replies saved" in console.err
    assert "Extraction succeeded; temporary-media cleanup is incomplete" in console.err
    assert "audio.wav" in console.err
    assert "Interpretation failed" not in console.err
    attempt = next((run / "attempts").iterdir())
    assert json.loads((attempt / "attempt.json").read_text("utf-8"))["status"] == "succeeded"
    assert (attempt / "reply.txt").read_text("utf-8") + "\n" == console.out
    assert (run / "temporary-media" / "audio.wav").exists()
    assert not (run / "temporary-media" / "video.mp4").exists()
    assert all(path.read_bytes() == raw for path, raw in protected.items())


@pytest.mark.parametrize(
    "relative",
    [
        r"..\source.mp4",
        r"C:\source.mp4",
        r"\source.mp4",
        r"frames\frame.jpg",
        r"temporary-media\..\frame.jpg",
        "temporary-media",
        r"temporary-media\speech-request.json",
        r"temporary-media\speech-response.json",
        r"temporary-media\audio.wav:stream",
    ],
)
def test_unsafe_registry_paths_are_reported_without_deleting_targets(workspace, relative):
    run, protected = workspace
    manifest = load_manifest(run)
    manifest.collection.temporary_media = [TemporaryMedia(kind="video", path=relative)]
    manifest.collection.speech.temporary_audio_path = None
    assert cleanup_media(run, manifest)
    assert all(path.read_bytes() == raw for path, raw in protected.items())
    assert (run / "temporary-media" / "audio.wav").exists()


@pytest.mark.parametrize("protected_kind", ["video", "subtitle", "description", "frame"])
def test_registered_path_cannot_delete_protected_input_or_retained_frame(workspace, protected_kind):
    run, _ = workspace
    manifest = load_manifest(run)
    target = run / "temporary-media" / "audio.wav"
    if protected_kind == "video":
        manifest.bundle.source.path = str(target)
    elif protected_kind == "subtitle":
        manifest.collection.supplied_subtitles.source.path = str(target)
    elif protected_kind == "description":
        manifest.bundle.evidence[-1].source.path = str(target)
    else:
        manifest.bundle.evidence[0].path = r"temporary-media\audio.wav"
    assert cleanup_media(run, manifest)
    assert target.exists()


def test_hardlinked_media_is_not_deleted(workspace):
    run, protected = workspace
    audio = run / "temporary-media" / "audio.wav"
    audio.unlink()
    audio.hardlink_to(next(iter(protected)))
    assert cleanup_media(run, load_manifest(run))
    assert audio.exists()
    assert all(path.read_bytes() == raw for path, raw in protected.items())


@pytest.mark.parametrize("linked", ["directory", "file"])
def test_reparse_points_are_refused_without_following_them(workspace, monkeypatch, linked):
    run, protected = workspace
    target = run / "temporary-media"
    if linked == "file":
        target /= "audio.wav"
    original_lstat = Path.lstat

    def lstat(path, *args, **kwargs):
        if path == target:
            return SimpleNamespace(
                st_mode=stat.S_IFDIR if linked == "directory" else stat.S_IFREG,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
            )
        return original_lstat(path, *args, **kwargs)

    manifest = load_manifest(run)
    monkeypatch.setattr(Path, "lstat", lstat)
    assert cleanup_media(run, manifest)
    assert (run / "temporary-media" / "audio.wav").exists()
    assert all(path.read_bytes() == raw for path, raw in protected.items())


def test_legacy_audio_metadata_is_sufficient_and_bare_bundles_have_no_targets(workspace):
    run, protected = workspace
    manifest = load_manifest(run)
    manifest.collection.temporary_media = []
    assert cleanup_media(run, manifest) == []
    assert not (run / "temporary-media" / "audio.wav").exists()
    assert (run / "temporary-media" / "video.mp4").exists()
    assert cleanup_media(run, RunManifest(bundle=manifest.bundle)) == []
    assert all(path.read_bytes() == raw for path, raw in protected.items())


def test_explicit_agent_protected_inputs_are_preserved_without_deterministic_metadata(workspace):
    from reels_to_text.models import SourceIdentity

    run, protected = workspace
    audio = run / "temporary-media" / "audio.wav"
    staged = run / "temporary-media" / "zakira-input" / "source.mkv"
    staged.parent.mkdir()
    staged.write_bytes(b"owned staged copy")
    errors = cleanup_owned_media(
        run,
        RunManifest(bundle=load_manifest(run).bundle),
        ["temporary-media/audio.wav", "temporary-media/zakira-input/source.mkv"],
        protected_inputs=[SourceIdentity(path=str(audio), sha256="d" * 64)],
    )
    assert len(errors) == 1
    assert audio.exists()
    assert not staged.exists()
    assert all(path.read_bytes() == raw for path, raw in protected.items())


@pytest.mark.parametrize("linked", ["temporary-media", "zakira-input", "source.mkv"])
def test_nested_agent_staged_media_refuses_every_linked_path_component(
    workspace, monkeypatch, linked
):
    run, protected = workspace
    staged = run / "temporary-media" / "zakira-input" / "source.mkv"
    staged.parent.mkdir()
    staged.write_bytes(b"retained linked target")
    target = next(
        item for item in (staged.parent.parent, staged.parent, staged) if item.name == linked
    )
    lstat = Path.lstat

    def linked_info(path, *args, **kwargs):
        if path == target:
            return SimpleNamespace(
                st_mode=stat.S_IFREG if path == staged else stat.S_IFDIR,
                st_file_attributes=getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400),
            )
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", linked_info)
    errors = cleanup_owned_media(
        run,
        RunManifest(bundle=load_manifest(run).bundle),
        ["temporary-media/zakira-input/source.mkv"],
    )
    assert errors
    assert staged.read_bytes() == b"retained linked target"
    assert all(path.read_bytes() == raw for path, raw in protected.items())
