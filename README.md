# ReelsToText

Local, evidence-backed extraction of travel recommendations from short videos.
Implementation is in progress: local input validation, timestamped frame sampling,
local multilingual transcription, subtitle/description collection, retained
evidence bundles, and validated data contracts are available.
Recommendation interpretation and re-interpretation commands are not implemented yet.

## Development setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev,copilot]'
.\.venv\Scripts\reels-to-text.exe --help
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

The package requires Python 3.11 or newer. Dependencies are isolated in `.venv`;
the optional `copilot` extra pins the SDK used for feasibility checks.

## Data contracts and interpretation boundary

`src\reels_to_text\models.py` supports evidence bundles and extraction results
with integer schema versions 1 and 2. Version 1 retains its timed-only format.
Version 2 additionally supports `post_description` evidence with retained text
and supplied-file identity/provenance (`source.path`, `source.sha256`, and an
optional `source.url`). Description text is preserved without trimming, and
whitespace-only descriptions are rejected.

Timed citations retain their existing shape:
`{"evidence_id": "speech-1", "timestamp_seconds": 3.0}`.
Untimed citations contain only the identifier:
`{"evidence_id": "description-1"}`.
Description citations must omit the timestamp field entirely, including `null`;
speech, subtitle, and frame citations must include a finite timestamp within
video bounds. Version-1 data cannot contain descriptions or untimed citations.
Reading supported JSON does not upgrade it or rewrite saved files; unknown
versions and noninteger version values are rejected.

Recommendations require evidence citations, including recommendations supported
only by the supplied description. Optional details have their own citations, and
unnamed recommendations require an uncertainty note.

`src\reels_to_text\interpretation.py` defines the typed `Interpreter` interface.
Its request carries only timed text evidence, separately labeled descriptions
(identifier, kind, and text only), contact-sheet bytes/frame mappings, video
duration, and profile instructions, not source-file identity or credentials.
Descriptions may be omitted. `validate_result` parses raw model JSON and checks
citation identifiers, timed/untimed citation types, and timestamp bounds against
the bundle, for both recommendations and optional details. A valid empty list is
accepted; malformed output raises an explicit validation error. Structural
validation cannot prove that a cited image/text supports a claim or that a
description is good Hebrew.

The standalone collection commands below produce evidence using these contracts.
Recommendation interpretation and readable Hebrew replies are later tasks.
Source URLs remain provenance, not fetch requests.

## Project-local FFmpeg

The portable Windows essentials build was downloaded with WinGet, which verified
the archive against its package manifest checksum. It is not added to the system
PATH. On the current setup, enable it for a PowerShell process with:

```powershell
$env:PATH = "$(Join-Path $PWD '.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin');$env:PATH"
ffmpeg -version
ffprobe -version
```

The `.tools` directory is ignored by Git. This installation is specific to the
current Windows machine; it is not included in the Python package.

## Local input validation

After enabling FFmpeg on PATH as above:

```powershell
.\.venv\Scripts\reels-to-text.exe probe 'C:\videos\my reel.mp4'
```

`probe` checks that the source is a readable, nonempty local file with a video
stream and a finite positive duration of at most 180 seconds (exactly 180 is
accepted). It rejects longer inputs before decoding or calling any model, without
truncation. Accepted inputs are decoded to a null sink to detect corrupt packet
data; neither the original nor any evidence is written or deleted. An audio-only
file or attached cover image does not qualify as a video. Probe reports audio
presence, not whether speech was recognized. No transcription or interpretation
is performed by this command.

FFmpeg and ffprobe run without shell interpolation, with checked exit codes,
local file/pipe protocols only, and a default 120-second timeout per subprocess.
Use `--media-timeout 240` to change that bound, or `--ffmpeg` and `--ffprobe` to
specify executable paths instead of PATH lookup. Errors identify the failed
`input`, `probe`, or `decode` stage and the CLI exits nonzero; missing tools,
unreadable media, invalid metadata, decode failures, and timeouts are not success.

