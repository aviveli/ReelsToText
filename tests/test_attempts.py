import json
from pathlib import Path

import pytest

import reels_to_text.attempts as storage
from reels_to_text.attempts import AttemptRecord, AttemptStorageError, InterpretationAttempt
from reels_to_text.interpretation import INTERPRETATION_INSTRUCTIONS, validate_result
from reels_to_text.models import EvidenceBundle
from reels_to_text.profiles import load_profile
from reels_to_text.rendering import validate_and_render


@pytest.fixture
def prepared(tmp_path):
    profile = load_profile("restaurants")
    bundle = EvidenceBundle(
        schema_version=2,
        source={"path": "user-owned.mp4", "sha256": "a" * 64},
        duration_seconds=10.0,
        evidence=[
            {
                "id": "description-1",
                "kind": "post_description",
                "text": "I recommend Harbor Cafe.",
                "source": {"path": "user-owned.txt", "sha256": "b" * 64},
            }
        ],
    )
    raw = json.dumps(
        {
            "schema_version": 2,
            "recommendations": [
                {
                    "name": "Harbor Cafe",
                    "category": "cafe",
                    "description_he": "\u05de\u05e7\u05d5\u05dd \u05de\u05d5\u05de\u05dc\u05e5.",
                    "evidence_refs": [{"evidence_id": "description-1"}],
                }
            ],
        }
    )
    parent = tmp_path / "attempts \u05e8\u05d9\u05e6\u05d5\u05ea"

    def create():
        attempt = InterpretationAttempt.create(
            parent,
            model="claude-haiku-4.5",
            profile=profile,
            profile_instructions=profile.to_instructions(),
            system_instructions=INTERPRETATION_INSTRUCTIONS,
        )
        attempt.received_response()
        return attempt

    return create, validate_and_render(raw, bundle), bundle, profile


def _record(attempt):
    return AttemptRecord.model_validate_json(
        (attempt.directory / "attempt.json").read_text(encoding="utf-8")
    )


def test_persists_separate_utf8_outputs_and_exact_profile_snapshot(prepared):
    create, reply, bundle, profile = prepared
    snapshot = profile.model_dump()
    instructions = profile.to_instructions()
    attempt = create()
    profile.categories.append("changed-after-request")
    profile.instructions = "Changed after the request."
    saved = attempt.complete(reply)
    assert saved.attempt_directory == attempt.directory
    assert validate_result((attempt.directory / "result.json").read_text("utf-8"), bundle) == (
        reply.result
    )
    assert (attempt.directory / "reply.txt").read_bytes() == reply.reply_he.encode("utf-8")
    assert not list(attempt.directory.glob("*.pending"))
    record = _record(attempt)
    assert record.status == "succeeded"
    assert record.model == "claude-haiku-4.5"
    assert record.profile.model_dump() == snapshot
    assert record.profile_instructions == instructions
    assert record.system_instructions == INTERPRETATION_INSTRUCTIONS
    before = {path: path.read_bytes() for path in attempt.directory.iterdir()}
    with pytest.raises(AttemptStorageError, match="preserved"):
        attempt.complete(reply)
    with pytest.raises(AttemptStorageError, match="preserved"):
        attempt.fail("storage", OSError("later failure"))
    assert before == {path: path.read_bytes() for path in attempt.directory.iterdir()}
    later = create()
    later.complete(reply)
    assert later.directory != attempt.directory
    assert _record(later).profile.instructions == profile.instructions
    assert before == {path: path.read_bytes() for path in attempt.directory.iterdir()}


