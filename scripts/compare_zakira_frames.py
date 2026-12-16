"""Offline framing-only gallery; no acquisition, transcription, or model calls."""

import argparse
import html
import json
from pathlib import Path

from reels_to_text.frames import FrameSamplingSettings, sample_frames
from reels_to_text.media import MediaStageError, MediaTools, probe_video
from reels_to_text.models import FrameEvidence
from reels_to_text.workspace import new_run, source_identity
from reels_to_text.zakira import (
    ZakiraBinding,
    ZakiraSettings,
    collect_zakira_frames,
    preflight_zakira,
)


def _gallery(title: str, frames: list[FrameEvidence], prefix: str) -> str:
    items = []
    for frame in frames:
        image_url = html.escape(prefix + frame.path.replace("\\", "/"))
        items.append(
            f'<figure><a href="{image_url}">'
            f'<img loading="lazy" src="{image_url}" alt="{html.escape(frame.id)}"></a>'
            f"<figcaption>{html.escape(frame.id)} | {frame.timestamp_seconds:.6f}s</figcaption>"
            "</figure>"
        )
    return (
        f"<section><h3>{html.escape(title)} ({len(frames)} frames)</h3>"
        + "".join(items)
        + "</section>"
    )


def compare(
    sources: list[Path], output: Path, *, binding: ZakiraBinding, tools: MediaTools
) -> Path:
    run = new_run(output)
    cases = []
    sections = []
    settings = FrameSamplingSettings(
        max_frames=binding.settings.max_frames, max_edge=binding.settings.max_edge
    )
    for number, source in enumerate(sources, start=1):
        case_id = f"case-{number:02d}"
        case = run / case_id
        case.mkdir()
        (case / "legacy").mkdir()
        (case / "zakira").mkdir()
        try:
            video = probe_video(source, tools=tools)
            identity = source_identity(video.path)
            legacy = sample_frames(video, case / "legacy", tools=tools, settings=settings)
            candidate = collect_zakira_frames(
                video, case / "zakira", binding, timeout=tools.timeout_seconds
            )
            result = {
                "case_id": case_id,
                "status": "completed",
                "source": identity.model_dump(),
                "duration_seconds": video.duration_seconds,
                "legacy": [frame.model_dump() for frame in legacy],
                "candidate": candidate.model_dump(),
            }
            sections.append(
                f"<h2>{case_id}</h2><div class='pair'>"
                + _gallery("Legacy interval sampler", legacy, f"{case_id}/legacy/")
                + _gallery(
                    "Zakira scenes + exact anchors", candidate.evidence, f"{case_id}/zakira/"
                )
                + "</div>"
            )
            print(f"{case_id}: legacy={len(legacy)}, Zakira+anchors={len(candidate.evidence)}")
        except (MediaStageError, OSError, ValueError) as error:
            result = {"case_id": case_id, "status": "failed", "error": str(error)}
            sections.append(f"<h2>{case_id}: FAILED</h2><pre>{html.escape(str(error))}</pre>")
            print(f"{case_id}: FAILED: {error}")
        cases.append(result)
    report = {
        "kind": "manual-framing-comparison",
        "model_calls": 0,
        "acquisition_calls": 0,
        "limitations": [
            "Framing only: no transcription, interpretation, semantic score, or quality winner.",
            "Smoke cases are not a frozen or unseen holdout.",
            "Scene selection can miss brief overlays; inspect full-size images and original video.",
        ],
        "backend": binding.model_dump(),
        "legacy_frame_settings": settings.model_dump(),
        "cases": cases,
    }
    (run / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    page = (
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<title>Manual framing comparison</title><style>"
        "body{font-family:system-ui;margin:2rem;background:#eee}"
        ".pair{display:grid;grid-template-columns:1fr 1fr;gap:2rem}"
        "section{background:white;padding:1rem}figure{display:inline-block;margin:.4rem;"
        "vertical-align:top}img{width:200px;height:300px;object-fit:contain;background:#222}"
        "figcaption{font-size:.75rem}pre{white-space:pre-wrap}"
        "@media(max-width:700px){.pair{grid-template-columns:1fr}}</style>"
        "<h1>Legacy vs Zakira scene + boundary frames</h1>"
        "<p>Framing only; zero model calls. Click an image for full size. Compare readable names,"
        " opening/closing details, missing brief overlays, and duplicate views. Timestamps use"
        " the first decoded video frame as zero. Neither side performs OCR.</p>"
        + "".join(sections)
        + "</html>"
    )
    (run / "index.html").write_text(page, encoding="utf-8")
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, default=Path(".tools") / "zakira" / "comparisons")
    parser.add_argument(
        "--ffmpeg", default="ffmpeg", help="Existing deterministic FFmpeg executable"
    )
    parser.add_argument(
        "--ffprobe", default="ffprobe", help="Existing deterministic ffprobe executable"
    )
    parser.add_argument("--timeout", type=float, default=120)
    arguments = parser.parse_args()
    binding = preflight_zakira(ZakiraSettings.project_local(Path.cwd()), timeout=arguments.timeout)
    run = compare(
        arguments.sources,
        arguments.output,
        binding=binding,
        tools=MediaTools(arguments.ffmpeg, arguments.ffprobe, arguments.timeout),
    )
    print(f"Open: {run / 'index.html'}")
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    if any(case["status"] != "completed" for case in report["cases"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
