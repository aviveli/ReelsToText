# ReelsToText

Local, evidence-backed extraction of travel recommendations from short videos.
Implementation is in progress: deterministic extraction defaults to a text-first
targeted visual lookup, with explicit text-only and full multimodal modes. Local
input validation, timestamped media collection, retained evidence bundles,
validated data contracts, an isolated Copilot SDK adapter, and Hebrew replies are
available through extraction and retained-bundle re-interpretation commands.
Real-video acceptance remains pending.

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

For extraction, also install the `speech` extra and download a local multilingual
model using the commands under **Local multilingual speech**. Enable FFmpeg
using **Project-local FFmpeg** (or install FFmpeg/ffprobe on PATH). All examples
run from the repository root; replace `C:\videos\...` with your own supplied files.

### Experimental agent CLI (PowerShell)

`agent-extract` is a separate explicit opt-in; deterministic extraction defaults
to targeted visual lookup.
Complete the development, local multilingual speech, and project-local FFmpeg setup
below first, and provide an already authenticated Copilot home. Install the separate
Zakira/FFmpeg pair under **Agent-only Zakira framing** only for multimodal runs.
No browser login, token collection, dependency installation, or download happens
automatically. Inputs must be authorized local videos of at most 180 seconds.

These are **three alternative, remote-capable extractions**, not setup checks.
Run only the example you intend to authorize. Replace the video/model/home paths
and `YOUR-COPILOT-MODEL` with your own downloaded multilingual model, authenticated
home, and available remote model. `--model` controls unchanged local Hebrew
faster-whisper CPU/int8 recognition; `--copilot-model` selects remote interpretation
and, for the agent, the controller too. `--language he` remains local recognition.
Replace the UTF-8 description path, or omit `--description-file` if none is supplied.

Deterministic extraction starts with text, then captures frames only for validated
visual gaps. It scans across the timeline locally only for eligible name gaps:

```powershell
.\.venv\Scripts\reels-to-text.exe extract 'C:\videos\case-01.mp4' `
  --output '.\.tools\runs\deterministic' --evidence-scope targeted `
  --model 'C:\models\faster-whisper-small' --language he `
  --copilot-home 'C:\copilot-home' --copilot-model 'YOUR-COPILOT-MODEL' `
  --description-file 'C:\videos\case-01.txt' `
  --profile travel `
  --ffmpeg '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe' `
  --ffprobe '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffprobe.exe'
```

The first request sends selected speech/subtitles and any supplied post description
to Copilot for a Hebrew draft and specific, actionable visual questions. The host
rejects unsupported or already answered questions. It can also add name gaps for
unnamed recommendations with timed speech or subtitle citations. It checks up to
eight gaps in total, including up to four detail gaps. At most one additional
interpretation request receives selected images, not the full reel. There are no
targeted transport retries. A failed or limited visual pass retains the validated
text draft and reports the outcome. Frame lookup never starts from an untimed
description alone.

Use explicit text-only scope to disable visual lookup, or full multimodal scope to
send all selected Zakira scenes in a single interpretation:

```powershell
.\.venv\Scripts\reels-to-text.exe extract 'C:\videos\case-01.mp4' `
  --output '.\.tools\runs\text-only' --evidence-scope text-only `
  --model 'C:\models\faster-whisper-small' --language he `
  --copilot-home 'C:\copilot-home' --copilot-model 'YOUR-COPILOT-MODEL' `
  --description-file 'C:\videos\case-01.txt'
```

Text-only collection does not capture frames. Full multimodal mode requires
`--frame-mode multimodal`; targeted and text-only modes require `--frame-mode none`.
Interpretation sends only selected evidence. `reinterpret` and `agent-extract`
do not acquire source media. The deterministic `extract` command can download an
explicitly supplied supported public video URL through SoClip. Other source URLs
and links in descriptions are not fetched.

For an explicit full multimodal run, select Zakira scenes and decoded boundary
frames. Use the compatible project-local Zakira **0.17.2** and FFmpeg/ffprobe
**8.0.1** pair; it is separate from the application's FFmpeg version:

```powershell
.\.venv\Scripts\reels-to-text.exe extract 'C:\videos\case-01.mp4' `
  --output '.\.tools\runs\deterministic-full' `
  --model 'C:\models\faster-whisper-small' --language he `
  --copilot-home 'C:\copilot-home' --copilot-model 'YOUR-COPILOT-MODEL' `
  --evidence-scope multimodal --frame-mode multimodal --max-frames 40 --max-edge 1280 `
  --description-file 'C:\videos\case-01.txt' `
  --zakira-executable '.\.tools\zakira\bin\zakira-replay.exe' `
  --zakira-ffmpeg '.\.tools\zakira\media\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe' `
  --zakira-ffprobe '.\.tools\zakira\media\ffmpeg-8.0.1-essentials_build\bin\ffprobe.exe'
```

The run retains Zakira configuration and scene-to-original-frame provenance.
Scenes plus first/last decoded anchors must fit the 40-frame cap. Missing or
incompatible dependencies, timeouts, and overflow fail explicitly; full mode
never falls back to interval sampling.

Targeted capture uses bounded host FFmpeg decoding rather than Zakira: the
current Zakira scene interface has no verified single-cue capture route with
trusted actual timestamps. The host resolves timed cues against decoded frame
timestamps and retains each requested time beside the actual decoded time.
Detail lookups use cue windows of at most five seconds. An unnamed
recommendation with a valid timed speech/subtitle citation also gets up to nine
samples across an eight-second name window. On Windows, when local OCR is
available, the host scans up to 120 frames across the reel to find repeated
on-screen labels. Scan frames remain local; OCR only selects frames and is not
evidence. The follow-up sends only selected frames, capped at 40, for visual
confirmation. If OCR is unavailable or finds no matching label, the cue-window
frames remain the fallback. Fully named recommendations and runs without an
eligible timed name cue do not trigger this scan. Variable-rate and nonzero-start
timelines use the first decoded video frame as time zero. This capture route is
used only after the targeted model response passes Python validation. Lookup
scope/outcome and submitted frames are retained in the manifest; candidate
questions, cue citations, OCR selection metadata, and requested/actual frame
mappings are kept with the corresponding attempt.

Agent text scope never collects or sends frames and needs no Zakira:

```powershell
.\.venv\Scripts\reels-to-text.exe agent-extract 'C:\videos\case-01.mp4' `
  --output '.\.tools\runs\agent-text' --evidence-mode text-supported `
  --model 'C:\models\faster-whisper-small' --language he `
  --copilot-home 'C:\copilot-home' --copilot-model 'YOUR-COPILOT-MODEL' `
  --description-file 'C:\videos\case-01.txt' `
  --profile travel --run-timeout 1800 --max-tool-invocations 12 `
  --ffmpeg '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe' `
  --ffprobe '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffprobe.exe'
```

Multimodal scope permits optional Zakira scenes plus exact decoded first/last-frame
anchors. It does not force the controller to request frames; omissions are recorded.
There is no agent `--interval`. The following explicit backend overrides equal the
project-local defaults; application media tools and Zakira media tools stay separate:

```powershell
.\.venv\Scripts\reels-to-text.exe agent-extract 'C:\videos\case-01.mp4' `
  --output '.\.tools\runs\agent-multimodal' --evidence-mode multimodal `
  --model 'C:\models\faster-whisper-small' --language he `
  --copilot-home 'C:\copilot-home' --copilot-model 'YOUR-COPILOT-MODEL' `
  --description-file 'C:\videos\case-01.txt' `
  --profile travel --run-timeout 1800 --max-tool-invocations 12 `
  --max-frames 40 --max-edge 1280 `
  --ffmpeg '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe' `
  --ffprobe '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffprobe.exe' `
  --zakira-executable '.\.tools\zakira\bin\zakira-replay.exe' `
  --zakira-ffmpeg '.\.tools\zakira\media\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe' `
  --zakira-ffprobe '.\.tools\zakira\media\ffmpeg-8.0.1-essentials_build\bin\ffprobe.exe'
