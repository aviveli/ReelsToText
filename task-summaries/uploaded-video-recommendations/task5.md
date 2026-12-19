# Task 5: End-to-End Acceptance

## What we completed

OpenSpec marks **5.1 and 5.2 complete** and reports **30 of 30 tasks checked**.
The evaluation and technical checks ran. This does not mean every case passed,
and live recognition of Exit A remains unverified.

### 5.1 - Compare the three scopes

The baseline used the same retained evidence from four previously exposed reels
with 14 expected picks per scope. We scored matching a pick separately from
naming it correctly. The report records collection stage times, interpretation
wall times, and available request usage. Reused evidence means these are not
three separate collection benchmarks.

| Scope | Matched picks / 14 | Correct names / 14 | Valid empty results | Failed cases |
| --- | ---: | ---: | ---: | ---: |
| Targeted | 7 | 5 | 1 | 0 |
| Text-only | 6 | 3 | 0 | 1 |
| Full multimodal | 12 | 11 | 0 | 0 |

All four baseline targeted runs proposed no visual question and captured zero
frames. The visual-only shopping case returned a valid empty targeted result.
The text-only failure was not an empty result. The evaluation also recorded
an incorrect product pick, wrong names, and missing picks. The subtitle/ASR
conflict remained explicit. Full multimodal delivered 14 frames for the taxi
case but did not identify Exit A. The report does not establish why.

The baseline submitted 16 requests, observed 12 inference rounds, and recorded
127,972 input and 15,281 output tokens. The provider reported 12 cost units
without a known currency. Four schema rejections had no usage events.

#### Taxi follow-up

1. After a prompt update for unresolved directions across languages, one live
   attempt still proposed no question. A later attempt proposed a question but
   could not start capture because `ffprobe` was unavailable on its PATH.
2. With the local media tools available, the next live attempt captured one
   frame at 6.0 seconds. It showed baggage claim 3, not Exit A. The model
   correctly reported `no_match`. These reruns used four more requests,
   reaching the original 20-request cap.
3. After the capture fix, an offline replay of the saved draft captured frames
   at 6.0 and 9.0 seconds within one bounded batch. The 9.0-second frame clearly
   shows Exit A. The replay made no provider requests and preserved the original
   source and retained bundle. It confirms the sampling fix, not an end-to-end
   live model match.

A separate synthetic test uses real FFmpeg capture and mocked provider responses
to verify both a match and no match. The agent comparison was not rerun.

### 5.2 - Verify the complete path

- The acceptance report records the full and focused suites, plus checks for
  subtitle discovery before ASR, retained descriptions and subtitles, citation
  timing, explicit stage failures, and version-1/2 compatibility.
- The follow-up ran **791 tests** with the local media tools before the final
  disclosure fix. The final patch passed **171 focused tests**, including
  real-media checks for delayed sign capture and extraction followed by
  reinterpretation. Lint, formatting, and strict OpenSpec validation passed.
- The acceptance checks confirmed that the selected sources and descriptions
  still matched their recorded hashes. Reinterpretation did not reacquire
  evidence or overwrite older attempts.

## Checkpoint (2026-12-19)

The technical checks passed. Do not treat the checked tasks as approval to
archive: the fixed pipeline has not yet produced a confirmed live Exit A match.
See the [README acceptance results](../../README.md#current-scope-acceptance-2026-12-19)
and [OpenSpec checklist](../../openspec/changes/uploaded-video-recommendations/tasks.md#5-end-to-end-acceptance).
Detailed reports remain in the local Git-ignored evaluation directory.
