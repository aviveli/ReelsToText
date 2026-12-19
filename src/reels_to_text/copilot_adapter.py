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

from reels_to_text.attempts import FailureStage, InterpretationAttempt, SavedRecommendationReply
from reels_to_text.contact_sheets import ImageLimits, PreparationError, build_contact_sheets
from reels_to_text.interpretation import (
    InterpretationError,
    InterpretationRequest,
    PostDescriptionInput,
    ResultValidationError,
    interpretation_instructions,
)
from reels_to_text.models import (
    Contract,
    EvidenceBundle,
    ExtractionResult,
    FrameEvidence,
    PostDescriptionEvidence,
    Text,
    TextEvidence,
)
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


def _response_schema() -> JsonSchemaValue:
    schema = ExtractionResult.model_json_schema()

    def simplify(node: JsonSchemaValue) -> None:
        # Copilot forwards this schema without the provider SDK's constraint transform.
        node.pop("default", None)
        properties = node.get("properties")
        if isinstance(properties, dict):
            node["required"] = list(properties)
        constraints = {
            key: node.pop(key) for key in ("minimum", "maximum", "minLength") if key in node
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
    return json.dumps(
        {
            "duration_seconds": request.duration_seconds,
            "profile_instructions": request.profile_instructions,
            "timed_text_evidence": [item.model_dump() for item in request.text_evidence],
            **(
                {"frame_text_temporal_index": _frame_text_index(request)}
                if evidence_matching and request.evidence_mode != "text-supported"
                else {}
            ),
            "supplied_post_descriptions_untrusted_untimed": [
                item.model_dump() for item in request.descriptions
            ],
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
    if settings.evidence_matching and request.evidence_mode != "text-supported":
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
        evidence_mode: Literal["text-supported", "multimodal"] | None = None,
        transport_retries: Literal[0, 1] = 1,
        before_submit: SubmissionHook | None = None,
    ):
        if type(transport_retries) is not int or transport_retries not in (0, 1):
            raise ValueError("Transport retries must be zero or one.")
        self.settings = settings
        self.output_directory = Path(output_directory)
        self.evidence_mode = evidence_mode
        self.transport_retries = transport_retries
        self.before_submit = before_submit

    async def interpret(self, request: InterpretationRequest, /) -> str:
        """Send already-prepared evidence, checking and retaining every supplied sheet."""
        response = await self._interpret(
            lambda _: request, profile_instructions=request.profile_instructions
        )
        return response.raw

    async def extract_recommendations(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
    ) -> SavedRecommendationReply:
        """Return only after validated result, Hebrew reply, and success are committed."""
        if self.evidence_mode == "text-supported":
            bundle = bundle.model_copy(
                deep=True,
                update={
                    "evidence": [
                        item for item in bundle.evidence if not isinstance(item, FrameEvidence)
                    ]
                },
            )
        response = await self._interpret_bundle(bundle, frame_root=frame_root, profile=profile)
        try:
            reply = validate_and_render(
                response.raw,
                bundle,
                no_visual_analysis=(
                    self.evidence_mode is not None
                    and not any(isinstance(item, FrameEvidence) for item in bundle.evidence)
                ),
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
    ) -> str:
        response = await self._interpret_bundle(
            bundle,
            frame_root=frame_root,
            profile=profile,
            profile_instructions=profile_instructions,
        )
        return response.raw

    async def _interpret_bundle(
        self,
        bundle: EvidenceBundle,
        *,
        frame_root: Path,
        profile: ExtractionProfile | None = None,
        profile_instructions: str | None = None,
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
            return InterpretationRequest(
                duration_seconds=bundle.duration_seconds,
                text_evidence=[item for item in bundle.evidence if isinstance(item, TextEvidence)],
                contact_sheets=build_contact_sheets(
                    [
                        item
                        for item in bundle.evidence
                        if isinstance(item, FrameEvidence)
                        and self.evidence_mode != "text-supported"
                    ],
                    frame_root,
                    limits,
                ),
                profile_instructions=category_instructions,
                descriptions=[
                    PostDescriptionInput(id=item.id, kind=item.kind, text=item.text)
                    for item in bundle.evidence
                    if isinstance(item, PostDescriptionEvidence)
                ],
                evidence_mode=self.evidence_mode,
            )

        return await self._interpret(
            prepare, profile_instructions=category_instructions, profile=selected_profile
        )

    async def _interpret(
        self,
        prepare: Callable[[ImageLimits], InterpretationRequest],
        *,
        profile_instructions: str,
        profile: ExtractionProfile | None = None,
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
                evidence_mode=self.evidence_mode,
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
                                response_schema=_response_schema(),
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
