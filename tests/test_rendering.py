import json

import pytest

from reels_to_text.final_reply import (
    render_final_reply,
    render_final_reply_html,
    render_telegram_reply,
)
from reels_to_text.interpretation import ResultValidationError
from reels_to_text.models import EvidenceBundle
from reels_to_text.rendering import ReplyFormattingError, validate_and_render

DESCRIPTION_HE = "\u05d1\u05d9\u05ea \u05e7\u05e4\u05d4 \u05de\u05d5\u05de\u05dc\u05e5."
DESCRIPTION_SOURCE_HE = (
    "\u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8 \u05e9\u05e1\u05d5\u05e4\u05e7"
)
VIDEO_ATTRIBUTION_HE = "\u05dc\u05e4\u05d9 \u05d4\u05e1\u05e8\u05d8\u05d5\u05df"
UNCERTAINTY_HE = "\u05d4\u05e9\u05dd \u05d0\u05d9\u05e0\u05d5 \u05d5\u05d3\u05d0\u05d9."
PRICE_HE = "\u05de\u05d7\u05d9\u05e8"


def _bundle(text="I recommend Harbor Cafe.", *, description=None, version=2, url=None):
    evidence = [
        {
            "id": "speech-1",
            "kind": "speech",
            "start_seconds": 0.0,
            "end_seconds": 10.0,
            "text": text,
        },
        {
            "id": "frame-1",
            "kind": "frame",
            "timestamp_seconds": 2.125,
            "path": r"frames\frame-1.jpg",
        },
    ]
    if description is not None:
        evidence.append(
            {
                "id": "description-1",
                "kind": "post_description",
                "text": description,
                "source": {"path": "missing-description.txt", "sha256": "b" * 64},
            }
        )
    return EvidenceBundle(
        schema_version=version,
        source={"path": r"C:\videos\my reel.mp4", "sha256": "a" * 64, "url": url},
        duration_seconds=180.0,
        evidence=evidence,
    )