```

Zakira **0.17.2** requires its compatible **FFmpeg/ffprobe 8.0.1**, not the
application's FFmpeg 9. Its local synthetic/version/hash preflight adds overhead
even if the controller later omits frames. Scenes plus anchors must fit
`--max-frames` (1-40, including anchors); overflow fails, never silently truncates.
Scene boundaries can miss brief overlays or small text; this is not continuous
watching, OCR, or guaranteed coverage. `--subtitles`, `--description-file`,
`--source-url` (provenance only), `--profile`, and `--evidence-matching` are supported.
`agent-extract` uses local video paths only. The separate deterministic `extract`
command can download an explicitly supplied public Instagram, TikTok, or Facebook
video URL through SoClip. It does not use browser sessions, cookies, or login
access. It does not fetch links from descriptions.

Before any model request, stderr discloses eligible remote text/images, retention,
and effective limits. Defaults are 1,800 seconds per run, 120 per media operation,
1,200 for transcription, 180 for interpretation, 12 attempted tool invocations,
and 65,536 UTF-8 bytes per tool reply. Override with `--run-timeout`,
`--media-timeout`, `--transcription-timeout`, `--interpretation-timeout`,
`--max-tool-invocations`, and `--max-tool-reply-bytes`. Rejected/repeated/paging
requests also consume the tool budget. `--max-interpretation-calls` is fixed at 1.
There is at most one controller plus one isolated interpreter top-level request,
with no interpretation transport retry. Internal inference rounds, tokens, and
billing are **not** capped by that request count. Compared with deterministic
extraction, controller reasoning and tool rounds add latency and provider usage.

Only the durably saved Hebrew reply goes to stdout; safe tool traces, limitations,
state/result paths, and cleanup/operational warnings go to stderr. Exit codes:
`0` saved success (including empty recommendations), `1` failure, `2` argument
error **or saved success with cleanup/operational warnings**, `130` cancellation.
Inspect stderr and the saved attempt before retrying; do not repeat paid
interpretation just to retry cleanup. Failures never switch to deterministic
extraction or another provider. Private evidence, source paths, frames, requests,
attempts, and failed temporary media remain in the printed run directory without
automatic expiry or encryption. See **Agent deadlines, saved success, and recovery**
for bounded teardown, retained-bundle recovery, and post-success cleanup rules.
The documented CLI flows are checked with synthetic inputs and mocked providers;
no live-runtime compatibility or real-video quality comparison is claimed yet.

### Experimental agent foundation (Python API)

The opt-in agent provides strict tool contracts, an isolated Copilot controller,
shared local media handlers, bounded evidence pages, per-run caching, atomic private
checkpoints, frozen interpretation, and post-success cleanup. The 12-reel quality
comparison remains pending.

The six tool definitions in `reels_to_text.agent_tools.TOOL_DEFINITIONS` expose
JSON schemas and typed outcomes:

| Tool | Authorized input | Outcome |
| --- | --- | --- |
| `extract_subtitles` | Host-issued video ID | Supplied/embedded discovery status and timed evidence page |
| `speech_to_text` | Host-issued video ID | Local recognition status and timed speech page |
| `read_description` | Host-issued description ID, including an omitted-input ID | Collected untimed description page or absence |
| `sample_frames` | Host-issued video ID; multimodal scope only | Timestamped frame handles, not OCR |
| `read_evidence` | Host-issued evidence-set ID, page, and bounded page size | Evidence page with an explicit continuation |
| `interpret_evidence` | Host-issued run ID | Handle to the validated, durably saved result |

`RunResources.issue(...)` creates opaque IDs; the trusted host must first validate
the actual inputs and bind their availability. IDs from another run, paths, URLs,
extra arguments, and invalid limits are rejected before handlers execute.
`BoundToolCatalog.issue_evidence_set()` is for trusted handlers, never a model tool.
Pages contain evidence, not filesystem paths. Collection handlers must return the
appropriate typed outcome; the interpretation handler must return a real
`SavedRecommendationReply` whose committed files match under this run's `attempts`
directory. A model-provided handle or natural-language answer cannot finalize a run.

`AgentDispatcher` enforces subtitle discovery before speech, required supplementary
speech when audio exists, retention of supplied inputs, text-scope frame denial,
finalization prerequisites, and rejection of evidence changes after interpretation.
Handlers must be async and cancellation-safe; local collection runs in an owned
subprocess tree rather than an abandoned worker thread. Handler failures stop the run, while argument/scope
rejections return bounded reasons and any required tools.

The following complete Python example runs **offline**, uses only fake handlers,
and deliberately does not produce an extraction result:

```python
import asyncio
import tempfile
from pathlib import Path
from uuid import uuid4

from reels_to_text.agent import AgentDispatcher, AgentError, AgentSettings
from reels_to_text.agent_tools import TOOL_DEFINITIONS, RunResources, SubtitlesOutcome


async def unused_handler(arguments):
    raise AgentError("This offline example has no real media handlers.")


async def fake_subtitles(arguments):
    return SubtitlesOutcome(operation_id=f"operation_{uuid4().hex}", status="absent")


async def main():
    resources = RunResources.issue(has_audio=True, description_supplied=False)
    handlers = {tool.name: unused_handler for tool in TOOL_DEFINITIONS}
    handlers["extract_subtitles"] = fake_subtitles
    settings = AgentSettings(home="unused-offline", evidence_mode="text-supported")
    with tempfile.TemporaryDirectory() as directory:
        host = AgentDispatcher(settings, resources, handlers, run_directory=Path(directory))
        video = {"video_id": resources.video_id}
        early = await host.dispatch("speech_to_text", video)
        assert early.required_tools == ["extract_subtitles"]
        await host.dispatch("extract_subtitles", video)
        denied = await host.dispatch("sample_frames", video)
        assert denied.reason == "scope"
        assert host.invocation_count == 3
        print("Offline dispatch complete; no media or model calls.")


asyncio.run(main())
```

Default host limits are 12 attempted tool invocations (including rejected requests,
evidence pages, and repeated requests), one interpretation submission, 1,800 seconds
per run, 120 seconds per ordinary tool operation, 1,200 seconds for recognition,
and 180 seconds for interpretation. Each operation is also bounded by remaining
run time. Tool replies are limited to 64 KiB of serialized UTF-8. The shared handlers
paginate complete retained evidence; follow `next_page` with the returned `page_size`
unchanged. Oversized text uses `text_fragment` items with the original evidence ID,
kind, timestamps (only for timed evidence), character offset and total character
count. Offsets count Unicode characters, not UTF-8 bytes; concatenate fragments in
order. These are controller views, not new evidence IDs or truncated interpretation
inputs. Equivalent concurrent/repeated collection calls share one result and retain
stable identifiers; each dispatch still consumes an invocation and records a cache hit.

`preflight_agent(...)` in `reels_to_text.agent_collection` probes and hashes the
authorized video, validates/snapshots supplied subtitles and descriptions, loads the
profile, and creates a writable unique run before any controller request.
`AgentCollection(preflight).dispatcher` binds the concrete handlers. Speech/frame
settings cannot change within a run. Supplied text is read from the validated
snapshot, not reopened by a model-selected path; replacement video identities fail
explicitly. Omitted descriptions remain absent and captions never establish complete
speech coverage. Multimodal frame sampling is optional and audio-independent;
without frames, checkpoints explicitly report **no visual analysis**.

The private retained layout currently includes `RUN\agent-run.json` (sidecar
version 2; version 1 remains readable), `RUN\<operation>-<unique-id>.request.json`
and `.result.json`, retained `RUN\zakira\...` frame artifacts, and owned
`RUN\temporary-media\audio.wav` plus local recognition
request/response text when speech runs. The sidecar atomically checkpoints complete
collected evidence, original input hashes/protected identities, model/profile and
effective settings, actual stage states/timings, scope/omissions, bounded tool traces,
cache hits, and explicit owned-media targets. Not-run stages are not recorded as
successes. Admitted top-level request allowances are separate from unobserved (`null`)
actual submissions, inference, token and provider-unit measurements. Admission reserves
budget before transport and is not proof of a transmitted or billed request.
Credentials, authenticated-home settings,
private model reasoning and raw provider diagnostics are not checkpoint fields.
Worker stderr is not retained. Evidence/profile text and local paths are private
user data; none of these files are encrypted or automatically expired.

Checkpoint replacement errors are explicit failures and preserve the previous
canonical checkpoint; uniquely named `agent-run.*.pending.json` files can remain
after failed writes. `load_agent_state(run)` validates this sidecar without rewriting
ordinary or legacy bundles. A checkpoint is **not** a frozen `manifest.json` or saved
interpretation success. Interpretation freezes the ordinary manifest before the
isolated interpreter runs. Only matching durable successful attempt/result/Hebrew-reply
files can finalize the run; free-form controller text is never published as the result.

#### Project-local Zakira setup

Full multimodal extraction and multimodal agent preflight require **Zakira 0.17.2**
executable and isolated **FFmpeg/ffprobe 8.0.1** pair. The unbuilt 0.17.4 source
checkout is not the installed version. Run from the project root:

```powershell
# Fresh installation only; do not reinstall over an existing local tool.
dotnet tool install Zakira.Replay --version 0.17.2 --tool-path '.\.tools\zakira\bin'
# Extract the separately obtained official 8.0.1 essentials ZIP:
New-Item -ItemType Directory -Force '.\.tools\zakira\media' | Out-Null
Expand-Archive 'C:\Downloads\ffmpeg-8.0.1-essentials_build.zip' '.\.tools\zakira\media'