For real-media tests, enable FFmpeg on PATH before running:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_media.py tests\test_cli.py
```

The real-media cases generate temporary synthetic clips, including silent and
audio-bearing video, the 180-second boundary, over-limit input, and paths with
spaces and Hebrew characters. They are explicitly skipped if the tools are not
on PATH; deterministic subprocess/error tests still run.

## Independent visual sampling

After enabling FFmpeg on PATH:

```powershell
.\.venv\Scripts\reels-to-text.exe sample-frames 'C:\videos\my reel.mp4' --output '.\sample-output'
```

This validates the video, then writes resized JPEGs in `sample-output\frames`
and prints stable `frame-001` identifiers, actual video-relative timestamps, and
relative paths. The `frames` subdirectory must not already exist: previous frames
and user-owned media are never overwritten or deleted. Failed extraction can
leave partial frames at the location reported in the error. This stage does not
transcribe, contact a model, or persist a complete evidence bundle.

The default policy selects the first decoded frame, the first available frame
at or after each five-second target, and the last decoded frame, deduplicating
overlapping selections. Timestamps come from actual presentation times normalized
to the first decoded video frame, not the requested target or an assumed frame
rate. Selection never depends on audio availability, silence, or recognized speech.
If the interval would exceed the 40-frame cap, targets are spread uniformly over
the whole decoded timeline instead of truncating the tail. A one-frame clip yields
one image. Variable-rate and sparse video can have larger gaps than the requested
interval.

`--interval` changes the positive sampling interval in seconds; `--max-frames`
sets a cap from 2 to 40. `--max-edge` sets the resize bound (default 1280 pixels);
images preserve their aspect ratio, are not upscaled, and have even dimensions.
The same executable-path and `--media-timeout` options as `probe` apply, with
explicit `frames`-stage errors for timestamp, extraction, and output failures.
**Sampling can miss brief names or captions**, and resizing/JPEG compression can
obscure small text. This is not exhaustive visual recognition or dedicated OCR.

Run synthetic sampling checks, including silent/audio-bearing and variable-rate
clips, with FFmpeg on PATH:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_frames.py tests\test_media.py tests\test_cli.py
```

## Local multilingual speech

