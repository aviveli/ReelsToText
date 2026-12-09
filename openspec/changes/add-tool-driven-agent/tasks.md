# Tasks

Implement in dependency order. Start with group 1: agent creation and tool definitions. Planning completion does not mean these tasks are implemented. Keep existing deterministic commands and interpreter isolation unchanged; no live calls run as part of ordinary tests.

## 1. Agent creation and typed tool definitions

- [x] 1.1 Add typed agent settings, run-bound resource identifiers, tool arguments/outcomes, and the six tool definitions from the design. Verify generated argument schemas and focused tests reject unknown fields, arbitrary paths/URLs, unknown resource IDs, and invalid limits before side effects.
- [x] 1.2 Implement an isolated controller-session factory using pinned SDK 2.0.3. Verify with mocked SDK tests that only the application allowlist is exposed, inherited context and unrelated permissions stay disabled, and unexpected effective tools/context fail before evidence transmission; preserve existing no-tool interpreter tests.
- [x] 1.3 Implement the host dispatcher and run state machine with prerequisite/finalization checks, invocation accounting, and finite deadlines. Verify synthetic traces reject recognition before subtitles, frames in text scope, interpretation before required collection, and free-form agent answers without durable output.
- [x] 1.4 Document the initial controller/tool API and limit units in the README, explicitly distinguishing top-level SDK submissions from internal inference/billing. Verify examples use host-bound identifiers and run offline against fake handlers; report any pinned-SDK enforcement blocker instead of upgrading or broadening permissions.

## 2. Shared evidence operations and retained run state

- [ ] 2.1 Extract only the workspace/source-identity/manifest helpers needed for shared collection and add host preflight for authorized auxiliary files and settings. Verify existing bundle tests plus agent tests preserve input hashes, reject invalid inputs before any model request, and keep deterministic collection behavior unchanged.
- [ ] 2.2 Wire subtitle, supplied-description, and local-speech handlers to existing processing functions. Verify timed versus untimed evidence, no-audio/no-speech outcomes, caption/ASR disagreement, supplied-file errors, subtitle-first ordering, conservative supplementary ASR, and explicit recognizer failure without fallback providers.
- [ ] 2.3 Wire authorized optional frame sampling and paginated evidence reads. Verify silent-section coverage, stable original identifiers/timestamps, denied text-scope sampling, bounded UTF-8 reply pages without evidence loss, and honest no-visual-analysis notices when no frames are collected.
- [ ] 2.4 Add single-flight per-run caching keyed by source/auxiliary identities and effective settings. Verify concurrent/repeated transcription launches one worker, cache hits preserve identifiers and consume invocation allowance, failed stages cannot be cached as absence, and changed settings cannot bypass run binding.
- [ ] 2.5 Persist a typed versioned agent sidecar with stage state, effective scope, omissions, trace checkpoints, explicit owned-media targets, and safe usage summaries. Verify atomic-write failure remains explicit, skipped stages are not fabricated as successes, private reasoning/credentials/raw diagnostics are excluded, and ordinary legacy bundle loading is unchanged; document the private retained layout.

## 3. Interpretation, cancellation, and recovery

- [ ] 3.1 Connect `interpret_evidence` to atomic evidence freezing and the existing isolated interpreter. Reuse landed mode-aware support or add the minimal explicit attempt-scope support without changing existing defaults. Verify incomplete/failed required stages block interpretation, text requests exclude frames and visual mappings, and citations are validated only against the frozen view.
- [ ] 3.2 Add the agent-specific one-submission interpretation policy while preserving deterministic retry defaults. Verify equivalent repeat requests reuse the saved result, changed/frozen requests are rejected, invalid output never becomes empty success, and complete multimodal contact-sheet delivery still obeys advertised limits.
- [ ] 3.3 Enforce remaining whole-run deadlines across SDK calls and local media/recognition subprocesses. Verify timeout, cancellation, and budget exhaustion stop owned workers and sessions within bounded shutdown; no background child continues and no new work starts after termination.
- [ ] 3.4 Share existing cleanup target/protected-path validation with agent-sidecar cleanup and ordinary retained-bundle recovery. Verify durable-success-only deletion, preservation of supplied inputs/frames/attempts, refusal of linked or escaping targets, explicit malformed-sidecar errors, and agent interpretation failure followed by successful ordinary reinterpretation and registered-audio cleanup.
- [ ] 3.5 Add lifecycle integration tests proving that only committed validated Hebrew replies are published, late controller shutdown errors do not erase saved success or repeat paid interpretation, and cleanup errors remain separate. Document failure recovery and remaining operational errors alongside those tests.

