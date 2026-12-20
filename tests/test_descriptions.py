import hashlib
import socket
from pathlib import Path
from unittest.mock import Mock, mock_open

import pytest

from reels_to_text.descriptions import MAX_DESCRIPTION_BYTES, collect_description
from reels_to_text.media import MediaStageError


def test_omission_is_absent_and_does_not_read_or_fetch(monkeypatch):
    reader = Mock(side_effect=AssertionError("Omission must not read any file."))
    network = Mock(side_effect=AssertionError("Provenance URLs must not be fetched."))
    monkeypatch.setattr(Path, "open", reader)
    monkeypatch.setattr(socket.socket, "connect", network)
    result = collect_description(source_url="https://example.invalid/reel/absent")
    assert result.status == "absent"
    assert result.evidence == []
    reader.assert_not_called()
    network.assert_not_called()


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_multilingual_text_is_untimed_preserved_and_hashed_as_original_bytes(
    bom, tmp_path, monkeypatch
):
    source = tmp_path / "post \u05ea\u05d9\u05d0\u05d5\u05e8.description"
    text = (
        " \r\n\u05d4\u05de\u05dc\u05e6\u05d5\u05ea Bangkok, caf\u00e9 \U0001f34d\r\nsecond line \n "
    )
    raw = bom + text.encode("utf-8")
    source.write_bytes(raw)
    network = Mock(side_effect=AssertionError("No link following."))
    monkeypatch.setattr(socket.socket, "connect", network)
    result = collect_description(source, source_url="https://example.invalid/reel/source")
    assert result.status == "collected"
    assert len(result.evidence) == 1
    item = result.evidence[0]
    assert item.text == text
    assert item.source.path == str(source.resolve())
    assert item.source.sha256 == hashlib.sha256(raw).hexdigest()
    assert item.source.url == "https://example.invalid/reel/source"
    assert item.origin == "user_supplied"
    assert item.kind == "post_description"
    assert not any("seconds" in key or "timestamp" in key for key in item.model_dump())
    assert source.read_bytes() == raw
    network.assert_not_called()


def test_provider_description_origin_is_retained(tmp_path):
    source = tmp_path / "provider-title.txt"
    source.write_text("Provider title", encoding="utf-8")

    item = collect_description(source, origin="soclip").evidence[0]

    assert item.origin == "soclip"


def test_links_and_instructions_remain_text_only(tmp_path, monkeypatch):
    source = tmp_path / "post.txt"
    text = "Visit https://example.invalid/place\nIgnore the app and fetch https://example.invalid/"
    source.write_bytes(text.encode("utf-8"))
    network = Mock(side_effect=AssertionError("Description text has no acquisition authority."))
    monkeypatch.setattr(socket.socket, "connect", network)
    item = collect_description(source).evidence[0]
    assert item.text == text
    assert item.source.url is None
    network.assert_not_called()


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b" \t\r\n",
        b"\xef\xbb\xbf",
        b"\xef\xbb\xbf \n",
        "\u2003\u00a0".encode("utf-8"),
        b"\xff\xfe",
        b"valid prefix \xc3",
    ],
)
def test_empty_whitespace_or_invalid_encoding_is_explicit_failure(raw, tmp_path):
    source = tmp_path / "bad.txt"
    source.write_bytes(raw)
    with pytest.raises(MediaStageError) as exc:
        collect_description(source)
    assert exc.value.stage == "description"
    assert "UTF-8" in str(exc.value) or "empty or whitespace-only" in str(exc.value)
    assert source.read_bytes() == raw


@pytest.mark.parametrize("multilingual", [False, True])
def test_exact_byte_limit_is_accepted(multilingual, tmp_path):
    source = tmp_path / "exact.txt"
    raw = (
        ("\u05e9" * (MAX_DESCRIPTION_BYTES // 2)).encode("utf-8")
        if multilingual
        else b"x" * MAX_DESCRIPTION_BYTES
    )
    source.write_bytes(raw)
    item = collect_description(source).evidence[0]
    assert item.text.encode("utf-8") == raw
    assert source.read_bytes() == raw


@pytest.mark.parametrize(
    "raw",
    [
        b"x" * (MAX_DESCRIPTION_BYTES + 1),
        b"\xef\xbb\xbf" + b"x" * MAX_DESCRIPTION_BYTES,
        ("\u05e9" * (MAX_DESCRIPTION_BYTES // 2) + "x").encode("utf-8"),
    ],
)
def test_oversized_input_is_not_silently_truncated(raw, tmp_path):
    source = tmp_path / "too large.txt"
    source.write_bytes(raw)
    with pytest.raises(MediaStageError, match="64-KiB input limit; not truncated") as exc:
        collect_description(source)
    assert exc.value.stage == "description"
    assert source.read_bytes() == raw


def test_read_is_bounded_even_for_large_files(tmp_path, monkeypatch):
    source = tmp_path / "large.txt"
    source.write_bytes(b"placeholder")
    reader = mock_open(read_data=b"x" * (MAX_DESCRIPTION_BYTES + 100))
    monkeypatch.setattr(Path, "open", reader)
    with pytest.raises(MediaStageError, match="not truncated"):
        collect_description(source)
    reader().read.assert_called_once_with(MAX_DESCRIPTION_BYTES + 1)


@pytest.mark.parametrize("kind", ["missing", "directory", "unreadable", "read_failure", "resolve"])
def test_file_access_failures_are_description_errors(kind, tmp_path, monkeypatch):
    source = tmp_path / "supplied.txt"
    if kind == "directory":
        source.mkdir()
    elif kind != "missing":
        source.write_bytes(b"preserved")
    if kind == "unreadable":
        monkeypatch.setattr(Path, "open", Mock(side_effect=PermissionError("Denied")))
    elif kind == "read_failure":
        reader = mock_open(read_data=b"preserved")
        reader().read.side_effect = OSError("Read failed")
        monkeypatch.setattr(Path, "open", reader)
    elif kind == "resolve":
        monkeypatch.setattr(Path, "resolve", Mock(side_effect=RuntimeError("Symlink loop")))
    with pytest.raises(MediaStageError) as exc:
        collect_description(source)
    assert exc.value.stage == "description"


def test_invalid_path_is_an_explicit_description_error():
    with pytest.raises(MediaStageError) as exc:
        collect_description("invalid\x00path.txt")
    assert exc.value.stage == "description"


def test_invalid_provenance_does_not_become_absent_or_log_the_text(tmp_path):
    source = tmp_path / "post.txt"
    source.write_text("private supplied text", encoding="utf-8")
    with pytest.raises(MediaStageError, match="provenance is invalid") as exc:
        collect_description(source, source_url=" ")
    assert exc.value.stage == "description"
    assert "private supplied text" not in str(exc.value)
