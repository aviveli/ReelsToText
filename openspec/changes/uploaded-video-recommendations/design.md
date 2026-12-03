# Design

## Context

See `proposal.md` for motivation and change scope. Inspection found only `.agents` skills and OpenSpec scaffolding, with no application, tests, dependency manifest, or existing data model. This is a greenfield local Windows application.

Design is necessary because the slice introduces media processing, local model execution, a remote multimodal boundary, and a retained evidence/result format. The two capability deltas define behavior; choices below are lightweight implementation defaults, not claims that hardware or provider compatibility has been validated.

## Goals / Non-Goals

**Goals:**
- Separate deterministic orchestration from probabilistic recognition and interpretation.
- Make stages independently testable and failures diagnosable.
- Preserve enough provenance to inspect and reinterpret results without retaining original media.
- Establish reusable boundaries for later Telegram intake and trip persistence.

**Non-Goals:**
- Framework-driven agents, external research, automatic business verification, or autonomous tool execution.
- A job server, trip database, downloader, or provider-independent plugin ecosystem in this slice.
- Guaranteed identification of every brief visual name or perfect multilingual transcription.

## Decisions

### 1. A Python package with a local CLI

Use a small package with intake/probing, evidence extraction, interpretation, validation, and rendering modules. The CLI accepts a video path, optional supported subtitle path, optional `--description-file PATH`, optional source URL, output directory, and extraction profile. A second operation reinterprets an existing evidence bundle.

Use Python package metadata, an isolated environment, pytest, and a small existing-style formatter/linter configuration introduced with the application. There is no existing project tooling to preserve. Prefer these minimal boundaries to a web service or agent framework, since phone integration is a later change.

### 2. Explicit sequential stages

```text
Probe input --> Prepare run workspace --> Extract evidence
                                                |
                                                v
                                      Persist evidence bundle
                                                |
                                                v
                                   Interpret --> Validate result
                                                     |
                                                     v
                                      Persist result + Hebrew reply
                                                     |
                                                     v
                                           Clean temporary media
```

Probe duration before model calls; accept 0 < duration <= 180 seconds without truncation. Invoke FFmpeg/ffprobe without shell interpolation, using checked exit codes and bounded subprocess execution. Execute one video per CLI invocation initially.

Use explicit failed-stage reports, not broad exception swallowing. Proposed defaults: 120 seconds per media subprocess, 20 minutes for local transcription, and three minutes per interpretation call; expose these as configuration rather than promising interactive speed. Permit at most one retry for transient interpretation transport failures, not invalid structured results. Do not silently drop an audio-bearing transcription failure.

### 3. Local multilingual transcription and independent visual sampling

Use `faster-whisper` as the local inference engine, with configurable model selection and language settings. Start with CPU-compatible quantization; use GPU acceleration only when available and working. The engine and model are separate choices: ivrit.ai provides Hebrew-specialized weights compatible with `faster-whisper`.

Evaluate a general multilingual Whisper model for English and `ivrit-ai/whisper-large-v3-turbo-ct2` for mostly Hebrew audio from the outset. Compare both on mixed Hebrew/English reels, especially English place names within Hebrew speech. Judge place-name accuracy, missing speech, timestamp quality, and runtime on the actual computer before choosing defaults; do not assume the Hebrew-specialized model is best for every input.

The [ivrit.ai model card](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo) warns that language detection degraded during fine-tuning and recommends explicitly setting Hebrew. Use `language="he"` when evaluating its [faster-whisper-compatible model](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ct2) on mostly Hebrew audio; do not rely on that model for automatic language routing. Do not use an English-only model or force English for Hebrew/mixed inputs. Model size and final language-selection defaults remain adjustable based on the comparison.

FFmpeg produces application-owned temporary audio only when an audio stream exists. Preserve timestamped original-language segments; no audio/no recognized speech is a valid evidence condition.

Collect supported text subtitle tracks and explicit SRT/WebVTT input separately. Start with the first supported embedded text track, record which was used, and report unsupported or failed supplied-track parsing explicitly. Do not infer track availability from visible captions. Still run local transcription when audio exists in this first slice: a subtitle-only optimization would need evidence-quality rules that do not yet exist.

Sample frames approximately every five seconds, covering the beginning and end under a maximum of 40 frames. Store actual video-relative timestamps and resized images. Sampling is independent of speech activity. Dedicated OCR and adaptive sampling are deferred; the multimodal model reads sampled images directly. Uniform sampling is simpler to debug but can miss fleeting names, which must be disclosed.