& '.\.tools\zakira\bin\zakira-replay.exe' version
& '.\.tools\zakira\media\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe' -version
```

`preflight_agent(..., settings=AgentSettings(..., evidence_mode="multimodal"), ...)`
selects these paths by default. Hosts can explicitly supply `zakira_settings=`
`ZakiraSettings(executable=..., ffmpeg=..., ffprobe=...)`; model tool arguments
cannot. Preflight checks hashes/versions and exercises a local synthetic scene
capture before controller submission. It never installs dependencies. Text-only
agent runs do not require Zakira. The production deterministic sampler is unchanged.

The adapter losslessly remuxes only the authorized video stream into owned
`RUN\temporary-media\zakira-input\source.mkv`, checks its decoded timeline, and uses
an isolated generated configuration/environment, not the user's general Zakira
configuration. Local scene capture has downloads, grouping, sharpness selection,
and smart crop disabled. It does not invoke audio extraction, transcription, OCR,
vision, a browser, a URL resolver, or Zakira MCP. Hebrew recognition remains our
existing local `faster-whisper` CPU/int8 path.

Zakira supplies scene frames; host FFmpeg selects the exact first/last decoded
frames by index. Requested spot-seek times are not used as actual citations.
Actual scene times are matched to the staged decoded timeline and mapped onto
the original first-video-frame clock, including nonzero-start/VFR inputs.
Distinct decoded frames are not merged because their perceptual hashes look alike.
The complete set must fit 40 frames (or the explicitly smaller host budget).
Detector-cap warnings, overflows, invalid artifacts, or missing anchors fail the
whole operation without truncation or a legacy/provider fallback. Frames do not
constitute OCR, continuous watching, or guaranteed brief-overlay coverage.

`RUN\zakira\runs\scenes\frame-capture.json`, original scene/anchor JPEGs, and the
generated config remain inspectable. Version 2 sidecars retain source/staged hashes,
executable and managed-payload identities, media versions, complete visual policy,
application/backend IDs, actual times, warnings, and ownership. Only the staged video
is temporary; source inputs, frame images, and provenance are retained. Agent success
and ordinary retained-bundle recovery share the guarded post-success cleanup below.
No production URL/login support or paid-downloader replacement is implied.

For a **local framing-only comparison**, using already downloaded files:

```powershell
.\.venv\Scripts\python.exe .\scripts\compare_zakira_frames.py 'C:\videos\case-01.mp4' `
  --ffmpeg '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe' `
  --ffprobe '.\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffprobe.exe'
```

Open the printed `index.html` in a browser. Each side lists actual timestamps and
clickable full-size images; `report.json` retains settings, identities, provenance,
and failures. Outputs default to ignored `.tools\zakira\comparisons`. This performs
no acquisition, transcription, or model calls and does not score semantic quality
or implement the separate frozen-dataset/orchestration evaluation tasks.

`controller_session(settings, host.dispatch)` is a **remote-capable** async context
manager: it verifies existing authentication and the effective six-tool registry
before yielding, but does not itself send evidence. `run_controller(host)` submits
one controller SDK request with the authorized resource summary, ignores free-form
controller answers, and returns only `host.finish()`'s saved reply. Production
callers must provide preflighted inputs and remote-data disclosure. `AgentCollection`
connects the interpreter and post-success cleanup; `agent-extract` supplies the host
preflight, disclosure, trace reporting, and saved-reply/exit routing shown above.

#### Agent deadlines, saved success, and recovery

The host rechecks remaining whole-run time after queued/binding work and before
controller/interpreter submissions. Media/recognition workers receive the remaining
stage/run allowance, including worker startup; Zakira scenes and host boundary
anchors share their worker's total allowance. Timeout, user cancellation, or
invocation exhaustion stops and joins the owned worker tree before closing the
controller SDK session/runtime. POSIX workers own process groups; Windows workers
also use kill-on-close jobs so an unexpected worker exit cannot orphan descendants.
Partial scene/anchor outputs never become a published frame set.

Processing deadlines exclude bounded teardown: local-handler joining allows up to
65 seconds, and SDK abort, graceful close, force-stop, and cancellation-drain waits
are individually limited to five seconds. SDK resources are also force-stopped if
startup is cancelled. These limits are operational bounds, not latency or billing
guarantees; no new model request or collection stage is admitted after termination.

`SavedRecommendationReply.cleanup_errors` describes incomplete temporary-media
deletion; `.operational_errors` separately describes late controller cancellation,
shutdown, or checkpoint failures. A committed validated reply remains successful,
including an empty recommendation list. Repeated finalization neither reinterprets
nor repeats cleanup. Version 2 sidecars checkpoint both diagnostic lists when
writable; checkpoint failure after saved success cannot erase the attempt, but its
final diagnostics may exist only in the returned Python object. No raw SDK error
payload is included in these diagnostic lists.

After failed interpretation with a frozen `manifest.json`, inspect the retained
bundle and use the existing `reinterpret` command rather than recollecting media.
Reinterpretation is a new remote request requiring your authorization, not an
automatic retry. It validates any version 1/2 agent sidecar against the bundle
**before** interpretation, preserves its explicit evidence scope, and deletes
registered audio/staged video only after the new reply is durably saved. Malformed,
unsupported, linked, or mismatching metadata fails explicitly; do not remove a
sidecar merely to bypass that error. Earlier attempts, source inputs, canonical
frames, original Zakira provenance, and speech request/response artifacts remain.
If there is no frozen manifest, retain the failed run for inspection; it is not a
reinterpretable bundle. If cleanup alone failed, inspect/remove only the named owned
media rather than repeating paid interpretation.

Only the six application callbacks bypass interactive permission prompts; host
validation still applies to every dispatch. Built-in/MCP tools, inherited context,
agents, skills, plugins, schedules, and cross-session memory remain disabled.
Unexpected runtime tools, schemas, or inherited context fail closed. The separate
existing interpreter still has no tools or permissions. SDK 2.0.3 registration
and isolation are checked with mocks; live runtime compatibility is not claimed.

Controller and interpreter **top-level SDK requests are not inference rounds,
tokens, or billing units**. One controller request can trigger multiple internal
model rounds. The foundation enforces tool/time limits, not an exact monetary cap.
No live evaluation, automatic SDK upgrade, new provider, or acquisition is implied.
In-memory `host.trace` holds bounded dispatch diagnostics without raw rejected
arguments, provider payloads, or private reasoning; persistence and usage
telemetry are later tasks.

### Downloading public reels for acceptance tests

This optional test-preparation helper is separate from the application's
local-file pipeline. It makes network requests to download public Instagram
reels/posts; it does not interpret them, call a model, or fetch links from their
descriptions. It does not import browser cookies or attempt login. Downloads
can be blocked; provide the video manually if that happens.

Install the optional downloader in the project environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[download]'
```

Save a UTF-8 text file containing one HTTPS Instagram reel/post URL per line
(blank lines and lines beginning with `#` are allowed). Keep this private file
outside Git, for example at `C:\ReelsAcceptance\urls.txt`, then run:

```powershell
.\.venv\Scripts\python.exe scripts\download_reels.py 'C:\ReelsAcceptance\urls.txt'
```

The default output is Git-ignored `.tools\evaluation\downloads`. Override it
with `--output 'C:\ReelsAcceptance\downloaded'` if desired. Each URL gets a stable
hashed subdirectory containing `video.<extension>`, an available
`video.description` in UTF-8, `source-url.txt`, and a `download.json` completion
record with file hashes. Tracking parameters are removed and duplicate URLs
are downloaded once. Missing descriptions are reported as `unavailable`;
the video remains usable without `--description-file`.

Rerunning skips completed downloads only after verifying their retained files.
Failures leave no completion record and can be retried by running the same command.
Other URLs continue after a failure, but the batch exits nonzero. The default
per-reel timeout is 240 seconds (`--timeout` overrides it). Changed or missing files
in a completed download cause an explicit error rather than an overwrite; choose
a fresh output directory to download a replacement. Nothing is automatically
deleted. Downloaded videos still have to pass the application's 180-second
processing limit. The helper does not collect separate subtitle tracks.

Use the printed video path with `extract`, its description path with
`--description-file` when available, and the URL with `--source-url`.
Downloaded files, descriptions, and URL lists are private retained content:
do not commit them. Choosing an output outside `.tools` does not automatically
Git-ignore it. Downloading itself incurs no model usage; subsequent extraction does.

