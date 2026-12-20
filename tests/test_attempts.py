import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import reels_to_text.attempts as storage
from reels_to_text.attempts import AttemptRecord, AttemptStorageError, InterpretationAttempt
from reels_to_text.final_reply import FINAL_REPLY_HTML_FILENAME, render_final_reply
from reels_to_text.interpretation import INTERPRETATION_INSTRUCTIONS, validate_result
from reels_to_text.models import EvidenceBundle, ExtractionResult
from reels_to_text.profiles import load_profile
from reels_to_text.rendering import RecommendationReply, validate_and_render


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
    assert (attempt.directory / FINAL_REPLY_HTML_FILENAME).read_text("utf-8") == (
        saved.final_reply_html
    )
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


def test_reader_version_omits_citations_and_keeps_actionable_details(prepared):
    create, reply, _, _ = prepared
    result = reply.result.model_dump()
    recommendation = result["recommendations"][0]
    note = "\u05d4\u05e9\u05e2\u05d5\u05ea \u05dc\u05d0 \u05d5\u05d3\u05d0\u05d9\u05d5\u05ea."
    source_only_note = (
        "\u05d4\u05e9\u05dd Waterfall Cafe \u05de\u05d5\u05e4\u05d9\u05e2 "
        "\u05e8\u05e7 \u05d1\u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8 "
        "\u05e9\u05e1\u05d5\u05e4\u05e7 \u05d5\u05dc\u05d0 \u05e0\u05d0\u05de\u05e8 "
        "\u05d1\u05d5\u05d5\u05d9\u05d3\u05d0\u05d5."
    )
    recommendation.update(
        {
            "description_he": (
                "\u05dc\u05e4\u05d9 \u05d4\u05e1\u05e8\u05d8\u05d5\u05df, "
                "\u05de\u05e7\u05d5\u05dd \u05de\u05d5\u05de\u05dc\u05e5. "
                "\u05dc\u05e4\u05d9 \u05ea\u05d9\u05d0\u05d5\u05e8 "
                "\u05d4\u05e4\u05d5\u05e1\u05d8, \u05db\u05d3\u05d0\u05d9 \u05dc\u05d1\u05d5\u05d0."
            ),
            "details": [
                {
                    "label_he": "\u05e9\u05e2\u05d5\u05ea",
                    "value": "08:30 <script>",
                    "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 3}],
                },
            ],
            "uncertainty_notes": [note],
        }
    )
    result.update(
        schema_version=3,
        summary_he="\u05e1\u05d9\u05db\u05d5\u05dd",
        summary_evidence_refs=[{"evidence_id": "description-1"}],
        cautions=[
            {
                "description_he": "\u05e2\u05d5\u05de\u05e1",
                "evidence_refs": [{"evidence_id": "description-1"}],
            }
        ],
    )
    result["recommendations"].append(
        {
            **recommendation,
            "name": "Waterfall Cafe",
            "reader_icon": "waterfall",
            "uncertainty_notes": [note, source_only_note],
        }
    )
    attempt = create()
    saved = attempt.complete(
        RecommendationReply(result=ExtractionResult.model_validate(result), reply_he=reply.reply_he)
    )
    markdown = (attempt.directory / "final-reply.md").read_text("utf-8")
    assert markdown == saved.final_reply_md
    assert '<ol dir="rtl">' in markdown
    assert '<li dir="rtl">\n<strong>\u2615 Harbor Cafe</strong>' in markdown
    assert (
        "\u05dc\u05e4\u05d9 \u05d4\u05e1\u05e8\u05d8\u05d5\u05df, "
        "\u05de\u05e7\u05d5\u05dd \u05de\u05d5\u05de\u05dc\u05e5. "
        "\u05dc\u05e4\u05d9 \u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8, "
        "\u05db\u05d3\u05d0\u05d9 \u05dc\u05d1\u05d5\u05d0.</p>" in markdown
    )
    assert (
        '<ul dir="rtl">\n<li><strong>\u05e9\u05e2\u05d5\u05ea:</strong> '
        "08:30 &lt;script&gt;</li>" in markdown
    )
    assert "<script>" not in markdown
    assert f"<strong>\u05d0\u05d9-\u05d5\u05d3\u05d0\u05d5\u05ea:</strong> {note}</p>" in markdown
    assert (
        f"<strong>\u05d0\u05d9-\u05d5\u05d3\u05d0\u05d5\u05ea:</strong> {source_only_note}</p>"
        in markdown
    )
    assert (
        '## \u05d0\u05d6\u05d4\u05e8\u05d5\u05ea\n\n<ul dir="rtl">\n'
        "<li>\u05e2\u05d5\u05de\u05e1</li>" in markdown
    )
    reader_notice = (
        "\u05d4\u05e4\u05e8\u05d8\u05d9\u05dd \u05de\u05d1\u05d5\u05e1\u05e1\u05d9\u05dd"
    )
    assert reader_notice in markdown
    html = (attempt.directory / FINAL_REPLY_HTML_FILENAME).read_text("utf-8")
    assert html.startswith('<!doctype html>\n<html lang="he" dir="rtl">')
    assert "<style>" in html
    assert "<h1>\u05d4\u05de\u05dc\u05e6\u05d5\u05ea</h1>" in html
    assert '<ol dir="rtl">' in html
    assert '<bdi class="recommendation-number" dir="ltr">1.</bdi> \u2615 Harbor Cafe' in html
    assert '<bdi class="recommendation-number" dir="ltr">2.</bdi> \U0001f4a6 Waterfall Cafe' in html
    assert "<strong>\U0001f4a6 Waterfall Cafe</strong>" in markdown
    assert 'id="copy-message"' in html
    assert "recommendation-number" not in markdown
    assert "viewport" in html
    assert reader_notice in html
    assert "\u05dc\u05e4\u05d9 \u05d4\u05e1\u05e8\u05d8\u05d5\u05df" in html
    for audit_detail in (
        "speech-1",
        "description-1",
        "00:03",
    ):
        assert audit_detail not in markdown
    assert (attempt.directory / "reply.txt").read_text("utf-8") == reply.reply_he


