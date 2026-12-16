# Task 1: Agent Creation and Typed Tool Definitions

## What we completed

Steps **1.1 through 1.4 are complete** for `add-tool-driven-agent`.
We created the agent's controlled execution foundation: the tools it can request,
the isolated Copilot session that exposes them, and the host code that decides
whether a request is valid and allowed.

This is not yet a working agent-based video extraction command. The real media
handlers, retained agent metadata, CLI integration, and 12-reel comparison are
later tasks. The existing deterministic extraction flow remains unchanged.

This summary is separate from `task-summaries\uploaded-video-recommendations\task1.md`, which describes the
earlier `uploaded-video-recommendations` change.

## Architecture: what changed and why

Previously, Python decided the processing steps and Copilot interpreted the
collected evidence. We are adding another orchestration path in the same project:
Copilot can request application tools, while Python retains authority over inputs,
permissions, execution limits, and successful completion.

The distinction is:

**The agent proposes the next operation; the host decides whether to execute it.**

We did not give Copilot a shell, arbitrary file access, or permission to run our
scripts freely. Instead, it sees six named operations with narrowly defined inputs.
Those operations will ultimately call the same Python processing functions used
by the deterministic pipeline, rather than duplicate their implementations.

The intended separation has two AI roles:

| Role | Responsibility | Authority |
| --- | --- | --- |
| Controller | Choose evidence-gathering tools and request interpretation | Only registered, run-scoped application tools |
| Interpreter | Turn collected evidence into grounded recommendations | Existing isolated interpretation path, with no tools |

This preserves the interpreter's existing isolation and validation behavior.
It can also add model overhead: a controller request is additional to the
interpretation request. We have not demonstrated better quality, speed, or cost.

## Big picture: how the code works

```text
Trusted host binds inputs and settings
                 |
                 v
RunResources issues opaque IDs for this run
                 |
                 v
controller_session verifies the allowed tools and isolated context
                 |
                 v
Copilot requests a named tool with typed arguments
                 |
                 v
AgentDispatcher validates arguments, resource ownership, and prerequisites
                 |
                 v
Allowed async handler runs within host limits
                 |
                 v
Typed, bounded outcome returns to the controller
                 |
                 v
interpret_evidence returns a committed SavedRecommendationReply
                 |
                 v
Host verifies the saved files; finish() returns the saved reply
```

The controller/session and dispatch machinery exist now. Real input preflight
and real evidence/interpretation handler wiring are not connected in this slice.
Tests exercise the flow using fake async handlers and mocked SDK sessions.

### Main code boundaries

| File | Responsibility |
| --- | --- |
| `src\reels_to_text\agent_tools.py` | Tool names, argument/result contracts, generated schemas, resource IDs, and run-bound request validation |
| `src\reels_to_text\agent.py` | Agent settings, isolated session creation, dispatch state, prerequisites, budgets, deadlines, and saved-reply checks |
| `tests\test_agent_tools.py` | Invalid arguments, strict settings, generated schemas, and cross-run resource rejection |
| `tests\test_agent.py` | Mocked SDK registration, isolation, unexpected authority, abort, and session cleanup |
| `tests\test_agent_dispatch.py` | Synthetic tool sequences, failures, deadlines, finalization, and the executable offline README example |

## What each subtask delivered

### 1.1 - Define strict settings, resource IDs, and six tools

We added Pydantic contracts for tool inputs and outcomes. Their schemas describe
the permitted arguments to Copilot; the host also validates each actual request.
Unknown fields and invalid values are rejected rather than silently converted.

`RunResources.issue(...)` generates opaque run, video, and description IDs.
The host retains the relationship between these IDs and the real inputs.
An ID from another run is not authorized, even if its format is valid.
Tools accept these IDs instead of arbitrary paths, URLs, executables, or credentials.

The six definitions are:

| Tool | Purpose |
| --- | --- |
| `extract_subtitles` | Collect supplied and supported embedded subtitle evidence |
| `speech_to_text` | Request local recognition after subtitle discovery |
| `read_description` | Read the authorized supplied description as untimed evidence |
| `sample_frames` | Request timestamped frames only in authorized multimodal scope |
| `read_evidence` | Read a bounded page from an authorized evidence set |
| `interpret_evidence` | Request final interpretation after required collection |

