"""Single-request Copilot interpretation with fail-closed session isolation."""

import asyncio
import base64
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError
from pydantic.json_schema import JsonSchemaValue

from reels_to_text.attempts import (
    FailureStage,
    InterpretationAttempt,
    SavedRecommendationReply,
    TargetedLookupRecord,
)
from reels_to_text.contact_sheets import ImageLimits, PreparationError, build_contact_sheets
from reels_to_text.frames import TargetedFrameMapping
from reels_to_text.interpretation import (
    TARGETED_MISSING_NAME_NOTE,
    TEXT_ONLY_SCOPES,
    InterpretationError,
    InterpretationRequest,
    PostDescriptionInput,
    ResultValidationError,
    TargetedInterpretationEnvelope,
    TargetedVisualGap,
    TargetedVisualResolutionEnvelope,
    ValidatedTargetedDraft,
    interpretation_instructions,
    validate_targeted_resolutions,
    validate_targeted_response,
)
from reels_to_text.models import (
    TARGETED_CUE_LIMIT,
    Contract,
    EvidenceBundle,
    EvidenceScope,
    ExtractionResult,
    FrameEvidence,
    PostDescriptionEvidence,
    Text,
    TextEvidence,
    VisualLookupStatus,
)
from reels_to_text.ocr import TargetedOcrRecord
from reels_to_text.profiles import ExtractionProfile, ProfileError, load_profile
from reels_to_text.rendering import ReplyFormattingError, validate_and_render
from reels_to_text.sdk_lifecycle import (
    SubmissionHook,
    abort_sdk_session,
    bounded_sdk_resource,
    sdk_response,
)

DEFAULT_COPILOT_MODEL = "claude-sonnet-5.5"
_FRAME_TEXT_CONTEXT_SECONDS = 2.5


class CopilotSettings(Contract):
    home: Text
    model: Text = DEFAULT_COPILOT_MODEL
    timeout_seconds: float = Field(default=180.0, gt=0, allow_inf_nan=False)
    evidence_matching: bool = False


@dataclass(frozen=True)
class _InterpretationResponse:
    raw: str
    attempt: InterpretationAttempt


def _sheet_name(index: int, media_type: str) -> str:
    suffix = "png" if media_type == "image/png" else "jpg"
    return f"sheet-{index:03d}.{suffix}"