Install the optional local speech engine and explicitly download public weights:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[speech]'
.\.venv\Scripts\python.exe -c "from faster_whisper import download_model; download_model('small', output_dir=r'.tools\speech-models\small', use_auth_token=False)"
.\.venv\Scripts\python.exe -c "from faster_whisper import download_model; download_model('ivrit-ai/whisper-large-v3-turbo-ct2', output_dir=r'.tools\speech-models\ivrit-turbo', use_auth_token=False)"
```

These are sizeable, one-time model downloads, not speech API calls. Models live
under ignored `.tools`; processing uses **local files only**, never uploads audio,
and never falls back to a paid recognizer. An unavailable model/dependency fails
explicitly. Python 3.14.10 on Windows was verified with faster-whisper 1.2.1,
CTranslate2 4.9.1, ONNX Runtime 1.32.0, and PyAV 16.1.0. The speech extra bounds
PyAV below 17: the unconstrained install selected 19.0.2, whose removed
`metadata_errors` API broke faster-whisper's audio decoding.

After enabling FFmpeg on PATH, choose a model explicitly:

```powershell
.\.venv\Scripts\reels-to-text.exe transcribe 'C:\videos\my reel.mp4' --output '.\speech-output' --model '.tools\speech-models\small'
.\.venv\Scripts\reels-to-text.exe transcribe 'C:\videos\hebrew reel.mp4' --output '.\hebrew-output' --model '.tools\speech-models\ivrit-turbo' --language he
```

`--language` is an optional language code; omission uses the general model's
detection. **Use `--language he` with the Hebrew-specialized model**, whose model
card warns about degraded language detection. English-only models are rejected;
speech is transcribed, not translated. There is deliberately no automatically
selected model or automatic model routing yet.

Inference uses CPU/int8 with four threads and one worker. `--cpu-threads` changes
the thread budget; `--transcription-timeout` changes the default 1,200-second
recognizer deadline, including model import/loading and lazy segment decoding.
A separate killable Python process enforces it; a timeout terminates the worker
and fails, rather than returning silence or partial speech. The usual FFmpeg
path and `--media-timeout` options apply separately to media subprocesses.

The first audio stream becomes application-owned mono 16-kHz PCM at
`OUTPUT\temporary-media\audio.wav`. Audio timestamps are aligned to the same
first decoded video frame as frame sampling, including delayed audio (leading
silence) and audio preceding the video (trimmed pre-video audio). The original
is untouched. Voice-activity detection reduces non-speech input but can miss
quiet speech; recognition is not guaranteed accurate, especially for names.
Segments retain original-language text and video-relative start/end times.

The stage distinguishes `no_audio`, `no_speech` (nothing recognized), and
`transcribed`. No audio creates no workspace and never loads a model; empty
recognition is not a failure or a reliable detected-language claim. Existing
subtitle tracks do not suppress transcription. Recognizer, decode, malformed
output, and timestamp failures are explicit nonzero errors. `--json` prints
stage settings, provenance/status, timings, evidence, and owned-audio location;
normal output prints readable segments. Terminal/redirected output is UTF-8.

These are independent evidence-stage commands, **not the full extraction
pipeline or a saved evidence bundle**. Audio and worker request/response files
remain for inspection, including after this standalone command succeeds;
automatic post-result cleanup belongs to task 4.1. A failure identifies remaining
temporary media. Reusing an existing `temporary-media` directory is refused,
never overwritten; use a different output directory for another attempt.

### Local speech measurements

Measured on this machine with four CPU threads/int8, including audio preparation
and fresh worker/model loading but excluding downloads and initial input probing:

| Clip | Model / language | Duration | Stage runtime | Recognized segments |
| --- | --- | --- | --- | --- |
| Original synthetic English voice | multilingual `small` / auto | 7.83s | 8.96s | 2 |
| Supplied Bangkok reel | multilingual `small` / auto | 22.08s | 12.01s | 9 |
| Supplied Bangkok reel | ivrit turbo / `he` | 22.08s | 20.23s | 2 |
| Supplied Ko Tao reel | multilingual `small` / auto | 7.06s | 4.18s | 0 |
| Supplied Ko Tao reel | ivrit turbo / `he` | 7.06s | 5.36s | 0 |

English recovered the deliberate fixture wording with case differences. The
Hebrew-specialized Bangkok transcript was markedly more fluent than `small`,
but place-name spelling remains uncertain and its segments are coarser (one
spans about 19 seconds). This is a small comparison, not a measured word-error
rate, verified place-name lookup, per-word alignment, or final model choice.
Both models returned no recognized speech for Ko Tao; frames and the supplied
post description remain important evidence, not substitutes for failed ASR.
No real reel text/audio was sent to an interpretation service for these checks.
Ignored `.tools\evaluation\speech-checks-7e819a` holds the detailed local records.

## Separate subtitle evidence

After enabling FFmpeg on PATH:

```powershell
.\.venv\Scripts\reels-to-text.exe collect-subtitles 'C:\videos\my reel.mp4'
.\.venv\Scripts\reels-to-text.exe collect-subtitles 'C:\videos\my reel.mp4' --subtitles 'C:\videos\captions.vtt' --json
```

The collector selects the first supported embedded text stream in probe order:
SubRip/SRT, WebVTT, MOV text, ASS/SSA, or plain text. It records stream index,
codec, unsupported stream indices, and timestamp origin. Bitmap subtitles are
not OCR'd; they are reported as unsupported, not inferred from visible captions.
An absent, unsupported, or supported-but-empty track is recorded distinctly.

An optional supplied `.srt`, `.vtt`, or `.webvtt` file is read separately as
strict UTF-8 (BOM allowed), with resolved path and SHA-256 identity. Its times
must already be relative to the first video frame. Embedded times are translated
from their original media clock using the same decoded-video origin as frames
and audio, with millisecond precision through FFmpeg's SRT bridge. Cues must be
within video bounds; invalid intervals are not silently dropped or truncated.
Text, multiline payloads/markup, timestamps, distinct evidence kinds, and stable
`embedded-subtitle-001` / `supplied-subtitle-001` identifiers are retained.

Supported input includes numbered SRT cues, optional SRT coordinates, WebVTT
cue identifiers/settings, and NOTE/STYLE/REGION blocks (non-cue blocks are not
evidence). Unsupported WebVTT timestamp maps, malformed cues, missing/unreadable
files, invalid encoding, and unsupported supplied formats fail explicitly at
`subtitles`. No supplied file or video is modified. Burned-in captions alone
still mean no separate subtitle track; both supplied reels exhibited this.
This command does not run ASR or interpretation; neither does it replace the
independent transcription stage when audio is present.

The focused checks use synthetic embedded tracks across supported codecs,
Hebrew supplied cues, delayed/nonzero media clocks, burned-in-only video,
absence, recognizer failures/timeouts, and malformed inputs:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_speech.py tests\test_subtitles.py tests\test_frames.py tests\test_media.py tests\test_cli.py
```

