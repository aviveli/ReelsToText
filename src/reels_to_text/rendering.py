"""Validated Hebrew replies, without converting invalid output into empty extraction."""

from reels_to_text.final_reply import name_formatter, recommendation_title
from reels_to_text.interpretation import InterpretationError, validate_result
from reels_to_text.models import (
    Citation,
    Contract,
    EvidenceBundle,
    EvidenceReference,
    EvidenceScope,
    ExtractionResult,
    Text,
    UntimedEvidenceReference,
    VisualLookupStatus,
)

_SOURCE_LABELS = {
    "speech": "\u05d3\u05d9\u05d1\u05d5\u05e8",
    "embedded_subtitle": (
        "\u05db\u05ea\u05d5\u05d1\u05d9\u05d5\u05ea \u05de\u05e9\u05d5\u05d1\u05e6\u05d5\u05ea"
    ),
    "supplied_subtitle": (
        "\u05db\u05ea\u05d5\u05d1\u05d9\u05d5\u05ea \u05e9\u05e1\u05d5\u05e4\u05e7\u05d5"
    ),
    "frame": "\u05ea\u05de\u05d5\u05e0\u05d4",
    "post_description": (
        "\u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8 "
        "\u05e9\u05e1\u05d5\u05e4\u05e7"
    ),
}
_VIDEO = "\u05d4\u05e1\u05e8\u05d8\u05d5\u05df"
_DESCRIPTION = _SOURCE_LABELS["post_description"]
_ACCORDING_TO = "\u05dc\u05e4\u05d9"
_SOURCES = "\u05de\u05e7\u05d5\u05e8\u05d5\u05ea"
_UNCERTAINTY = "\u05d0\u05d9-\u05d5\u05d3\u05d0\u05d5\u05ea"
_EMPTY = (
    "\u05dc\u05d0 \u05e0\u05de\u05e6\u05d0\u05d5 \u05d4\u05de\u05dc\u05e6\u05d5\u05ea "
    "\u05d7\u05d9\u05d5\u05d1\u05d9\u05d5\u05ea \u05d1\u05e8\u05d0\u05d9\u05d5\u05ea "
    "\u05e9\u05e0\u05d0\u05e1\u05e4\u05d5."
)
_SUMMARY = "\u05e1\u05d9\u05db\u05d5\u05dd"
_CAUTION = "\u05d0\u05d6\u05d4\u05e8\u05d4"
_MULTIMODAL_NOTICE = (
    "\u05d4\u05e1\u05e8\u05d8\u05d5\u05df \u05e0\u05d1\u05d3\u05e7 "
    "\u05d1\u05de\u05d5\u05d3\u05dc \u05d7\u05d6\u05d5\u05ea\u05d9 "
    "\u05de\u05dc\u05d0 \u05dc\u05e4\u05d9 \u05d4\u05de\u05d2\u05d1\u05dc\u05d5\u05ea "
    "\u05e9\u05e0\u05e7\u05d1\u05e2\u05d5; \u05d3\u05d2\u05d9\u05de\u05d4 "
    "\u05e2\u05dc\u05d5\u05dc\u05d4 \u05dc\u05d4\u05d7\u05de\u05d9\u05e5 "
    "\u05ea\u05d5\u05db\u05df \u05e7\u05e6\u05e8."
)
_TARGETED_NOTICE = {
    "not_searched": (
        "\u05d4\u05d8\u05e7\u05e1\u05d8 \u05e0\u05d1\u05d3\u05e7; "
        "\u05dc\u05d0 \u05d1\u05d5\u05e6\u05e2 \u05d7\u05d9\u05e4\u05d5\u05e9 "
        "\u05d7\u05d6\u05d5\u05ea\u05d9 \u05db\u05d9 \u05dc\u05d0 "
        "\u05d6\u05d5\u05d4\u05d4 \u05e4\u05e8\u05d8 \u05d7\u05e1\u05e8 "
        "\u05d4\u05e0\u05d3\u05e8\u05e9 \u05dc\u05d4\u05d7\u05dc\u05d8\u05d4. "
        "\u05d6\u05d4 \u05dc\u05d0 \u05de\u05e2\u05d9\u05d3 \u05e2\u05dc "
        "\u05ea\u05d5\u05db\u05df \u05e9\u05dc\u05d0 \u05e0\u05d1\u05d3\u05e7."
    ),
    "in_progress": (
        "\u05d4\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d4\u05d7\u05d6\u05d5\u05ea\u05d9 "
        "\u05d4\u05d9\u05d9\u05ea\u05d4 \u05de\u05de\u05d5\u05e7\u05d3\u05ea "
        "\u05d5\u05db\u05dc\u05dc\u05d4 \u05d0\u05ea \u05d4\u05de\u05e1\u05d2\u05e8\u05d5\u05ea "
        "\u05e9\u05e0\u05d1\u05d7\u05e8\u05d5 \u05d1\u05dc\u05d1\u05d3."
    ),
    "match": (
        "\u05d4\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d4\u05d7\u05d6\u05d5\u05ea\u05d9 "
        "\u05d4\u05de\u05de\u05d5\u05e7\u05d3\u05ea \u05de\u05e6\u05d0\u05d4 "
        "\u05de\u05d9\u05d3\u05e2 \u05e8\u05dc\u05d5\u05d5\u05e0\u05d8\u05d9."
    ),
    "no_match": (
        "\u05d4\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d4\u05d7\u05d6\u05d5\u05ea\u05d9 "
        "\u05d4\u05de\u05de\u05d5\u05e7\u05d3\u05ea \u05dc\u05d0 \u05e4\u05ea\u05e8\u05d4 "
        "\u05d0\u05ea \u05d4\u05e4\u05e8\u05d8; \u05d6\u05d4 \u05dc\u05d0 "
        "\u05de\u05e2\u05d9\u05d3 \u05e9\u05d4\u05e4\u05e8\u05d8 \u05d0\u05d9\u05e0\u05d5 "
        "\u05e7\u05d9\u05d9\u05dd \u05d1\u05e1\u05e8\u05d8\u05d5\u05df."
    ),
    "failed": (
        "\u05d4\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d4\u05d7\u05d6\u05d5\u05ea\u05d9 "
        "\u05d4\u05de\u05de\u05d5\u05e7\u05d3\u05ea \u05e0\u05db\u05e9\u05dc\u05d4; "
        "\u05d0\u05d9\u05df \u05dc\u05d4\u05e1\u05d9\u05e7 \u05de\u05db\u05da "
        "\u05e9\u05d4\u05e4\u05e8\u05d8 \u05dc\u05d0 \u05e7\u05d9\u05d9\u05dd."
    ),
    "limited": (
        "\u05d4\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d4\u05d7\u05d6\u05d5\u05ea\u05d9 "
        "\u05d4\u05de\u05de\u05d5\u05e7\u05d3\u05ea \u05d4\u05d2\u05d9\u05e2\u05d4 "
        "\u05dc\u05de\u05d2\u05d1\u05dc\u05d4; \u05d4\u05d7\u05e1\u05e8 "
        "\u05d1\u05ea\u05e9\u05d5\u05d1\u05d4 \u05d0\u05d9\u05e0\u05d5 "
        "\u05d4\u05d5\u05db\u05d7\u05d4 \u05dc\u05d4\u05e2\u05d3\u05e8."
    ),
}
_DISCLAIMER = (
    "\u05d4\u05de\u05d9\u05d3\u05e2 \u05de\u05d9\u05d5\u05d7\u05e1 "
    "\u05dc\u05de\u05e7\u05d5\u05e8\u05d5\u05ea "
    "\u05e9\u05e1\u05d5\u05e4\u05e7\u05d5 \u05d5\u05dc\u05d0 \u05d0\u05d5\u05de\u05ea "
    "\u05d7\u05d9\u05e6\u05d5\u05e0\u05d9\u05ea; \u05d0\u05d9\u05df \u05dc\u05e8\u05d0\u05d5\u05ea "
    "\u05d1\u05d5 \u05de\u05d9\u05d3\u05e2 \u05e2\u05e1\u05e7\u05d9 \u05e2\u05d3\u05db\u05e0\u05d9 "
    "\u05de\u05d0\u05d5\u05de\u05ea."
)