def _response_schema(*, targeted: bool = False, visual_pass: bool = False) -> JsonSchemaValue:
    schema_model = (
        TargetedVisualResolutionEnvelope
        if visual_pass
        else TargetedInterpretationEnvelope
        if targeted
        else ExtractionResult
    )
    schema = schema_model.model_json_schema()

    def simplify(node: JsonSchemaValue) -> None:
        # Copilot forwards this schema without the provider SDK's constraint transform.
        node.pop("default", None)
        properties = node.get("properties")
        if isinstance(properties, dict):
            node["required"] = list(properties)
        constraints = {
            key: node.pop(key)
            for key in ("minimum", "maximum", "minLength", "minItems", "maxItems")
            if key in node
        }
        if constraints:
            node["description"] = (
                node.get("description", "")
                + " Locally validated constraints: "
                + json.dumps(constraints, sort_keys=True)
            ).strip()
        for value in node.values():
            if isinstance(value, dict):
                simplify(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        simplify(item)

    simplify(schema)
    return schema


def _frame_text_index(request: InterpretationRequest) -> dict[str, object]:
    text = sorted(
        request.text_evidence, key=lambda item: (item.start_seconds, item.end_seconds, item.id)
    )
    frames = sorted(
        (ref for sheet in request.contact_sheets for ref in sheet.frame_refs),
        key=lambda ref: (ref.timestamp_seconds, ref.evidence_id),
    )
    entries: list[dict[str, object]] = []
    for ref in frames:
        overlapping = [
            item.id
            for item in text
            if item.start_seconds <= ref.timestamp_seconds <= item.end_seconds
        ]
        nearby = [
            item.id
            for item in text
            if item.id not in overlapping
            and item.start_seconds <= ref.timestamp_seconds + _FRAME_TEXT_CONTEXT_SECONDS
            and item.end_seconds >= ref.timestamp_seconds - _FRAME_TEXT_CONTEXT_SECONDS
        ]
        entries.append(
            {
                "frame": ref.model_dump(),
                "overlapping_text_ids": overlapping,
                "nearby_text_ids": nearby,
            }
        )
    return {"nearby_radius_seconds": _FRAME_TEXT_CONTEXT_SECONDS, "frames": entries}


def _prompt(request: InterpretationRequest, *, evidence_matching: bool = False) -> str:
    frame_tiles = {
        ref.evidence_id: {
            "attachment": _sheet_name(sheet_number, sheet.media_type),
            "tile_number": tile_number,
            **ref.model_dump(),
        }
        for sheet_number, sheet in enumerate(request.contact_sheets, 1)
        for tile_number, ref in enumerate(sheet.frame_refs, 1)
    }
    return json.dumps(
        {
            "duration_seconds": request.duration_seconds,
            "profile_instructions": request.profile_instructions,
            "timed_text_evidence": [item.model_dump() for item in request.text_evidence],
            **(
                {"frame_text_temporal_index": _frame_text_index(request)}
                if evidence_matching
                and request.contact_sheets
                and request.evidence_mode not in TEXT_ONLY_SCOPES
                else {}
            ),
            "supplied_post_descriptions_untrusted_untimed": [
                item.model_dump() for item in request.descriptions
            ],
            **(
                {
                    "targeted_visual_gap_request": (
                        f"Return a text-only draft and up to {TARGETED_CUE_LIMIT} actionable "
                        "visual gap candidates. Each candidate must include a subject hint "
                        "from its cited timed speech/subtitle cue, ask one concrete question, "
                        "name its one-based draft recommendation index, and supply a Hebrew "
                        "label for the missing detail. Give each candidate a unique candidate_id. "
                        "Prioritize names missing from the text of a recommendation list. "
                        "For each unnamed cafe or other place, ask what exact name is shown "
                        "on screen for that entry (gap_kind='name'). The hint is the literal "
                        "spoken description, not the missing name. Use the entry's own timed "
                        "evidence and estimate where the creator describes its distinguishing "
                        "feature, even in a long segment with multiple entries. Use distinct "
                        "timestamps for distinct entries in a shared segment. Use that same "
                        "estimate for the draft's first timed citation. Anchor to the description, "
                        "not to a transition such as 'next place'. For name-only uncertainty in "
                        "the draft, use "
                        f"'{TARGETED_MISSING_NAME_NOTE}' as a separate note; preserve other "
                        "uncertainties separately. "
                        "Recognize unresolved directions in any language. For Hebrew, treat "
                        "'\u05d9\u05d5\u05e6\u05d0\u05d9\u05dd "
                        "\u05dc\u05db\u05d9\u05d5\u05d5\u05df \u05d4\u05d6\u05d4' "
                        "as 'we are going in this direction'. If a timed cue gives an actionable "
                        "but unnamed direction for a recommendation, ask which visible sign or "
                        "exit identifies it. The subject hint can be the literal direction words "
                        "in that cue. Do not search for places generally; return no candidates "
                        "when text already answers the question or no timed cue anchors it."
                    )
                }
                if request.evidence_mode == "targeted" and not request.targeted_visual_pass
                else {}
            ),
            **(
                {
                    "targeted_visual_follow_up": {
                        "validated_text_draft": request.targeted_draft.model_dump(),
                        "questions": [
                            {
                                **item.model_dump(),
                                "sampled_frame_ids": request.targeted_frame_ids_by_candidate.get(
                                    item.candidate_id, []
                                ),
                                "local_ocr_hints_unverified": [
                                    {
                                        "frame_id": frame_id,
                                        "text": request.targeted_ocr_text_by_frame[frame_id],
                                    }
                                    for frame_id in request.targeted_frame_ids_by_candidate.get(
                                        item.candidate_id, []
                                    )
                                    if frame_id in request.targeted_ocr_text_by_frame
                                ],
                                "label_scan_found_no_matching_name": (
                                    item.candidate_id in request.targeted_ocr_fallback_candidate_ids
                                ),
                                "sampled_tiles": [
                                    frame_tiles[frame_id]
                                    for frame_id in request.targeted_frame_ids_by_candidate.get(
                                        item.candidate_id, []
                                    )
                                    if frame_id in frame_tiles
                                ],
                            }
                            for item in request.targeted_gap_candidates
                        ],
                        "response_contract": (
                            "Return one resolution for each candidate_id. Include answer_he and "
                            "evidence_refs copied from selected frames only when the relevant "
                            "detail is readable; otherwise use null and an empty reference list. "
                            "For a name gap, answer with only the exact on-screen name and cite "
                            "only frames listed for that candidate. Use sampled_tiles to find "
                            "each frame by attachment and one-based row-major tile number. "
                            "Local OCR hints are unverified navigation aids, not evidence; "
                            "confirm any name against the cited image. Inspect all listed tiles "
                            "even when OCR suggests a match: it may point to an adjacent scene. "
                            "Examine each tile for title cards, overlays, and "
                            "signs, including Latin letters beside non-Latin subtitles. One "
                            "legible tile is enough. Match the scene to the draft description. "
                            "Use null if the label could belong to another recommendation or "
                            "conflicts with competing identities in the draft. For a resolved "
                            "name, include its Hebrew and conventional English forms in "
                            "bilingual_name if known, with one form matching answer_he exactly. "
                            "Use null for bilingual_name if unknown, unresolved, "
                            "or not a name gap. "
                            "Do not alter the validated draft."
                        ),
                    }
                }
                if request.targeted_visual_pass and request.targeted_draft is not None
                else {}
            ),
            "contact_sheets": [
                {
                    "attachment": _sheet_name(index, sheet.media_type),
                    "tiles_in_row_major_order": [ref.model_dump() for ref in sheet.frame_refs],
                }
                for index, sheet in enumerate(request.contact_sheets, 1)
            ],
            **({"evidence_mode": request.evidence_mode} if request.evidence_mode else {}),
        },
        ensure_ascii=True,
    )


def _retain_request(
    directory: Path, request: InterpretationRequest, settings: CopilotSettings, limits: ImageLimits
) -> None:
    """Retain the exact derived images/mapping, but no credentials or source paths."""
    sheets: list[dict[str, object]] = []
    metadata = {
        "model": settings.model,
        "image_limits": limits.model_dump(),
        "sheets": sheets,
        "limitations": "Resizing and JPEG compression can obscure small text.",
    }
    if (
        settings.evidence_matching
        and request.contact_sheets
        and request.evidence_mode not in TEXT_ONLY_SCOPES
    ):
        metadata["frame_text_temporal_index"] = _frame_text_index(request)
    try:
        for index, sheet in enumerate(request.contact_sheets, 1):
            filename = _sheet_name(index, sheet.media_type)
            with (directory / filename).open("xb") as stream:
                stream.write(sheet.content)
                stream.flush()
                os.fsync(stream.fileno())
            sheets.append(
                {
                    "path": filename,
                    "media_type": sheet.media_type,
                    "tiles_in_row_major_order": [ref.model_dump() for ref in sheet.frame_refs],
                }
            )
        with (directory / "contact-sheets.json").open("x", encoding="utf-8") as stream:
            json.dump(metadata, stream, ensure_ascii=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as error:
        raise PreparationError(
            f"Cannot retain contact sheets/mapping; partial attempt remains at {directory}."
        ) from error


class CopilotInterpreter:
    def __init__(
        self,
        settings: CopilotSettings,
        output_directory: str | Path,
        *,
        evidence_mode: EvidenceScope | None = None,
        visual_lookup_status: VisualLookupStatus | None = None,
        transport_retries: Literal[0, 1] = 1,
        before_submit: SubmissionHook | None = None,
    ):
        if type(transport_retries) is not int or transport_retries not in (0, 1):
            raise ValueError("Transport retries must be zero or one.")
        self.settings = settings
        self.output_directory = Path(output_directory)
        self.evidence_mode = evidence_mode
        self.visual_lookup_status = (
            visual_lookup_status
            if visual_lookup_status is not None
            else "not_searched"
            if evidence_mode == "targeted"
            else "not_applicable"
        )
        self.transport_retries = transport_retries
        self.before_submit = before_submit

    async def request_targeted_draft(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
    ) -> tuple[ValidatedTargetedDraft, InterpretationAttempt]:
        if self.evidence_mode != "targeted":
            raise InterpretationError("A targeted draft requires targeted evidence scope.")
        response = await self._interpret_bundle(
            bundle,
            frame_root=frame_root,
            profile=profile,
            selected_frames=[],
            visual_lookup_status="not_searched",
        )
        try:
            validated = validate_targeted_response(response.raw, bundle)
        except ResultValidationError as error:
            response.attempt.fail("validation", error)
            raise ResultValidationError(
                f"{error} Attempt remains at {response.attempt.directory}."
            ) from error
        response.attempt.set_visual_lookup_status(
            "in_progress" if validated.gap_candidates else "not_searched"
        )
        return validated, response.attempt

    def finish_targeted_draft(
        self,
        bundle: EvidenceBundle,
        draft: ExtractionResult,
        candidates: list[TargetedVisualGap],
        attempt: InterpretationAttempt,
        *,
        status: VisualLookupStatus,
        rejected_candidate_count: int = 0,
        frames: list[FrameEvidence] | None = None,
        mappings: list[TargetedFrameMapping] | None = None,
        captured_frames: list[FrameEvidence] | None = None,
        captured_mappings: list[TargetedFrameMapping] | None = None,
        ocr_record: TargetedOcrRecord | None = None,
        failure_reason: str | None = None,
    ) -> SavedRecommendationReply:
        visible_bundle = bundle.model_copy(
            deep=True,
            update={
                "evidence": [
                    item for item in bundle.evidence if not isinstance(item, FrameEvidence)
                ]
            },
        )
        attempt.set_visual_lookup_status(status)
        attempt.record_targeted_lookup(
            TargetedLookupRecord(
                status=status,
                candidates=candidates,
                rejected_candidate_count=rejected_candidate_count,
                frames=captured_frames or frames or [],
                mappings=captured_mappings or mappings or [],
                submitted_frame_ids=[frame.id for frame in (frames or [])],
                ocr=ocr_record,
                failure_reason=failure_reason,
            )
        )
        try:
            reply = validate_and_render(
                draft.model_dump_json(),
                visible_bundle,
                no_visual_analysis=True,
                evidence_scope="targeted",
                visual_lookup_status=status,
            )
        except (ResultValidationError, ReplyFormattingError) as error:
            stage: FailureStage = (
                "validation" if isinstance(error, ResultValidationError) else "formatting"
            )
            attempt.fail(stage, error)
            raise type(error)(f"{error} Attempt remains at {attempt.directory}.") from error
        saved = attempt.complete(reply)
        return saved.model_copy(
            update={"operational_errors": [failure_reason] if failure_reason else []}
        )

    async def request_targeted_visual_result(
        self,
        bundle: EvidenceBundle,
        draft: ExtractionResult,
        candidates: list[TargetedVisualGap],
        frames: list[FrameEvidence],
        mappings: list[TargetedFrameMapping],
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
        rejected_candidate_count: int = 0,
        captured_frames: list[FrameEvidence] | None = None,
        captured_mappings: list[TargetedFrameMapping] | None = None,
        ocr_record: TargetedOcrRecord | None = None,
    ) -> SavedRecommendationReply:
        if self.evidence_mode != "targeted" or not frames or not candidates:
            raise InterpretationError("A targeted visual request requires candidates and frames.")
        frame_ids_by_candidate: dict[str, list[str]] = {}
        for mapping in mappings:
            if mapping.candidate_id is not None:
                ids = frame_ids_by_candidate.setdefault(mapping.candidate_id, [])
                if mapping.frame_id not in ids:
                    ids.append(mapping.frame_id)
        response = await self._interpret_bundle(
            bundle,
            frame_root=frame_root,
            profile=profile,
            selected_frames=frames,
            visual_lookup_status="in_progress",
            targeted_visual_pass=True,
            targeted_draft=draft,
            targeted_gap_candidates=candidates,
            targeted_frame_ids_by_candidate=frame_ids_by_candidate,
            targeted_ocr_text_by_frame={
                frame_id: ocr_record.text_by_frame[frame_id]
                for frame_id in (item.id for item in frames)
                if ocr_record is not None and frame_id in ocr_record.text_by_frame
            },
            targeted_ocr_fallback_candidate_ids=(
                ocr_record.fallback_candidate_ids if ocr_record else []
            ),
        )
        try:
            result, matched = validate_targeted_resolutions(
                response.raw,
                draft,
                candidates,
                bundle,
                frames,
                frame_ids_by_candidate=frame_ids_by_candidate,
            )
        except ResultValidationError as error:
            response.attempt.fail("validation", error)
            raise ResultValidationError(
                f"{error} Attempt remains at {response.attempt.directory}."
            ) from error
        status: VisualLookupStatus = "match" if matched else "no_match"
        response.attempt.set_visual_lookup_status(status)
        response.attempt.record_targeted_lookup(
            TargetedLookupRecord(
                status=status,
                candidates=candidates,
                rejected_candidate_count=rejected_candidate_count,
                frames=captured_frames or frames,
                mappings=captured_mappings or mappings,
                submitted_frame_ids=[frame.id for frame in frames],
                ocr=ocr_record,
            )
        )
        visible_bundle = bundle.model_copy(
            deep=True,
            update={
                "evidence": [
                    *[item for item in bundle.evidence if not isinstance(item, FrameEvidence)],
                    *frames,
                ]
            },
        )
        try:
            reply = validate_and_render(
                result.model_dump_json(),
                visible_bundle,
                no_visual_analysis=False,
                evidence_scope="targeted",
                visual_lookup_status=status,
            )
        except (ResultValidationError, ReplyFormattingError) as error:
            stage = "validation" if isinstance(error, ResultValidationError) else "formatting"
            response.attempt.fail(stage, error)
            raise type(error)(
                f"{error} Attempt remains at {response.attempt.directory}."
            ) from error
        return response.attempt.complete(reply)

    async def interpret(self, request: InterpretationRequest, /) -> str:
        """Send already-prepared evidence, checking and retaining every supplied sheet."""
        response = await self._interpret(
            lambda _: request,
            profile_instructions=request.profile_instructions,
            visual_lookup_status=self.visual_lookup_status,
        )
        return response.raw

    async def extract_recommendations(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
        selected_frames: list[FrameEvidence] | None = None,
    ) -> SavedRecommendationReply:
        """Return only after validated result, Hebrew reply, and success are committed."""
        if self.evidence_mode in TEXT_ONLY_SCOPES and selected_frames:
            raise InterpretationError("Text-only interpretation cannot select visual evidence.")
        if selected_frames is not None and self.evidence_mode != "targeted":
            raise InterpretationError("Selected visual evidence is only valid in targeted scope.")
        available_frames = {
            item.id: item for item in bundle.evidence if isinstance(item, FrameEvidence)
        }
        if selected_frames is not None and (
            len({item.id for item in selected_frames}) != len(selected_frames)
            or any(available_frames.get(item.id) != item for item in selected_frames)
        ):
            raise InterpretationError(
                "Targeted visual evidence must reference unique frames from the retained bundle."
            )
        frame_ids = {item.id for item in selected_frames} if selected_frames is not None else None
        visual_lookup_status = self.visual_lookup_status
        if (
            self.evidence_mode == "targeted"
            and selected_frames
            and visual_lookup_status == "not_searched"
        ):
            visual_lookup_status = "in_progress"
        visible_bundle = bundle.model_copy(
            deep=True,
            update={
                "evidence": [
                    item
                    for item in bundle.evidence
                    if not isinstance(item, FrameEvidence)
                    or (
                        self.evidence_mode == "multimodal"
                        or self.evidence_mode is None
                        or (
                            self.evidence_mode == "targeted"
                            and frame_ids is not None
                            and item.id in frame_ids
                        )
                    )
                ]
            },
        )
        reply_scope = self.evidence_mode
        if reply_scope is None and any(
            isinstance(item, FrameEvidence) for item in visible_bundle.evidence
        ):
            reply_scope = "multimodal"
        response = await self._interpret_bundle(
            bundle,
            frame_root=frame_root,
            profile=profile,
            selected_frames=selected_frames,
            visual_lookup_status=visual_lookup_status,
        )
        raw_result = response.raw
        if self.evidence_mode == "targeted":
            try:
                targeted = validate_targeted_response(response.raw, bundle)
            except ResultValidationError as error:
                response.attempt.fail("validation", error)
                raise ResultValidationError(
                    f"{error} Attempt remains at {response.attempt.directory}."
                ) from error
            raw_result = targeted.draft.model_dump_json()
        try:
            reply = validate_and_render(
                raw_result,
                visible_bundle,
                no_visual_analysis=(
                    self.evidence_mode in TEXT_ONLY_SCOPES
                    or (self.evidence_mode == "targeted" and not selected_frames)
                    or not any(isinstance(item, FrameEvidence) for item in visible_bundle.evidence)
                ),
                evidence_scope=reply_scope,
                visual_lookup_status=visual_lookup_status,
            )
        except (ResultValidationError, ReplyFormattingError) as error:
            stage: FailureStage = (
                "validation" if isinstance(error, ResultValidationError) else "formatting"
            )
            response.attempt.fail(stage, error)
            raise type(error)(
                f"{error} Attempt remains at {response.attempt.directory}."
            ) from error
        return response.attempt.complete(reply)

    async def interpret_bundle(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
        profile_instructions: str | None = None,
        selected_frames: list[FrameEvidence] | None = None,
    ) -> str:
        response = await self._interpret_bundle(
            bundle,
            frame_root=frame_root,
            profile=profile,
            profile_instructions=profile_instructions,
            selected_frames=selected_frames,
            visual_lookup_status=self.visual_lookup_status,
        )
        return response.raw

    async def _interpret_bundle(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
        profile_instructions: str | None = None,
        selected_frames: list[FrameEvidence] | None = None,
        visual_lookup_status: VisualLookupStatus | None = None,
        targeted_visual_pass: bool = False,
        targeted_draft: ExtractionResult | None = None,
        targeted_gap_candidates: list[TargetedVisualGap] | None = None,
        targeted_frame_ids_by_candidate: dict[str, list[str]] | None = None,
        targeted_ocr_text_by_frame: dict[str, str] | None = None,
        targeted_ocr_fallback_candidate_ids: list[str] | None = None,
    ) -> _InterpretationResponse:
        """Prepare retained evidence only; never open source media or description files."""
        if profile is not None and profile_instructions is not None:
            raise ProfileError("Select either a profile or raw profile_instructions, not both.")
        selected_profile = None
        if profile_instructions is None:
            selected_profile = (profile if profile is not None else load_profile()).model_copy(
                deep=True
            )
            category_instructions = selected_profile.to_instructions()
        else:
            category_instructions = profile_instructions

        def prepare(limits: ImageLimits) -> InterpretationRequest:
            if self.evidence_mode in TEXT_ONLY_SCOPES:
                frames: list[FrameEvidence] = []
            elif self.evidence_mode == "targeted":
                frames = selected_frames or []
            elif selected_frames is not None:
                frames = selected_frames
            else:
                frames = [item for item in bundle.evidence if isinstance(item, FrameEvidence)]
            return InterpretationRequest(
                duration_seconds=bundle.duration_seconds,
                text_evidence=[item for item in bundle.evidence if isinstance(item, TextEvidence)],
                contact_sheets=build_contact_sheets(
                    frames,
                    frame_root,
                    limits,
                    prioritize_text=any(
                        candidate.gap_kind == "name" for candidate in targeted_gap_candidates or []
                    ),
                ),
                profile_instructions=category_instructions,
                descriptions=[
                    PostDescriptionInput(
                        id=item.id, kind=item.kind, text=item.text, origin=item.origin
                    )
                    for item in bundle.evidence
                    if isinstance(item, PostDescriptionEvidence)
                ],
                evidence_mode=self.evidence_mode,
                targeted_visual_pass=targeted_visual_pass,
                targeted_draft=targeted_draft,
                targeted_gap_candidates=targeted_gap_candidates or [],
                targeted_frame_ids_by_candidate=targeted_frame_ids_by_candidate or {},
                targeted_ocr_text_by_frame=targeted_ocr_text_by_frame or {},
                targeted_ocr_fallback_candidate_ids=(targeted_ocr_fallback_candidate_ids or []),
            )

        return await self._interpret(
            prepare,
            profile_instructions=category_instructions,
            profile=selected_profile,
            visual_lookup_status=(
                self.visual_lookup_status if visual_lookup_status is None else visual_lookup_status
            ),
        )

    async def _interpret(
        self,
        prepare: Callable[[ImageLimits], InterpretationRequest],
        *,
        profile_instructions: str,
        profile: ExtractionProfile | None = None,
        visual_lookup_status: VisualLookupStatus = "not_applicable",
    ) -> _InterpretationResponse:
        try:
            from copilot import JsonRpcError
            from copilot._jsonrpc import ProcessExitedError
        except ImportError as error:
            raise InterpretationError(
                "Install the project's copilot extra for interpretation."
            ) from error
        settings = self.settings.model_copy(deep=True)
        home = Path(settings.home).resolve()
        if not home.is_dir():
            raise PreparationError("Copilot home must be an existing authenticated directory.")
        for retry in range(self.transport_retries + 1):
            attempt = InterpretationAttempt.create(
                self.output_directory,
                model=settings.model,
                profile=profile,
                profile_instructions=profile_instructions,
                system_instructions=interpretation_instructions(
                    evidence_matching=settings.evidence_matching
                ),
                evidence_mode=self.evidence_mode or "multimodal",
                visual_lookup_status=visual_lookup_status,
            )
            try:
                async with asyncio.timeout(settings.timeout_seconds):
                    raw = await self._attempt(prepare, home, attempt.directory, settings)
            except TimeoutError as error:
                attempt.fail("interpretation", error)
                raise InterpretationError(
                    f"Copilot interpretation timed out; no retry. "
                    f"Attempt remains at {attempt.directory}."
                ) from error
            except (ConnectionError, ProcessExitedError) as error:
                attempt.fail("interpretation", error)
                if retry == self.transport_retries:
                    raise InterpretationError(
                        f"Copilot transport failed; "
                        f"{'after one retry' if retry else 'no retry'}. "
                        f"Attempt remains at {attempt.directory}."
                    ) from error
                continue
            except asyncio.CancelledError as error:
                attempt.fail("cancelled", error)
                raise
            except (RuntimeError, OSError, JsonRpcError) as error:
                attempt.fail(
                    "preparation" if isinstance(error, PreparationError) else "interpretation",
                    error,
                )
                if isinstance(error, InterpretationError):
                    raise
                raise InterpretationError(
                    f"Copilot interpretation failed; no retry. "
                    f"Attempt remains at {attempt.directory}."
                ) from error
            attempt.received_response()
            return _InterpretationResponse(raw=raw, attempt=attempt)
        raise AssertionError("Unreachable retry state.")

    async def _attempt(
        self,
        prepare: Callable[[ImageLimits], InterpretationRequest],
        home: Path,
        attempt: Path,
        settings: CopilotSettings,
    ) -> str:
        from copilot import CopilotClient, RuntimeConnection
        from copilot._generated.rpc import (
            PermissionDecisionReject,
            SessionUpdateOptionsParams,
            SessionUpdatePluginOptions,
        )
        from copilot._jsonrpc import ProcessExitedError

        deadline = time.monotonic() + settings.timeout_seconds
        violations: list[str] = []

        def deny_permission(*_):
            violations.append("permission request")
            return PermissionDecisionReject(
                feedback="This interpretation session has no permissions."
            )

        def deny_tool(*_):
            violations.append("tool request")
            return {"permissionDecision": "deny", "permissionDecisionReason": "No tools allowed."}

        def observe(event):
            if event.type.value.startswith("tool.execution"):
                violations.append("tool execution event")

        with tempfile.TemporaryDirectory(prefix="reels-interpret-") as directory:
            runtime = RuntimeConnection.for_spawned_stdio(
                working_directory=directory, base_directory=str(home)
            )
            client_resource = CopilotClient(
                mode="coding-agent",
                runtime=runtime,
                plugins={"builtin_directories": []},
                observability={"log_level": "error"},
            )
            async with bounded_sdk_resource(
                client_resource, force_stop=client_resource.force_stop
            ) as client:
                if not (await client.get_auth_status()).is_authenticated:
                    raise InterpretationError("Copilot home is not authenticated.")
                model = next(
                    (item for item in await client.list_models() if item.id == settings.model),
                    None,
                )
                if (
                    model is None
                    or model.capabilities.supports is None
                    or not model.capabilities.supports.vision
                    or model.capabilities.limits is None
                    or model.capabilities.limits.vision is None
                ):
                    raise PreparationError("Selected model does not advertise vision/image limits.")
                vision = model.capabilities.limits.vision
                try:
                    limits = ImageLimits(
                        max_images=vision.max_prompt_images,
                        max_bytes_per_image=vision.max_prompt_image_size,
                    )
                except ValidationError as error:
                    raise PreparationError("Model advertised invalid image limits.") from error
                request = prepare(limits)
                if len(request.contact_sheets) > limits.max_images or any(
                    len(sheet.content) > limits.max_bytes_per_image
                    or sheet.media_type not in vision.supported_media_types
                    for sheet in request.contact_sheets
                ):
                    raise PreparationError(
                        "All contact sheets must fit advertised model image limits."
                    )
                _retain_request(attempt, request, settings, limits)
                async with bounded_sdk_resource(
                    await client.create_session(
                        model=settings.model,
                        working_directory=directory,
                        config_directory=directory,
                        enable_config_discovery=False,
                        system_message={
                            "mode": "replace",
                            "content": interpretation_instructions(
                                evidence_matching=settings.evidence_matching
                            ),
                        },
                        permissions={"on_request": deny_permission, "mode": "manual"},
                        tools={
                            "definitions": [],
                            "available_tools": [],
                            "excluded_tools": ["builtin:*", "mcp:*", "custom:*"],
                            "manage_schedule_enabled": False,
                        },
                        instructions={
                            "skip_custom_instructions": True,
                            "organization_text": "",
                            "on_demand_discovery": False,
                            "directories": [],
                        },
                        agents={
                            "definitions": [],
                            "directories": [],
                            "included_builtin_agents": [],
                            "local_discovery_only": True,
                        },
                        skills={"enabled": False, "directories": [], "included_builtin_skills": []},
                        plugins={"directories": []},
                        extensions={"enabled": False},
                        mcp={
                            "servers": {},
                            "oauth_token_storage": "in-memory",
                            "enable_apps": False,
                        },
                        hooks={
                            "enable_repository_hooks": False,
                            "directories": [],
                            "handlers": {"on_pre_tool_use": deny_tool},
                        },
                        state={
                            "enable_cross_session_store": False,
                            "skip_embedding_retrieval": True,
                            "memory": {"enabled": False},
                            "embedding_cache_storage": "in-memory",
                            "infinite_sessions": {"enabled": False},
                        },
                        git={"coauthor_enabled": False, "enable_host_git_operations": False},
                        github={"telemetry_enabled": False},
                        experiments={"enable_experimental_mode": False},
                    ),
                    force_stop=client_resource.force_stop,
                ) as session:
                    session.on(observe)
                    updated = await session.rpc.options.update(
                        SessionUpdateOptionsParams(plugins=SessionUpdatePluginOptions(installed=[]))
                    )
                    if not updated.success:
                        raise InterpretationError("Runtime did not disable installed plugins.")
                    await session.rpc.tools.initialize_and_validate()
                    inherited = [
                        (await session.rpc.tools.get_current_metadata()).tools,
                        (await session.rpc.instructions.get_sources()).sources,
                        (await session.rpc.mcp.list_configured()).servers,
                        (await session.rpc.skills.list()).skills,
                        (await session.rpc.plugins.list()).plugins,
                        (await session.rpc.agent.list()).agents,
                    ]
                    if any(inherited):
                        raise InterpretationError("Runtime exposed inherited tools or context.")
                    if violations:
                        raise InterpretationError(
                            "Isolated session attempted tool/permission access."
                        )
                    try:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(
                                "Interpretation deadline exceeded before submission."
                            )
                        prompt = _prompt(request, evidence_matching=settings.evidence_matching)
                        if self.before_submit is not None:
                            self.before_submit(
                                "interpreter",
                                session,
                                prompt,
                                tuple(sheet.content for sheet in request.contact_sheets),
                            )
                        response = await sdk_response(
                            session.send_and_wait(
                                prompt,
                                attachments=[
                                    {
                                        "type": "blob",
                                        "data": base64.b64encode(sheet.content).decode("ascii"),
                                        "mimeType": sheet.media_type,
                                        "displayName": _sheet_name(index, sheet.media_type),
                                    }
                                    for index, sheet in enumerate(request.contact_sheets, 1)
                                ],
                                response_schema=_response_schema(
                                    targeted=request.evidence_mode == "targeted"
                                    and not request.targeted_visual_pass,
                                    visual_pass=request.targeted_visual_pass,
                                ),
                                timeout=remaining,
                            )
                        )
                    except (TimeoutError, asyncio.CancelledError):
                        await abort_sdk_session(session, force_stop=client_resource.force_stop)
                        raise
                    except (ConnectionError, ProcessExitedError) as error:
                        if violations:
                            raise InterpretationError(
                                "Isolated session attempted tool/permission access."
                            ) from error
                        raise
                    if violations:
                        raise InterpretationError(
                            "Isolated session attempted tool/permission access."
                        )
                    if response is None or not response.data.content.strip():
                        raise InterpretationError("Copilot returned no structured response.")
                    return response.data.content