def test_success_publication_follows_both_output_fsyncs_and_atomic_replacements(
    prepared, monkeypatch
):
    create, reply, _, _ = prepared
    attempt = create()
    events = []
    current_file = None
    original_write = storage._write_atomic
    original_sync = storage.os.fsync
    original_replace = Path.replace

    def write(directory, filename, content):
        nonlocal current_file
        current_file = filename
        original_write(directory, filename, content)

    def sync(fd):
        original_sync(fd)
        events.append(("synced", current_file))

    def replace(path, target):
        filename = Path(target).name
        if filename == "attempt.json":
            assert json.loads(path.read_text(encoding="utf-8"))["status"] == "succeeded"
            assert (attempt.directory / "result.json").read_text("utf-8") == (
                reply.result.model_dump_json(indent=2)
            )
            assert (attempt.directory / "reply.txt").read_text("utf-8") == reply.reply_he
            assert _record(attempt).status == "unvalidated"
        result = original_replace(path, target)
        events.append(("published", filename))
        return result

    monkeypatch.setattr(storage, "_write_atomic", write)
    monkeypatch.setattr(storage.os, "fsync", sync)
    monkeypatch.setattr(Path, "replace", replace)
    attempt.complete(reply)
    assert events == [
        ("synced", "result.json"),
        ("published", "result.json"),
        ("synced", "reply.txt"),
        ("published", "reply.txt"),
        ("synced", "attempt.json"),
        ("published", "attempt.json"),
    ]


@pytest.mark.parametrize(
    "failure",
    [
        "result_write",
        "reply_write",
        "result_fsync",
        "reply_fsync",
        "result_rename",
        "reply_rename",
        "success_status",
        "status_fsync",
        "status_rename",
    ],
)
def test_write_failures_never_report_success_or_change_earlier_success(
    prepared, monkeypatch, failure
):
    create, reply, _, _ = prepared
    first = create()
    first.complete(reply)
    before = {path: path.read_bytes() for path in first.directory.iterdir()}
    failed = create()
    original_write = storage._write_atomic
    original_sync = storage.os.fsync
    original_replace = Path.replace
    current_file = None
    current_status = None

    def write(directory, filename, content):
        nonlocal current_file, current_status
        current_file = filename
        current_status = json.loads(content)["status"] if filename == "attempt.json" else None
        if (
            (failure == "result_write" and filename == "result.json")
            or (failure == "reply_write" and filename == "reply.txt")
            or (
                failure == "success_status"
                and filename == "attempt.json"
                and json.loads(content)["status"] == "succeeded"
            )
        ):
            raise OSError("Simulated storage failure with PRIVATE_DIAGNOSTIC_CONTENT")
        original_write(directory, filename, content)

    def sync(fd):
        if (
            (failure == "result_fsync" and current_file == "result.json")
            or (failure == "reply_fsync" and current_file == "reply.txt")
            or (
                failure == "status_fsync"
                and current_file == "attempt.json"
                and current_status == "succeeded"
            )
        ):
            raise OSError("Simulated flush failure")
        original_sync(fd)

    def replace(path, target):
        filename = Path(target).name
        if (
            (failure == "result_rename" and filename == "result.json")
            or (failure == "reply_rename" and filename == "reply.txt")
            or (
                failure == "status_rename"
                and filename == "attempt.json"
                and json.loads(path.read_text(encoding="utf-8"))["status"] == "succeeded"
            )
        ):
            raise OSError("Simulated rename failure")
        return original_replace(path, target)

    monkeypatch.setattr(storage, "_write_atomic", write)
    monkeypatch.setattr(storage.os, "fsync", sync)
    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(AttemptStorageError) as error:
        failed.complete(reply)
    assert str(failed.directory) in str(error.value)
    record = _record(failed)
    assert record.status == "failed"
    assert record.failure_stage == "storage"
    assert "PRIVATE_DIAGNOSTIC_CONTENT" not in record.model_dump_json()
    assert _record(first).status == "succeeded"
    assert before == {path: path.read_bytes() for path in first.directory.iterdir()}


def test_unwritable_failure_status_remains_explicit_and_never_looks_successful(
    prepared, monkeypatch
):
    create, reply, _, _ = prepared
    attempt = create()
    original_write = storage._write_atomic

    def fail(directory, filename, content):
        if filename == "reply.txt" or (
            filename == "attempt.json" and json.loads(content)["status"] == "failed"
        ):
            raise OSError("Persistent storage failure")
        original_write(directory, filename, content)

    monkeypatch.setattr(storage, "_write_atomic", fail)
    with pytest.raises(AttemptStorageError, match="Cannot commit attempt status"):
        attempt.complete(reply)
    assert _record(attempt).status == "unvalidated"
    assert (attempt.directory / "result.json").exists()
    assert not (attempt.directory / "reply.txt").exists()
