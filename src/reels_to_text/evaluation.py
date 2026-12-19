"""Private paired evaluation. The fixed arm uses no controller or legacy frame sampler."""

import hashlib
import json
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from reels_to_text.agent import CONTROLLER_INSTRUCTIONS, AgentError, AgentSettings, run_controller
from reels_to_text.agent_collection import AgentCollection, AgentPreflight, preflight_agent
from reels_to_text.agent_state import AgentRunRecordV2, load_agent_state
from reels_to_text.agent_tools import TOOL_DEFINITIONS, RejectedOutcome
from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import load_manifest
from reels_to_text.comparison import ComparisonPreflightError, _sha256
from reels_to_text.copilot_adapter import CopilotInterpreter, CopilotSettings
from reels_to_text.interpretation import interpretation_instructions
from reels_to_text.media import MediaTools
from reels_to_text.sdk_lifecycle import SubmissionHook
from reels_to_text.speech import TranscriptionSettings
from reels_to_text.zakira import ZakiraSettings

if TYPE_CHECKING:
    from copilot import CopilotSession

Arm = Literal["deterministic", "agent"]
Record = dict[str, Any]


def fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def code_identity(root: Path) -> Record:
    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", "--no-pager", *args], cwd=root)

    revision = git("rev-parse", "HEAD").decode().strip()
    diff = git("diff", "--no-ext-diff", "--no-textconv", "--binary", revision, "--")
    # A diff alone omits new modules in an uncommitted checkout.
    new_files = git("ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
    new = {name: _sha256(root / name) for name in new_files if name}
    return {
        "revision": revision,
        "dirty": bool(diff or new),
        "diff_sha256": hashlib.sha256(diff).hexdigest(),
        "untracked_sha256": fingerprint(new),
    }


def configuration(bound: AgentPreflight, code: Record) -> Record:
    return {
        "code": code,
        "original_controller_revision": "dd9be80a6af8ce8a26d4623eabd330904b8f08d7",
        "controller": CONTROLLER_INSTRUCTIONS,
        "tools": [
            {"name": t.name, "description": t.description, "schema": t.parameters_schema()}
            for t in TOOL_DEFINITIONS
        ],
        "interpreter": interpretation_instructions(
            evidence_matching=bound.settings.evidence_matching
        ),
        "shared_model_and_limits": bound.settings.model_dump(exclude={"home"}),
        "profile": bound.profile.model_dump(mode="json"),
        "speech": bound.speech_settings.model_dump(),
        "backend": bound.zakira.model_dump(mode="json") if bound.zakira else None,
        "media_tools": [str(bound.tools.ffmpeg), str(bound.tools.ffprobe)],
        "transport_retries": 0,
    }


def bind_case(
    root: Path, output: Path, case: Record, settings: AgentSettings, speech: TranscriptionSettings
) -> AgentPreflight:
    backend = ZakiraSettings.project_local(Path.cwd())
    bound = preflight_agent(
        root / case["video"]["path"],
        output,
        description_file=root / case["description"]["path"],
        settings=settings,
        speech_settings=speech,
        zakira_settings=backend if settings.evidence_mode == "multimodal" else None,
        tools=MediaTools(backend.ffmpeg, backend.ffprobe, settings.media_timeout_seconds),
    )
    if (
        bound.source.sha256 != case["video"]["sha256"]
        or bound.description.evidence[0].source.sha256 != case["description"]["sha256"]
    ):
        raise ComparisonPreflightError(f"{case['case_id']} changed since preflight.")
    return bound


async def fixed_schedule(collection: AgentCollection) -> SavedRecommendationReply:
    dispatcher = collection.dispatcher
    resources = collection.preflight.resources
    video = {"video_id": resources.video_id}
    steps = [
        ("read_description", {"description_id": resources.description_id}),
        ("extract_subtitles", video),
    ]
    if resources.has_audio:
        steps.append(("speech_to_text", video))
    if dispatcher.settings.evidence_mode == "multimodal":
        steps.append(("sample_frames", video))
    steps.append(("interpret_evidence", {"run_id": resources.run_id}))
    for tool, arguments in steps:
        result = await dispatcher.dispatch(tool, arguments)
        if isinstance(result, RejectedOutcome):
            raise AgentError(f"Fixed step {tool} rejected: {result.reason}")
    return dispatcher.finish()


async def _replay(bound: AgentPreflight, hook: SubmissionHook) -> SavedRecommendationReply:
    run = bound.run_directory
    settings = CopilotSettings.model_validate(
        bound.settings.model_dump(include={"home", "model", "timeout_seconds", "evidence_matching"})
    )
    adapter = CopilotInterpreter(
        settings,
        run / "attempts",
        evidence_mode=bound.settings.evidence_mode,
        transport_retries=0,
        before_submit=hook,
    )
    return await adapter.extract_recommendations(
        load_manifest(run).bundle, frame_root=run, profile=bound.profile
    )


async def measure(
    bound: AgentPreflight, arm: Arm, row: Record, hook: SubmissionHook, *, replay: bool
) -> None:
    run = bound.run_directory
    row.update(
        artifact=str(run),
        timing="retained_only" if replay else "full",
        cache="retained_evidence" if replay else "cold_run_cache",
        external_cache="unknown",
    )
    started = time.perf_counter()
    collection = None

    def submit(
        layer: Literal["controller", "interpreter"],
        session: "CopilotSession",
        prompt: str,
        images: tuple[bytes, ...],
    ) -> None:
        digest = fingerprint([prompt, [hashlib.sha256(image).hexdigest() for image in images]])
        hook(layer, session, prompt, images)
        row[f"{layer}_request_sha256"] = digest
        if layer == "interpreter":
            row["evidence_sha256"] = digest
            row["submitted_sheets"] = len(images)

    try:
        if replay:
            saved = await _replay(bound, submit)
        else:
            collection = AgentCollection(bound)
            collection.dispatcher.before_submit = submit
            saved = (
                await run_controller(collection.dispatcher)
                if arm == "agent"
                else await fixed_schedule(collection)
            )
        row.update(
            status="succeeded",
            result="recommendations" if saved.result.recommendations else "empty",
            reply_sha256=fingerprint([saved.result.model_dump(mode="json"), saved.reply_he]),
            attempt=str(saved.attempt_directory),
            cleanup_errors=saved.cleanup_errors,
            operational_errors=saved.operational_errors,
        )
    except (RuntimeError, ValueError, OSError, ExceptionGroup) as error:
        stage = "interpret_evidence" if replay else "controller" if arm == "agent" else "setup"
        if collection:
            for trace in reversed(collection.dispatcher.trace):
                if trace.outcome == "failed":
                    stage = trace.tool
                    break
        row.update(status="failed", stage=stage, error=type(error).__name__)
    finally:
        row["elapsed_seconds"] = time.perf_counter() - started
    if collection is not None or replay:
        state = load_agent_state(run)
        row["trace"] = [] if replay else [t.model_dump() for t in state.trace]
        row["coverage"] = dict(Counter(item.kind for item in state.bundle.evidence))
        row["omissions"] = [item.model_dump() for item in state.omissions]
        row["stages"] = {} if replay else state.stages.model_dump()
        if isinstance(state, AgentRunRecordV2) and state.visual_frames:
            row["frames"] = [m.model_dump() for m in state.visual_frames.mappings]
            row["visual_warnings"] = state.visual_frames.warnings


def assess_pair(fixed: Record, agent: Record) -> Record:
    reasons = []
    for key in ("case_id", "inputs", "configuration", "timing", "cache"):
        if not fixed.get(key) or fixed[key] != agent.get(key):
            reasons.append(key)
    if fixed.get("status") != "succeeded" or agent.get("status") != "succeeded":
        reasons.append("incomplete")
    if bool(fixed.get("submitted_sheets")) != bool(agent.get("submitted_sheets")):
        reasons.append("visual_coverage")
    evidence = fixed.get("evidence_sha256")
    if not evidence or not agent.get("evidence_sha256"):
        reasons.append("unverified_delivery")
    same = bool(evidence and evidence == agent.get("evidence_sha256"))
    return {
        "confounded": bool(reasons),
        "reasons": reasons,
        "identical_evidence": same if "unverified_delivery" not in reasons else None,
        "attribution": (
            "unknown"
            if same and fixed.get("reply_sha256") != agent.get("reply_sha256")
            else "requires_semantic_review"
        ),
    }


async def evaluate_pairs(
    root: Path,
    output: Path,
    cases: list[Record],
    settings: AgentSettings,
    speech: TranscriptionSettings,
    *,
    include_replay: bool,
    admit: Callable[[Arm, bool, Record], SubmissionHook | None],
    publish: Callable[[Record], None],
    candidate: str | None = None,
) -> Record:
    """Reserve every denominator slot before execution, then checkpoint each arm."""
    code = code_identity(Path.cwd())
    report: Record = {"runs": [], "pairs": [], "configurations": {}}
    if candidate is not None:
        report["candidate_sha256"] = candidate
    arms: tuple[Arm, ...] = ("deterministic", "agent")
    modes = (False, True) if include_replay else (False,)
    for case in cases:
        for replay in modes:
            for arm in arms:
                report["runs"].append(
                    {
                        "case_id": case["case_id"],
                        "arm": arm,
                        "inputs": {k: case[k]["sha256"] for k in ("video", "description")},
                        "historical_exposure": case["historical_exposure"],
                        "timing": "retained_only" if replay else "full",
                        "status": "not_run",
                        "reason": "pending",
                    }
                )
    publish(report)
    rows = iter(report["runs"])
    for case in cases:
        retained: dict[Arm, AgentPreflight] = {}
        for replay in modes:
            pair = [next(rows), next(rows)]
            for arm, row in zip(arms, pair, strict=True):
                if replay and arm not in retained:
                    row["reason"] = "no_successful_collection"
                    continue
                hook = admit(arm, replay, row)
                if hook is None:
                    row["reason"] = "request_ceiling"
                    continue
                if code_identity(Path.cwd()) != code:
                    raise ComparisonPreflightError("Code changed during the comparison.")
                row.pop("reason")
                started = time.perf_counter()
                try:
                    bound = (
                        retained[arm] if replay else bind_case(root, output, case, settings, speech)
                    )
                except ComparisonPreflightError:
                    raise
                except (RuntimeError, ValueError, OSError) as error:
                    row.update(
                        status="failed",
                        stage="preflight",
                        error=type(error).__name__,
                        elapsed_seconds=time.perf_counter() - started,
                    )
                    publish(report)
                    continue
                config = configuration(bound, code)
                key = fingerprint(config)
                report.setdefault("candidate_sha256", key)
                report["configurations"][key] = config
                row["configuration"] = key
                row["artifact"] = str(bound.run_directory)
                row["preflight_seconds"] = time.perf_counter() - started if not replay else 0
                if key != report["candidate_sha256"]:
                    row.update(status="failed", stage="preflight", error="configuration_changed")
                    publish(report)
                    continue
                row["status"] = "running"
                publish(report)
                await measure(bound, arm, row, hook, replay=replay)
                row["elapsed_seconds"] += row["preflight_seconds"]
                if not replay and row["status"] == "succeeded":
                    retained[arm] = bound
                publish(report)
            report["pairs"].append(
                {
                    "case_id": case["case_id"],
                    "timing": pair[0]["timing"],
                    **assess_pair(*pair),
                }
            )
            publish(report)
    return report