def test_malformed_source_url_does_not_break_attempt_save(prepared):
    create, reply, _, _ = prepared
    attempt = create()
    saved = attempt.complete(reply.model_copy(update={"source_url": "https://[oops/reel"}))

    assert _record(attempt).status == "succeeded"
    assert "<a " not in saved.final_reply_md
    assert "<a " not in saved.final_reply_html
    assert (attempt.directory / "result.json").is_file()
    assert (attempt.directory / "reply.txt").is_file()


def test_reader_formatting_failure_preserves_raw_outputs_and_marks_attempt_failed(
    prepared, monkeypatch
):
    create, reply, _, _ = prepared
    attempt = create()
    monkeypatch.setattr(
        storage,
        "render_final_reply",
        Mock(side_effect=ValueError("invalid reader output")),
    )

    with pytest.raises(AttemptStorageError, match="Cannot format the saved result"):
        attempt.complete(reply)

    record = _record(attempt)
    assert record.status == "failed"
    assert record.failure_stage == "formatting"
    assert (attempt.directory / "result.json").is_file()
    assert (attempt.directory / "reply.txt").read_text("utf-8") == reply.reply_he
    assert not (attempt.directory / "final-reply.md").exists()
    assert not (attempt.directory / FINAL_REPLY_HTML_FILENAME).exists()


def test_reader_version_adds_bilingual_names_without_changing_evidence_reply(prepared):
    create, reply, bundle, _ = prepared
    payload = reply.result.model_dump()
    dish_he = "\u05e7\u05d0\u05d5 \u05e1\u05d5\u05d9"
    cafe_he = "\u05d4\u05d0\u05e8\u05d1\u05d5\u05e8 \u05e7\u05e4\u05d4"
    payload["recommendations"][0]["description_he"] += f" {dish_he} (Khao Soi). \u05d1{dish_he}."
    evidence_reply = validate_and_render(json.dumps(payload), bundle)
    payload["bilingual_names"] = [
        {"hebrew": dish_he, "english": "Khao Soi"},
        {"hebrew": cafe_he, "english": "Harbor Cafe"},
        {"hebrew": "\u05d0\u05d7\u05e8", "english": "Unmentioned"},
    ]
    reply = validate_and_render(json.dumps(payload), bundle)
    saved = create().complete(
        reply.model_copy(update={"source_url": "https://example.com/reel?a=1&b=2"})
    )
    assert saved.reply_he == evidence_reply.reply_he
    assert '<a href="https://example.com/reel?a=1&amp;b=2">' in saved.final_reply_md
    assert '<a href="https://example.com/reel?a=1&amp;b=2">' in saved.final_reply_html
    assert "<a " not in render_final_reply(reply.result, source_url="javascript:alert(1)")
    assert f'{cafe_he} (<bdi dir="ltr">Harbor Cafe</bdi>)' in saved.final_reply_md
    assert f'\u05d1{dish_he} (<bdi dir="ltr">Khao Soi</bdi>)' in saved.final_reply_md
    assert f"{dish_he} (Khao Soi)." in saved.final_reply_md
    assert "Unmentioned" not in saved.final_reply_md


def test_success_publication_follows_output_fsyncs_and_atomic_replacements(prepared, monkeypatch):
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
            assert (attempt.directory / "final-reply.md").is_file()
            assert (attempt.directory / FINAL_REPLY_HTML_FILENAME).is_file()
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
        ("synced", "final-reply.md"),
        ("published", "final-reply.md"),
        ("synced", "final-reply.html"),
        ("published", "final-reply.html"),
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
        "final_reply_write",
        "final_reply_html_write",
        "final_reply_html_fsync",
        "final_reply_html_rename",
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
            or (failure == "final_reply_write" and filename == "final-reply.md")
            or (failure == "final_reply_html_write" and filename == "final-reply.html")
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
            or (failure == "final_reply_html_fsync" and current_file == "final-reply.html")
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
            or (failure == "final_reply_html_rename" and filename == "final-reply.html")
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
