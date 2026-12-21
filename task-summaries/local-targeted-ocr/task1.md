# Task 1: Filter targeted name frames with local OCR

## What we completed

- Added a Windows built-in OCR pass between bounded frame capture and the one targeted Copilot visual request.
- For each name lookup, send the single sampled frame with the strongest non-empty OCR text. If OCR finds no text or is unavailable, retain and send that recommendation's full sampled window.
- Keep all captured frames in the run manifest, while recording OCR text, per-recommendation selection, fallback choices, and submitted frame IDs in `targeted-lookup.json`.
- Pass exact attachment/tile coordinates and unverified OCR hints to Copilot. The model must confirm names from the cited image; OCR text is not evidence.

## Architecture

`frames.py` captures bounded frames. `ocr.py` invokes the installed Windows OCR engine locally and chooses frames without network access. `copilot_adapter.py` sends the selected images and maps each original frame ID to its contact-sheet tile. `attempts.py` retains the OCR and selection provenance. On non-Windows systems or OCR failure, the full captured window remains eligible for the visual request.

## Checks and limitations

- Unit tests cover local invocation, output validation, OCR-positive selection, no-text/error fallback, candidate isolation, and path containment.
- The new OCR adapter was run against a retained 32-frame capture from the saved video. It found text in 16 frames and selected 7 frames, one for each of the 7 café names; some OCR readings were imperfect. This was a local selection check; no new Copilot interpretation request was made.
- Windows built-in OCR uses installed recognition languages and may return imperfect text. Copilot still has to verify a name against the image. OCR unavailable/failure is recorded and does not suppress frames.

## Checkpoint

This OCR-filtering subtask is complete. Existing targeted capture bounds and the single visual follow-up remain unchanged.