Accept a supplied post/reel description as a separate optional UTF-8 text file, with an optional UTF-8 BOM and a maximum input size of 64 KiB. Omission is valid absent evidence. An explicitly supplied unreadable, invalid-encoding, empty/whitespace-only, or oversized file produces a description-stage error before interpretation; do not silently truncate or ignore it. Keep the text separate from speech and subtitle cues: it has no video-relative timestamp. Record the supplied file's path and SHA-256 identity plus the optional source URL. Association with the video is user-supplied, not independently verified; neither that URL nor links inside the description are fetched by the application.

### 4. Versioned local evidence and results, not trip persistence

Each run gets its own directory, separate from the user input. A versioned manifest contains source path/identity, optional URL, duration, evidence identifiers, transcript/subtitle segments, frame paths and timestamps, supplied description text and provenance when present, collection settings, and stage status. The retained text must be sufficient for re-interpretation without the supplied description file.

Introduce version-2 evidence/result contracts for a distinct post-description evidence kind and timed versus untimed citations. Speech, subtitle, and frame citations require valid video-relative timestamps. Description citations identify the retained description without a video timestamp; assigning a numeric timestamp to one is invalid, as is omitting a required timed citation's timestamp. Preserve support for reading valid version-1 bundles/results with their original timed-only semantics; reject unknown versions and do not rewrite saved files as a side effect of reading them.

Each interpretation attempt saves validated structured results and a UTF-8 Hebrew text reply separately, recording the model and extraction-profile snapshot. Results contain nullable names, concise descriptions, optional evidenced details, uncertainty notes, and references to evidence identifiers. Recommendations may be supported only by the supplied description. Reinterpretation uses retained descriptions alongside other evidence and creates a new attempt without replacing a prior success.

Write complete outputs through temporary files and atomic replacement, and mark an attempt successful only after both result and reply are durable. Keep failed status and diagnostic information distinct from successful results. A local bundle is not a saved trip list; SQLite belongs to the later collection change.

### 5. A narrow multimodal boundary, with Copilot SDK evaluated first

Send the transcript, subtitle cues, selected frames, and supplied post description when present in one evidence-grounded interpretation request. Label each evidence source with its identifier and provenance type; include video timestamps only for timed evidence, not the description. Use a configurable travel profile, with a restaurant-focused example. Keep invariant instructions for classification, uncertainty, claim attribution, evidence grounding, and Hebrew descriptions outside category customization.

Deliver all selected frames through labeled contact sheets alongside the text in that single request. Each tile must show its original frame evidence identifier and actual video-relative timestamp. Retain the original sampled frames unchanged, and save each interpretation attempt's contact sheets and tile-to-frame mapping for inspection. Result evidence references continue to identify original frames, not newly invented sheet-level evidence.

Generate sheets within the selected model's advertised image-count and per-image byte limits, including bundles at the 40-frame sampling cap. If all selected frames cannot fit within those limits, report an explicit interpretation-preparation error before a model request; do not silently omit frames or split interpretation into multiple requests. Contact-sheet layout and encoding are implementation details, but reduced small-text readability must be disclosed and evaluated on English/Hebrew names at maximum density.

Copilot SDK is the first candidate, not a verified dependency commitment. Before coupling the application to it, check supported Python/runtime versions, account authentication, available vision models, image payload limits, structured response behavior, and observed usage on a representative bundle. Use a fresh isolated session per attempt, disable inherited agents/skills/MCP tools and built-in tool access, and deny tool permissions. Do not copy permissive SDK examples.

The provider must receive only the intended evidence, not project files, credentials, or unrelated local context. Treat all video text, supplied descriptions, and profile content as data/instructions bounded by the invariant contract; content in a reel or description must not grant permissions, trigger external actions, or cause linked pages to be fetched. Preserve conflicts between description and video evidence rather than treating either as automatically authoritative.

Prefer this narrow SDK adapter over shelling out to interactive CLI sessions. A direct multimodal API remains an alternative if the SDK feasibility check fails, but switching to separate billing requires approval; report the blocker rather than implementing a success-shaped fallback.

### 6. Validate contracts; evaluate meaning separately

Use a typed result schema and validate referenced identifiers, citation kind against the referenced evidence, finite timestamps within video bounds for timed references, nonempty evidence for each recommendation, and optional-field shape. Untimed description citations must not acquire fabricated video timestamps, and timed evidence must not evade timestamp validation. Do not let malformed output become an empty list.

Schema checks cannot prove that a frame actually supports a name or that Hebrew descriptions are accurate. Evaluate real English/Hebrew reels manually against expected recommendations, negative/incidental mentions, silent text, ambiguity, absent details, description-only recommendations, and conflicts between video and description. Keep model-dependent evaluation separate from fast deterministic tests.

Render concise Hebrew text with source-spelled names, supporting video timestamps where applicable, uncertainty notes, attributed creator claims, and source identity. Label support from the supplied post description in Hebrew rather than inventing a video timestamp such as `00:00`. Attribute description content to the supplied description, not verified live-post content or current business facts. Persist structured data separately; no raw JSON as the normal reply.

