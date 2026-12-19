# Task 4: Media Lifecycle and Local Operation

## Current checkpoint (2026-12-19)

OpenSpec marks **4.1 through 4.3 complete**. The original 4.1-4.2 account and
its recorded test results remain below.

- **4.1:** Full multimodal extraction creates a temporary video-only copy for
  Zakira. Successful extraction can clean up that registered copy and owned
  audio. Cleanup preserves original inputs, retained evidence, and earlier
  attempts. Targeted and text-only extraction read the original video directly.
- **4.2:** The [README](../../README.md#extraction-and-re-interpretation) reflects
  the current setup, retention and cleanup behavior, and remote data disclosure.
- **4.3:** The README documents default targeted extraction, explicit text-only
  and full Zakira modes, and retained-evidence reinterpretation. The CLI uses
  the effective scope for its pre-request disclosure, including when no override
  is supplied. Targeted and text-only reinterpretation send no images.

`--source-url` records provenance. Only `--lookup-subtitles` explicitly
requests online subtitle lookup. This version records `unsupported` without
making a lookup request, then checks local tracks.

The updated smoke test covers all three scopes with real local media and mocked
provider responses. It verifies cleanup and reinterprets a relocated bundle
after the original inputs are removed. See [Task 5](task5.md) for acceptance.

## Historical checkpoint: 4.1 and 4.2

## What we completed

Steps **4.1 and 4.2 are complete**: successful extraction now cleans up explicitly
owned temporary media, and the README documents startup, authentication,
diagnostics, retention, privacy, and manual deletion.

A live command check also uncovered a provider-schema incompatibility. With
approval, we fixed that narrow adapter issue without weakening local validation.
Real-video quality acceptance remains pending.

### 4.1 - Clean up temporary media after durable success

We added `src\reels_to_text\cleanup.py` and connected it to the retained-bundle
orchestration in `extraction.py`, used by both `extract` and `reinterpret`.

Cleanup runs only after the validated result, Hebrew reply, and successful
attempt status have been durably saved. A validated empty extraction follows
the same policy.

New collection manifests record explicit audio/video cleanup targets in
`collection.temporary_media`. Older manifests remain supported through their
recorded `collection.speech.temporary_audio_path`. Reading or cleaning up a run
does not rewrite its manifest.

The current collector processes the supplied video directly, so it creates no
video copy. Explicitly registered application-owned video copies follow the same
cleanup policy as extracted audio.

Cleanup is deliberately narrow:

- Remove only registered direct files inside the run's `temporary-media` directory.
- Never recursively scan or delete a directory.
- Refuse escaping paths, symbolic links/reparse points, and multiply linked files.
- Preserve supplied video, subtitle, and description files and retained frames.
- Leave unregistered files and worker request/response text diagnostics untouched.
- Treat already-missing targets as clean.

Retained descriptions, manifests, frames, contact sheets, mappings, results,
replies, and earlier attempts survive cleanup.

#### Success, failure, and cleanup are separate outcomes

| Outcome | Behavior |
| --- | --- |
| Saved extraction and completed cleanup | Exit 0; readable Hebrew reply on stdout, saved location and cleanup outcome on stderr |
| Processing, interpretation, validation, or storage failure | Exit 1; no successful reply; remaining media location is disclosed when a workspace exists |
| Saved extraction but cleanup failure | Exit 2 with the saved reply; stderr explicitly reports extraction success and incomplete cleanup |
| Evidence collection only | Audio remains because no validated result/reply has been saved yet |

Argument errors also use exit 2, but occur before processing and do not produce
a saved-success reply.

Cleanup errors do not change a successful attempt into a failed extraction.
Python callers receive them separately in `SavedRecommendationReply.cleanup_errors`.
The low-level Copilot adapter only saves outputs; automatic cleanup belongs to
the high-level orchestration, not raw or unvalidated interpretation calls.

### 4.2 - Document local operation and data retention

The README now explains:

- Isolated Python setup, optional speech/Copilot dependencies, FFmpeg, and model downloads.
- Browser/device-code authentication with a separate Copilot home.
- Extraction, retained-bundle re-interpretation, and local-only inspection.
- Processing limits, timeouts, frame sampling, and resizing limitations.
- Optional UTF-8 description input and provenance-only source URLs.
- Diagnostic locations, attempt status, partial files, and CLI exit behavior.
- Safe manual deletion of an inspected, explicitly identified run directory.

Local speech recognition does **not** make interpretation offline. Collected
speech, subtitles, supplied descriptions, and derived frame images go to Copilot
and consume provider usage. The CLI discloses this before sending evidence.
Source URLs and links in descriptions do not authorize fetching or external actions.

Authentication files are kept separate from run bundles. Tests use synthetic
credential markers to verify they are not copied into saved bundles or ordinary
application diagnostics.

There is no automatic expiry for retained evidence, replies, failed media, or
worker text diagnostics. Those files can contain private text and local paths;
ignored output is not encrypted storage.

## Approved compatibility fix

The first live extraction failed because the selected provider rejected numeric
`minimum` constraints in the Pydantic response schema forwarded by Copilot SDK.
The failed run correctly retained its audio and reported its location.

After approval, the adapter was changed to send a schema dictionary with
unsupported `minimum`, `maximum`, and `minLength` constraints expressed in
descriptions rather than schema keywords.

The complete local Pydantic contract is unchanged. Negative timestamps, blank
required text, unsupported schema versions, and invalid evidence references
still fail validation before success is saved. This is a wire-schema
compatibility fix, not a provider switch or relaxed result contract.

## Checks and observations

The full suite passed **410 tests** before the additional schema-compatibility
regressions were added. After that fix, the affected adapter, cleanup, and contract
selection passed **169 tests**, with real-media integration enabled.
Lint, formatter, and diff-whitespace checks also passed.

Lifecycle checks cover durable-success ordering, positive and empty results,
preserved inputs/evidence, legacy metadata, unsafe cleanup targets, linked files,
write failures, and cleanup failures reported separately from saved extraction.

Live verification used only a **one-second synthetic blue video with silent
audio** and a supplied test description recommending Harbor Cafe:

1. Initial extraction failed on the provider schema and retained its audio.
2. Restaurant-profile `reinterpret` recovered that retained run after the fix.
3. A separate travel-profile `extract` and `inspect-bundle --json` succeeded.

Both successful runs retained validated Hebrew replies with untimed description
citations and removed their owned audio. Supplied inputs remained available.

The restaurant attempt duplicated the recommendation four times; the travel
attempt returned it once but included spurious wording in an uncertainty note.
These observations are recorded for task 5.1, not treated as completed semantic
quality acceptance. No deduplication or unrelated quality changes were added.

These were operational checks, not a performance comparison. Total runtimes and
provider usage were not recorded. Synthetic artifacts remain under ignored
`.tools\operation-check-20261203`, with a structured record at
`.tools\evaluation\operation-check-20261203.json`.

## Checkpoint after task 4

Both section-4 checkboxes are complete. Overall OpenSpec progress is
**14 of 19 tasks** for `uploaded-video-recommendations` (`spec-driven`).

Tasks **2.6, 3.1, 3.2, 5.1, and 5.2** remain unchecked. The approved adapter fix
does not independently complete task 3.1. Representative real-video quality
acceptance and final full-slice verification are still required before archiving.
