import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from reels_to_text import compare, evaluation
from reels_to_text.comparison import (
    ComparisonOutcomeFixture,
    ComparisonPreflightError,
    prepare_comparison,
)
from reels_to_text.comparison_usage import BatchBudget, summarize
from reels_to_text.evaluation import assess_pair

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "comparison_outcomes.json"


def test_pair_requires_matching_configuration_and_actual_coverage():
    fixed = dict(
        case_id="sample",
        inputs={"video": "v", "description": "d"},
        timing="full",
        cache="cold",
        configuration="zakira",
        status="succeeded",
        submitted_sheets=1,
        evidence_sha256="same",
        reply_sha256="first",
    )
    changed = assess_pair(fixed, {**fixed, "reply_sha256": "different"})
    assert changed["identical_evidence"] and changed["attribution"] == "unknown"
    skipped = assess_pair(fixed, {**fixed, "submitted_sheets": 0, "evidence_sha256": "text"})
    assert skipped["confounded"] and "visual_coverage" in skipped["reasons"]
    old = assess_pair(fixed, {**fixed, "configuration": "legacy", "timing": "retained_only"})
    assert old["reasons"] == ["configuration", "timing"]


def _identity(data: bytes) -> dict[str, int | str]:
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _inventory(root: Path, *, omit_identity_for_third: bool = False) -> Path:
    root.mkdir()
    clips = []
    for index in range(1, 13):
        video = f"video-{index}".encode()
        description = f"description-{index}".encode()
        directory = f"{index:02d}-{hashlib.sha256(video).hexdigest()[:12]}"
        case_dir = root / directory
        case_dir.mkdir()
        (case_dir / "video.mp4").write_bytes(video)
        (case_dir / "video.description").write_bytes(description)
        clip = {
            "index": index,
            "directory": directory,
            "status": "succeeded",
            "video_identity": _identity(video),
            "description_identity": _identity(description),
        }
        if omit_identity_for_third and index == 3:
            clip.pop("video_identity")
            clip.pop("description_identity")
        clips.append(clip)
    (root / "report.json").write_text(
        json.dumps(
            {
                "clips": clips,
                "verification": {
                    "retained_videos": 12,
                    "distinct_video_hashes": 12,
                    "all_full_decodes_passed": True,
                    "all_description_files_valid_utf8": True,
                    "all_description_files_within_64_kib": True,
                },
            }
        ),
        encoding="utf-8",
    )
    return root


def test_preflight_freezes_private_hashes_and_reproducible_split(tmp_path: Path) -> None:
    root = _inventory(tmp_path / "inventory")

    manifest_path = prepare_comparison(root)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    second_path = prepare_comparison(root)

    assert second_path == manifest_path
    assert len(manifest["cases"]) == 12
    assert len(manifest["partition"]["development"]) == 8
    assert len(manifest["partition"]["held_out"]) == 4
    assert set(manifest["partition"]["development"]) | set(manifest["partition"]["held_out"]) == {
        case["case_id"] for case in manifest["cases"]
    }
    assert all(case["historical_exposure"] == "unknown" for case in manifest["cases"])
    assert manifest["partition"]["held_out_status"] == "retrospective"
    assert manifest["execution"] == {
        "model_calls": 0,
        "acquisition": 0,
        "private": True,
    }


def test_preflight_uses_directory_prefix_and_baseline_for_missing_hashes(
    tmp_path: Path,
) -> None:
    root = _inventory(tmp_path / "inventory", omit_identity_for_third=True)

    manifest = json.loads(prepare_comparison(root).read_text(encoding="utf-8"))
    case = next(case for case in manifest["cases"] if case["case_id"].startswith("case-03-"))

    assert case["video"]["identity_source"] == "preflight-baseline"
    assert case["video"]["verified_against_inventory"] is False
    assert case["description"]["identity_source"] == "preflight-baseline"
    assert case["description"]["verified_against_inventory"] is False


def test_preflight_rejects_changed_input_and_keeps_frozen_split(tmp_path: Path) -> None:
    root = _inventory(tmp_path / "inventory")
    manifest_path = prepare_comparison(root)
    video_path = next(root.glob("*/video.mp4"))
    video_path.write_bytes(b"changed")

    with pytest.raises(ComparisonPreflightError, match="no longer matches"):
        prepare_comparison(root)

    assert manifest_path.is_file()


def test_preflight_rejects_missing_input_without_freezing(tmp_path: Path) -> None:
    root = _inventory(tmp_path / "inventory")
    video_path = next(root.glob("*/video.mp4"))
    video_path.unlink()

    with pytest.raises(ComparisonPreflightError, match="missing"):
        prepare_comparison(root)

    assert not (root / "comparison" / "preflight.json").exists()


def test_preflight_rejects_inventory_hash_mismatch_without_freezing(tmp_path: Path) -> None:
    root = _inventory(tmp_path / "inventory")
    report_path = root / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["clips"][0]["video_identity"]["sha256"] = "0" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(ComparisonPreflightError, match="recorded identity"):
        prepare_comparison(root)

    assert not (root / "comparison" / "preflight.json").exists()


def test_preflight_will_not_write_manifest_outside_private_inventory(tmp_path: Path) -> None:
    root = _inventory(tmp_path / "inventory")

    with pytest.raises(ComparisonPreflightError, match="inside private"):
        prepare_comparison(root, tmp_path / "tracked.json")


