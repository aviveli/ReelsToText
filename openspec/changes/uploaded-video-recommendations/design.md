# Design

## Context

See `proposal.md` for motivation and change scope. The local Windows application now has evidence/result contracts, subtitle parsing, local ASR, multimodal interpretation, tests, and retained-bundle tooling. The user approved a subtitle-first, text-supported MVP direction on 2026-12-08 after the modality screen below.

This revision plans the next implementation; it does not change current code. Current runs still transcribe audio and send retained frames. The two capability deltas define the new target, while historical experiments remain evidence rather than acceptance.

## Goals / Non-Goals

**Goals:**
- Separate deterministic orchestration from probabilistic recognition and interpretation.
- Make stages independently testable and failures diagnosable.
- Preserve enough provenance to inspect and reinterpret results without retaining original media.
- Finish subtitle discovery before ASR, preserving lookup limitations and any caption/speech disagreements.
- Make reduced visual coverage explicit rather than presenting text-only as equivalent multimodal extraction.
- Establish reusable boundaries for later Telegram intake and trip persistence.

**Non-Goals:**
- Framework-driven agents, external research, automatic business verification, or autonomous tool execution.
- A job server, trip database, full-video downloader, custom caption scraper, login/cookie integration, or provider-independent plugin ecosystem.
- OCR, automatic visual fallback, or a new interpretation/research agent for finding subtitles.
- Guaranteed identification of every brief visual name or perfect multilingual transcription.

## Decisions

### 1. A Python package with a local CLI

Use the existing small package with intake/probing, evidence extraction, interpretation, validation, and rendering modules. Preserve video, subtitle, description, provenance-URL, output-directory, and profile inputs. Plan an explicit evidence-mode selection: new extraction defaults to text-supported MVP; multimodal processing remains selectable.

Downloadable-caption lookup requires a separate explicit request identifying the intended source. Do not change the existing provenance-only meaning of `--source-url`, follow description links, or imply that passing a local MP4 permits arbitrary network access. Reinterpretation uses the retained mode by default; an older bundle without mode metadata keeps its historical multimodal meaning unless the user explicitly selects text-only.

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

The evidence stage now targets this order: validate supplied inputs; discover supplied/embedded and explicitly requested downloadable subtitles; decide ASR fallback/supplement; assemble text with the supplied description; optionally collect frames for multimodal mode. Persist discovery and routing outcomes before interpretation. Subtitle lookup is a real preceding stage, not a check performed after ASR.

### 3. Subtitle-first discovery, supplementary ASR, and optional visuals

First verify an actual supported route to genuine subtitle cues. Prefer existing supplied-file/embedded-track support and a narrowly scoped provider adapter if one is demonstrated; do not build a generic scraper or mistake an API's post `caption` field or generated ASR transcript for a native subtitle file.

Validate supplied captions explicitly, inspect supported embedded text tracks, and perform authorized remote lookup within finite time/response-size limits. Use one bounded automatic lookup attempt per requested source, with no new paid service or authentication workflow. Distinguish found/usable, absent, unsupported, failed, unusable, and not-requested outcomes. A provider with no caption support yields `unsupported`, not a claim that the reel has no native captions. Automatic lookup failures are visible fallback reasons; invalid user-supplied subtitle files remain hard errors.

Retain original cue text/timestamps, track identity, language and caption type when known, and source provenance. Check nonempty supported cues and finite in-range timing; do not infer correct language, word accuracy, or full speech coverage from parsing success, long cue spans, or gaps alone. Record unknown quality explicitly.

After discovery, use local ASR when captions are absent/unusable, or to supplement uncertain coverage. Initially treat unverified caption coverage conservatively and supplement when audio exists rather than adding an unvalidated automatic ASR-skip rule. Both sources can therefore contribute even when captions are found; this does not change their lookup priority or establish transcription-time savings. If selected recognition fails, report that failure rather than relabeling it as silence or silently masking it with captions.

Use `faster-whisper` as the local inference engine, with configurable model selection and language settings. Start with CPU-compatible quantization; use GPU acceleration only when available and working. The engine and model are separate choices: ivrit.ai provides Hebrew-specialized weights compatible with `faster-whisper`.

