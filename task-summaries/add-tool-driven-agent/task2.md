# Task 2: Shared Evidence Operations and Retained Run State

## What we completed

Steps **2.1 through 2.5 are complete** for `add-tool-driven-agent`.
The controller's collection tools now connect to the existing local processing
functions through a preflighted Python API. They collect subtitles, local speech,
supplied descriptions and optional frames, provide bounded evidence pages,
reuse completed work, and retain inspectable partial-run checkpoints.

This is not yet a complete agent extraction command. Connecting the real
interpreter, freezing the final manifest, recovery cleanup and lifecycle
acceptance are group 3. The opt-in CLI and private comparison remain later work.
Existing deterministic commands and interpreter isolation remain unchanged.

## Architecture: what changed and why

The agent still chooses operations rather than gaining filesystem or shell
authority. Trusted host code validates actual inputs and settings, then binds
them to the opaque resource IDs introduced in task 1.

Collection reuses the same subtitle, speech, description and frame semantics as
the deterministic pipeline. Blocking media work runs in an application-owned
subprocess tree instead of a thread that could continue after its async caller
is cancelled. This establishes local worker ownership; it does not complete the
whole-run deadline and shutdown acceptance planned for group 3.

Complete evidence stays separate from the controller's bounded view. Pagination
and text fragments control reply size without changing original evidence IDs
or discarding text. Caching belongs to the host, so repeated model requests
cannot launch duplicate recognition or change the run's effective settings.

Partial agent state uses a versioned sidecar rather than pretending every
deterministic collection stage ran successfully. A checkpoint is not a frozen
manifest, a validated interpretation, or permission to delete temporary media.

## Big picture: how the code works

```text
Authorized local inputs + explicit scope/settings/profile
                           |
                           v
preflight_agent validates, hashes and snapshots supplied text
                           |
                           v
AgentCollection binds handlers to one AgentDispatcher
                           |
                           v
Request validation + prerequisites + run-binding/cache checks
                           |
             +-------------+----------------+
             |                              |
             v                              v
Supplied-text snapshot             Owned local worker
                                   shared subtitle/speech/frame functions
             |                              |
             +-------------+----------------+
                           |
                           v
Complete evidence registry -> bounded controller pages/fragments
                           |
                           v
Atomic agent-run.json checkpoint: stages, scope, trace and ownership
```

### Main code boundaries

| File | Responsibility |
| --- | --- |
| `src\reels_to_text\workspace.py` | Shared unique-run creation and source hashing |
| `src\reels_to_text\bundles.py` | Existing bundle collection/loading and shared manifest publication boundary |
| `src\reels_to_text\agent_collection.py` | Input preflight, concrete handlers, worker ownership, run binding, cache and checkpoints |
| `src\reels_to_text\agent_worker.py` | Private subprocess entry point delegating to existing processing functions |
| `src\reels_to_text\agent_evidence.py` | Lossless byte-bounded evidence pagination |
| `src\reels_to_text\agent_state.py` | Typed version-1 sidecar, safe usage fields and atomic persistence |
| `src\reels_to_text\agent_tools.py` | Controller page/fragment contracts and cache-hit outcomes |
| `src\reels_to_text\agent.py` | Existing dispatch gates plus cache-hit traces and checkpoint hooks |
| `tests\test_agent_collection.py` | Preflight, shared handlers, pagination, caching, retained-state and worker checks |

## What each subtask delivered

### 2.1 - Share collection helpers and preflight authorized inputs

Unique workspace creation and SHA-256 source identities moved into shared
helpers. Manifest publication and supplied-subtitle collection now have named
reusable boundaries; deterministic collection retains its existing behavior.

`preflight_agent(...)` revalidates settings, loads the profile, probes the local
video, records its hash, validates supplied subtitle/description files and
creates a writable unique run. It performs no controller or interpreter call.

Supplied text and provenance are snapshotted before orchestration. Handlers do
not reopen agent-selected paths, and changed video identities fail explicitly
before or after local collection instead of silently following replacement data.
Input files are not modified.

### 2.2 - Connect subtitle, supplied-description and local-speech handlers

The handlers delegate to existing collectors rather than implementing a second
parsing or recognition pipeline. Embedded and supplied subtitle tracks retain
separate provenance. Descriptions remain untimed, preserve their text and
supplied-file identity, and do not authorize fetching embedded links.

