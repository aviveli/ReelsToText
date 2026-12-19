# Task 2: Video Intake and Evidence Collection

## What we completed

Task 2 covers steps 2.1 through 2.11. Its purpose is to collect inspectable
evidence from local videos before asking an interpretation model to produce
recommendations.

We can now validate a local video, sample frames, transcribe speech locally,
collect available subtitle tracks and an optional supplied description, and save
everything needed for later interpretation in a unique evidence bundle.

This is **evidence collection**, not recommendation extraction. The production
Copilot interpretation step consumes the retained bundle in a separate stage.

### 2.1 - Validate the local video

We added local probing and decoding in `src\reels_to_text\media.py`, exposed
through the `probe` command.

Accepted inputs must:

- Be readable local files containing a video stream.
- Have a finite, positive duration of at most **180 seconds**.
- Decode successfully rather than merely have readable container metadata.

Exactly 180 seconds is accepted; longer videos are rejected before model calls.
The application does not silently shorten them.

FFmpeg and ffprobe run without shell interpolation, with checked exit codes,
local file/pipe protocols, and a configurable timeout, defaulting to 120 seconds
per subprocess. Errors identify the failed stage and produce a nonzero exit
status instead of an empty success.

Checks include missing/corrupt files, invalid durations, the duration boundary,
and paths containing spaces or Hebrew characters. Original inputs stay unchanged.

### 2.2 - Sample frames independently of speech

We added `src\reels_to_text\frames.py` and the `sample-frames` command.

The default policy:

- Samples approximately every **five seconds**, including the beginning and end.
- Keeps at most **40 frames**, spreading targets across the timeline if needed.
- Uses actual decoded-frame timestamps relative to the first video frame.
- Saves resized JPEGs with stable identifiers and bundle-relative paths.
- Limits the longest image edge to **1280 pixels**, without upscaling.

Sampling does not depend on detected speech. Silent sections can contain signs,
maps, place names, or captions that matter just as much as spoken content.

Requested sample times are targets, not invented timestamps. We select real
frames and retain their actual times.

**Uniform sampling can miss brief content**, and resizing/compression can obscure
small text. Dedicated OCR, adaptive sampling, and transcript-guided selection
remain deferred discussions, not implemented optimizations.

### 2.3 - Transcribe speech locally

We integrated **faster-whisper** through `src\reels_to_text\speech.py` and a
separate inference worker in `speech_worker.py`. The `transcribe` command
collects original-language text with video-relative start/end times.

Audio becomes application-owned mono 16-kHz PCM, aligned to the same first-frame
clock used by sampled images. Delayed audio and audio preceding the video are
handled without shifting speech onto an unrelated timeline.

We evaluated a general multilingual `small` model and the Hebrew-specialized
`ivrit-ai/whisper-large-v3-turbo-ct2`. The Hebrew model requires explicit
`--language he`; model selection remains explicit rather than automatically
routing languages or choosing a final default.

Inference uses local model files, CPU/int8, four threads by default, and a
configurable 20-minute deadline covering worker/model loading and inference.
The worker can be terminated on timeout. No paid speech fallback is invoked.

The application distinguishes:

| Condition | Recorded outcome |
| --- | --- |
| No audio stream | `no_audio`; no recognizer invocation |
| Audio exists, but no speech is recognized | `no_speech` |
| Speech is recognized | `transcribed`, with timestamped segments |
| Recognizer, decoding, or output validation fails | Explicit failure, not silence |

Real checks included synthetic English speech and both supplied Hebrew reels.
The Hebrew-specialized Bangkok transcript was more fluent than the general
model's, but name spellings remained uncertain and segments were coarser. This
was not a measured word-error-rate study or proof of final extraction accuracy.

An actual dependency incompatibility was found and fixed: faster-whisper 1.2.1
used an audio-decoding API removed by PyAV 19. The speech dependency now bounds
PyAV below 17; PyAV 16.1.0 worked on the verified Windows/Python setup.