class ReplyFormattingError(InterpretationError):
    """Validated structure cannot be presented as the required Hebrew reply."""


class RecommendationReply(Contract):
    result: ExtractionResult
    reply_he: Text
    source_url: Text | None = None


def _require_hebrew(text: str, field: str) -> None:
    if not any("\u05d0" <= character <= "\u05ea" for character in text):
        raise ReplyFormattingError(f"Expected Hebrew text in {field}; no reply was produced.")


def _timestamp(seconds: float) -> str:
    minutes, remainder = divmod(round(seconds * 1000), 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    suffix = f".{milliseconds:03d}" if milliseconds else ""
    return f"{minutes:02d}:{whole_seconds:02d}{suffix}"


def _attribution(refs: list[Citation]) -> str:
    timed = any(isinstance(ref, EvidenceReference) for ref in refs)
    untimed = any(isinstance(ref, UntimedEvidenceReference) for ref in refs)
    if timed and untimed:
        source = f"{_VIDEO} \u05d5{_DESCRIPTION}"
    else:
        source = _VIDEO if timed else _DESCRIPTION
    return f"{_ACCORDING_TO} {source}"


def validate_and_render(
    raw: str,
    bundle: EvidenceBundle,
    *,
    no_visual_analysis: bool = False,
    evidence_scope: EvidenceScope | None = None,
    visual_lookup_status: VisualLookupStatus = "not_applicable",
) -> RecommendationReply:
    """Validate first, then render names, claims, uncertainty, and actual citation types."""
    result = validate_result(raw, bundle)
    evidence_by_id = {item.id: item for item in bundle.evidence}
    format_names = name_formatter(result.bilingual_names, str, text_markup=str)

    def citations(refs: list[Citation]) -> str:
        labels = []
        for ref in refs:
            label = _SOURCE_LABELS[evidence_by_id[ref.evidence_id].kind]
            if isinstance(ref, EvidenceReference):
                label += f" {_timestamp(ref.timestamp_seconds)}"
            labels.append(f"{label} [{ref.evidence_id}]")
        return "; ".join(dict.fromkeys(labels))

    lines: list[str] = []
    if result.summary_he is not None and result.summary_evidence_refs is not None:
        _require_hebrew(result.summary_he, "summary_he")
        lines.extend(
            [
                f"{_SUMMARY}: {result.summary_he}",
                f"{_SOURCES}: {citations(result.summary_evidence_refs)}",
                "",
            ]
        )
    for index, recommendation in enumerate(result.recommendations, 1):
        _require_hebrew(recommendation.description_he, "description_he")
        lines.extend(
            [
                f"{index}. {format_names(recommendation_title(recommendation))}",
                f"{_attribution(recommendation.evidence_refs)}: {recommendation.description_he}",
                f"{_SOURCES}: {citations(recommendation.evidence_refs)}",
            ]
        )
        for detail in recommendation.details:
            _require_hebrew(detail.label_he, "label_he")
            lines.append(
                f"{detail.label_he}: {detail.value} "
                f"({_attribution(detail.evidence_refs)}; {citations(detail.evidence_refs)})"
            )
        for note in recommendation.uncertainty_notes:
            _require_hebrew(note, "uncertainty_notes")
            lines.append(f"{_UNCERTAINTY}: {note}")
        lines.append("")

    for caution in result.cautions:
        _require_hebrew(caution.description_he, "caution")
        lines.extend(
            [
                f"{_CAUTION}: {caution.description_he}",
                f"{_attribution(caution.evidence_refs)}; "
                f"{_SOURCES}: {citations(caution.evidence_refs)}",
                "",
            ]
        )

    if not result.recommendations:
        if evidence_scope in {"targeted", "text-only", "text-supported"}:
            lines.extend(
                [
                    "\u05dc\u05d0 \u05e0\u05de\u05e6\u05d0\u05d5 "
                    "\u05d4\u05de\u05dc\u05e6\u05d5\u05ea "
                    "\u05d7\u05d9\u05d5\u05d1\u05d9\u05d5\u05ea "
                    "\u05d1\u05d8\u05e7\u05e1\u05d8 \u05e9\u05e0\u05d5\u05ea\u05d7.",
                    "",
                ]
            )
        else:
            lines.extend([_EMPTY, ""])
    source = bundle.source.url if bundle.source.url is not None else bundle.source.path
    lines.append(f"\u05de\u05e7\u05d5\u05e8: {source}")
    if result.recommendations:
        lines.extend(["", _DISCLAIMER])
    if evidence_scope == "targeted":
        if visual_lookup_status in _TARGETED_NOTICE:
            lines.extend(["", _TARGETED_NOTICE[visual_lookup_status]])
    elif evidence_scope == "multimodal":
        lines.extend(["", _MULTIMODAL_NOTICE])
    elif evidence_scope in {"text-only", "text-supported"} or no_visual_analysis:
        lines.extend(
            [
                "",
                "\u05dc\u05d0 \u05d1\u05d5\u05e6\u05e2 \u05e0\u05d9\u05ea\u05d5\u05d7 "
                "\u05d7\u05d6\u05d5\u05ea\u05d9; \u05ea\u05d5\u05db\u05df "
                "\u05d7\u05d6\u05d5\u05ea\u05d9 \u05d1\u05dc\u05d1\u05d3 "
                "\u05dc\u05d0 \u05e0\u05d1\u05d3\u05e7.",
            ]
        )
    return RecommendationReply(
        result=result, reply_he="\n".join(lines), source_url=bundle.source.url
    )