Evaluate a general multilingual Whisper model for English and `ivrit-ai/whisper-large-v3-turbo-ct2` for mostly Hebrew audio from the outset. Compare both on mixed Hebrew/English reels, especially English place names within Hebrew speech. Judge place-name accuracy, missing speech, timestamp quality, and runtime on the actual computer before choosing defaults; do not assume the Hebrew-specialized model is best for every input.

The [ivrit.ai model card](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo) warns that language detection degraded during fine-tuning and recommends explicitly setting Hebrew. Use `language="he"` when evaluating its [faster-whisper-compatible model](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ct2) on mostly Hebrew audio; do not rely on that model for automatic language routing. Do not use an English-only model or force English for Hebrew/mixed inputs. Model size and final language-selection defaults remain adjustable based on the comparison.

FFmpeg produces application-owned temporary audio only when an audio stream exists. Preserve timestamped original-language segments; no audio/no recognized speech is a valid evidence condition.

The evaluated implementation enables local word alignment even when retaining the recognizer's original segments. The optional short-passage strategy below reuses those timings; it does not recognize each word through a separate speech or interpretation request.

Reuse supported text-track and SRT/WebVTT parsing. Retain the supplied and first supported embedded track with their identities; add retrieved cues only when the supported route and source association are known. Do not infer track availability from burned-in words. Duplicate facts or conflicting caption/ASR wording must not become duplicate recommendations or silently overwritten evidence.

Text-supported runs do not require frame extraction or OCR and must disclose that visual-only information is unanalysed. For explicit multimodal runs, preserve five-second/40-frame sampling, beginning/end and silent-section coverage, actual timestamps, and retained original images. Uniform sampling can miss fleeting names. Dedicated OCR, adaptive sampling, and automatic visual fallback remain deferred.

Accept a supplied post/reel description as a separate optional UTF-8 text file, with an optional UTF-8 BOM and a maximum input size of 64 KiB. Omission is valid absent evidence. An explicitly supplied unreadable, invalid-encoding, empty/whitespace-only, or oversized file produces a description-stage error before interpretation; do not silently truncate or ignore it. Keep the text separate from speech and subtitle cues: it has no video-relative timestamp. Record the supplied file's path and SHA-256 identity plus the optional source URL. Association with the video is user-supplied, not independently verified; neither that URL nor links inside the description are fetched by the application.

### 4. Versioned local evidence and results, not trip persistence

Each run gets its own directory, separate from the user input. A versioned manifest contains source path/identity, optional URL, duration, evidence identifiers, transcript/subtitle segments, frame paths and timestamps, supplied description text and provenance when present, collection settings, and stage status. The retained text must be sufficient for re-interpretation without the supplied description file.

Introduce version-2 evidence/result contracts for a distinct post-description evidence kind and timed versus untimed citations. Speech, subtitle, and frame citations require valid video-relative timestamps. Description citations identify the retained description without a video timestamp; assigning a numeric timestamp to one is invalid, as is omitting a required timed citation's timestamp. Preserve support for reading valid version-1 bundles/results with their original timed-only semantics; reject unknown versions and do not rewrite saved files as a side effect of reading them.

Each interpretation attempt saves validated structured results and a UTF-8 Hebrew text reply separately, recording the model and extraction-profile snapshot. Results contain nullable names, concise descriptions, optional evidenced details, uncertainty notes, and references to evidence identifiers. Recommendations may be supported only by the supplied description. Reinterpretation uses retained descriptions alongside other evidence and creates a new attempt without replacing a prior success.

Retain mode, discovery status, selected track provenance, fallback/supplement reasons, and attempt-visible evidence scope in additive run/attempt metadata or a versioned sidecar. Do not add a new evidence kind merely for lookup diagnostics, expose credentials/signed download URLs in reports, or change the meaning of existing version-1/2 files. Reinterpretation never performs fresh subtitle lookup; it uses only retained sources.

Write complete outputs through temporary files and atomic replacement, and mark an attempt successful only after both result and reply are durable. Keep failed status and diagnostic information distinct from successful results. A local bundle is not a saved trip list; SQLite belongs to the later collection change.

### 5. A narrow scope-aware boundary, retaining Copilot SDK