Typed outcomes distinguish conditions such as collected evidence, absent
subtitles, unsupported tracks, no audio, and no recognized speech.
Evidence pages have explicit continuation metadata and do not expose frame paths.
Implementing actual collection and pagination adapters remains later work.

### 1.2 - Create an isolated controller-session factory

`controller_session(...)` uses the pinned Copilot SDK 2.0.3 to register the six
application callbacks in a fresh temporary working/configuration directory.
It checks existing authentication; it does not sign in or switch providers.

Built-in and MCP tools, inherited instructions, agents, skills, plugins,
schedules, and cross-session memory are disabled. The host checks the effective
tool names, descriptions, and argument schemas before allowing evidence submission.
Unexpected tools, altered metadata, or inherited context fail the session.

Only the registered application callbacks bypass interactive permission prompts.
Their requests still pass through host validation. This is not blanket approval
for shell commands or filesystem access. Unrelated permission requests are denied.

The existing interpreter's no-tool policy was not relaxed. Factory verification
used SDK mocks; this is not proof of live runtime compatibility.

### 1.3 - Enforce run state, prerequisites, limits, and finalization

`AgentDispatcher` sits between a tool request and its trusted async handler.
It validates the request, checks its resource binding, enforces scope/order,
and serializes handler execution.

For example:

- Speech requested before subtitle discovery returns the missing prerequisite.
- Frame sampling in text-supported scope is rejected.
- Interpretation cannot omit required speech or explicitly supplied descriptions.
- Explicitly supplied subtitles cannot be reported as simply absent.
- A selected handler failure stops the run instead of becoming empty evidence.
- Evidence changes are rejected after interpretation freezes the run.

The state machine distinguishes gathering, interpreting, succeeded, failed,
and cancelled runs. Defaults include 12 attempted tool invocations and a
1,800-second whole-run deadline, with shorter operation-specific deadlines.
Rejected requests count toward the invocation budget. Async handler cancellation
is covered; real subprocess ownership and termination remain later integration.

Finalization requires more than the controller saying "done." The interpretation
handler must return `SavedRecommendationReply`. The dispatcher checks the
matching `attempt.json`, `result.json`, and `reply.txt` under this run's attempt
directory, including the canonical successful status.

These checks verify the committed handoff, not semantic truth. Connecting the
real interpreter and evidence-based citation validation remains later work.
Repeated successful interpretation requests reuse the saved result handle.
General evidence caching remains task 2.4.

`run_controller(...)` submits one top-level controller request and ignores its
free-form answer as an extraction result. Only the saved reply can be returned
as success. A later controller shutdown problem does not overwrite saved success.

### 1.4 - Explain the foundation API and provide an offline example

The README now documents the tool contracts, host/session boundaries, limits,
and unfinished integration work.

Its runnable Python example uses fake handlers only. It demonstrates a rejected
early speech request, successful synthetic subtitle discovery, and denied frame
sampling in text scope. It performs no media processing or model calls and does
not pretend to produce a completed extraction.

The documentation distinguishes a **top-level SDK request** from internal model
inference rounds, tokens, or billing units. One controller request can involve
multiple internal model rounds. Current tool/time limits are not an exact
monetary cap.

## Checks and limitations

The focused agent, existing interpreter-adapter, and CLI selection passed
**157 tests, with 2 skipped**. Repository lint and formatting checks passed.
The README's offline example is also executed by a test.

No live model calls or 12-reel processing were performed. In-memory dispatch
traces exist, but persisted agent traces and usage telemetry are later work.
There is no `agent-extract` CLI command yet.

## Checkpoint after task 1

All four task-1 checkboxes are complete: **4 of 24 tasks overall** for
`add-tool-driven-agent` (`spec-driven`).

The next group connects shared evidence operations and retained run state.
The existing deterministic commands and interpreter remain available unchanged.
