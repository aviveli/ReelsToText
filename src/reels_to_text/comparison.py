"""Offline preparation of the private agent-versus-deterministic dataset."""

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EXPECTED_CASES = 12
DEVELOPMENT_CASES = 8
HELD_OUT_CASES = 4
SPLIT_VERSION = "sha256-rank-task5-v1"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CASE_DIRECTORY_RE = re.compile(r"^\d{2}-([0-9a-f]{12})$")


class ComparisonPreflightError(ValueError):
    """Raised when a private comparison input cannot be safely frozen."""


class ComparisonOutcomeFixture(BaseModel):
    """Synthetic outcome used to verify comparison status and scope handling."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    fixture_id: str = Field(min_length=1)
    run_status: Literal["succeeded", "failed", "not_run"]
    result_status: Literal["recommendations", "empty", "unavailable"]
    evidence_scope: Literal["text_supported", "multimodal"]
    recommendation_ids: list[str] = Field(default_factory=list)
    partial_output_ids: list[str] = Field(default_factory=list)
    scope_excluded_recommendation_ids: list[str] = Field(default_factory=list)
    excluded_modalities: list[Literal["visual", "speech", "subtitles", "description"]]
    historical_exposure: Literal["unknown", "known_exposed", "known_unexposed"]
    partition: Literal["development", "held_out"]
    partition_status: Literal["development", "retrospective_holdout"]
    analysis_complete: bool
    failure_reason: str | None = None
    not_run_reason: str | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> "ComparisonOutcomeFixture":
        if self.partition == "development" and self.partition_status != "development":
            raise ValueError("Development fixtures must keep the development partition label.")
        if self.partition == "held_out" and self.partition_status != "retrospective_holdout":
            raise ValueError("Held-out fixtures must be labeled retrospective.")
        if set(self.recommendation_ids) & set(self.scope_excluded_recommendation_ids):
            raise ValueError("Out-of-scope recommendations cannot count as recovered.")
        if self.scope_excluded_recommendation_ids and not self.excluded_modalities:
            raise ValueError("Scope exclusions must identify the excluded evidence modality.")

        if self.run_status == "failed":
            if (
                self.result_status != "unavailable"
                or self.analysis_complete
                or self.recommendation_ids
                or not self.failure_reason
                or self.not_run_reason is not None
            ):
                raise ValueError(
                    "Failed fixtures must remain unavailable and identify the failure."
                )
        elif self.run_status == "not_run":
            if (
                self.result_status != "unavailable"
                or self.analysis_complete
                or self.recommendation_ids
                or not self.not_run_reason
                or self.failure_reason is not None
            ):
                raise ValueError(
                    "Not-run fixtures must remain unavailable and identify the reason."
                )
        elif (
            self.result_status == "unavailable"
            or not self.analysis_complete
            or self.failure_reason is not None
            or self.not_run_reason is not None
        ):
            raise ValueError("Successful fixtures must contain a complete available result.")

        if self.result_status == "empty" and self.recommendation_ids:
            raise ValueError("Valid empty fixtures cannot contain recovered recommendations.")
        if self.result_status == "recommendations" and not self.recommendation_ids:
            raise ValueError("Recommendation fixtures must contain at least one recommendation.")
        return self


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _has_symlink_component(root: Path, candidate: Path) -> bool:
    current = root
    for component in candidate.relative_to(root).parts:
        current = current / component
        if current.is_symlink():
            return True
    return False


def _contained_file(root: Path, relative: str, *, label: str) -> Path:
    relative_path = Path(relative)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise ComparisonPreflightError(f"{label} path is not a local inventory path.")
    candidate = root / relative_path
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise ComparisonPreflightError(f"{label} is missing: {relative}") from error
    if _has_symlink_component(root, candidate) or not resolved.is_relative_to(root):
        raise ComparisonPreflightError(f"{label} is outside the inventory or linked.")
    if not resolved.is_file():
        raise ComparisonPreflightError(f"{label} is not a regular file: {relative}")
    return resolved


def _check_recorded_identity(
    identity: Any, path: Path, *, label: str, required: bool
) -> tuple[str, str]:
    actual_hash = _sha256(path)
    if identity is None:
        if required:
            raise ComparisonPreflightError(f"{label} has no recorded identity.")
        return actual_hash, "preflight-baseline"
    if not isinstance(identity, dict):
        raise ComparisonPreflightError(f"{label} identity is malformed.")
    expected_hash = identity.get("sha256")
    expected_size = identity.get("bytes")
    if (
        not isinstance(expected_hash, str)
        or not _SHA256_RE.fullmatch(expected_hash)
        or not isinstance(expected_size, int)
        or isinstance(expected_size, bool)
    ):
        raise ComparisonPreflightError(f"{label} identity is malformed.")
    if actual_hash != expected_hash or path.stat().st_size != expected_size:
        raise ComparisonPreflightError(f"{label} no longer matches its recorded identity.")
    return actual_hash, "inventory-report"


def _case_id_rank(case_id: str) -> str:
    return hashlib.sha256(f"{SPLIT_VERSION}\0{case_id}".encode()).hexdigest()


def _read_report(root: Path) -> tuple[dict[str, Any], str]:
    report_path = _contained_file(root, "report.json", label="Inventory report")
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ComparisonPreflightError("Inventory report is not valid UTF-8 JSON.") from error
    if not isinstance(report, dict) or not isinstance(report.get("clips"), list):
        raise ComparisonPreflightError("Inventory report has an unsupported structure.")
    if len(report["clips"]) != EXPECTED_CASES:
        raise ComparisonPreflightError(
            f"Expected {EXPECTED_CASES} inventory cases; found {len(report['clips'])}."
        )
    verification = report.get("verification")
    if (
        not isinstance(verification, dict)
        or verification.get("retained_videos") != EXPECTED_CASES
        or verification.get("distinct_video_hashes") != EXPECTED_CASES
        or verification.get("all_full_decodes_passed") is not True
        or verification.get("all_description_files_valid_utf8") is not True
        or verification.get("all_description_files_within_64_kib") is not True
    ):
        raise ComparisonPreflightError("Inventory report does not verify all retained videos.")
    return report, _sha256(report_path)


def _load_cases(root: Path, report: dict[str, Any]) -> list[dict[str, Any]]:
    cases = []
    seen_ids: set[str] = set()
    seen_directories: set[str] = set()
    for clip in report["clips"]:
        if not isinstance(clip, dict) or clip.get("status") != "succeeded":
            raise ComparisonPreflightError("Every inventory case must have succeeded.")
        directory = clip.get("directory")
        index = clip.get("index")
        if (
            not isinstance(directory, str)
            or Path(directory).name != directory
            or "/" in directory
            or "\\" in directory
            or not isinstance(index, int)
            or isinstance(index, bool)
            or int(directory[:2]) != index
        ):
            raise ComparisonPreflightError("Inventory case identifier is malformed.")
        directory_match = _CASE_DIRECTORY_RE.fullmatch(directory)
        if not directory_match:
            raise ComparisonPreflightError("Inventory case directory has an invalid identity.")
        case_id = f"case-{index:02d}-{directory_match.group(1)}"
        if case_id in seen_ids or directory in seen_directories:
            raise ComparisonPreflightError("Inventory contains duplicate case identifiers.")
        seen_ids.add(case_id)
        seen_directories.add(directory)

        video_path = _contained_file(root, f"{directory}/video.mp4", label=f"{case_id} video")
        description_path = _contained_file(
            root, f"{directory}/video.description", label=f"{case_id} description"
        )
        video_hash, video_identity_source = _check_recorded_identity(
            clip.get("video_identity"),
            video_path,
            label=f"{case_id} video",
            required=False,
        )
        description_hash, description_identity_source = _check_recorded_identity(
            clip.get("description_identity"),
            description_path,
            label=f"{case_id} description",
            required=False,
        )
        if description_path.stat().st_size > 64 * 1024:
            raise ComparisonPreflightError(f"{case_id} description exceeds 64 KiB.")
        try:
            description_path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise ComparisonPreflightError(f"{case_id} description is not valid UTF-8.") from error

        cases.append(
            {
                "case_id": case_id,
                "historical_exposure": "unknown",
                "video": {
                    "path": f"{directory}/video.mp4",
                    "sha256": video_hash,
                    "identity_source": video_identity_source,
                    "verified_against_inventory": video_identity_source == "inventory-report",
                },
                "description": {
                    "path": f"{directory}/video.description",
                    "sha256": description_hash,
                    "identity_source": description_identity_source,
                    "verified_against_inventory": description_identity_source == "inventory-report",
                },
            }
        )
    if len(seen_ids) != EXPECTED_CASES:
        raise ComparisonPreflightError("Inventory case identifiers are not unique.")
    return sorted(cases, key=lambda case: case["case_id"])


def _make_manifest(report_hash: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
    ranked_ids = sorted((case["case_id"] for case in cases), key=_case_id_rank)
    held_out = sorted(ranked_ids[:HELD_OUT_CASES])
    development = sorted(ranked_ids[HELD_OUT_CASES:])
    return {
        "schema_version": 1,
        "created_utc": datetime.now(UTC).isoformat(),
        "inventory_report_sha256": report_hash,
        "partition": {
            "algorithm": SPLIT_VERSION,
            "development": development,
            "held_out": held_out,
            "held_out_status": "retrospective",
            "unseen_generalization_verified": False,
            "exposure_note": "Per-case historical exposure was not verified at freeze time.",
        },
        "cases": cases,
        "execution": {
            "model_calls": 0,
            "acquisition": 0,
            "private": True,
        },
        "inventory_identity_limitations": [
            "Files without recorded inventory hashes are frozen as local baselines, "
            "not verified against a prior digest."
        ],
    }


def _verify_frozen_manifest(
    root: Path, manifest_path: Path, report_hash: str, report: dict[str, Any]
) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ComparisonPreflightError("Frozen comparison manifest is unreadable.") from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("inventory_report_sha256") != report_hash
        or not isinstance(manifest.get("cases"), list)
    ):
        raise ComparisonPreflightError(
            "Frozen comparison manifest does not match the current inventory report."
        )
    current_cases = _load_cases(root, report)
    if manifest["cases"] != current_cases:
        raise ComparisonPreflightError("Frozen case identities do not match the current inventory.")
    case_ids: set[str] = set()
    for case in manifest["cases"]:
        if not isinstance(case, dict) or not isinstance(case.get("case_id"), str):
            raise ComparisonPreflightError("Frozen comparison manifest has a malformed case.")
        case_id = case["case_id"]
        if case_id in case_ids:
            raise ComparisonPreflightError("Frozen comparison manifest has duplicate cases.")
        case_ids.add(case_id)
        for field in ("video", "description"):
            identity = case.get(field)
            if not isinstance(identity, dict):
                raise ComparisonPreflightError(f"Frozen {field} identity is malformed.")
            relative = identity.get("path")
            expected_hash = identity.get("sha256")
            if (
                not isinstance(relative, str)
                or not isinstance(expected_hash, str)
                or not _SHA256_RE.fullmatch(expected_hash)
            ):
                raise ComparisonPreflightError(f"Frozen {field} identity is malformed.")
            path = _contained_file(root, relative, label=f"Frozen {case_id} {field}")
            if _sha256(path) != expected_hash:
                raise ComparisonPreflightError(
                    f"Frozen {case_id} {field} changed; refusing to replace the split."
                )
    partition = manifest.get("partition")
    development = partition.get("development") if isinstance(partition, dict) else None
    held_out = partition.get("held_out") if isinstance(partition, dict) else None
    if (
        len(case_ids) != EXPECTED_CASES
        or not isinstance(partition, dict)
        or not isinstance(development, list)
        or not isinstance(held_out, list)
        or any(not isinstance(case_id, str) for case_id in development + held_out)
        or len(development) != DEVELOPMENT_CASES
        or len(held_out) != HELD_OUT_CASES
        or set(development) | set(held_out) != case_ids
        or set(development) & set(held_out)
    ):
        raise ComparisonPreflightError("Frozen comparison partition is malformed.")
    if partition != _make_manifest(report_hash, current_cases)["partition"]:
        raise ComparisonPreflightError("Frozen comparison split or exposure labels changed.")
    return manifest


def prepare_comparison(
    inventory_root: Path,
    output_path: Path | None = None,
) -> Path:
    """Verify local inputs and create the private, immutable case partition."""
    if inventory_root.is_symlink():
        raise ComparisonPreflightError("Inventory root cannot be a symbolic link.")
    inventory_root = inventory_root.resolve(strict=True)
    if not inventory_root.is_dir():
        raise ComparisonPreflightError("Inventory root is not a directory.")
    report, report_hash = _read_report(inventory_root)
    default_output = inventory_root / "comparison" / "preflight.json"
    manifest_path = (output_path or default_output).absolute()
    try:
        manifest_parent = manifest_path.parent.resolve()
    except OSError as error:
        raise ComparisonPreflightError("Manifest output directory is unavailable.") from error
    if not manifest_parent.is_relative_to(inventory_root):
        raise ComparisonPreflightError(
            "Manifest output must remain inside private inventory storage."
        )
    if _has_symlink_component(inventory_root, manifest_path.parent):
        raise ComparisonPreflightError("Manifest output cannot use a symbolic-link directory.")
    if manifest_path.exists():
        if manifest_path.is_symlink():
            raise ComparisonPreflightError("Frozen manifest cannot be a symbolic link.")
        _verify_frozen_manifest(inventory_root, manifest_path, report_hash, report)
        return manifest_path

    cases = _load_cases(inventory_root, report)
    manifest = _make_manifest(report_hash, cases)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    if manifest_path.parent.resolve() != manifest_parent:
        raise ComparisonPreflightError("Manifest output directory changed during preflight.")
    payload = json.dumps(manifest, ensure_ascii=True, indent=2) + "\n"
    try:
        with manifest_path.open("x", encoding="utf-8", newline="\n") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
    except FileExistsError:
        _verify_frozen_manifest(inventory_root, manifest_path, report_hash, report)
    return manifest_path