The host still requires subtitle discovery before recognition. Parsed captions
do not establish verified speech coverage: audio requires supplementary local
recognition before interpretation. Caption and ASR disagreements remain separate
evidence rather than overwriting either source.

No audio, no recognized speech and recognizer failure remain distinct outcomes.
A selected-stage failure stops the run, without an empty-success result or
fallback speech provider. Valid empty supplied tracks retain their metadata
without claiming that subtitle cues were collected.

### 2.3 - Add optional frames and lossless bounded evidence access

Frame requests use the existing audio-independent sampling function and preserve
its original frame IDs and timestamps. Text-supported runs deny sampling;
multimodal runs may choose it. Runs without collected frames explicitly report
no visual analysis. Sampling is not described as OCR or exhaustive visual coverage.

The evidence registry sizes serialized UTF-8 replies against the configured
limit, normally 64 KiB. Pages include explicit continuation metadata; callers
follow `next_page` with the returned `page_size` unchanged.

A single oversized cue or description is represented by `text_fragment` items.
Each fragment keeps the original evidence ID, kind, character offset and total
character count, plus the original interval for timed text only. Concatenating
fragments reconstructs the text; these are not new citation IDs. The complete
evidence remains available independently of pages the controller reads.

### 2.4 - Cache equivalent requests within a bound run

The cache identity includes the operation, source and supplied-evidence
identities, profile, effective settings and run binding. Serialized dispatch and
the collection cache lock ensure concurrent/repeated requests share one
collection result instead of launching duplicate workers.

Cache hits retain evidence-set IDs and evidence IDs but receive a distinct
dispatch operation ID. They still consume invocation allowance and appear as
cache hits in the trace. Failed or invalid outcomes are not cached as absence.
Changing bound settings or inputs cannot quietly reuse a different configuration
inside the same run.

### 2.5 - Persist truthful private run state

`RUN\agent-run.json` is a typed version-1 sidecar. It retains complete collected
evidence, protected input identities, model/profile and effective settings,
stage states/timings, effective scope, omissions, tool traces and cache hits.
Stages that were not run are not fabricated as successes.

Owned temporary audio is explicitly registered before speech work starts, so
failure does not erase its ownership record. This prepares recovery cleanup;
it does not enable sidecar-driven deletion yet.

Checkpoints use a pending file, flush/fsync and atomic replacement. Write failure
is explicit and preserves the previous canonical checkpoint; pending files may
remain for inspection. Checkpoint errors after a committed saved interpretation
are recorded separately rather than erasing the durable success.

The sidecar excludes authenticated-home configuration, credentials, private model
reasoning and raw provider diagnostics. Worker stderr is not retained. Evidence,
profiles, local paths and worker request/result files remain private retained
data, not encrypted storage, and have no automatic expiry.

Admitted model-request allowances are distinct from actual submissions and
billing. Unobserved submission, inference, token and provider-unit measurements
remain `null`, not zero or an invented monetary cost. Ordinary and legacy bundle
loading does not depend on reading or rewriting the new sidecar.

## Checks and limitations

During implementation, the full repository suite passed **516 tests, with 24
skipped**. After the final focused additions, the agent selection passed **107
tests**. These are separate runs, not additive totals. Repository lint,
formatting and diff-whitespace checks passed.

Most collection/SDK checks use synthetic inputs and mocked workers or providers.
A real local collection subprocess exercised the no-audio path without model or
media-tool access. This does not establish live ASR quality, live controller
compatibility, exhaustive process-tree cancellation, or real-video semantic quality.

No live model calls or private 12-reel processing were performed. There is still
no `agent-extract` CLI. `AgentCollection` requires later interpretation integration
to produce a saved reply; its sidecar is not the final `manifest.json`.

## Checkpoint after task 2

All five task-2 checkboxes are complete: **9 of 24 tasks overall** for
`add-tool-driven-agent` (`spec-driven`).

The next unfinished group is interpretation, cancellation and recovery:
freeze/publish the evidence view, connect isolated interpretation, enforce its
submission policy, complete lifecycle shutdown checks and share safe recovery
cleanup. The deterministic extraction path remains available unchanged.