def test_synthetic_outcome_fixtures_preserve_status_scope_and_exposure() -> None:
    fixtures = [
        ComparisonOutcomeFixture.model_validate(item)
        for item in json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    ]

    by_id = {fixture.fixture_id: fixture for fixture in fixtures}
    assert by_id["failed_after_partial_output"].run_status == "failed"
    assert by_id["failed_after_partial_output"].partial_output_ids == ["partial-pick"]
    assert by_id["failed_frame_cap_exceeded"].failure_reason == "frame_cap_exceeded"
    assert by_id["failed_frame_cap_exceeded"].result_status == "unavailable"
    assert by_id["valid_empty_text_scope"].result_status == "empty"
    assert by_id["valid_empty_text_scope"].scope_excluded_recommendation_ids == [
        "visual-only-place"
    ]
    assert by_id["valid_empty_text_scope"].historical_exposure == "unknown"
    assert by_id["not_run_retrospective_case"].run_status == "not_run"
    assert by_id["not_run_retrospective_case"].partition_status == "retrospective_holdout"
    assert all(fixture.historical_exposure == "unknown" for fixture in fixtures)


def test_outcome_fixture_rejects_empty_result_with_recommendations() -> None:
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    fixture = next(item for item in fixtures if item["fixture_id"] == "valid_empty_text_scope")
    fixture["recommendation_ids"] = ["unexpected-pick"]

    with pytest.raises(ValidationError, match="Valid empty fixtures"):
        ComparisonOutcomeFixture.model_validate(fixture)


def test_outcome_fixture_rejects_unverified_holdout_label() -> None:
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    fixture = next(item for item in fixtures if item["fixture_id"] == "not_run_retrospective_case")
    fixture["partition_status"] = "unseen_holdout"

    with pytest.raises(ValidationError, match="Input should be"):
        ComparisonOutcomeFixture.model_validate(fixture)


@pytest.fixture
def private_batch(tmp_path, monkeypatch):
    root = _inventory(tmp_path / "private")
    manifest = prepare_comparison(root)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.with_name("expectations.json").write_text(
        json.dumps(
            {
                "status": "frozen_before_candidate_outputs",
                "freeze_basis": {"candidate_outputs_seen": False},
                "preflight": {"sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()},
                "cases": [{"case_id": key} for key in data["partition"]["development"]],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(compare, "_private_root", lambda: root)
    return root


def test_default_plan_does_not_start_evaluation(private_batch, monkeypatch):
    evaluate = Mock(side_effect=AssertionError("unexpected model path"))
    monkeypatch.setattr(compare, "evaluate_pairs", evaluate)
    assert compare.main(["--limit", "8", "--max-requests", "24"]) == 0
    with pytest.raises(SystemExit, match="2"):
        compare.main(["--live"])
    evaluate.assert_not_called()


def test_batch_stops_before_unaffordable_agent_and_keeps_denominator(
    private_batch, monkeypatch, capsys
):
    submissions = []

    async def measure(bound, arm, row, hook, *, replay):
        assert "ceiling=2" in capsys.readouterr().out
        hook("interpreter", Mock(), "private prompt", ())
        submissions.append(arm)
        row.update(status="succeeded", elapsed_seconds=1, cache="cold", evidence_sha256="input")

    monkeypatch.setattr(evaluation, "measure", measure)
    monkeypatch.setattr(evaluation, "code_identity", lambda _: {"revision": "synthetic"})
    monkeypatch.setattr(evaluation, "configuration", lambda *_: {"scope": "text-supported"})
    monkeypatch.setattr(
        evaluation, "bind_case", lambda *_: SimpleNamespace(run_directory=private_batch)
    )
    assert (
        compare.main(
            [
                "--live",
                "--max-requests",
                "2",
                "--copilot-home",
                str(private_batch),
                "--copilot-model",
                "synthetic",
                "--model",
                "local",
                "--limit",
                "2",
                "--evidence-mode",
                "text-supported",
            ]
        )
        == 1
    )
    assert submissions == ["deterministic"]
    report_path = next((private_batch / "comparison").glob("run-*/report.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert [r["status"] for r in report["runs"]] == ["succeeded"] + ["not_run"] * 3
    assert all(r["reason"] == "request_ceiling" for r in report["runs"][1:])
    assert report["usage"]["total"]["submitted_requests"] == 1
    assert report["usage"]["total"]["input_tokens"] is None
    assert "private prompt" not in json.dumps(report)


def test_usage_counts_inference_separately_and_preserves_unknowns():
    row = {}
    budget = BatchBudget(live=True, ceiling=2)
    submit = budget.admit("agent", False, row)
    controller, interpreter = Mock(), Mock()
    submit("controller", controller, "", ())
    submit("interpreter", interpreter, "", ())
    event = SimpleNamespace(
        type=SimpleNamespace(value="assistant.usage"),
        data=SimpleNamespace(
            input_tokens=10,
            output_tokens=4,
            cost=0.25,
            copilot_usage=SimpleNamespace(total_nano_aiu=20),
        ),
    )
    observe = controller.on.call_args.args[0]
    observe(event)
    observe(event)
    event.data.cost = None
    interpreter.on.call_args.args[0](event)
    report = {"runs": [row]}
    summarize(report)
    usage = report["usage"]
    assert usage["controller"]["provider_units"] == 0.5
    assert usage["interpreter"]["provider_units"] is None
    assert usage["total"]["provider_units"] is None
    assert usage["total"]["nano_aiu"] == 60
    assert usage["total"]["input_tokens"] == 30
    assert usage["total"]["inference_rounds"] == 3
    assert usage["total"]["submitted_requests"] == 2
    with pytest.raises(RuntimeError, match="refused"):
        submit("interpreter", interpreter, "", ())
