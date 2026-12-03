# Proposal

## Why

Short travel videos scatter useful recommendations across speech, captions, and images, making them hard to turn into a trustworthy shortlist. Prove an evidence-backed extraction flow first, within a personal project's two-to-three-week delivery goal, before adding messaging and social-platform acquisition.

## What Changes

- Accept a local video file of at most three minutes through a local command-line entry point.
- Collect timestamped English/Hebrew speech, available subtitle tracks, and sampled visual evidence, including silent sections.
- Accept an optional local UTF-8 post/reel description alongside the video, retain it as separate source-level evidence, and allow recommendations supported only by that description without inventing video timestamps.
- Use configurable travel extraction instructions and a multimodal model to identify positive recommendations, distinguish negative/incidental mentions, and flag uncertainty.
- Validate structured results and produce readable Hebrew descriptions, preserving evidenced source spellings of place names rather than inventing transliterations.
- Retain recommendations, transcripts, subtitle evidence, selected frames, supplied post descriptions with their provenance, and source references in a local run bundle for inspection and re-interpretation.
- Delete application-owned video copies and extracted audio after a successful run; never delete the user's supplied source file.
- Surface invalid input, processing failures, unsupported model output, and empty extraction explicitly.

This change is only the first local extraction slice. The overall vision includes a private Telegram bot, saved trip/destination lists, offline-readable export, best-effort Instagram links with upload fallback, and later cloud deployment. Those remain follow-on changes, not acceptance criteria here.

## Capabilities

### New Capabilities

- `video-evidence`: Bounded local video intake, timestamped multimodal evidence collection, and safe evidence/media lifecycle.
- `recommendation-extraction`: Evidence-grounded interpretation, validated results, and readable Hebrew recommendation output.

### Modified Capabilities

None. The project has no existing capability specifications.

## Impact

The workspace is greenfield and currently contains OpenSpec scaffolding only. Implementation will introduce a local Python application, FFmpeg integration, local English/Hebrew speech recognition, a multimodal provider boundary, focused tests, and local usage instructions.

Copilot SDK is the first interpretation candidate because it can use an existing Copilot allowance; access, image support, structured output, and observed usage must be checked rather than assumed. Local transcription is evaluated first; switching to a separately billed API requires user approval. No autonomous orchestration, Telegram integration, downloader, trip database, cloud deployment, custom model training, business verification, or itinerary generation is included.

A supplied description file is associated with the local video by the user. It does not authorize fetching the source URL, downloading from Instagram, or verifying that the supplied text matches the live post.