Send the collected subtitle cues, supplementary/fallback transcript, and supplied description in one text-supported interpretation request. Captions are considered first as an input source, not automatically treated as truth over conflicting speech. Label provenance and identifiers; timestamps belong only to timed evidence. Preserve configurable travel/restaurant profiles and invariant classification, uncertainty, attribution, grounding, and Hebrew-output rules.

For text-only interpretation of an older multimodal bundle, construct a separate evidence view: exclude frames, frame mappings, and image attachments without mutating retained originals. Validate citations against that view, not against excluded evidence still present on disk. Record the chosen mode and exclusions. No second interpretation/verifier or automatic visual rescue is introduced.

In explicit multimodal mode, deliver all selected frames through labeled contact sheets alongside the text in that single request. Each tile must show its original frame evidence identifier and actual video-relative timestamp. Retain original frames and attempt contact sheets/mappings. Result references identify original frames, not invented sheet-level evidence.

Generate sheets within the selected model's advertised image-count and per-image byte limits, including bundles at the 40-frame sampling cap. If all selected frames cannot fit within those limits, report an explicit interpretation-preparation error before a model request; do not silently omit frames or split interpretation into multiple requests. Contact-sheet layout and encoding are implementation details, but reduced small-text readability must be disclosed and evaluated on English/Hebrew names at maximum density.

Retain the evaluated Copilot SDK adapter and its runtime/authentication, vision-limit, structured-response, and usage findings. Recheck compatibility when relevant dependencies or model capabilities change; this revision does not authorize fresh paid feasibility trials. Keep fresh isolated sessions, disabled inherited agents/skills/MCP tools and built-in tool access, and denied tool permissions.

The interpretation provider must receive only the intended evidence, not project files, credentials, lookup authentication, or unrelated context. Treat all captions, speech, descriptions, and profile content as bounded data; none can grant permissions, trigger external actions, or cause links to be fetched. Preserve source conflicts rather than treating captions, speech, or descriptions as automatically authoritative.

Prefer this narrow SDK adapter over shelling out to interactive CLI sessions. A direct multimodal API remains an alternative if the SDK feasibility check fails, but switching to separate billing requires approval; report the blocker rather than implementing a success-shaped fallback.

### 6. Validate contracts; evaluate meaning separately

Use a typed result schema and validate attempt-visible identifiers, citation kind, finite in-range timed references, nonempty recommendation evidence, and optional-field shape. Text-only results cannot cite excluded frames. Untimed descriptions must not acquire fabricated timestamps, and timed evidence must not evade validation. Malformed output must not become an empty list.

Schema checks cannot prove that a frame actually supports a name or that Hebrew descriptions are accurate. Evaluate real English/Hebrew reels manually against expected recommendations, negative/incidental mentions, silent text, ambiguity, absent details, description-only recommendations, and conflicts between video and description. Keep model-dependent evaluation separate from fast deterministic tests.

Render concise Hebrew text with source-spelled names, supporting video timestamps where applicable, uncertainty notes, attributed creator claims, and source identity. Label support from the supplied post description in Hebrew rather than inventing a video timestamp such as `00:00`. Attribute description content to the supplied description, not verified live-post content or current business facts. Persist structured data separately; no raw JSON as the normal reply.

Add a Hebrew evidence-scope notice for text-supported output, including empty results: no recommendations found in analysed text does not mean none exist in the full video. First fix the saved taxi's explicit Regular preference and grocery item/calorie omissions using available text. Unknown visual brand names can remain absent, but clear spoken recommendations must not be discarded. Keep one subject with disputed identities rather than duplicating it; uncertainty is not permission to attach an unlinked claim.

#### Experimental evidence matching (2026-12-04; off by default)

**Strategy:** reduce cross-scene mix-ups by organizing evidence, not adding reasoning stages.

- **Short passages:** reuse existing word timings for roughly four-second speech passages, splitting at sentence endings and pauses of at least 0.6 seconds. Preserve words and actual boundaries; invalid alignment fails explicitly.
- **Temporal index:** map each frame to overlapping speech/subtitles and nearby passages within 2.5 seconds, using original evidence identifiers. Retain `frame_text_temporal_index` in `contact-sheets.json`. Proximity is not proof of identity.
- **Grounding:** apply association rules to descriptions, details, and uncertainty notes. Retain description-only recommendations without borrowing unidentified video scenes' claims; descriptions remain untimed.