#### Experiment measurement and comparisons

Collect raw per-run measurements as experiments are performed, retaining durable structured local records under ignored `.tools\evaluation`. Keep private media, transcripts, and descriptions out of Git. Record the scope and boundaries of each measurement: a stage-only experiment is not an end-to-end processing measurement. Existing records may be reused where their measurement scope is known; unrecorded values remain unknown rather than being reconstructed or reported as zero.

| Measurement | What to retain |
| --- | --- |
| Video duration | Each clip's length in seconds, recorded with every run and shown alongside its results in comparison tables. |
| Total processing time | Wall-clock seconds per run, with explicit start/end boundaries; end-to-end time when the full flow is exercised. |
| Stage timings | Wall-clock seconds for each exercised stage, such as probing, audio preparation, transcription, subtitle collection, frame/contact-sheet preparation, and interpretation. |
| Provider usage | Available provider-reported input, output, and cached-token counters, request/model identifiers, and usage/credit/cost values with their reported units. |
| Extraction quality | Expected recommendations/details found or missed, incorrect names, unsupported claims, and any unassessed quality dimensions. |
| Experiment conditions | Experiment ID/date, clip identity, available evidence, baseline/candidate strategy, code/model versions, settings, hardware/thread budget, loading/cache conditions, trial count, retries, and failures. |

Prefer paired baseline/candidate comparisons on the same videos, controlling settings other than the strategy being evaluated. Record setup/model downloads separately from processing, distinguish fresh model loading from warm inference, and retain individual trials. Repeat runs where feasible; report medians and variation once enough trials exist, keeping different loading/cache conditions separate.

Report absolute time and token changes, with percentage changes where meaningful, alongside video durations, sample sizes, and observed quality differences. Quality is a guardrail: faster processing caused by missed information is not equivalent-quality improvement. Per-video-minute figures are optional secondary summaries, not a required unit or a prediction of linear scaling; startup overhead can disproportionately affect short clips.

Keep local transcription time distinct from interpretation usage. Reusing subtitle text may save transcription time without changing provider tokens if the interpretation input remains equivalent. Mark unavailable counters explicitly, do not invent image/text token splits or infer currency from unspecified usage units, and claim savings only for measured comparable work.

### 7. Data ownership and cleanup

The user's input video, supplied subtitle file, and supplied description file are never cleanup targets. Temporary audio and any copied video live in the application-owned run workspace. After durable successful output, remove only those explicit temporary paths; retain selected frames and text evidence, including descriptions. A validated empty extraction follows the same cleanup policy.

If a run fails, report the failed stage and remaining temporary-data location for deliberate inspection/deletion. If cleanup fails after success, report extraction success and cleanup failure separately. Retained evidence has no automatic expiry in this slice; document manual deletion and the fact that transcripts/frames can contain personal content.

Local speech recognition does not make the entire pipeline offline: interpretation sends selected frames and text, including supplied descriptions, to Copilot. Explain this boundary before the first interpretation call. Use normal credential storage and never place tokens in bundles or logs.

## Risks / Trade-offs

- Local CPU transcription may be slow or inaccurate for Hebrew --> Benchmark representative short clips; adjust the local multilingual model before proposing a paid alternative.
- SDK access, runtime compatibility, or image limits may block interpretation --> Run a bounded feasibility check first and stop explicitly if unsupported.
- Uniform sampling may miss brief names --> Evaluate silent/text-led reels and report coverage limits; do not claim exhaustive extraction.
- Contact-sheet resizing may obscure small names --> Preserve original frames, label every tile, and evaluate English/Hebrew legibility at maximum density; flag uncertainty rather than invent unreadable names.
- Model output may be plausible but unsupported --> Require evidence references and manual real-video acceptance, not schema-only confidence.
- Local bundles grow and may contain sensitive content --> Delete temporary media after success, disclose retained content, and document manual bundle deletion.
- RTL/LTR names and descriptions may render awkwardly --> Use UTF-8 and inspect actual Hebrew output in the local terminal/text file.
- Provider usage is uncertain --> Record available usage metrics; keep frame and retry caps, and do not interpret an allowance as guaranteed free execution.

## Migration Plan

The implemented foundation already defines version-1 contracts. Extend the slice with version-2 description evidence and citation contracts while retaining read support for valid version-1 bundles/results through explicit version handling. Verify compatibility and rejection of unsupported versions without altering saved files. Deliver the local slice behind an explicit CLI invocation, with isolated dependencies and a versioned bundle format. Rollback means stopping use of the new CLI; leave user-owned media, supplied descriptions, and prior bundles untouched.