def _payload():
    return {
        "schema_version": 2,
        "recommendations": [
            {
                "name": "Harbor Cafe",
                "category": "cafe",
                "description_he": DESCRIPTION_HE,
                "evidence_refs": [
                    {"evidence_id": "speech-1", "timestamp_seconds": 1.0},
                    {"evidence_id": "frame-1", "timestamp_seconds": 2.125},
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "name",
    ["Harbor Cafe", "\u05e7\u05e4\u05d4 \u05d4\u05e0\u05de\u05dc"],
)
def test_positive_reply_is_hebrew_text_with_source_spellings_and_actual_timed_citations(name):
    bundle = _bundle(f"I recommend {name}.")
    payload = _payload()
    payload["recommendations"][0]["name"] = name
    raw = json.dumps(payload)
    output = validate_and_render(raw, bundle)
    assert output.result.recommendations[0].name == name
    assert output.reply_he.startswith(f"1. {name}\n")
    assert DESCRIPTION_HE in output.reply_he
    assert VIDEO_ATTRIBUTION_HE in output.reply_he
    assert "00:01 [speech-1]" in output.reply_he
    assert "00:02.125 [frame-1]" in output.reply_he
    assert bundle.source.path in output.reply_he
    assert output.reply_he != raw
    assert "schema_version" not in output.reply_he
    assert "evidence_refs" not in output.reply_he
    assert "\\u05" not in output.reply_he


@pytest.mark.parametrize(
    "text",
    [
        "Avoid Harbor Cafe; I do not recommend it.",
        "We passed Harbor Cafe on the way to the station.",
        "This video explains how to fold a paper map.",
    ],
    ids=["negative", "incidental", "no-recommendations"],
)
def test_valid_empty_classification_does_not_invent_entries_from_evidence(text):
    output = validate_and_render('{"schema_version":2,"recommendations":[]}', _bundle(text))
    assert output.result.recommendations == []
    assert output.reply_he.startswith(
        "\u05dc\u05d0 \u05e0\u05de\u05e6\u05d0\u05d5 \u05d4\u05de\u05dc\u05e6\u05d5\u05ea"
    )
    assert "Harbor Cafe" not in output.reply_he
    assert "1." not in output.reply_he
    assert r"C:\videos\my reel.mp4" in output.reply_he


@pytest.mark.parametrize(
    ("status", "notice"),
    [
        ("not_searched", "לא בוצע חיפוש חזותי"),
        ("no_match", "לא פתרה את הפרט"),
        ("failed", "נכשלה"),
        ("limited", "הגיעה למגבלה"),
    ],
)
def test_targeted_empty_result_limits_claim_to_analysed_text_and_distinguishes_outcome(
    status, notice
):
    output = validate_and_render(
        '{"schema_version":2,"recommendations":[]}',
        _bundle("No actionable missing detail."),
        evidence_scope="targeted",
        visual_lookup_status=status,
    )
    assert "בטקסט שנותח" in output.reply_he
    assert notice in output.reply_he
    assert "כל הסרטון" not in output.reply_he


@pytest.mark.parametrize("name", [None, "Harbor Cafe / Harbor Coffee"])
def test_unnamed_and_ambiguous_recommendations_keep_uncertainty_without_guessing(name):
    bundle = _bundle("I recommend this cafe, but I cannot read the name.")
    payload = _payload()
    recommendation = payload["recommendations"][0]
    recommendation["name"] = name
    recommendation["uncertainty_notes"] = [UNCERTAINTY_HE]
    output = validate_and_render(json.dumps(payload), bundle)
    assert output.result.recommendations[0].name == name
    assert UNCERTAINTY_HE in output.reply_he
    if name is None:
        assert output.reply_he.startswith(f"1. {DESCRIPTION_HE.rstrip('.')}\n")
        assert "Harbor" not in output.reply_he
    else:
        assert name in output.reply_he


def test_reply_surfaces_use_context_titles_and_english_place_spellings():
    payload = _payload()
    bangkok = "\u05d1\u05e0\u05e7\u05d5\u05e7"
    rooftops = "\u05d1\u05e8\u05d9\u05dd \u05e2\u05dc \u05d4\u05d2\u05d2"
    markets = "\u05e9\u05d5\u05d5\u05e7\u05d9 \u05dc\u05d9\u05dc\u05d4"
    payload["bilingual_names"] = [{"hebrew": bangkok, "english": "Bangkok"}]
    recommendation = payload["recommendations"][0]
    recommendation["name"] = bangkok
    payload["recommendations"].extend(
        dict(recommendation, name=None, title_he=title, is_general=True)
        for title in (rooftops, markets)
    )
    output = validate_and_render(json.dumps(payload), _bundle())
    assert f"1. {bangkok} (Bangkok)\n" in output.reply_he
    assert f"2. {rooftops}\n" in output.reply_he
    assert f"3. {markets}\n" in output.reply_he
    telegram = render_telegram_reply(output.result)
    assert f"{bangkok} (Bangkok)" in telegram
    assert f"{rooftops}</b>" in telegram
    assert f"{markets}</b>" in telegram
    for render in (render_final_reply, render_final_reply_html):
        reply = render(output.result)
        assert f'{bangkok} (<bdi dir="ltr">Bangkok</bdi>)' in reply
        assert f"{rooftops}</strong>" in reply
        assert f"{markets}</strong>" in reply


def test_missing_details_remain_absent_and_source_url_is_preserved():
    bundle = _bundle(url="https://example.invalid/reel/provenance-only")
    output = validate_and_render(json.dumps(_payload()), bundle)
    assert output.result.recommendations[0].details == []
    assert PRICE_HE not in output.reply_he
    assert "\u05db\u05ea\u05d5\u05d1\u05ea:" not in output.reply_he
    assert bundle.source.url in output.reply_he
    assert bundle.source.path not in output.reply_he


def test_creator_claims_are_attributed_using_each_details_own_evidence():
    bundle = _bundle(
        "I recommend Harbor Cafe; the price is 20.",
        description="The supplied description gives the price as 25.",
    )
    payload = _payload()
    payload["recommendations"][0]["details"] = [
        {
            "label_he": PRICE_HE,
            "value": "20",
            "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 3.0}],
        },
        {
            "label_he": PRICE_HE,
            "value": "25",
            "evidence_refs": [{"evidence_id": "description-1"}],
        },
    ]
    output = validate_and_render(json.dumps(payload), bundle)
    video_detail = next(line for line in output.reply_he.splitlines() if f"{PRICE_HE}: 20" in line)
    description_detail = next(
        line for line in output.reply_he.splitlines() if f"{PRICE_HE}: 25" in line
    )
    assert VIDEO_ATTRIBUTION_HE in video_detail
    assert "00:03 [speech-1]" in video_detail
    assert DESCRIPTION_SOURCE_HE in description_detail
    assert VIDEO_ATTRIBUTION_HE not in description_detail
    assert "00:" not in description_detail
    assert "\u05dc\u05d0 \u05d0\u05d5\u05de\u05ea \u05d7\u05d9\u05e6\u05d5\u05e0\u05d9\u05ea" in (
        output.reply_he
    )


def test_description_only_recommendation_has_hebrew_source_labels_and_no_video_timestamp():
    bundle = _bundle("Unrelated video speech.", description="I recommend Harbor Cafe.")
    payload = _payload()
    payload["recommendations"][0]["evidence_refs"] = [{"evidence_id": "description-1"}]
    output = validate_and_render(json.dumps(payload), bundle)
    assert DESCRIPTION_SOURCE_HE in output.reply_he
    assert "[description-1]" in output.reply_he
    assert VIDEO_ATTRIBUTION_HE not in output.reply_he
    assert "00:" not in output.reply_he
    assert "[speech-1]" not in output.reply_he
    assert "timestamp_seconds" not in output.result.model_dump_json()


def test_conflicting_description_and_video_preserve_both_sources_and_uncertainty():
    bundle = _bundle("I recommend Harbor Cafe.", description="The place is Harbor Coffee.")
    payload = _payload()
    recommendation = payload["recommendations"][0]
    recommendation["name"] = None
    recommendation["description_he"] = DESCRIPTION_HE
    recommendation["uncertainty_notes"] = [
        "\u05e1\u05ea\u05d9\u05e8\u05d4 \u05d1\u05e9\u05dd: Harbor Cafe / Harbor Coffee."
    ]
    recommendation["evidence_refs"] = [
        {"evidence_id": "speech-1", "timestamp_seconds": 1.0},
        {"evidence_id": "description-1"},
    ]
    output = validate_and_render(json.dumps(payload), bundle)
    assert output.result.recommendations[0].name is None
    assert "Harbor Cafe / Harbor Coffee" in output.reply_he
    assert DESCRIPTION_SOURCE_HE in output.reply_he
    assert "[speech-1]" in output.reply_he
    assert "[description-1]" in output.reply_he
    assert "00:01" in output.reply_he
    assert "00:00" not in output.reply_he


def test_version_three_renders_grouped_picks_summary_and_separate_cautions():
    bundle = _bundle(
        "Choose Regular, not short-distance. Sweet potato has 150 calories; another item has 160.",
        version=2,
    )
    payload = {
        "schema_version": 3,
        "summary_he": "\u05d4\u05e1\u05e8\u05d8\u05d5\u05df \u05de\u05de\u05dc\u05d9\u05e5 "
        "\u05e2\u05dc \u05e0\u05e1\u05d9\u05e2\u05d4 \u05d5\u05de\u05d5\u05e6\u05e8\u05d9\u05dd.",
        "summary_evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 1.0}],
        "recommendations": [
            {
                "name": "Public taxi",
                "category": "transport",
                "description_he": "\u05d1\u05d7\u05e8 Regular \u05d5\u05e2\u05e7\u05d5\u05d1 "
                "\u05d0\u05d7\u05e8 \u05d4\u05e9\u05dc\u05d1\u05d9\u05dd.",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 1.0}],
                "details": [
                    {
                        "label_he": "\u05d1\u05d7\u05d9\u05e8\u05d4",
                        "value": "Regular",
                        "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 2.0}],
                    },
                    {
                        "label_he": (
                            "\u05e9\u05dc\u05d1\u05d9\u05dd "
                            "\u05d5\u05d0\u05e4\u05e9\u05e8\u05d5\u05d9\u05d5\u05ea"
                        ),
                        "value": (
                            "\u05e0\u05e1\u05d9\u05e2\u05d4 \u05d1\u05de\u05e1\u05dc\u05d5\u05dc "
                            "\u05d4\u05e8\u05d2\u05d9\u05dc \u05d0\u05d5 "
                            "\u05d1\u05de\u05e1\u05dc\u05d5\u05dc \u05e7\u05e6\u05e8."
                        ),
                        "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 3.0}],
                    },
                ],
            },
            {
                "name": "Sweet-potato product",
                "category": "food",
                "description_he": "\u05de\u05d5\u05e6\u05e8 \u05de\u05de\u05dc\u05d0\u05d7.",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 4.0}],
                "details": [
                    {
                        "label_he": "\u05e7\u05dc\u05d5\u05e8\u05d9\u05d5\u05ea",
                        "value": "150",
                        "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 5.0}],
                    }
                ],
            },
            {
                "name": "Other product",
                "category": "food",
                "description_he": "\u05de\u05d5\u05e6\u05e8 \u05e0\u05d5\u05e1\u05e3.",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 6.0}],
                "details": [
                    {
                        "label_he": "\u05e7\u05dc\u05d5\u05e8\u05d9\u05d5\u05ea",
                        "value": "160",
                        "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 7.0}],
                    }
                ],
            },
            {
                "name": "Market",
                "category": "shop",
                "description_he": "\u05d7\u05e0\u05d5\u05ea \u05de\u05d5\u05de\u05dc\u05e6\u05ea.",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 8.0}],
            },
        ],
        "cautions": [
            {
                "description_he": (
                    "\u05d4\u05d9\u05d6\u05d4\u05e8\u05d5 "
                    "\u05de\u05de\u05d5\u05e0\u05d9\u05d5\u05ea "
                    "\u05d0\u05d7\u05e8\u05d5\u05ea."
                ),
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 9.0}],
            }
        ],
    }
    output = validate_and_render(json.dumps(payload), bundle)
    assert output.result.recommendations[0].details[0].value == "Regular"
    assert output.result.recommendations[1].details[0].value == "150"
    assert output.result.recommendations[2].details[0].value == "160"
    assert [item.name for item in output.result.recommendations] == [
        "Public taxi",
        "Sweet-potato product",
        "Other product",
        "Market",
    ]
    assert output.reply_he.index("סיכום:") < output.reply_he.index("1. Public taxi")
    assert output.reply_he.index("1. Public taxi") < output.reply_he.index(
        "2. Sweet-potato product"
    )
    assert output.reply_he.index("4. Market") < output.reply_he.index("אזהרה:")
    assert "00:01 [speech-1]" in output.reply_he
    assert output.reply_he.count("[speech-1]") >= 10
    assert output.reply_he != json.dumps(payload)


