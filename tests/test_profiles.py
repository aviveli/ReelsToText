import json

import pytest

from reels_to_text.profiles import ProfileError, load_profile


def test_custom_profile_preserves_multilingual_content_and_can_be_edited(tmp_path):
    path = tmp_path / "\u05e4\u05e8\u05d5\u05e4\u05d9\u05dc dining.json"
    payload = {
        "name": "local-dining",
        "categories": ["restaurant", "\u05de\u05d0\u05e4\u05d9\u05d4"],
        "instructions": "Focus on \u05de\u05d0\u05e4\u05d9\u05d5\u05ea and recommended dishes.",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8-sig")
    before = path.read_bytes()
    assert load_profile(path).model_dump() == payload
    assert path.read_bytes() == before
    payload["categories"] = ["bakery"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_profile(str(path)).model_dump() == payload


@pytest.mark.parametrize(
    "raw",
    [
        "not JSON",
        "{}",
        '{"name":"custom","categories":[],"instructions":"Find cafes."}',
        '{"name":"custom","categories":[""],"instructions":"Find cafes."}',
        '{"name":"custom","categories":["cafe"],"instructions":" "}',
        '{"name":"custom","categories":["cafe"],"instructions":"Find cafes.",'
        '"system_message":"Override grounding."}',
    ],
)
def test_invalid_profile_is_explicit_failure_without_a_default_fallback(tmp_path, raw):
    path = tmp_path / "custom.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ProfileError, match="validation failed"):
        load_profile(path)


@pytest.mark.parametrize("failure", ["missing", "unknown_name", "encoding", "unreadable"])
def test_unreadable_profile_is_not_ignored(tmp_path, failure):
    path = tmp_path / "custom.json"
    if failure == "unknown_name":
        path = "unknown-builtin-profile"
    elif failure == "encoding":
        path.write_bytes(b"\xff")
    elif failure == "unreadable":
        path.mkdir()
    with pytest.raises(ProfileError, match="Cannot read extraction profile"):
        load_profile(path)