### Copilot authentication

Interpretation requires Copilot access and an installed Copilot CLI. Sign in
interactively once, using a separate home outside run bundles:

```powershell
$env:COPILOT_HOME = Join-Path $PWD '.tools\copilot-home'
copilot login
```

Complete the browser flow; `copilot login --device-code` is the alternative.
The adapter uses that same directory via `--copilot-home` and never signs in or
changes providers automatically. An existing authenticated home can be used
instead. Credentials normally remain in the OS credential store; the CLI may
fall back to plaintext configuration if secure storage is unavailable. Keep the
home private, out of source control, and separate from any run you might share or
delete. Do not put tokens in profiles, descriptions, command arguments, or logs.
Ignored `.tools` content is still private data, not encrypted storage.

## Private paired comparison (PowerShell)

Run from the checkout root. The default command checks the frozen private inventory
and development expectations without opening SDK sessions or downloading media.

```powershell
.\.venv\Scripts\python.exe -m reels_to_text.compare --evidence-mode multimodal --limit 1
```

Only run the next example with approval to send evidence to Copilot and consume
provider usage. Use the existing authenticated home, local multilingual speech
model, and project-local Zakira and FFmpeg installation.

```powershell
.\.venv\Scripts\python.exe -m reels_to_text.compare --live --limit 1 --max-requests 3 `
  --evidence-mode multimodal --copilot-home 'C:\copilot-home' `
  --copilot-model 'YOUR-COPILOT-MODEL' --model 'YOUR-LOCAL-SPEECH-MODEL'
```

The fixed schedule uses the shared collectors, not the production frame sampler.
Both arms use the travel profile and Hebrew speech recognition. In `multimodal`
mode the fixed arm takes Zakira scenes and decoded boundary frames. The agent
can skip frames. Use `text-supported` to forbid images in both arms.

Each pair needs at most three top-level SDK submissions: two interpretations
and one controller request. `--include-replay` adds up to two interpretations
of retained evidence, timed separately. If the next arm cannot fit, it and all
remaining arms stay unrun. The ceiling does not limit internal inference,
tokens, or charges. Counts of `assistant.usage` events represent observed
inference rounds. Missing metrics are null. `provider_units` records the SDK
`cost` field without assuming currency. `nano_aiu` is a separate SDK metric.

Copilot receives prompts, tool results, profile instructions, supplied text,
recognized speech and selected images when applicable. The printed private
directory under `.tools\evaluation\soclip-batch-20261204\comparison` contains
the report and run artifacts. They can include source paths, text, images,
replies and partial failures. Do not share or commit them.

`--limit` selects the first 1 to 8 development cases. A successful eight-case
batch records `candidate_sha256`. Only after review and separate approval,
replace `--limit` with `--held-out-candidate DIGEST` for the four reserved
cases. Budget 12 requests without replays. The first admitted reserved run
locks the retrospective set, even if interrupted. It cannot establish unseen
generalization. The reports do not score semantic quality or select a winner.

## Private Telegram bot (PowerShell)

The bot runs on your PC and receives messages through Telegram long polling.
It needs no public endpoint or webhook. Approved users send a supported public
Instagram, TikTok, or Facebook video link in a private chat. The bot downloads
the video, runs the same extraction as `extract` with its defaults, and sends
the Hebrew reply to the same chat. The reply uses the `final-reply.md` reader
layout as Telegram formatting and omits evidence identifiers. The run folder
keeps the cited `reply.txt` and the evidence files. It processes one link at a time across all
users. If a link arrives while a job runs, the bot replies that it is busy and
does not queue the link.

Before the first run, complete the `extract` setup in
**Extraction and re-interpretation**. Then do these steps:

1. In Telegram, send `/newbot` to `@BotFather` and keep the token private.
   Optionally send `/setjoingroups` and select **Disable**. The bot ignores
   groups in all cases.
2. Install the Telegram extra:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -e '.[telegram]'
   ```

3. Save the token as a user environment variable. This prompt hides the token
   and keeps it out of the command history:

   ```powershell
   $secure = Read-Host "Telegram bot token" -AsSecureString
   [Environment]::SetEnvironmentVariable('TELEGRAM_BOT_TOKEN', [System.Net.NetworkCredential]::new('', $secure).Password, 'User')
   Remove-Variable secure
   ```

   Restart VS Code or open a new PowerShell window so that the variable is visible.
4. Approve yourself as an admin. Admins approve access requests in Telegram.
   To find your numeric ID, message `@userinfobot`.

   ```powershell
   .\.venv\Scripts\reels-to-text-bot.exe allow add 123456789 --admin
   ```

5. Start the bot from the repository root:

   ```powershell
   .\.venv\Scripts\reels-to-text-bot.exe run
   ```

To let a friend in, ask them to open the bot and send `/start`. Every admin
gets a message with the friend's name, username, and ID, and with **✅ אישור**
(approve) and **❌ דחייה** (deny) buttons. The first admin decision applies:
the bot saves it, tells the friend, and removes the buttons from every admin's
copy. Admins are notified once per request. More messages from a pending user
get a "still pending" reply, and messages from a denied user are ignored. Only
an admin on the current allowlist can decide. If no admin is configured or
reachable, the bot logs the request with the `allow add` command in the console.
Pending requests do not survive a restart, so the user sends `/start` again.

You can also manage users on the PC. Changes apply to the next message without
a restart:

```powershell
.\.venv\Scripts\reels-to-text-bot.exe allow add 987654321
.\.venv\Scripts\reels-to-text-bot.exe allow add 987654321 --admin
.\.venv\Scripts\reels-to-text-bot.exe allow remove 987654321
.\.venv\Scripts\reels-to-text-bot.exe allow list
```

`allow add` also clears a denial. `allow remove` also removes admin status.
`allow list` marks admins and denied IDs.

The allowlist is `.tools\telegram-allowed-users.json`, which Git ignores. It
holds `users`, `admins`, and `denied` lists. The commands never read the token.
The bot does not start if the token is missing or the allowlist is missing,
invalid, or has no users. If the allowlist becomes invalid while the bot runs,
the bot rejects all messages until you correct it.

`/start` and `/help` explain remote processing: the bot sends the link to
SoClip, and selected speech, subtitles, post description, and frames can go to
Copilot. The bot keeps the token out of Telegram messages and its log output.

The bot reports failures without presenting them as empty results:

- An unsupported link gets an explanation and is not fetched.
- A failed download gets a neutral message. SoClip does not report whether a
  post is private, so the bot does not claim that it is. The bot never uses
  browser sessions or login access. For a video that you can access, save it on
  the PC and run `reels-to-text extract` on the local file.
- A failure after download gets a separate extraction-failure message. Details
  stay in the local console.

To stop the bot, press Ctrl+C. If a job is active, the bot waits for it to
finish and sends the reply. Press Ctrl+C again to stop immediately without a
reply. A stopped job does not resume after a restart, so send the link again.

## Extraction and re-interpretation

Complete the local speech-model setup and enable FFmpeg as described below.
Use an **already authenticated** Copilot home; the verified local setup uses
`.tools\copilot-home`. Interpretation sends selected speech, subtitles, and supplied or retained post
descriptions to Copilot and consumes provider usage. Depending on the scope, it
can also send contact sheets of selected frames. The `extract` input can be a
local video path or a supported public HTTPS video URL:

| Platform | Direct video examples | Share link examples |
| --- | --- | --- |
| Instagram | `https://www.instagram.com/reel/ABC123/`, `https://www.instagram.com/p/ABC123/` | `https://www.instagram.com/share/reel/Demo123/` |
| TikTok | `https://www.tiktok.com/@demo/video/1234567890123456789` | `https://vt.tiktok.com/Demo123/`, `https://vm.tiktok.com/Demo123/`, `https://www.tiktok.com/t/Demo123/` |
| Facebook | `https://www.facebook.com/reel/1234567890/`, `https://www.facebook.com/watch/?v=1234567890`, `https://www.facebook.com/DemoPage/videos/1234567890/` | `https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true`, `https://fb.watch/Demo123/` |

These are format examples, not sample videos. The CLI follows at most four
HTTPS redirects on the same platform before it sends the canonical video URL
to SoClip. It does not use browser sessions, cookies, or login access. Private
posts, closed-group posts, and videos that require login are not supported.
If a share link does not resolve, copy the direct video URL or use a local file.

An explicit video URL triggers a SoClip request and download. A local video
with `--source-url` records provenance only and does not trigger a request.
The SoClip request and download have one attempt, a 120-second time limit,
a 256-KiB API response limit, and a 128-MiB video limit. The downloader keeps
the video under `OUTPUT\downloads\reel-*`. Reuse that local video for another
extraction without another SoClip request.