@pytest.mark.parametrize("field", ["description_he", "label_he", "uncertainty_notes"])
def test_non_hebrew_output_is_an_explicit_failure_not_a_raw_json_reply(field):
    payload = _payload()
    recommendation = payload["recommendations"][0]
    if field == "description_he":
        recommendation[field] = "A recommended cafe."
    elif field == "label_he":
        recommendation["details"] = [
            {
                "label_he": "Price",
                "value": "20",
                "evidence_refs": [{"evidence_id": "speech-1", "timestamp_seconds": 3.0}],
            }
        ]
    else:
        recommendation[field] = ["The name is uncertain."]
    with pytest.raises(ReplyFormattingError, match=field):
        validate_and_render(json.dumps(payload), _bundle())


@pytest.mark.parametrize(
    "raw",
    ["not JSON", '{"schema_version":3,"recommendations":[]}', "{}"],
)
def test_invalid_output_is_not_formatted_as_a_success_or_empty_extraction(raw):
    with pytest.raises(ResultValidationError):
        validate_and_render(raw, _bundle())


def test_valid_version_one_output_keeps_timed_semantics_and_does_not_modify_saved_input():
    payload = _payload()
    payload["schema_version"] = 1
    raw = json.dumps(payload)
    bundle = _bundle(version=1)
    before = bundle.model_dump_json()
    output = validate_and_render(raw, bundle)
    assert output.result.schema_version == 1
    assert "00:02.125 [frame-1]" in output.reply_he
    assert bundle.model_dump_json() == before
    assert json.dumps(payload) == raw


@pytest.mark.parametrize(
    ("timestamp", "display"),
    [(0.0, "00:00"), (59.9996, "01:00"), (180.0, "03:00")],
)
def test_timed_citation_formatting_handles_bounds_and_rounding_without_changing_result(
    timestamp, display
):
    bundle = _bundle()
    bundle.evidence[1].timestamp_seconds = timestamp
    payload = _payload()
    payload["recommendations"][0]["evidence_refs"] = [
        {"evidence_id": "frame-1", "timestamp_seconds": timestamp}
    ]
    output = validate_and_render(json.dumps(payload), bundle)
    assert f"{display} [frame-1]" in output.reply_he
    assert output.result.recommendations[0].evidence_refs[0].timestamp_seconds == timestamp