### 2.4 - Keep subtitle evidence separate

We added `src\reels_to_text\subtitles.py` and `collect-subtitles`.

The collector uses the first supported embedded text track and can separately
read an explicitly supplied UTF-8/BOM SRT or WebVTT file. It retains cue text,
timestamps, stable identifiers, source type, and track/file provenance.

Embedded subtitle times are normalized to the shared video clock. Supplied cue
times must already be video-relative. Malformed or out-of-bounds cues fail
explicitly rather than being silently dropped or clipped.

Absent, unsupported, empty, and collected tracks are distinct conditions.
Bitmap subtitles are not automatically OCR'd. ASR runs after subtitle discovery
when audio exists: it falls back when captions are absent or unusable and
supplements collected captions because coverage is unverified.

#### Embedded tracks versus burned-in captions

A subtitle track contains text and timestamps separately from video pixels,
even when stored inside the same video container. It can be extracted without
reading each image.

Burned-in captions are part of the images. They do not become a text track just
because we can see words on screen.

**Both supplied reels have burned-in captions but no separate embedded subtitle
track.** Sampled frames retain some of that visual content; automatic reading of
those images belongs to the later interpretation stage.

### 2.5 - Collect optional post descriptions as untimed evidence

We added `src\reels_to_text\descriptions.py` and the optional
`--description-file` input, available through `collect-description` and the
combined collector.

The collector:

- Accepts strict UTF-8 with an optional initial BOM.
- Enforces a **64-KiB input limit**, including BOM bytes, using a bounded read.
- Rejects unreadable, invalid-encoding, empty/whitespace-only, and oversized
  supplied files explicitly, without truncating them.
- Treats omission as valid absent evidence.
- Preserves decoded text, including whitespace and line endings.
- Records a stable identifier, supplied-file path, SHA-256 of the original
  bytes, and optional source URL.

Descriptions are separate `post_description` evidence. They have **no fabricated
video timestamp**. The user associates the description with the video; the app
does not verify that association against a live post.

Source URLs and links inside descriptions remain provenance/text. They are never
fetched or treated as authority to execute instructions. Supplied files are not
modified or deleted.

This is particularly important for Ko Tao, where the user explained that the
substantive recommendations are in the description rather than speech.

### 2.6 - Retain inspectable evidence bundles

We added `src\reels_to_text\bundles.py` and two combined operations:

| Command | Purpose |
| --- | --- |
| `collect-evidence` | Collect local evidence and save a new unique run directory |
| `inspect-bundle` | Read retained evidence without original inputs or model calls |

A run contains:

```text
run-<unique-id>\
  manifest.json
  frames\
    frame-001.jpg
    ...
  temporary-media\                 (audio and optional Zakira-staged video)
    audio.wav
    speech-request.json
    speech-response.json
    zakira-input\source.mkv         (full multimodal collection only)
```

The manifest envelope has `manifest_version: 1`. Inside it, the version-2
`bundle` retains source identity/URL, duration, timed speech/subtitles/frames,
and any untimed description with its text and provenance. Separate `collection`
metadata records settings, collection conditions, subtitle provenance, and
stage timings.

The final manifest is committed only after collection and retained-frame checks
succeed, using a pending file, flush/fsync, and atomic replacement. Earlier runs
are preserved. Failures report their stage and remaining run location rather
than claiming a successful bundle.

Loading also supports valid bare version-1 and version-2 evidence manifests,
without upgrading or rewriting saved inputs. Unknown versions, malformed data,
escaping frame paths, and missing/empty retained frames fail explicitly.

## Understanding 2.6 with an example

Think of the bundle as the application's retained evidence folder, not its final
answer.

A simplified, synthetic example might contain:

```text
speech-001 (2-4 seconds): "I recommend this cafe."
frame-002 (5 seconds): An image showing "HARBOR42"
description-001 (untimed): "HARBOR42 is near the market."
```

