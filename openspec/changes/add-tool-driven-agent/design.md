# Design

## Context

See `proposal.md` for motivation and the three capability deltas for behavior.

The package already separates `subtitles.py`, `speech.py`, `descriptions.py`, and `frames.py`. `bundles.collect_evidence` coordinates these functions, always collecting frames and speech before committing a manifest. `cli.py` exposes deterministic extraction and `extraction.reinterpret_bundle` reuses retained evidence. `CopilotInterpreter` deliberately uses a fresh isolated session with no tools or inherited context, then validates and saves the Hebrew reply through `InterpretationAttempt`.

Two constraints matter:

- The pending `uploaded-video-recommendations` change plans subtitle-first routing and a text-supported default, but these are not yet the current implementation. Its design excludes autonomous tool execution. This change introduces a separate controller only; the interpreter remains code-controlled and tool-free.
- `RunManifest.collection` currently describes a complete deterministic collection, including mandatory frame/speech settings. It cannot truthfully describe every partial agent run. Existing cleanup also depends on that collection metadata; omitting it without another owned-media registry would leak temporary audio.

The optional Copilot SDK is pinned to 2.0.3. Current adapter tests verify empty effective tool/context sets, denied permissions, bounded cancellation, and durable output. These guarantees cannot simply be replaced with blanket tool approval.

The private acquisition report records 12 successful, decoded, duration-eligible videos. This confirms dataset availability, not current file integrity, description completeness, semantic ground truth, or unseen holdout status.

## Goals / Non-Goals

**Goals:**

- Add a testable agent controller and concrete tool definitions first, independently of live model access.
- Share processing functions, evidence identities, result validation, and media lifecycle semantics between both orchestration paths.
- Make choice measurable without allowing the agent to redefine its own permissions or success conditions.
- Keep all additions opt-in and make synthetic/mocked checks the default development loop.

**Non-Goals:**

- Replacing deterministic commands, changing their defaults, or automatically promoting the agent.
- Remote acquisition, caption scraping, OCR, browser login, new speech services, Telegram, or trip persistence.
- New agent frameworks, subagents, independent verifier agents, arbitrary Python/shell execution, or a plugin ecosystem.
- Reworking existing semantic-grounding experiments or completing the earlier change's remote subtitle feasibility work.
- Running paid trials or processing the 12 reels during proposal creation.

## Decisions

### 1. One package, two entry paths, shared functions

Add proposed modules `agent.py` for controller/session lifecycle, `agent_tools.py` for typed definitions and dispatch, and a small shared collection/workspace boundary extracted from `bundles.py` where required. Keep existing public processing functions and deterministic commands stable.

Add `reels-to-text agent-extract` with local-video, auxiliary-input, model, authenticated-home, output, timeout, and profile settings consistent with the existing CLI. Require explicit `--evidence-mode text-supported|multimodal` initially; do not inherit an unimplemented default or silently reinterpret historical runs.

```text
extract ------> existing deterministic orchestration --+
                                                      |
agent-extract -> isolated controller -> typed tools ---+--> shared evidence functions
                                      |                         |
                                      +--> freeze + manifest <---+
                                                |
                                      isolated interpreter
                                                |
                                      validate + durable reply
                                                |
                                      host-controlled cleanup
```

Alternative: create a second repository or shell wrappers. Rejected because both would duplicate contracts, lifecycle handling, or environment configuration. A separate command is easier to compare and roll back than replacing `extract`.

### 2. The controller gathers; the existing interpreter concludes

The new Copilot session selects evidence tools. `interpret_evidence` calls the existing isolated interpreter once after host prerequisites pass. This intentionally uses an orchestration session plus a separate interpretation request; record both, not just interpreter usage. The controller receives a saved-result handle, not authority to rewrite the Hebrew reply.

Alternative: have the controller directly author the final structured recommendation result. This could reduce a model layer but would mix orchestration with interpretation and require revalidating more existing grounding behavior. Defer that optimization until the two-path comparison identifies an actual benefit.

The host stops new actions when interpretation begins, freezes evidence, and publishes only `SavedRecommendationReply`. Once an attempt is durably marked successful, controller shutdown errors cannot erase that success or trigger repeat interpretation. Report such operational errors separately. A natural-language controller answer before durable interpretation is not extraction success.

Agent-mode interpretation disables automatic transport retries so the one-interpretation budget represents one submitted request. Add a narrow retry-policy parameter if needed; preserve the deterministic adapter's existing retry default.

### 3. Typed tools use a host-bound run context

Use the existing Pydantic contract conventions: reject extra fields, validate finite bounds, and generate SDK argument schemas from those contracts. The host binds the probed video, supplied inputs, speech model/language, sampling settings, source identity, profile snapshot, and output workspace. Tool calls use opaque run-issued identifiers; they cannot supply new paths, URLs, executables, credentials, or profile instructions.

Initial tool definitions:

| Tool | Arguments | Outcome |
| --- | --- | --- |
| `extract_subtitles` | Authorized video identifier | Supplied/embedded discovery outcomes, track metadata, evidence identifiers, bounded cue page |
| `speech_to_text` | Authorized video identifier | Local recognition outcome, language/settings identity, evidence identifiers, bounded segment page |
| `read_description` | Authorized description identifier or the run's omitted-description identifier | Collected untimed evidence or explicit absent outcome |
| `sample_frames` | Authorized video identifier | Frame identifiers/timestamps and retained-artifact handles; allowed only in multimodal scope |
| `read_evidence` | Authorized evidence-set identifier and bounded page selector | Bounded original evidence page with explicit continuation/completeness metadata |
| `interpret_evidence` | Authorized run identifier | Saved-result/attempt handle after host freezing, interpretation, validation, and durable publication |

Every tool result includes operation identity, a typed status, evidence handles, and applicable limitations. Use operation-specific statuses rather than one ambiguous empty list. A failed stage terminates the extraction; a denied or malformed request can return a bounded actionable rejection while consuming its invocation allowance. Never return raw SDK errors or unbounded model-supplied arguments.

Keep complete evidence in the host registry and persisted files. Bound tool replies to 64 KiB of serialized UTF-8 by default, using explicit pages rather than truncating text. The interpreter receives the full frozen evidence view independent of which pages the controller read. If that view exceeds supported request limits, fail preparation explicitly.

Alternative: return raw files and let Copilot read them with built-in tools. Rejected because it expands filesystem authority and makes evidence scope and privacy harder to enforce.

### 4. Hard prerequisites limit unsafe or misleading choices

Host preflight validates duration, auxiliary files, profile, settings, and output permissions before any model request. The controller receives a bounded source summary and the untrusted-data rules, not the repository or authentication files.

Before interpretation require:

- Subtitle discovery completed.
- Every valid explicitly supplied subtitle and description is retained; omission cannot be an agent shortcut.
- Recognition completed when audio exists and captions are missing, unusable, or unverified. Initially coverage remains unknown unless a separately validated host policy establishes otherwise.
- Any requested optional stage completed successfully; failures cannot be erased by skipping evidence.
- The scope and omitted sources are explicit. In multimodal scope frame collection is optional agent choice, but no sampled frames means a no-visual-analysis notice. Text-supported scope never permits sampling.

Require subtitle discovery before `speech_to_text`; out-of-order requests receive prerequisite errors without side effects. Preserve caption/ASR conflicts rather than imposing source authority. No remote subtitle tool is registered in this change.

These conservative gates deliberately leave less agent freedom for the initial version. Choosing descriptions, inspecting evidence pages, and choosing optional visual collection are experimental orchestration choices, not a promise of large ASR savings. Broader recognition-skip policies would require separate evidence and approval.

### 5. Separate allowlisted session configuration

Reuse SDK runtime/authentication setup where safe, but keep separate explicit controller and interpreter session policies. Do not remove the interpreter's deny-all hooks or relax its regression tests.

The controller registers only the six named application tools. Disable built-ins, inherited instructions, MCP servers, skills, plugins, agents, repository hooks, host Git operations, schedules, cross-session memory, and context discovery as in the existing isolation boundary. Verify the effective registry matches the expected names and schemas before sending evidence; unexpected tools or context fail closed. Allow named application dispatch only, while rejecting unrelated permission requests.

Use the pinned installed SDK's actual public registration APIs. First validate schema delivery, pre-dispatch interception, effective registry inspection, and async callback cancellation with local/mocked tests. A small bounded live check belongs to implementation only after explicit live invocation. If SDK 2.0.3 cannot enforce the boundary, report the exact blocker rather than enabling all tools or silently upgrading.

### 6. Host budgets, idempotency, and cancellation

Initial configurable defaults are 12 tool invocations, one submitted interpretation request, a 1,800-second whole-run deadline, existing 120-second media deadlines, a 1,200-second recognition deadline, and a 180-second interpretation deadline. Each stage uses the smaller of its configured limit and remaining run time. Defaults are conservative starting settings, not service-level or monetary guarantees.

Count every attempted dispatch, including malformed requests, policy denials, evidence pages, and cache hits. Count top-level controller and interpreter SDK requests separately before submission. A controller request can contain multiple internal inference rounds: report those when observable and never equate a top-level request ceiling to a token, billing, or dollar ceiling. If exact inference-level limits are unavailable, say so; tool count plus elapsed-time limits remain hard host boundaries.

Use a per-run cache keyed by operation, source SHA-256, auxiliary-input identity, and effective settings. Equivalent concurrent calls share one in-flight operation; completed calls return stable identifiers. Do not cache failures as absence, repeat failed recognition automatically, or change settings inside a run. Repeated successful interpretation returns the same saved handle, never another model request.