On Windows, the CLI reads the protected API key from
`.tools\soclip-api-key.dpapi`. `SOCLIP_API_KEY` overrides that key and works on
other platforms. To save a key for your Windows account, run this from the
repository root:

```powershell
New-Item -ItemType Directory -Force '.tools' | Out-Null
Read-Host 'SoClip API key' -AsSecureString |
  ConvertFrom-SecureString |
  Set-Content -LiteralPath '.tools\soclip-api-key.dpapi'
```

The CLI uses a SoClip post title as untimed description evidence when available.
A supplied `--description-file` takes precedence. The title is not a subtitle
track or verified live-post text.

```powershell
$copilotHome = '.tools\copilot-home'
.\.venv\Scripts\reels-to-text.exe extract 'C:\videos\my reel.mp4' `
  --output '.tools\runs' --model '.tools\speech-models\ivrit-turbo' --language he `
  --description-file 'C:\videos\my reel.description' `
  --source-url 'https://example.invalid/reel/example/' `
  --copilot-home $copilotHome

.\.venv\Scripts\reels-to-text.exe reinterpret '.tools\runs\run-<printed-unique-id>' `
  --profile restaurants --copilot-home $copilotHome
```

Replace the run placeholder with the directory printed by `extract` (or an
existing `collect-evidence` run). `extract` collects evidence into a new unique
run, then interprets the committed bundle. Optional `--description-file`,
`--subtitles`, and `--source-url`, plus frame/media/speech settings, match
`collect-evidence`. `--model` is the **local speech-model directory**. Its
`extract` default is `.tools\speech-models\ivrit-turbo`; install that model
before extraction. `--copilot-model` is the **remote interpretation model**,
defaulting to `claude-sonnet-5.5` for both commands. `--interpretation-timeout`
changes the default 180-second interpretation deadline. Extraction accepts
videos up to 180 seconds.

`extract` also defaults to `.tools\runs` for output and
`.tools\copilot-home` for the authenticated Copilot home. If both project-local
FFmpeg 9 binaries exist under `.tools\ffmpeg`, `extract` uses them. Otherwise,
it resolves `ffmpeg` and `ffprobe` from `PATH`. Other commands keep their
existing explicit-argument requirements.

For a public link, `extract` resolves a supported share URL and sends the
canonical video URL to SoClip. It stores the downloaded video under the run's
`downloads\` directory. A local video with `--source-url` uses the URL only as
provenance. A supplied description file takes precedence over a SoClip title.
The title stays untimed and retains its provider origin.

| Extraction scope | Evidence and limits |
| --- | --- |
| `targeted` (default) | Sends text first. It can check up to eight gaps with timed cues. Detail windows are at most five seconds. For an unnamed recommendation, local Windows OCR scans up to 120 frames only when a valid timed name cue exists; it sends at most 40 selected frames for confirmation. If OCR is unavailable or finds no label, cue-window frames remain the fallback. Named recommendations do not trigger the full-reel scan. |
| `text-only` | Sends text only. It collects no frames and cannot recover visual-only details. |
| `multimodal` | Uses Zakira for scene frames and first/last decoded frames, up to 40 total. It sends their contact sheets with the text. Sampling can miss brief details, and resized images can obscure small text. |

For full multimodal extraction, first complete **Project-local Zakira setup**.
Use `--evidence-scope` to select an explicit mode:

```powershell
$extractArgs = @(
  'extract', 'C:\videos\my reel.mp4', '--output', '.tools\runs',
  '--model', '.tools\speech-models\ivrit-turbo', '--language', 'he',
  '--copilot-home', $copilotHome
)
.\.venv\Scripts\reels-to-text.exe @extractArgs --evidence-scope text-only
.\.venv\Scripts\reels-to-text.exe @extractArgs --evidence-scope multimodal
```

`--source-url` records provenance and does not authorize retrieval. On `extract`
or `collect-evidence`, add `--lookup-subtitles` with `--source-url` to request
online subtitle lookup separately. No supported route exists in this version.
The run records `unsupported`, makes no lookup request, and checks local tracks.
This status does not prove that the source has no captions. Use a public post
URL for provenance. Do not pass credentials or signed media URLs.

Both commands accept `--profile travel` (default), `--profile restaurants`, or
`--profile 'C:\profiles\my-dining.json'`. Invalid profiles fail explicitly, before
extraction starts collecting media. A profile changes category guidance, not the
evidence or invariant validation/Hebrew-output requirements.

`reinterpret` reads only the retained manifest and frames, including description
text already in the manifest. It requires no FFmpeg, speech model, original video,
supplied subtitles, or original description file. The run can be relocated with
its retained files. Each interpretation saves a new
`RUN\attempts\attempt-<unique-id>` containing `result.json`, `reply.txt`,
`final-reply.md`, `final-reply.html`, and `attempt.json`. The Markdown and HTML
files provide reader-friendly copies of the validated result. On success, the
console prints both files as clickable `file:///` links. Attempts that use
images also retain contact sheets and their mapping. Prior attempts and retained
frames remain unchanged.
Re-interpretation defaults to the scope recorded in the manifest and never
starts a new visual search. Targeted and text-only re-interpretation send no
images. To use retained frames, select `--evidence-scope multimodal`. Older
bundles without a recorded scope keep their legacy multimodal behavior.
Supported legacy version-1 bundles remain readable.

The normal standard output is the readable Hebrew reply, not JSON. Remote-data
disclosure, saved locations, and diagnostics go to standard error. Invalid
retained data, model output, or storage produces a nonzero exit without a normal
reply or saved-success claim. If interpretation fails after collection, use the
retained run with `reinterpret` rather than collecting the original again.
After durable success, both commands remove only explicitly recorded, owned
temporary video/audio files. See **Media lifecycle and diagnostics** below.

Python callers can use
`await reinterpret_bundle(run_directory, settings=settings, profile=profile)`
from `reels_to_text.extraction` to obtain the same `SavedRecommendationReply`.
This is also a remote interpretation call, not offline inspection; use
`inspect-bundle` for local-only viewing. After saved success it performs the same
cleanup as the CLI; `.cleanup_errors` lists any cleanup failures separately from
the durable `.result`, `.reply_he`, and `.attempt_directory`.

## Media lifecycle and diagnostics

| Outcome | CLI behavior and retained data |
| --- | --- |
| Durable extraction, including a valid empty result | Exit 0; Hebrew reply on stdout; saved attempt location and cleanup outcome on stderr. Only recorded owned temporary video/audio is removed. |
| Evidence collection only (`collect-evidence` or `transcribe`) | Temporary audio remains: there is no validated result/reply yet. Use `reinterpret` after bundle collection to finish. |
| Processing, interpretation, validation, or storage failure | Exit 1; failed stage and retained run/temporary-media location on stderr when a workspace exists; no successful reply. Media remains for inspection. Argument errors exit 2 before processing. |
| Saved extraction but incomplete cleanup | Exit 2 **with the saved Hebrew reply**; stderr explicitly distinguishes extraction success from cleanup errors and names remaining targets. The attempt stays `succeeded`; do not rerun paid interpretation merely to retry deletion. |

Cleanup does not scan or delete directories recursively. New manifests list
audio and video targets in `collection.temporary_media`. Cleanup also supports
`collection.speech.temporary_audio_path` in older manifests. Targets must be
direct files in that run's `temporary-media` directory or the registered
`temporary-media\zakira-input\source.mkv` copy. Cleanup refuses linked paths,
reparse points, multiply linked files, paths outside the run, supplied inputs,
and retained frames. Full multimodal collection creates a temporary video-only copy for
Zakira. Other deterministic modes read the original video directly.
Missing targets are already clean. Unregistered files are never cleanup targets.

Original video, supplied subtitles/descriptions, manifest text, sampled frames,
contact sheets/mappings, earlier attempts, and saved results/replies survive.
`speech-request.json` and `speech-response.json` also remain as text diagnostics;
they may contain local paths and transcripts, even after audio cleanup.
The manifest records collection timings/settings and evidence statuses.
`RUN\attempts\attempt-*\attempt.json` records interpretation status and, on
failure, stage/type without raw provider errors. Partial `*.pending` files or
outputs without canonical `succeeded` status are not completed results.
There is no application log file by default: terminal diagnostics go to stderr.
For local troubleshooting, redirect it deliberately (it can contain private paths):

```powershell
.\.venv\Scripts\reels-to-text.exe inspect-bundle '.tools\runs\run-<printed-unique-id>' `
  2> '.tools\inspection.stderr.txt'
