# Proposal

## Why

The current application fixes evidence collection order in Python and uses Copilot only for interpretation. An opt-in tool-driven agent would let us evaluate adaptive evidence gathering without replacing the working pipeline or duplicating its processing logic.

## What Changes

- Add an experimental agent entry point in this repository, alongside unchanged deterministic extraction and reinterpretation commands.
- Define typed, run-scoped tools over existing subtitle, local speech, supplied-description, frame-sampling, and interpretation functions. The agent selects tools; host code enforces prerequisites, permissions, deadlines, budgets, and durable success.
- Back the agent's optional visual tool with a host-controlled Zakira.Replay CLI adapter over validated local video. Combine scene frames with first/last decoded-frame anchors within the existing 40-frame cap, retaining JSON provenance without exposing Zakira's MCP server, shell, browser, or acquisition tools to the model.
- Keep the existing local `faster-whisper` Hebrew transcription, subtitle/description collection, and isolated recommendation interpreter. Import validated Zakira frames into our evidence contracts rather than replacing those contracts with external JSON.
- Reuse evidence/result contracts, grounding validation, Hebrew rendering, retained attempts, and safe cleanup. Preserve the existing interpreter's no-tool isolation.
- Record bounded tool decisions, evidence coverage, cache reuse, failures, and available provider usage for inspection and comparison.
- Prepare reproducible paired evaluation using the 12 already downloaded reels, separating development examples from a frozen held-out subset. Do not download again or claim improvement without evidence.
- Deliver agent creation and tool contracts first, followed by CLI integration and evaluation. Planning itself performs no media processing or model calls.
- Treat the separately authorized Zakira installation and three-link Instagram feasibility check as acquisition evidence only. They do not authorize production URL intake, browser login, paid-downloader removal, or an accuracy claim.

## Capabilities

### New Capabilities

- `agent-orchestration`: Opt-in constrained Copilot orchestration, run lifecycle, termination, and compatibility with deterministic extraction.
- `agent-tools`: Typed, bounded tools backed by local evidence processing, validated external frame artifacts, and the isolated interpreter.
- `extraction-comparison`: Compare deterministic and agent-selected evidence collection with Zakira fixed for visuals. Explain recommendation quality, reliability and usage differences on development and reserved cases in a written conclusion.

### Modified Capabilities

None in the main spec inventory, which is currently empty. The pending `uploaded-video-recommendations` change owns `video-evidence` and `recommendation-extraction`; this change references their contracts rather than redeclaring them. Its autonomous-tool non-goal is intentionally relaxed only for the new opt-in controller, not for the existing interpreter or deterministic commands.

## Impact

- New agent/controller and tool-registration modules under `src\reels_to_text`, a separate CLI command, focused tests, and usage documentation.
- Narrow shared helpers may be extracted from `bundles.py` and `copilot_adapter.py`; existing public functions, commands, bundle readers, and interpreter isolation remain compatible.
- Reuse the pinned optional `microsoft-copilot-sdk==2.0.3` dependency. Verify its custom-tool/session behavior before integration; do not silently upgrade SDKs, switch providers, or change billing.
- Add an independently versioned project-local Zakira CLI dependency and a validated frame-artifact adapter. Record the executable version, compatible FFmpeg version, source identity, frame settings, and original output artifacts. Do not replace Python speech dependencies or reuse Zakira's bundled Copilot SDK for application interpretation.
- Limit the initial backend migration to agent-mode visuals. Existing deterministic sampling, old bundles, and retained-bundle reinterpretation remain unchanged; matched-backend orchestration evaluation requires an explicit evaluation-only configuration.
- Additional orchestration model calls can increase latency and usage. Limits and remote-data disclosure apply before execution; no cost or accuracy improvement is assumed.
- Private evaluation inputs already reside under `.tools\evaluation\soclip-batch-20261204`. Inputs, source URLs, descriptions, transcripts, model output, and credentials must not be copied into tracked planning artifacts or fixtures.
- The pending subtitle-first/text-supported changes are not assumed implemented. Integrate with their supported behavior when available, without completing their unrelated retrieval or quality work here.
- Detailed installation, Instagram acquisition results, and frame-compatibility limitations belong in the design and unchecked integration tasks. Private URLs, response metadata, signed media links, and downloaded files remain under ignored `.tools\zakira`.
