"""Plan a private comparison offline or explicitly authorize a bounded live batch."""

import argparse
import asyncio
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from reels_to_text.agent import AgentSettings
from reels_to_text.comparison import (
    ComparisonPreflightError,
    _contained_file,
    _sha256,
    prepare_comparison,
)
from reels_to_text.comparison_usage import BatchBudget, summarize
from reels_to_text.evaluation import Record, evaluate_pairs
from reels_to_text.speech import TranscriptionSettings
from reels_to_text.workspace import new_run

INVENTORY = Path(".tools") / "evaluation" / "soclip-batch-20261204"


def _verify_freeze(root: Path, manifest: Path, data: Record) -> str:
    path = _contained_file(root, "comparison/expectations.json", label="Private expectations")
    expected = json.loads(path.read_text(encoding="utf-8"))
    if (
        expected.get("status") != "frozen_before_candidate_outputs"
        or expected["freeze_basis"]["candidate_outputs_seen"] is not False
        or expected["preflight"]["sha256"] != _sha256(manifest)
        or sorted(item["case_id"] for item in expected["cases"]) != data["partition"]["development"]
    ):
        raise ComparisonPreflightError("Expectations do not match the frozen development set.")
    return _sha256(path)


def _private_root() -> Path:
    root = INVENTORY.absolute()
    if root.resolve(strict=True) != root or (root / "comparison").resolve() != root / "comparison":
        raise ComparisonPreflightError("Comparison storage cannot be redirected.")
    for target in (root, root / "comparison" / "report.json"):
        subprocess.run(["git", "check-ignore", "-q", "--", str(target)], check=True)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--copilot-home", type=Path)
    parser.add_argument("--copilot-model")
    parser.add_argument("--model", help="Locally available multilingual faster-whisper model")
    parser.add_argument("--evidence-mode", choices=("text-supported", "multimodal"))
    parser.add_argument("--include-replay", action="store_true")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, choices=range(1, 9), default=1)
    selection.add_argument("--held-out-candidate", help="Frozen development candidate SHA-256")
    args = parser.parse_args(argv)
    if args.live and not all(
        (
            args.max_requests and args.max_requests > 0,
            args.copilot_home,
            args.copilot_model,
            args.model,
            args.evidence_mode,
        )
    ):
        parser.error(
            "--live requires positive --max-requests, --copilot-home, --copilot-model, "
            "--model and --evidence-mode"
        )
    if args.held_out_candidate is not None and not args.held_out_candidate:
        parser.error("A held-out run requires the frozen candidate digest.")
    try:
        root = _private_root()
        manifest = prepare_comparison(root)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        digest = _verify_freeze(root, manifest, data)
        folder = manifest.parent
        candidate = args.held_out_candidate
        partition = "held_out" if candidate else "development"
        ids = data["partition"][partition]
        if not candidate:
            ids = ids[: args.limit]
        cases = [case for case in data["cases"] if case["case_id"] in ids]
        maximum = len(cases) * (5 if args.include_replay else 3)
        print(
            f"{partition}: pairs={len(cases)}, scope={args.evidence_mode or 'not selected'}, "
            f"maximum planned SDK requests={maximum}."
        )
        if not args.live:
            print("Offline only. No SDK sessions, acquisition or speech recognition.")
            return 0
        settings = AgentSettings(
            home=str(args.copilot_home), model=args.copilot_model, evidence_mode=args.evidence_mode
        )
        speech = TranscriptionSettings(model=args.model, language="he")
        budget = BatchBudget(live=args.live, ceiling=args.max_requests)
        print(
            f"LIVE: {settings.model}; top-level SDK ceiling={budget.ceiling}, "
            f"at most {min(maximum, budget.ceiling)} submissions. Full fixed: 1 interpreter; "
            "agent: 1 controller + 1 interpreter; each replay: 1 interpreter. "
            f"Per run: {settings.max_tool_invocations} tools, {settings.run_timeout_seconds}s, "
            f"interpretation {settings.timeout_seconds}s. Copilot receives prompts, profile, "
            "tool results, descriptions, captions, speech text and, in multimodal scope, "
            "selected images. Provider usage applies; inference, tokens and charges are uncapped.",
            flush=True,
        )
        if candidate:
            marker = _contained_file(
                root, "comparison/development-candidate.json", label="Development candidate"
            )
            if json.loads(marker.read_text(encoding="utf-8")) != {
                "candidate": candidate,
                "expectations": digest,
            }:
                raise ComparisonPreflightError("Candidate differs from the development freeze.")
        output = new_run(folder)
        print(f"Private report: {output / 'report.json'}", flush=True)

        preflight_digest = _sha256(manifest)
        reserved = False

        def publish(report: Record) -> None:
            nonlocal reserved
            if candidate and not reserved and any(r["status"] == "running" for r in report["runs"]):
                with (folder / "held-out-started").open("x", encoding="utf-8") as lock:
                    lock.write(str(output))
                reserved = True
            report.update(
                schema_version=1,
                partition=partition,
                expectations_sha256=digest,
                preflight_sha256=preflight_digest,
                request_ceiling=budget.ceiling,
                held_out_status=data["partition"]["held_out_status"],
                unseen_generalization_verified=False,
            )
            summarize(report)
            pending = output / "report.pending"
            pending.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
            pending.replace(output / "report.json")

        report = asyncio.run(
            evaluate_pairs(
                root,
                output,
                cases,
                settings,
                speech,
                include_replay=args.include_replay,
                admit=budget.admit,
                publish=publish,
                candidate=candidate,
            )
        )
        if any(row["status"] != "succeeded" for row in report["runs"]):
            print("Incomplete batch. See failed and not-run rows in the report.", file=sys.stderr)
            return 1
        if not candidate and ids == data["partition"]["development"]:
            pending = output / "candidate.pending"
            pending.write_text(
                json.dumps({"candidate": report["candidate_sha256"], "expectations": digest}),
                encoding="utf-8",
            )
            pending.replace(folder / "development-candidate.json")
        return 0
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError, KeyError) as error:
        parser.exit(1, f"Comparison stopped: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