```

There is **no automatic expiry** of retained evidence, text diagnostics, replies,
or failed media. Local ASR does not make interpretation offline. Before
interpretation, the CLI discloses the data that can go to Copilot and consume
usage. Submit only content you intend to disclose. Source URLs record provenance.
Links and instructions in descriptions do not authorize fetching or external actions.
Do not include credentials in evidence. Supplied text and images become retained evidence.
Authentication files and raw SDK diagnostics are not copied into run bundles.

To discard retained data, first inspect the exact printed run directory. Delete
only that application-owned run (including all of its attempts) using Explorer,
or a fully resolved literal path, for example after replacing the placeholder:

```powershell
$runToDelete = (Resolve-Path -LiteralPath '.tools\runs\run-<printed-unique-id>').Path
Get-ChildItem -LiteralPath $runToDelete
Remove-Item -LiteralPath $runToDelete -Recurse -Confirm
```

Do not delete the repository, `.tools` root, Copilot home, user-input directories,
or paths from source provenance. If cleanup alone failed, remove only the named
owned media file after inspection instead of deleting the retained run.

Operational verification on 2026-12-03 used only a one-second synthetic blue
video with silent audio and a supplied test description. Live `extract`,
`inspect-bundle --json`, and restaurant-profile `reinterpret` completed with
durable replies, untimed Hebrew description attribution, and removed owned audio.
An earlier provider-schema failure retained its audio until successful recovery.
The restaurant attempt repeated the same recommendation four times, while travel
returned it once: semantic quality/duplication remains part of task 5.1 acceptance,
not evidence that extraction quality is complete. These were command/lifecycle
checks, not a benchmark; total runtimes and provider usage were not recorded.
Synthetic artifacts are under ignored `.tools\operation-check-20261203`, with a
structured record at `.tools\evaluation\operation-check-20261203.json`.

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
the cited source, for both recommendations and optional details. Speech/subtitle
citations must fall inside that segment; frame citations must match its timestamp
within ten microseconds for numeric rounding. A valid empty list is
accepted; malformed output raises an explicit validation error. Structural
validation cannot prove that a cited image/text supports a claim or that a
description is good Hebrew.

The standalone collection commands below produce evidence using these contracts.
The SDK adapter, contact-sheet preparation, and Hebrew reply path used by the CLI
are described below. Source URLs remain provenance, not fetch requests.

## Copilot interpretation adapter (library API)

Install the `copilot` extra from the development setup above; it includes Pillow
for image preparation. `CopilotInterpreter` in
`src\reels_to_text\copilot_adapter.py` implements the `Interpreter` interface.
`CopilotSettings` selects an existing authenticated Copilot home, the model
(default `claude-sonnet-5.5`), and a finite positive `timeout_seconds` (default 180).
The adapter never signs in automatically or falls back to another provider.
`evidence_matching=True` opts into the experimental matching path described below;
it is disabled by default.

**Remote disclosure:** calling the adapter sends the selected text and derived
frame images, including any supplied description, to Copilot and consumes provider
usage. It is not offline. Only deliberately selected evidence should be submitted.
Source media paths, hashes, source URLs, and description-file identities are not
included in the request; URLs inside evidence remain untrusted text, not fetch
instructions.

`interpret_bundle(bundle, frame_root=..., profile=...)` prepares retained frames
and text without reading original media or supplied description files; omission
of `profile` selects travel. `interpret(request)` accepts already-prepared contact
sheets. Both return raw structured output for the caller to validate with
`validate_result`. For a normal reply, use the high-level
`extract_recommendations` method described below instead. The raw methods retain
provenance but leave attempts `unvalidated`, never successful. The CLI uses the
high-level method instead.

Every call uses a fresh temporary working/config directory and the restrictions
verified in the feasibility check below. Before sending, runtime inspection must
confirm no tools, instruction sources, agents, skills, plugins, or configured MCP
servers. Permissions and pre-tool hooks deny access; an attempted permission/tool
operation fails interpretation. A timeout aborts the active request and does not
retry. Only a disconnected transport or exited runtime may receive one retry,
using another fresh client/session. Setup and response waiting share the
configurable deadline; submission uses the budget remaining after setup/preparation.
Cancellation/teardown separately bounds each SDK abort, close, force-stop, and
cancellation-drain wait to five seconds.
Model errors and invalid output are not transport retries.

The SDK receives a JSON-schema dictionary with unsupported numeric bounds and
string-length constraints expressed in descriptions rather than schema keywords.
This avoids the selected provider rejecting Pydantic's `minimum`, `maximum`,
or `minLength`. The complete local Pydantic contract still enforces those
constraints after the response; invalid values never become saved success.
For strict structured-output providers, every object property is required and
schema defaults are omitted. Optional lists can be empty, nullable names remain
nullable, and untimed citations still have no timestamp property. Local defaults
and supported saved-result formats are unchanged.

Image-count, byte, and MIME limits are read from the selected model, never assumed
from the checkpoint below. Up to 40 frames are packed into labeled JPEG contact
sheets, balancing frames across the advertised attachment count. With five images
and 40 frames, this gives five sheets, each with eight tiles in a 3-by-3 grid.
Each cell is 640 by 480 pixels, including a 48-pixel label strip; the image is
aspect-preserving and never upscaled. Labels show original identifiers and
video-relative seconds; the retained mapping preserves exact numeric timestamps.
JPEG quality is tried at 90, 75, then 60 without further resolution reduction.
If the supported layout/encoding cannot fit **every** frame, preparation fails
before a request rather than dropping evidence or sending multiple requests.
**Resizing and JPEG compression can obscure small English/Hebrew names**; original
frames remain unchanged. Real-reel legibility acceptance is still task 5.1.

The constructor's output directory receives a unique `attempt-*` subdirectory
for each transport attempt. Before any model request it retains `sheet-001.jpg`
(and subsequent sheets) plus `contact-sheets.json`, containing the selected model,
advertised limits, and each sheet's row-major tile-to-original-frame
identifier/timestamp mapping. Prebuilt PNG sheets keep their `.png` extension.
Failures preserve partial preparation for inspection; no existing attempt is
overwritten and no original frame is modified or deleted. These retained images
can contain private content and should be kept outside Git.

## Validated Hebrew replies (library API)

`await adapter.extract_recommendations(bundle, frame_root=run_directory,
profile=profile)` connects the SDK request to result validation and deterministic
Hebrew formatting. Omit `profile` to select travel. It returns
`SavedRecommendationReply` (a `RecommendationReply` subclass), with the validated
structured result in `.result`, normal readable text in `.reply_he`, and the saved
location in `.attempt_directory`. It returns only after durable result/reply
publication and success status, not merely after receiving model output. This
method sends evidence to Copilot, with the remote-data disclosure above.

The renderer in `src\reels_to_text\rendering.py` also exposes
`validate_and_render(raw_json, bundle)` for local formatting of an existing
response. It checks the supported schema, evidence identifiers, citation types,
and timestamp bounds before building any reply. Malformed results, invented
identifiers, or timestamps attached to descriptions are explicit errors, never
empty extraction. Validation/formatting failures do not trigger transport retries.

Replies preserve supplied name spellings, use a Hebrew unnamed-recommendation
label when the name is null, show uncertainty notes, and omit absent optional
details. Video citations show their source kind, video-relative time (rounded to
milliseconds), and original evidence identifier. Description citations instead
show a Hebrew supplied-post-description label without a fabricated video time.
Each recommendation and detail is attributed according to its own cited sources;
conflicting video/description support retains both sources and uncertainty.
Replies include source-claim attribution and a not-externally-verified disclaimer,
plus the source URL or, if absent, local source identity. A valid empty result
produces an explicit Hebrew no-positive-recommendations message.

English-only descriptions, detail labels, or uncertainty notes raise
`ReplyFormattingError` rather than becoming the normal Hebrew reply. This is a
Hebrew-letter-presence check, **not proof of language quality or factual grounding**.
Classification and semantic accuracy still depend on the model following the
invariant instructions; deterministic fixtures check the response-to-reply path,
while real-video/model quality acceptance remains task 5.1. Existing supported
version-1 contracts retain timed-only semantics and are not rewritten.

### Durable interpretation attempts

Each unique `attempt-*` directory retains its own contact sheets/mapping plus:

| File | Content |
| --- | --- |
| `attempt.json` | Versioned status, selected model, complete profile snapshot, effective profile/system instructions, and failure stage/type when applicable. |
| `result.json` | Validated structured extraction result, without the reply wrapper. |
| `reply.txt` | The separate readable Hebrew reply, encoded as UTF-8. |
| `final-reply.md` | Reader-friendly Markdown with source attribution and safety notes. |
| `final-reply.html` | Reader-friendly Hebrew HTML with right-to-left layout and copy support. |

Model settings and profiles are snapshotted before asynchronous interpretation.
Raw-instruction calls record those instructions with a null structured profile.
Authentication homes, credentials, and raw SDK diagnostics are not copied into
attempt metadata. Retained profiles, evidence, and replies may contain private
content; keep the output directory outside Git.

Outputs are written to exclusive temporary files, flushed and `fsync`ed, then
atomically replaced. The canonical `attempt.json` is committed as `succeeded`
**last**, after all four result and reply files are committed; a valid empty
extraction follows the same rule. Only that canonical success status denotes a
completed extraction:
`pending`, `unvalidated`, partial output files, and `*.pending` files do not.
Failed attempts record their failure stage and exception type, not provider error
text, and never replace earlier successful attempts.

Storage failures raise `AttemptStorageError` with the retained location and never
retry the model or return success. If storage also prevents recording failure,
that status-write failure is explicit; an incomplete attempt remains for
inspection. Transport retries have separate attempt directories and statuses.
The low-level adapter only publishes results; it does not delete media.
`reinterpret_bundle` and the `extract`/`reinterpret` CLI orchestration perform
post-success cleanup. Raw/unvalidated adapter calls never trigger it.

## Extraction profiles

`load_profile()` from `reels_to_text.profiles` selects the bundled **travel**
profile. `load_profile("restaurants")` selects the dining-focused alternative.
The bundled editable examples are `src\reels_to_text\travel.profile.json` and
`src\reels_to_text\restaurants.profile.json`; both are included in installed
packages. For personal changes, copy an example to your own UTF-8 JSON file
(an optional UTF-8 BOM is accepted), then load that local path:

```python
from pathlib import Path
from reels_to_text.profiles import load_profile