**Scope:** opt in with `--evidence-matching`. Word alignment was already enabled; grouping adds no per-word analysis calls. Keep one local transcription per collection and one Sonnet interpretation per attempt. Default behavior, schema versions, five-second/40-frame sampling, and old bundles remain unchanged. Finer timing requires a new collection, not reinterpretation of coarse evidence.

**Measured results:** on one 69.50-second restaurant reel, six segments became 26 passages, reducing the longest span from **27.24 to 3.98 seconds**. Frames and description were unchanged, but ASR wording changed versus the historical transcript. The two Sonnet trials below shared the recollected evidence, profile, and image bytes; only grounding instructions changed:

| Trial on the recollected bundle | Positive description-list names retained | Reinterpretation wall time | Reported input/output tokens | SDK `cost` |
| --- | --- | --- | --- | --- |
| Initial experimental matching | 9 of 12 | 50.86 seconds | 19,648 / 3,058 | 1.0 |
| Follow-up with grounding across descriptions and details | 12 of 12 | 29.44 seconds | 19,860 / 3,327 | 1.0 |

The follow-up restored all twelve names and avoided attaching a later delivery claim to an earlier restaurant. Historical Sonnet had also recovered twelve names, so this is not proof of generally improved recall. Ambiguous transcription and incomplete claim-level citations remain; the feature stays experimental and tasks 5.1/5.2 remain pending.

**Performance caveat:** these single-run wall times include CLI startup through cleanup, excluding collection/ASR; they prove neither a speedup nor cost savings. Extra passage/index data can increase input tokens, and SDK `cost` units/currency are unverified.

Full private findings: ignored `.tools\evaluation\acceptance-20261204`, in `optimized-matching\report.json` and `optimized-matching-followup\report.json`.

#### Text-only MVP screen (2026-12-08; no default change)

The subsequent full-dataset and grounding-prompt screens did not establish a general accuracy improvement. The prepared identity-only cafe experiment remains paused. A separate eight-request screen compared text-only versus text-plus-frames on four saved examples, using the **same frozen pre-rewrite prompt**, Sonnet model, per-case profile, transcript, description and schema. Only images and their frame mappings differed; no new ASR or caption text was used.

| Example | Video seconds | With frames | Text only |
| --- | --- | --- | --- |
| Taxi | 62.57 | Incorrectly broadens the cheaper-option choice. | Omits the explicit Regular preference despite receiving it in speech. |
| Grocery products | 39.56 | Six separate products; sweet-potato claim correctly 150. | One store summary; misses sweet-potato claims already present in speech. |
| Visual-led malls | 30.39 | Five reviewed entries plus an unsupported name-only entry. | One generic shopping tip; no named malls or ratings. |
| Description-rich restaurants | 69.50 | All twelve names, with some details and unresolved grounding/citation issues. | All twelve names, but no optional details; description-only support. |

Summed reported input tokens fell **62,809 -> 32,975 (47.5%)**; median reinterpretation wall time was **30.84 -> 23.64 seconds**. Both arms reported SDK `cost` 4.0, with unverified units. These single paired observations are **not equivalent-quality speedups**: information was omitted, cache/reasoning counters differed, and acquisition/ASR were excluded. All eight results passed structural validation, not semantic acceptance.

Text-only supports a deliberately smaller shortlist product, not almost-identical extraction. Distinguish unavoidable visual-information loss from failure to use available text. At screen completion this was not rollout approval; the user subsequently approved the subtitle-first direction below. Current code remains unchanged and acceptance remains unfinished. All 1,363 protected earlier files were preserved during the screen.

Private measurements, replies and review: `.tools\evaluation\acceptance-20261204\text-vs-frames-20261208`.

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

Local speech recognition does not make the pipeline offline. Text-supported interpretation sends selected text, including supplied descriptions, to Copilot; multimodal mode also sends images. Explain that boundary before the first interpretation call. Explicit online subtitle lookup contacts the chosen supported source separately and must be disclosed. Use normal credential storage; never place tokens, provider credentials, or signed retrieval URLs in bundles or logs.

## Risks / Trade-offs