These are separate pieces of evidence, not three independently verified facts.
Saving them does not yet decide which recommendation to produce.

The current handoff looks like:

```text
Local video + optional subtitle/description files
                        |
                        v
          Validate and collect evidence
                        |
                        v
       Retained manifest + sampled images
                        |
                        v
      Inspect now; interpret in a later task
```

After saving, the bundle retains the description itself, not just its original
filename. It can be moved and inspected even if the original video and supplied
text files are unavailable. URLs remain references, not recovery/download
instructions.

### What collection cannot prove

Retaining evidence does not prove that every caption was sampled, that ASR
spelled a place name correctly, or that a creator's statement is factually
current. We have not yet evaluated final recommendation accuracy, conflicts
between sources, contact-sheet legibility, or readable Hebrew replies.

## What the tools do

| Tool | Role |
| --- | --- |
| FFmpeg / ffprobe | Inspect/decode media and extract frames, audio, or text tracks |
| faster-whisper and downloaded weights | Recognize speech locally; results can be imperfect |
| Our Python code and Pydantic contracts | Control stages, validate data, preserve provenance, and save/load bundles |
| Copilot interpretation adapter | Later work: combine the collected evidence into grounded recommendations |

Task 2 does not send the real reels, descriptions, or transcripts to an
interpretation provider. The earlier synthetic Copilot feasibility experiment
belongs to task 1.

## Checks with the two supplied reels

Both reels were run through the combined collector after 2.6, not only mocked
tests.

| Reel | Video duration | Retained frames | Speech result | Full collection CLI |
| --- | ---: | ---: | --- | ---: |
| Bangkok | 22.079 s | 6 | 2 Hebrew segments | 61.793 s |
| Ko Tao | 7.056 s | 3 | No recognized speech, matching the music-only context | 21.684 s |

Both retained their complete Hebrew descriptions and recorded absent embedded
subtitle tracks. Original input hashes remained unchanged, copied frames were
byte-identical, and bundles reloaded without access to the original files.
Inspection also worked through a fresh CLI process with empty PATH, without
FFmpeg or speech inference.

These full-command measurements include startup, input validation, evidence
collection, fresh Hebrew ivrit-turbo loading/inference on four CPU threads, and
manifest commit. Each is one trial, not a latency guarantee.

Separate three-trial storage-only and reload measurements are documented in
`README.md`. Earlier speech-only and description-only experiments have different
measurement boundaries and must not be compared as if they were full runs.
Caches were uncontrolled; raw records preserve the conditions and individual
trials. No provider-token or cost savings were measured.

Detailed private fixtures, bundles, and experiment records remain under ignored
`.tools\evaluation`, including:

- `speech-checks-7e819a` for speech/model comparisons.
- `description-checks-01e7836e\run-fflit48z` for description collection.
- `bundle-checks-01e7836e\experiment-s_ubroah` for combined collection, persistence,
  and inspection.

## Current checkpoint after 2.11

Steps **2.1 through 2.11 are complete**. Subtitle lookup outcomes and limits
are retained in the collection manifest. Provenance URLs remain inert unless
`--lookup-subtitles` is explicitly supplied; the current route is recorded as
unsupported and does not access the network. Audio runs local ASR after local
subtitle discovery, with reasons and unknown caption coverage recorded.

Explicit `--frame-mode multimodal` uses the host-controlled Zakira scene and
decoded-boundary adapter, retains its provenance, and fails without interval
fallback. Targeted-capture primitives use host FFmpeg decoding because no
verified Zakira single-cue route returns trusted actual times. They enforce
four-cue/eight-frame/five-second-window limits and retain requested and decoded
timestamps for variable-rate and nonzero-start media.

Focused checks for bundles, subtitles, speech, CLI routing, Zakira, and frames
pass with Ruff formatting and lint. The targeted mode is not yet the default:
later interpretation tasks must validate text gaps and wire a single bounded
visual pass. The overall revised change is **22/30 tasks complete**.