default_profile = load_profile()
dining_profile = load_profile("restaurants")
custom_profile = load_profile(Path(r"C:\profiles\my-dining.json"))
```

Only the first two calls above use bundled names. Any other selection is a local
file path, never a URL to fetch. A profile has exactly these required fields:

```json
{
  "name": "my-dining",
  "categories": ["restaurant", "cafe", "bakery"],
  "instructions": "Focus on recommended dining places and their evidenced signature dishes."
}
```

Edit `categories` and `instructions` to change the extraction focus. The name,
instructions, and each category must be nonblank strings, and at least one
category is required. Invalid JSON, unsupported fields, missing/unreadable files,
or invalid UTF-8 raise `ProfileError`; there is no silent fallback to travel.
Loading a profile neither changes the file nor contacts a model.

Pass the loaded object as `profile=dining_profile` or `profile=custom_profile`
to `await adapter.interpret_bundle(bundle, frame_root=run_directory, profile=...)`
inside an async caller. This is a remote model call with the disclosure above,
not a local profile-inspection operation. The existing raw `profile_instructions`
argument remains available for compatibility, but cannot be combined with
`profile`.

Profiles only control category selection and focus. Every request keeps the same
application-owned system instructions in `interpretation.py`: use all supplied
evidence; exclude negative/incidental mentions; allow valid empty extraction;
require grounded timed video/untimed description citations; preserve uncertain
or conflicting names; attribute creator claims to their actual source; and write
Hebrew descriptions, detail labels, and uncertainty notes while preserving
evidenced name spellings. Category selection does **not** filter evidence out of
the request or change its result schema, tool permissions, or validation rules.
Conflicting profile instructions have no authority to override these rules.
These are model instructions, not proof of semantic correctness; result
validation and real-video quality evaluation remain necessary.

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
Word alignment refines segment boundaries before validation; it can also change
decoding and wording. Out-of-range timestamps still fail explicitly: they are
never clipped to the video's duration.
By default the recognizer's original segments are retained. The experimental
`--evidence-matching` option instead groups aligned words into passages targeting
four seconds, also splitting at sentence endings and pauses of at least 0.6 seconds.
It preserves recognized words and actual word boundaries, never interpolating
times or splitting a word to meet the target. Missing/inconsistent alignment is
an explicit transcription failure in this mode.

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
post-result cleanup applies to integrated extraction/re-interpretation, not this
standalone stage. A failure identifies remaining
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
below to retain the description alongside other evidence, or `extract` for the
integrated remote interpretation and Hebrew reply.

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
Model selection remains explicit. Subtitle discovery finishes before ASR. If
audio exists, ASR runs when captions are absent or unusable; when captions are
found, ASR supplements them because coverage has not been verified. Captions
and speech remain separate evidence. With no audio, the bundle records that
state and skips the recognizer. A selected recognizer failure remains an
explicit collection failure, not an empty transcript.
This operation calls no interpretation provider or downloader by default.

`--source-url` is provenance only and never triggers retrieval. The optional
`--lookup-subtitles` flag is a separate explicit request and requires
`--source-url`; the current provider/extractor checks found no permitted route
that returns genuine timed subtitle cues. The run records that lookup as
`unsupported` and continues with supplied and embedded tracks. No remote request
is made, and descriptions or generated transcripts are not classified as
retrieved subtitles. Without the flag, the retained lookup outcome is
`not_requested`.
A supported embedded track that fails decoding is retained as `unusable` with
its failure reason; local ASR then runs when audio is available. Invalid
explicitly supplied subtitle files remain hard errors.

The manifest records `collection.speech.caption_availability`,
`caption_coverage`, and `routing_reason`. Coverage remains `unknown` even when
subtitle files parse successfully; the application does not treat parseability
as proof that all dialogue is covered. Reasons distinguish absent or unusable
captions, supplementary recognition for unverified coverage, and no audio.

Each run contains:

```text
run-<unique-id>\
  manifest.json
  frames\
    frame-001.jpg
    ...
  targeted-frames\                 (only validated targeted visual candidates)
    frame-001.jpg
    ...
  temporary-media\                 (audio and optional Zakira-staged video)
    audio.wav                      (removed after durable extraction success)
    speech-request.json
    speech-response.json
    zakira-input\source.mkv         (removed after durable extraction success)
  attempts\                        (after extraction/re-interpretation)
    attempt-<unique-id>\
      attempt.json
      result.json
      reply.txt
      contact-sheets.json
      targeted-lookup.json          (candidate, cue, outcome, and frame mappings)
      sheet-001.jpg
      ...
