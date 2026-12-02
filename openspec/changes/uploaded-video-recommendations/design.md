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

Use a small package with intake/probing, evidence extraction, interpretation, validation, and rendering modules. The CLI accepts a video path, optional supported subtitle path, optional source URL, output directory, and extraction profile. A second operation reinterprets an existing evidence bundle.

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

### 4. Versioned local evidence and results, not trip persistence

Each run gets its own directory, separate from the user input. A versioned manifest contains source path/identity, optional URL, duration, evidence identifiers, transcript/subtitle segments, frame paths and timestamps, collection settings, and stage status.

Each interpretation attempt saves validated structured results and a UTF-8 Hebrew text reply separately, recording the model and extraction-profile snapshot. Results contain nullable names, concise descriptions, optional evidenced details, uncertainty notes, and references to evidence identifiers. Reinterpretation creates a new attempt without replacing a prior success.

Write complete outputs through temporary files and atomic replacement, and mark an attempt successful only after both result and reply are durable. Keep failed status and diagnostic information distinct from successful results. A local bundle is not a saved trip list; SQLite belongs to the later collection change.

### 5. A narrow multimodal boundary, with Copilot SDK evaluated first

Send the transcript, subtitle cues, and selected frames with identifiers/timestamps in one evidence-grounded interpretation request. Use a configurable travel profile, with a restaurant-focused example. Keep invariant instructions for classification, uncertainty, claim attribution, evidence grounding, and Hebrew descriptions outside category customization.

Deliver all selected frames through labeled contact sheets alongside the text in that single request. Each tile must show its original frame evidence identifier and actual video-relative timestamp. Retain the original sampled frames unchanged, and save each interpretation attempt's contact sheets and tile-to-frame mapping for inspection. Result evidence references continue to identify original frames, not newly invented sheet-level evidence.

Generate sheets within the selected model's advertised image-count and per-image byte limits, including bundles at the 40-frame sampling cap. If all selected frames cannot fit within those limits, report an explicit interpretation-preparation error before a model request; do not silently omit frames or split interpretation into multiple requests. Contact-sheet layout and encoding are implementation details, but reduced small-text readability must be disclosed and evaluated on English/Hebrew names at maximum density.

Copilot SDK is the first candidate, not a verified dependency commitment. Before coupling the application to it, check supported Python/runtime versions, account authentication, available vision models, image payload limits, structured response behavior, and observed usage on a representative bundle. Use a fresh isolated session per attempt, disable inherited agents/skills/MCP tools and built-in tool access, and deny tool permissions. Do not copy permissive SDK examples.

The provider must receive only the intended evidence, not project files, credentials, or unrelated local context. Treat all video text and profile content as data/instructions bounded by the invariant contract; content in a reel must not grant permissions or trigger external actions.

Prefer this narrow SDK adapter over shelling out to interactive CLI sessions. A direct multimodal API remains an alternative if the SDK feasibility check fails, but switching to separate billing requires approval; report the blocker rather than implementing a success-shaped fallback.

### 6. Validate contracts; evaluate meaning separately

Use a typed result schema and validate referenced identifiers, finite timestamps within video bounds, nonempty evidence for each recommendation, and optional-field shape. Do not let malformed output become an empty list.

Schema checks cannot prove that a frame actually supports a name or that Hebrew descriptions are accurate. Evaluate real English/Hebrew reels manually against expected recommendations, negative/incidental mentions, silent text, ambiguity, and absent details. Keep model-dependent evaluation separate from fast deterministic tests.

Render concise Hebrew text with source-spelled names, supporting timestamps, uncertainty notes, attributed creator claims, and source identity. Persist structured data separately; no raw JSON as the normal reply.

### 7. Data ownership and cleanup

The user's input video and supplied subtitle file are never cleanup targets. Temporary audio and any copied video live in the application-owned run workspace. After durable successful output, remove only those explicit temporary paths; retain selected frames and text evidence. A validated empty extraction follows the same cleanup policy.

If a run fails, report the failed stage and remaining temporary-data location for deliberate inspection/deletion. If cleanup fails after success, report extraction success and cleanup failure separately. Retained evidence has no automatic expiry in this slice; document manual deletion and the fact that transcripts/frames can contain personal content.

Local speech recognition does not make the entire pipeline offline: interpretation sends selected frames and text to Copilot. Explain this boundary before the first interpretation call. Use normal credential storage and never place tokens in bundles or logs.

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

No existing application or data requires migration. Deliver the local slice behind an explicit CLI invocation, with isolated dependencies and a versioned bundle format. Rollback means stopping use of the new CLI; leave user-owned media and prior bundles untouched.

Follow-on changes introduce Telegram uploads with file-limit checks, saved trip lists and text export, then Instagram acquisition/fallback. Evaluate cloud hosting only after the local tool is useful.

## Open Questions

- Which multilingual model size provides acceptable local latency and Hebrew accuracy on the actual computer?
- Which available vision model performs best on the evaluation bundles within acceptable observed usage?

These tune the chosen boundaries and do not authorize a paid provider or expand the slice.