## Optional post-description evidence

After enabling FFmpeg on PATH:

```powershell
.\.venv\Scripts\reels-to-text.exe collect-description 'C:\videos\my reel.mp4' --description-file 'C:\videos\my reel.description' --source-url 'https://example.invalid/reel/example/' --json
.\.venv\Scripts\reels-to-text.exe collect-description 'C:\videos\my reel.mp4'
```

This validates the video, then reads an optional local description file of any
extension. Omission produces `absent` evidence; an explicitly supplied missing,
unreadable, nonregular, invalid-UTF-8, empty/whitespace-only, or oversized file
fails at the `description` stage with a nonzero exit status, never an empty
success. The input limit is **64 KiB (65,536 bytes), including an optional UTF-8
BOM**. Reads are bounded and oversized inputs are rejected, not truncated.

Collected `post_description` evidence has a stable `description-001` identifier,
retained original text, resolved supplied-file path, SHA-256 of the original
bytes (including BOM), and optional `--source-url` provenance. Decoding removes
only the optional initial BOM; whitespace, line endings, multilingual text, and
links in the description are preserved. This evidence is **untimed**: it has no
fabricated video timestamp. The user associates it with the video; the app does
not verify it against a live post. Source URLs and links in the text are never
fetched or treated as instructions.

`--json` prints the complete collection-stage data, including text and
provenance. Without it, the command prints readable text labeled as untimed,
user-supplied evidence. Neither input video nor description is modified or
deleted. This command invokes no speech/interpretation model, creates no run
bundle, and sends no description text to a remote service. Use `collect-evidence`
below to retain the description alongside other evidence; integrated
interpretation remains later work.

Focused checks cover omission, Hebrew/English text and paths, BOM/line-ending
preservation, byte-size boundaries, read/encoding failures, and provenance/link
non-acquisition:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_descriptions.py tests\test_cli.py tests\test_contracts.py
```

Both user-provided Hebrew reel descriptions were collected faithfully, with
matching raw-byte hashes and unchanged original files. Local measurements:

| Clip | Video duration | Description bytes | Collector median, 3 trials | Full CLI, 1 trial |
| --- | ---: | ---: | ---: | ---: |
| Bangkok | 22.079 s | 205 | 1.045 ms | 0.964 s |
| Ko Tao | 7.056 s | 1,561 | 1.052 ms | 0.705 s |

Collector times include file reading, validation, hashing, and evidence creation,
but exclude imports, video validation, and CLI startup. Files were read for
fidelity/hash checks before timing; the OS cache was uncontrolled and likely warm.
Full CLI times include fresh-process startup and video probe/decode validation.
These are collection checks, not recommendation-quality or savings comparisons;
no provider was called and token/cost savings were not measured. Raw trials,
stage timings, conditions, code hashes, and CLI diagnostics are retained locally
under ignored `.tools\evaluation\description-checks-01e7836e\run-fflit48z`.

## Retained evidence bundles

After enabling FFmpeg on PATH and downloading a multilingual model as described
above:

```powershell
.\.venv\Scripts\reels-to-text.exe collect-evidence 'C:\videos\my reel.mp4' --output '.tools\runs' --model '.tools\speech-models\ivrit-turbo' --language he --description-file 'C:\videos\my reel.description' --source-url 'https://example.invalid/reel/example/'
.\.venv\Scripts\reels-to-text.exe inspect-bundle '.tools\runs\run-<printed-unique-id>'
.\.venv\Scripts\reels-to-text.exe inspect-bundle '.tools\runs\run-<printed-unique-id>' --json
```

`collect-evidence` validates the video, creates a **new unique run directory**,
and collects descriptions, separate subtitle sources, independent frames, and
local speech. Optional `--description-file`, `--subtitles`, and `--source-url`
can be omitted. Frame, media-timeout, and speech options match the standalone
commands: five seconds/40 frames/1280-pixel maximum edge, 120 seconds per media
subprocess, and four CPU threads/1200 seconds for transcription by default.
Model selection remains explicit, even for a video without audio; the recognizer
is never invoked when there is no audio. A subtitle track does not skip ASR.
This operation calls no interpretation provider or downloader.

Each run contains:

```text
run-<unique-id>\
  manifest.json
  frames\
    frame-001.jpg
    ...
  temporary-media\                 (audio-bearing input only)
    audio.wav
    speech-request.json
    speech-response.json
