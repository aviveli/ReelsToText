"""Admission and allowlisted Copilot usage events for sequential comparison runs."""

import math
from typing import TYPE_CHECKING, Literal

from reels_to_text.evaluation import Arm, Record
from reels_to_text.sdk_lifecycle import SubmissionHook

if TYPE_CHECKING:
    from copilot import CopilotSession
    from copilot._generated.session_events import SessionEvent

LAYERS = ("controller", "interpreter")
METRICS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "provider_units",
    "nano_aiu",
)


def _metric(value: object) -> int | float | None:
    if (
        isinstance(value, (float, int))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    ):
        return value
    return None


def _summary(events: list[Record], submitted: int) -> Record:
    result: Record = {"submitted_requests": submitted, "inference_rounds": len(events) or None}
    for field in METRICS:
        values = [event[field] for event in events]
        result[field] = sum(values) if values and None not in values else None
    return result


def totals(layers: list[Record]) -> Record:
    active = [layer for layer in layers if layer["submitted_requests"]]
    result: Record = {"submitted_requests": sum(layer["submitted_requests"] for layer in active)}
    for field in ("inference_rounds", *METRICS):
        values = [layer[field] for layer in active]
        result[field] = sum(values) if values and None not in values else None
    return result


class BatchBudget:
    def __init__(self, *, live: bool, ceiling: int):
        if live is not True or type(ceiling) is not int or ceiling <= 0:
            raise ValueError("Live comparison requires explicit opt-in and a positive ceiling.")
        self.ceiling = ceiling
        self.submitted = 0
        self.stopped = False

    def admit(self, arm: Arm, replay: bool, row: Record) -> SubmissionHook | None:
        allowed = {"interpreter"}
        if arm == "agent" and not replay:
            allowed.add("controller")
        if self.stopped or self.submitted + len(allowed) > self.ceiling:
            self.stopped = True
            return None
        usage = row["usage"] = {layer: _summary([], 0) for layer in LAYERS}

        def submit(
            layer: Literal["controller", "interpreter"],
            session: "CopilotSession",
            prompt: str,
            images: tuple[bytes, ...],
        ) -> None:
            if layer not in allowed or self.stopped or self.submitted >= self.ceiling:
                self.stopped = True
                raise RuntimeError("Comparison SDK submission refused.")
            events: list[Record] = []

            def observe(event: "SessionEvent") -> None:
                if event.type.value != "assistant.usage":
                    return
                data = event.data
                metrics = {name: _metric(getattr(data, name, None)) for name in METRICS}
                metrics["provider_units"] = _metric(getattr(data, "cost", None))
                copilot_usage = getattr(data, "copilot_usage", None)
                metrics["nano_aiu"] = _metric(getattr(copilot_usage, "total_nano_aiu", None))
                events.append(metrics)
                usage[layer] = _summary(events, 1)

            session.on(observe)
            allowed.remove(layer)
            self.submitted += 1
            usage[layer] = _summary([], 1)

        return submit


def summarize(report: Record) -> None:
    for row in report["runs"]:
        if "usage" in row:
            row["usage"]["total"] = totals([row["usage"][layer] for layer in LAYERS])
    report["usage"] = {
        layer: totals([row["usage"][layer] for row in report["runs"] if "usage" in row])
        for layer in (*LAYERS, "total")
    }
