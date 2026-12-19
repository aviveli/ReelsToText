# Proposal

## Why

Short travel videos scatter recommendations across speech, captions, descriptions, and images. Start with text and inspect frames only when a specific missing detail can change what the reader does.

## What Changes

- Accept a local video file of at most three minutes through a local command-line entry point.
- Search for usable subtitle files before starting speech recognition: supplied files, supported embedded tracks, and supported downloadable tracks when the user explicitly requests source lookup. Record unsupported lookup separately from a confirmed absence; captions are never an eligibility requirement.
- Use local English/Hebrew speech recognition when subtitles are absent or inadequate and as a supplement when their coverage is uncertain. Retain both sources when used, preserve their provenance and disagreements, and do not assume captions are inherently more accurate.
- Accept an optional local UTF-8 post/reel description alongside the video, retain it as separate source-level evidence, and allow recommendations supported only by that description without inventing video timestamps.
- **BREAKING (planned default):** use text-first extraction with targeted visual lookup. Python controls one bounded visual pass for actionable gaps anchored in timed text. If no gap qualifies, collect no frames.
- Keep explicit text-only and full multimodal modes. Full multimodal uses Zakira scenes and decoded boundary frames instead of intervals. Keep `agent-extract` opt-in.
- Use configurable travel extraction instructions to identify positive recommendations, distinguish negative/incidental mentions, and flag uncertainty. Preserve separate recommended items and explicit choices already present in text instead of collapsing products or dropping clear instructions.
- Save a grounded per-reel summary and structured picks. Group steps and options under the relevant pick, distinguish cautions from endorsements, and render readable Hebrew with source spellings.
- Retain recommendations, collected transcripts/subtitles, supplied descriptions, source references, subtitle-lookup/routing outcomes, and the chosen evidence scope in a local run bundle. Keep selected frames when the multimodal path is used.
- Delete application-owned video copies and extracted audio after a successful run; never delete the user's supplied source file.
- Surface invalid input, processing failures, unsupported model output, and empty extraction explicitly.

This change is only the first local extraction slice. The overall vision includes a private Telegram bot, saved trip/destination lists, offline-readable export, best-effort Instagram links with upload fallback, and later cloud deployment. Those remain follow-on changes, not acceptance criteria here.

## Capabilities

### New Capabilities

- `video-evidence`: Bounded local intake, subtitle-first discovery, local speech, targeted or full visual collection, and safe media handling.
- `recommendation-extraction`: Grounded per-reel summaries and structured recommendations with scope-aware Hebrew replies.

### Modified Capabilities

None. The project has no existing capability specifications.

## Impact

The local pipeline and retained-bundle foundation already exist. Production collection still uses interval frames. This plan replaces that policy for new extraction and reuses the local Zakira integration where it meets the selected mode's requirements.

Keep the isolated Copilot SDK boundary and local speech engine. Current checks have not demonstrated downloadable Instagram captions. Unsupported lookup does not block local routing. This revision does not authorize paid experiments, provider changes, login workflows, scrapers, OCR, an autonomous search loop, or cross-reel storage.

A supplied description file is associated with the local video by the user. Existing source URLs remain provenance-only: network subtitle lookup requires a separate explicit request for the intended source, not a URL found in the description or an interpretation-model action. Supported subtitle lookup does not authorize full-video acquisition or verification of the supplied description against a live post.