Follow-on changes introduce Telegram uploads with file-limit checks, saved trip lists and text export, then Instagram acquisition/fallback. Evaluate cloud hosting only after the local tool is useful.

## Open Questions

- Which multilingual model size provides acceptable local latency and Hebrew accuracy on the actual computer?
- Which available vision model performs best on the evaluation bundles within acceptable observed usage?

These tune the chosen boundaries and do not authorize a paid provider or expand the slice.

### Future discussion: hybrid frame sampling

Keep the five-second/40-frame baseline for the current slice. Revisit adaptive selection once transcription and the initial end-to-end flow are available, using real-reel quality evaluation to identify information missed between samples. This is an open follow-up, not an approved architecture decision or a new acceptance requirement.

- Consider combining uniform timeline coverage with candidates around meaningful transcript timestamps, such as place/product mentions or location cues. Account for visuals appearing before or after the spoken reference.
- Transcript cues alone cannot find silently displayed maps or names. Consider scene/text-change signals while preserving first/last-frame and silent-section coverage.
- Deduplicate near-identical images and rank candidates within an explicit budget. A typical three-minute video already yields about 37 frames, leaving only three slots under the current cap. Rebalancing baseline/adaptive slots versus raising the cap remains undecided.
- Compare recovered information, runtime, retained image volume, contact-sheet legibility, and observed model usage against the baseline. Frame count alone does not determine interpretation cost.
- These comparisons require an available original video; retained bundles cannot recover unsampled frames. Do not change the existing cleanup policy.

Present the sampling strategy and budget tradeoffs to the user for a decision before implementing an adaptive approach.

### Future discussion: avoid duplicate speech/caption work

Explore saving effort when captions faithfully reproduce speech, especially when an embedded or supplied text-and-timestamp track exists. This is a deferred discussion, not an approved optimization; the current slice still transcribes audio and collects subtitles separately.

- Consider reusing reliable subtitle text/timestamps to reduce transcription or repeated visual caption reading. Define checks for completeness, language, alignment, and omitted speech; translated or shortened captions are not equivalent to the original speech.
- A short speech sample can suggest agreement, not prove a whole-video match. Comparing against a full transcript has already incurred transcription cost; distinguish first-pass savings from downstream deduplication and reuse.
- Without a text track, explore caption-change detection and selective visual recognition, retaining reusable text and approximate display times. Burned-in captions cannot become text without initial image analysis; speech alone does not establish their exact wording or display timing.
- Preserve provenance, citation identifiers, conflicts, and visual coverage for maps/signs or other extra information. Measure missed details, name accuracy, CPU/runtime, and interpretation usage against the baseline. Agree on quality rules and tradeoffs with the user before implementation.

### Future extension: private Telegram interface

Make Telegram the next user-interface milestone after the local extraction flow is proven. This is a separate follow-on change, not an acceptance requirement for the current CLI slice, and does not depend on Instagram carousel or Facebook post support.

- Provide a private bot for sending videos or links from a phone and receiving concise, readable Hebrew recommendations rather than raw JSON.
- Run the backend locally first; consider cloud deployment only after the local tool works well. Telegram exchanges messages with the application, not runs the extraction pipeline itself.
- Start with uploaded videos, then add best-effort Instagram link acquisition with a clear video-upload fallback. A shared link does not guarantee access to the underlying video; never present thumbnail-only processing as full-video extraction.
- Check Telegram file limits when designing uploads, restrict bot access to the authorized user, and keep bot credentials out of evidence bundles and ordinary logs.
- Add saved trip/destination lists and offline-readable text export in subsequent changes without delaying the first working Telegram extraction flow.

### Future extension: Instagram carousels and Facebook posts

Extend recommendation extraction beyond videos in a separate follow-on change. This is a future direction, not an approved acquisition/authentication architecture or an acceptance requirement for the current local-video slice.

- Support Instagram image-carousel posts: combine the post caption with text and visual details across all slides, preserving slide order and the context of recommendations spanning multiple pictures.
- Support Facebook recommendations from post text and attached pictures, including posts whose recommendation details appear only as text inside images.
- Preserve separate provenance for post text and each slide/image. Cite stable slide/image identifiers rather than inventing video timestamps. Reuse evidence grounding, uncertainty handling, Hebrew output, and retained-evidence/reinterpretation principles; define any new evidence contracts in the follow-on change.
- Some Facebook posts may be in private groups and require user login plus existing group access. Evaluate supported, platform-permitted authenticated access without bypassing restrictions. Keep credentials and session tokens out of retained bundles, logs, and model inputs.
- Disclose remote processing of private-group text/images and obtain explicit consent before sending that content to an interpretation provider.
- Decide acquisition and authentication details with the user before implementation, including evaluation of a manual text/image upload fallback when direct access is unavailable.
