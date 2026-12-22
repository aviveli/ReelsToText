# Local OCR name recovery - Task 1

## What we completed

Ported conditional local OCR name recovery onto `fix/local-ocr-name-recovery`,
based on the merged `main` at `72aac66`. The targeted pipeline now detects
unnamed recommendations with valid timed speech or subtitle citations, captures
bounded cue-window evidence, and can use local Windows OCR to navigate to
candidate name frames. OCR output is not treated as evidence: the visual model
must confirm a name from submitted frames, and the result must cite the
candidate's own frame evidence.

The full-reel label scan runs only when an eligible recommendation is unnamed
and local Windows OCR is available. It is capped at 120 locally scanned frames;
only selected confirmation frames are sent, with a total cap of 40. When OCR
is unavailable or finds no matching label, cue-window frames remain the
fallback. Fully named recommendations do not trigger this scan.

## Architecture

```text
Validated text draft
  -> identify eligible unnamed recommendations
  -> sample bounded cue windows
  -> local OCR (Windows only); optionally scan up to 120 frames for labels
  -> choose candidate-specific confirmation frames (maximum 40 submitted)
  -> visual confirmation and citation validation
  -> persist selected frames and OCR provenance with the attempt
```

| Area | Responsibility |
| --- | --- |
| `interpretation.py` | Creates name-gap candidates and validates confirmed names and citations. |
| `frames.py` | Defines cue-window samples, bounded label-scan capture, and frame mappings. |
| `ocr.py` | Runs local Windows OCR, groups likely labels, matches names, and selects confirmation frames. |
| `extraction.py` | Runs OCR only for eligible name gaps and submits selected frames. |
| `copilot_adapter.py`, `attempts.py` | Enforce candidate-to-frame citations and retain lookup/OCR provenance. |
| `models.py` | Defines shared capture limits. |
| `README.md`, OpenSpec delta specs | Document user-visible behavior and requirements. |

## Checks and limitations

- Full test suite passed with `python -X utf8 -m pytest -q`.
- Ruff checks and formatting checks passed for all modified Python files.
- `openspec validate uploaded-video-recommendations` passed.
- `git diff --check` passed.
- A local Windows OCR smoke test recognized `CAFE KAFE` in a synthetic image.
- Focused tests cover OCR selection, scan bounds, citation validation, and
  fallback behavior.
- Reran the previously downloaded TikTok on this branch without another
  SoClip request. The targeted lookup matched all seven unnamed
  recommendations; the result includes frame-confirmed names for After the
  rain coffee, Park Shathorn, Bubble in the forest, Manpal Sainam Cafe, Little
  zoo garden Capybara, Little zoo Cafe, and Chill Cat Cafe. The host scanned
  49 frames locally and submitted seven for confirmation: six from the scan
  and one cue-window fallback.
- This live run used a text request and a visual follow-up to Copilot after
  local transcription. The result and OCR provenance are under
  `.tools\runs\run-j5ago1sg`.

## Checkpoint

The follow-up branch contains the implementation and documentation. The saved
video confirmed all seven name recoveries. Telegram bot exploration has not
started.