Serialize mutation and freeze/finalization through a run lock. Local subprocess work must remain cancellable: cancellation cannot merely abandon a worker thread while FFmpeg or recognition continues. Reuse bounded subprocess ownership/termination, wait for owned child completion, then close the SDK session/runtime. Test deadlines during active local work and during the nested interpretation.

### 7. Compatible evidence and truthful agent metadata

Retain an ordinary supported `EvidenceBundle` and `RunManifest` so inspection and reinterpretation keep working. Persist `manifest.json` atomically before interpretation, and never mutate it after freezing. Agent-selected scope uses only attempt-visible evidence; excluded frame identifiers must not pass result validation.

Store partial stage state, effective scope, omissions, tool trace, usage summaries, and an explicit temporary-media registry in a versioned `agent-run.json` sidecar. Do not fabricate deterministic `CollectionMetadata` for skipped work; an agent manifest can have `collection=None`. Checkpoints and final sidecar records use atomic publication; traces exclude hidden reasoning, credentials, and raw provider payloads.

Extract the owned-target deletion/protected-path checks from `cleanup.py` into a shared helper. Existing `cleanup_media` continues deriving targets from legacy/deterministic metadata unchanged; the agent supplies validated targets and protected inputs from its typed sidecar/context. Ordinary `reinterpret_bundle` must also recognize a validated agent sidecar for post-success cleanup, so recovery after failed agent interpretation does not leak registered audio. Malformed agent metadata is an explicit error, never a reason to delete more or silently skip required cleanup.

Reuse a mode-aware interpreter if the pending text-mode work has landed. Otherwise add only explicit attempt-scope support needed here, preserving current deterministic defaults and old-bundle meanings. Do not copy prompts/validators or silently exclude frames that an attempt claims to include. Text-supported replies, including empty results, disclose unanalysed visuals.

### 8. Private paired evaluation with honest holdout labels

Add a local comparison harness, not a CI benchmark that makes paid calls. Default to preflight/dry-run. Use `.tools\evaluation\soclip-batch-20261204\report.json` to locate existing assets and verify hashes; never fetch the recorded URLs. Use local case identifiers in tracked examples, never private content.

Prepare a reproducible eight-development/four-held-out split before new tuning. Record historical exposure; examples already used in earlier experiments are not genuinely unseen. If all 12 have been inspected, call the reserved four a retrospective holdout and keep unseen-data generalization unverified. Freeze expectations before candidate outputs; annotate recommendations, supported claims, uncertainty, negative/incidental mentions, and scope-dependent omissions.

Run paired cases with the same input hashes, model/profile snapshots, local ASR settings, and explicit evidence scope. Record code revision plus dirty-diff identity when applicable. Distinguish full collection runs from reinterpretation-only tests, cold from warm cache, and controller from interpreter usage. A historical output with mismatched configuration is not the baseline.

Use development cases for bounded tuning, freeze a candidate, then evaluate the reserved subset without feeding its outputs back into the same claimed holdout score. Preserve failed, exhausted, and not-run cases in the denominator/report. A changed candidate after seeing holdout output is a new development iteration, not fresh holdout evidence.

Live invocations display per-run limits, maximum admitted top-level SDK requests, scope, and data disclosure before proceeding. No background tuning loop or fresh provider adoption is authorized. Report semantic quality, failures, latency, usage availability/units, and tool choices; no automatic winner promotion.

## Risks / Trade-offs

- Extra controller inference increases latency and usage -> retain deterministic mode, expose limits, and include full orchestration overhead in reports.
- Conservative recognition prerequisites limit apparent adaptability -> measure actual choices; do not weaken coverage guarantees to manufacture savings.
- Host tools remain powerful despite model isolation -> validate run-bound identifiers at dispatch and keep all file/subprocess authority in shared code.
- Metadata or cleanup divergence could leak or delete media -> share cleanup guards and test agent failure followed by ordinary retained-bundle recovery.
- The earlier extraction change is still active -> keep shared changes narrow, preserve defaults, and reconcile landed mode support rather than implementing a second version.
- Twelve reels are small and previously used -> freeze expectations and splits, label retrospective holdouts, and avoid broad accuracy claims.
- SDK custom-tool semantics might differ from current documentation -> verify the pinned build before remote work and stop rather than broadening permissions.

## Migration Plan

1. Implement typed contracts, host context, synthetic tests, and an isolated controller factory; no default changes or live calls.
2. Wire shared stage functions, idempotent dispatch, evidence persistence, and cleanup, then add the opt-in CLI.
3. Keep all existing tests passing and verify a local synthetic extraction/recovery lifecycle with mocked provider responses.
4. Prepare the private dataset and freeze the comparison configuration; run deliberately bounded live checks only on explicit invocation.
5. Present comparison evidence. Any default switch or baseline removal is a separate user decision and change.

Rollback is to stop using `agent-extract`; existing commands and supported saved bundles remain usable. Do not delete historical evidence or attempts.