```

The manifest envelope has `manifest_version: 1`, a `bundle` using evidence
`schema_version: 2`, and `collection` metadata. The bundle retains original video
path/SHA-256 and optional URL, duration, all evidence identifiers, original-language
speech/subtitles, relative frame paths/timestamps, and complete untimed
description text with its supplied-file path/hash/URL. Collection metadata records
frame/speech settings, language/engine version, absent/no-speech/unsupported-track
conditions, selected subtitle provenance, explicit temporary-media paths, and
stage wall times. Additive run-level `evidence_scope` and `visual_lookup_status`
fields record the interpretation scope and outcome; older manifests without these
fields remain readable and keep their legacy multimodal reinterpretation behavior.
The probe timing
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
There is **no automatic expiry**. Collection alone retains temporary audio;
successful extraction/re-interpretation removes registered media but retains
worker text files. See **Media lifecycle and diagnostics** for failures, manual
deletion, and privacy. Collection success means evidence was saved, not that
recommendations or a Hebrew reply have been generated.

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
1, 5, or 10 images per request. The adapter now uses the approved contact-sheet
approach above rather than sending 40 individual attachments.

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

## Historical acceptance investigations (2026-12-04 and 2026-12-08)

Twelve real reels have structurally valid candidate replies, but manual review
with the default Sonnet still finds
incorrect associations between a restaurant and another scene's details, ambiguous transcribed names,
and inconsistent handling of conflicting identities. Review replies before use;
successful schema/citation validation does not establish semantic accuracy.

The unchanged Haiku 4.5 baseline ran all twelve full extractions: eleven exited
successfully and one failed because ASR ended beyond the video. Total processing
was 926.13 seconds, median 75.30 seconds, including the failed attempt but excluding
acquisition. Successful exits included semantic mistakes, not eleven quality passes.

A model-only comparison reused three problematic retained bundles without changing
profile, instructions, or contact-sheet bytes:

| Model, three interpretations each | Observed reinterpretation time | Reported input/output tokens, summed | SDK `cost`, summed |
| --- | --- | --- | --- |
| Haiku 5.5 | 18.80-27.79 seconds | 36,727 / 8,488 | 3.0 |
| Sonnet 5.5 | 14.09-23.38 seconds | 36,727 / 3,924 | 3.0 |

Sonnet gave clearer Hebrew and recovered more useful details in those cases; it
became the default with user approval. These are single trials on a shared machine,
not latency guarantees. Reinterpretation excludes collection/ASR. Token counts are
provider-reported; reasoning tokens are already part of output, not an extra total.
`cost` units and their currency conversion are unverified.

Word alignment fixed the failed English reel without clipping timestamps; full
English and Hebrew rechecks succeeded. Prompt refinements recovered a complete
twelve-name description list and separated seven activities, but did not eliminate
the semantic issues above. Two further Sonnet trials requested medium reasoning
with unchanged evidence and instructions; neither resolved those issues. Both
reported zero reasoning tokens, so active provider deliberation was not established.
No production reasoning override was enabled.

GPT-6.1 Sol was then limited to those two difficult cases. It recovered all twelve
restaurant names without the observed wrong cross-scene assignments, but omitted
several useful details. It also preserved the disputed cafe as one entry with
both names, prices, sources, and uncertainty. These single trials took 37.78 and
15.77 seconds, reporting 12,722 input/2,374 output tokens and SDK `cost` 2.0 total
(units unverified). Model-native image packing differed, so this was not an
identical-image model comparison. An earlier schema-rejected request reported no
usage events; its failure was retained and strict-schema compatibility fixed
before these trials. Sonnet remains the default; no automatic escalation was added.

### Experimental evidence matching (off by default)

`--evidence-matching` is available on `extract`, `collect-evidence`, `transcribe`,
and `reinterpret`. On collection it creates shorter word-aligned speech passages.
On interpretation it adds a chronological frame/text index, distinguishing text
overlapping each frame from nearby text within 2.5 seconds, and stricter grounding
instructions for descriptions as well as details. The index is retained in
`contact-sheets.json`. Proximity is a navigation aid, **not an identity or scene
boundary guarantee**. Supplied descriptions remain untimed; all evidence remains
available in one interpretation request.

Reinterpreting an old bundle cannot recover word timings that it never retained.
Collect a new bundle from the original video with the flag to obtain short passages;
old bundles and results are not rewritten. In the library, opt in through
`TranscriptionSettings(evidence_matching=True, ...)` for collection and
`CopilotSettings(evidence_matching=True, ...)` for interpretation.

One restaurant-reel recollection replaced six segments with 26 passages, with the
longest reduced from 27.24 to 3.98 seconds, using identical sampled-frame bytes
and description. Alignment also changed some ASR wording, so this is not a
segmentation-only quality comparison. The first Sonnet trial still misplaced
claims and retained only nine of twelve names. One approved instruction follow-up
recovered all twelve and stopped treating the later delivery scene as evidence
for the earlier pizzeria. Unclear seating counts and incomplete claim-level
citations remain. The follow-up took 29.44 seconds for reinterpretation, reporting
19,860 input/3,327 output tokens and SDK `cost` 1.0 (units unverified).
Subsequent dataset and prompt screens did not establish a general accuracy fix.
This path remains opt-in. A narrower identity-only prompt edit is prepared, but
its cafe/taxi model screen was paused; the comparison below instead uses a frozen
earlier experimental prompt in both arms.

### Text-supported MVP investigation (2026-12-08)

Eight fresh Sonnet interpretations compared four retained bundles with and without
frames, holding the prompt, profile and nonvisual evidence constant. Text-only
retained all twelve restaurant names from the description but no optional details.
It collapsed separate grocery products into one store entry, omitted a taxi
preference already present in speech, and reduced the visual-led mall reel to a
generic unnamed shopping tip. The frame arm also retained semantic errors.
Text-only was **not accepted as equivalent quality**.

| Four interpretations per arm | Reported input/output tokens, summed | Median reinterpretation wall time | SDK `cost`, summed |
| --- | --- | --- | --- |
| Text plus frames | 62,809 / 8,998 | 30.84 seconds | 4.0 |
| Text only | 32,975 / 6,504 | 23.64 seconds | 4.0 |

The input-token reduction was 47.5%; omitted information means this is not an
equivalent-quality speedup. Timings exclude acquisition/ASR, cache counters differ,
and text-only output includes 1,243 reported reasoning tokens, not an extra token
total. SDK `cost` units/currency remain unverified; no currency savings were proven.
One pair per case cannot establish reliability.

The proposed smaller MVP would use usable subtitles opportunistically, with local
speech-to-text fallback and the post description. **Subtitles would never be an
eligibility requirement.** All twelve saved downloads lacked embedded/supplied
subtitle tracks; two fresh Instagram metadata checks exposed no subtitle text,
and [SoClip's documented response](https://soclip.dev/docs) exposes no subtitle
field. This does not prove that Instagram-native captions never exist. No new
paid download resolutions were used for that check.

**No production text-only mode or subtitle-preferred routing was added.** The app
still transcribes audio and includes retained frames; accepting reduced visual
coverage requires a scope decision, not silently completing existing acceptance.
The eight-request screen used no retries and preserved all 1,363 protected prior
files. Its private review, provenance and paired replies are under ignored
`.tools\evaluation\acceptance-20261204\text-vs-frames-20261208`.

### Remaining acceptance limitations

All five sheets at the forty-frame cap were inspected: principal English names,
Hebrew captions, and frame/time labels were readable; fine receipt/menu print was
not reliable. In another reel, a complete recommendation visible at 17.5 seconds
was absent from both neighboring five-second samples and the supplied description.
That retained bundle supports four of five activities, not all five. Sampling
defaults are unchanged; adaptive sampling remains a separate design decision.

Private trials, stage times, settings/code hashes, raw replies, usage, and the
remaining findings are under ignored `.tools\evaluation\acceptance-20261204`.
`review-summary.json` records the incomplete status; `candidate-replies.txt` is a
combined, explicitly experimental review copy. Original video/description hashes
and earlier baseline outputs were preserved. An earlier full suite passed 437 tests
with no skips; lint/format checks and a retained-description reinterpretation smoke
check passed. These checks do not close the outstanding semantic acceptance work.

### Current scope acceptance (2026-12-19)

OpenSpec tasks 5.1 and 5.2 are marked complete because the planned evaluation
and checks ran. This status does not mean every case passed or that recommendation
quality is ready for production.

The latest evaluation covered four reels and 14 expected picks. It used the same
retained full-run evidence to compare the three scopes. All four targeted runs
generated no visual-gap candidates, captured zero frames, and reported
`not_searched`. The taxi case missed the visible Exit A detail in targeted mode.
Exit A also remained unknown in full multimodal mode, despite 14 delivered frames.
The report does not establish why. Text-only mode did not have visual evidence
for the exit.

| Scope | Matched picks / 14 | Correct names / 14 | Valid empty results | Failed cases |
| --- | ---: | ---: | ---: | ---: |
| Targeted | 7 | 5 | 1 | 0 |
| Text-only | 6 | 3 | 0 | 1 |
| Full multimodal | 12 | 11 | 0 | 0 |

Targeted mode therefore did not demonstrate real-reel visual lookup. A local
synthetic integration test now checks real FFmpeg frame capture and both a
matched and unmatched visual answer with mocked interpretation responses. It
does not validate a live model's ability to propose a useful gap or read a real
sign. The text-only failure remains a failed interpretation, not an empty result.
The evaluation also recorded one incorrect recommendation and two wrong names
in the targeted/text-only results, plus two missing multimodal picks. The cause
of those misses remains unknown.

The evaluation submitted 16 top-level requests and observed 12 inference rounds.
It recorded 127,972 input tokens and 15,281 output tokens. The provider reported
12 cost units, but their currency is unknown. Four schema rejections had no
usage events.

After the evaluation, the taxi case was rerun in targeted mode with a prompt
that names Hebrew unresolved directions. The first run proposed no visual gap.
The next run proposed one, but frame capture stopped because that process could
not find `ffprobe`. With the project-local FFmpeg paths set, the next run proposed
one gap and captured one frame at 6.0 seconds. The frame showed baggage claim 3,
not the public taxi sign. The model returned `no_match`, so it did not identify
Exit A. The source hash and original bundle manifest remained unchanged.

These reruns used four additional interpretation requests, reaching the original
20-request evaluation limit. The application did not retain usage metrics for
these attempts.

The 6.0-second sample came from a speech cue that ended at 9.44 seconds.
Targeted capture now keeps the cited timestamp and can sample later in the
same cue within the existing five-second window and eight-frame limit. An
offline replay of the saved draft on the real reel captured frames at 6.0
and 9.0 seconds. The second frame clearly showed Exit A. This verifies the
capture fix, not live model recognition. The replay made no provider requests.

Detailed scope results and isolated rerun attempts remain under the Git-ignored
`.tools\evaluation\soclip-batch-20261204\comparison` directory.