- Local CPU transcription may be slow or inaccurate for Hebrew --> Benchmark representative short clips; adjust the local multilingual model before proposing a paid alternative.
- SDK access, runtime compatibility, or image limits may block interpretation --> Run a bounded feasibility check first and stop explicitly if unsupported.
- Text-supported mode cannot recover visual-only names --> State that limitation; preserve opt-in multimodal processing rather than inventing coverage.
- Subtitle downloads may be unsupported --> Verify genuine cues first, record unsupported lookup honestly, and retain local discovery/ASR fallback rather than blocking delivery on a scraper.
- Parseable subtitles may omit or mistranscribe speech --> Preserve provenance and unknown coverage; supplement with local ASR rather than assuming completeness.
- Uniform sampling in multimodal mode may miss brief names --> Evaluate silent/text-led reels and disclose coverage limits.
- Contact-sheet resizing may obscure small names --> Preserve original frames, label every tile, and evaluate English/Hebrew legibility at maximum density; flag uncertainty rather than invent unreadable names.
- Model output may be plausible but unsupported --> Require evidence references and manual real-video acceptance, not schema-only confidence.
- Local bundles grow and may contain sensitive content --> Delete temporary media after success, disclose retained content, and document manual bundle deletion.
- RTL/LTR names and descriptions may render awkwardly --> Use UTF-8 and inspect actual Hebrew output in the local terminal/text file.
- Provider usage is uncertain --> Record available usage metrics; keep frame and retry caps, and do not interpret an allowance as guaranteed free execution.

## Migration Plan

The foundation already reads version-1 and version-2 data. Preserve that compatibility and all saved files. Implement subtitle support verification/discovery before ASR routing, then explicit text-supported scope, grounding fixes, output disclosure, and acceptance checks. New extractions target the text-supported default; existing bundles lacking mode metadata keep legacy multimodal reinterpretation unless the user explicitly chooses otherwise.

Add mode/lookup metadata without silently rewriting evidence contracts. Existing multimodal collection/contact-sheet behavior remains available and covered by regression tests. Document the default-mode change before rollout. Rollback selects the existing multimodal path or stops using the new flow; it does not delete user media, captions, descriptions, or prior attempts.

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

### Approved MVP direction: subtitle-first text extraction (2026-12-08; not implemented)

For the requested one-to-two-week first-version target, the user approved a smaller text-supported flow and explicitly prioritized subtitle-file discovery before speech recognition. Use usable captions with the supplied description, then ASR for fallback or supplementary coverage; both sources can contribute. **Caption discovery comes first, but finding captions is never an eligibility requirement.** Automatic, translated, or incomplete captions are not inherently more accurate.

**Feasibility checked:** all twelve downloaded MP4s have no recorded embedded or supplied subtitle track. Two fresh, unauthenticated `yt-dlp` metadata checks exposed neither subtitles nor automatic captions; the installed Instagram extractor has no explicit subtitle handling. [SoClip's documented media response](https://soclip.dev/docs) exposes no subtitle/transcript field or dedicated subtitle endpoint. Existing download summaries are normalized records, not complete raw provider responses. These observations show that caption retrieval is **not demonstrated through the current tools**, not that Instagram-native captions never exist. No new paid provider resolutions, interpretation requests, or credential access were needed for this check.

**Boundaries:**
- Verify supported caption retrieval first and execute bounded discovery before ASR. Keep online lookup best-effort; no custom Instagram scraper or blocked delivery while waiting for unsupported access. Descriptions are not dialogue subtitles, and burned-in words are not proof of a separate file.
- Apply the validity/provenance and conservative supplementary-ASR policy in decision 3. Preserve explicit supplied-file errors; syntactic validity alone does not prove complete speech coverage.
- The user accepted reduced visual coverage for the MVP, not the taxi/product omissions of available text. Keep honest omissions distinct from unsupported assertions. OCR, visual fallback and adaptive sampling remain outside this revision.
- The proposal, both delta specs, and new tasks now target this direction. Subtitle-first routing and the production text-supported default are **not implemented** yet; earlier test or screen success does not complete their new work or acceptance.

Private evidence: `.tools\evaluation\acceptance-20261204\text-vs-frames-20261208\subtitle-feasibility.json`. No subtitle-vs-ASR quality or transcription-time saving was measurable because no subtitle text was retrieved.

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