```

The manifest envelope has `manifest_version: 1`, a `bundle` using evidence
`schema_version: 2`, and `collection` metadata. The bundle retains original video
path/SHA-256 and optional URL, duration, all evidence identifiers, original-language
speech/subtitles, relative frame paths/timestamps, and complete untimed
description text with its supplied-file path/hash/URL. Collection metadata records
frame/speech settings, language/engine version, absent/no-speech/unsupported-track
conditions, selected subtitle provenance, and stage wall times. The probe timing
includes input validation and decode; transcription includes audio preparation
and fresh worker/model loading. These timings exclude imports, workspace creation,
and final manifest commit; they are not full CLI measurements.

Frames are retained as image files, not paths back to the original video.
Description text is retained inside JSON, including original whitespace and line
endings after BOM decoding. Neither original videos nor supplied subtitle or
description files are moved, rewritten, or deleted. Source URLs and links in text
remain data and are never fetched; supplied descriptions are not live-post verified.

`inspect-bundle` needs **no FFmpeg, speech model, original video, or supplied text
files**. It reads the manifest and checks the referenced retained frames, printing
readable evidence by default or the complete manifest with `--json`. Python callers
can use `load_manifest(run_directory)` for metadata or `load_bundle(run_directory)`
for the validated `EvidenceBundle`. The loader also accepts valid bare version-1
and version-2 evidence JSON in `manifest.json`; reading never upgrades or rewrites
the saved file. Unknown versions, malformed data, escaping frame paths, and
missing/empty retained frames fail explicitly.

The final manifest is committed only after all collection and frame checks
succeed, through an exclusive pending file, flush/fsync, and atomic replacement.
Earlier runs are not overwritten. A failed stage exits nonzero and reports the
partial run location; without a committed manifest it is not a loadable successful
bundle. Failed/pending files remain for deliberate inspection.

Bundles contain potentially private text, frames, source paths, and temporary
speech data. `.tools\runs` is ignored; keep other output directories out of Git.
There is **no automatic expiry or cleanup yet**: temporary audio and worker
request/response files remain until the later lifecycle task is implemented.
To discard a run, manually delete only its printed application-owned directory,
not the user's original files. Collection success means evidence was saved, not
that recommendations or a Hebrew reply have been generated.

Local retention experiment on the two supplied Hebrew reels:

| Clip | Video duration | Frames | Collection CLI, 1 trial | Evidence-copy median, 3 trials | Reload median, 3 trials |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bangkok | 22.079 s | 6 | 61.793 s | 109.8 ms | 13.0 ms |
| Ko Tao | 7.056 s | 3 | 21.684 s | 89.4 ms | 10.5 ms |

Collection CLI time includes startup, input validation, all collection stages,
fresh Hebrew ivrit-turbo loading/inference on four CPU threads, and manifest
commit. Bangkok retained two speech segments; Ko Tao correctly retained
`no_speech`. Both retained complete descriptions and no embedded subtitle track.
Evidence-copy trials time only copying already-collected text/frames and
fsync/manifest commit, without collection metadata, media work, or imports.
Reload trials use the full original manifests and check retained frame references.
Caches were uncontrolled and inputs/retained files had been read for fidelity
checks. These scopes are not interchangeable or optimization comparisons.

Original input hashes and copied frame bytes remained unchanged. Inspection
succeeded with original-file access blocked, media/network calls forbidden, and
also through a fresh CLI process with empty PATH. Raw trials, per-stage times,
conditions, code hashes, and diagnostics are retained under ignored
`.tools\evaluation\bundle-checks-01e7836e\experiment-s_ubroah`.
No interpretation/provider call was made, so recommendation quality and
provider-token/cost savings were not assessed.

## Copilot feasibility checkpoint

Observed locally on 2026-12-03:

| Component | Observation |
| --- | --- |
| Python | 3.14.10; editable package installation and initial tooling work |
| FFmpeg / ffprobe | Portable essentials 9.0.2; both version commands succeed |
| Python SDK | `microsoft-copilot-sdk==2.0.3`; installed successfully; dependency check succeeds |
| SDK runtime | SDK downloaded its pinned runtime 1.0.116 to its normal local cache |
| Existing authentication | SDK authentication-status check recognizes the existing user login |
| Separate-home browser sign-in | CLI sign-in completed using `.tools\copilot-home` |
| SDK authentication | `coding-agent` mode uses the separate home's browser login and system keychain |
| Vision model / image limits | `claude-haiku-4.5`; advertises 5 images/request, 3,145,728 bytes/image |
| Structured response | SDK `response_schema` produced a validated observation using both synthetic speech and an image-only name |
| Usage | Successful check: 877 input tokens, 391 output tokens (including 301 reasoning tokens); SDK `cost=0.33` |
| Runtime | Successful check took 9.76 seconds including setup |
| Tool execution | Zero tool-execution events and zero permission requests |

The SDK requires explicit storage for `mode="empty"` and deliberately disables
system keychain access in that mode. Browser sign-in to the separate home
succeeded, but did not make its securely stored credential available to empty
mode. With user approval, the experiment instead uses `coding-agent` mode with
explicit restrictions. Before sending evidence, runtime inspection confirmed
an empty tool allowlist and no instruction sources, configured MCP servers,
skills, plugins, or agents.

The session uses a temporary working/config directory outside the repository,
a replacement system prompt, no config discovery, and no built-in plugin
directories. It disables inherited instructions, skills, agents, MCP, repository
hooks, extensions, scheduling, memory, cross-session storage/retrieval, host Git
operations, and infinite-session compaction. Permission requests and pre-tool
hooks deny execution as additional safeguards. It preserves the separate Copilot
home only for authentication and runtime state. No separately billed provider
has been configured as a fallback.

The experiment sends only the fixed synthetic speech and one generated PNG.
It recovered `HARBOR42` from the image, cited both evidence IDs at the expected
timestamp, and returned a Hebrew description validated against the response
schema. `cost` is the SDK-reported metric, not a verified dollar amount or a
promise of free usage. The image limits above are advertised capabilities, not
an empirical maximum-payload stress test. Available models advertised limits of
1, 5, or 10 images per request: sending all of the planned maximum 40 frames as
individual attachments requires a design decision before implementation.

Copilot CLI supports browser/device-code sign-in with `copilot login`. It keeps
account-selection state under `COPILOT_HOME` and normally stores credentials in the
operating-system credential store. If secure storage is unavailable, the CLI can
fall back to a plaintext config file. Do not copy credentials into this repository,
evidence bundles, or ordinary logs, or paste tokens into chat.

Interpretation sends selected text and frames to Copilot; local speech recognition
does not make that step offline. To repeat only the no-model isolation check:

```powershell
.\.venv\Scripts\python.exe .\scripts\check_copilot.py `
  --ffmpeg .\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe `
  --inspect-only
```

Omit `--inspect-only` to send the synthetic evidence and consume Copilot usage.
The response wait defaults to 180 seconds; the full experiment is also bounded.
`--home` selects an already authenticated Copilot home and `--model` selects an
available vision model. The script's diagnostic JSON escapes Hebrew for Windows
consoles that cannot print Unicode; this is not the application's normal reply
format. All generated media is temporary and is deleted when the check exits.