## 4. Opt-in CLI integration

- [ ] 4.1 Add `agent-extract` with existing-style inputs, authenticated home, profile/model settings, output location, explicit evidence mode, and finite host budgets. Verify help/argument tests, invalid-input preflight, remote-data disclosure before model execution, and unchanged routing/defaults for every existing command.
- [ ] 4.2 Connect agent traces, safe stderr diagnostics, saved Hebrew stdout, and existing-style exit outcomes. Verify mocked end-to-end success, valid empty output, stage failure, no interpretation, deadline exhaustion, durable success with cleanup error, and no silent deterministic/provider fallback.
- [ ] 4.3 Document PowerShell setup and agent-versus-deterministic examples, including local model versus remote model settings, budget semantics, retained private data, visual limitations, and extra orchestration usage. Verify examples with synthetic inputs and mocked providers; do not make live calls in documentation checks.

## 5. Private comparison and bounded tuning

- [ ] 5.1 Add an offline comparison preflight that reads the existing private 12-reel inventory, verifies selected video/description hashes, and freezes local case identifiers and an eight-development/four-held-out partition with historical-exposure labels. Verify missing/changed inputs fail before calls, no acquisition occurs, and no private data is added to tracked files.
- [ ] 5.2 Define the private expectation/report schema for supported recommendation recall, false positives, unsupported details, duplicates, name/detail association, citation validity, uncertainty, source attribution, and Hebrew readability. Verify scoring/report fixtures preserve failures, empty results, scope exclusions, and retrospective-versus-unseen holdout labels.
- [ ] 5.3 Implement paired evaluation with frozen code/diff, prompt, model, profile, input, speech-setting, and scope identities; record cache state and separate collection-inclusive from retained-evidence timings. Verify synthetic reports flag mismatched actual visual coverage or historical configurations as confounded instead of attributing differences solely to orchestration.
- [ ] 5.4 Add explicit live opt-in and pre-submission batch ceilings for top-level controller/interpreter SDK requests, plus separate available inference/token/usage telemetry. Verify offline defaults contact no services, exhausted ceilings mark remaining cases not run, absent metrics remain unavailable, and unverified usage units are not reported as currency; document invocation and privacy limits.
- [ ] 5.5 On explicit bounded live invocation, run a small development smoke comparison before a broader development batch, tune only against development cases, freeze a candidate, and evaluate the reserved four once. Deliver a private per-case/aggregate report including failures, both model layers' overhead, semantic inspection, actual tool choices, and holdout limitations; report blockers without substituting providers or claiming a default switch.

## 6. Cross-path acceptance

- [ ] 6.1 Run the existing suite plus new focused agent/comparison tests, `.\.venv\Scripts\python.exe -m ruff check .`, and `.\.venv\Scripts\python.exe -m ruff format --check .`. Verify both orchestration paths share contracts and existing deterministic behavior, isolated interpretation, old-bundle meanings, and ordinary retained-bundle recovery remain intact.
- [ ] 6.2 Complete synthetic extraction-to-inspection-to-reinterpretation checks spanning text and multimodal agent runs, cancellation, saved-success shutdown issues, and cleanup failures. Verify stable retained evidence, truthful scope notices, no unauthorized external actions, no leaked owned subprocesses, and a comparison report that makes no unsupported quality/cost claim.

## Workflow follow-up

- Review these artifacts before requesting implementation; begin implementation with group 1.
- Keep pending `uploaded-video-recommendations` tasks distinct and reconcile shared mode support as it lands; do not mark that change complete through this work.
- Default promotion or baseline removal requires a separate user decision after reviewing comparison evidence.
- Archive only after implementation, deterministic checks, and explicitly invoked live acceptance are complete.
