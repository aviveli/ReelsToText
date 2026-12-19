# How the agent calls the tools

The **controller** chooses tools. The **host** checks each request and runs the Python handler.
The **interpreter** receives the collected evidence and writes the Hebrew reply. It cannot call tools.

**Where do skills fit?** The repository's OpenSpec skills help developers plan and implement changes.
They do not call the [six extraction tools](AGENT-TOOLS.md) at runtime.
The application disables SDK skills in both the [controller](src/reels_to_text/agent.py#L663) and the [interpreter](src/reels_to_text/copilot_adapter.py#L490).

## Who calls what

```mermaid
flowchart TD
    CLI["CLI command: agent-extract"] --> P["Host code: Preflight validates local inputs and issues IDs"]
    P --> C["Agent: The controller chooses a tool"]
    C --> D["Host code: The dispatcher checks IDs, scope, prerequisites and budgets"]
    D --> S["Tool: extract_subtitles"]
    D --> A["Tool: speech_to_text"]
    D --> T["Tool: read_description"]
    D --> V["Tool: sample_frames"]
    S --> E["Data: Collected evidence"]
    A --> E
    T --> E
    V --> E
    E -->|Status and first page when available| C
    D --> R["Tool: read_evidence"]
    R -->|Another page from existing evidence| C
    D --> I["Tool: interpret_evidence"]
    E -->|All collected evidence| I
    I --> H["AI model: The isolated interpreter writes the Hebrew reply"]
    H --> O["Host code: Validate and save the reply"]
```

The arrows show calls and data flow, not a mandatory sequence. Collection tools do not call one another.
The [controller](src/reels_to_text/agent.py#L485) requests each step through the [dispatcher](src/reels_to_text/agent.py#L314).

## Example: a video with audio and a supplied description

1. [Preflight](src/reels_to_text/agent_collection.py#L89) reads the local description. `read_description` makes that snapshot available as evidence.
2. `extract_subtitles` checks the subtitle tracks. The host requires this step before `speech_to_text`.
3. `speech_to_text` recognizes the audio. The controller instructions put speech before frames.
4. In multimodal mode, the controller can request `sample_frames` to resolve a clue such as "go that way." Text-supported mode forbids frames.
5. The controller can use `read_evidence` between steps. The interpreter receives all collected evidence, including pages the controller did not read.
6. `interpret_evidence` freezes the evidence and starts interpretation. The controller stops after success and cannot rewrite the saved reply.

### Inside `speech_to_text`

| Step | Code |
| --- | --- |
| Dispatch the tool and check its cache | [Handler registration](src/reels_to_text/agent_collection.py#L280) and [cache logic](src/reels_to_text/agent_collection.py#L449) |
| Start a local collection worker | [`speech_to_text`](src/reels_to_text/agent_collection.py#L579) calls [`_collect`](src/reels_to_text/agent_collection.py#L493), which uses [`run_collection_worker`](src/reels_to_text/agent_collection.py#L179) |
| Route the request to transcription | [Worker routing](src/reels_to_text/agent_worker.py#L43) calls [`transcribe_video`](src/reels_to_text/speech.py#L157) |
| Extract audio and run recognition | [FFmpeg audio extraction](src/reels_to_text/speech.py#L53) and [recognition worker launch](src/reels_to_text/speech.py#L104) |
| Turn audio into timed text | [`recognize`](src/reels_to_text/speech_worker.py#L60) loads the local model and calls [`model.transcribe`](src/reels_to_text/speech_worker.py#L79) |

## Other callers

The [fixed comparison schedule](src/reels_to_text/evaluation.py#L96) calls the same dispatcher without a controller.
It always requests frames in multimodal mode. Both comparison paths use [Zakira scenes and decoded boundary frames](src/reels_to_text/zakira.py#L428).

The [production deterministic pipeline](src/reels_to_text/bundles.py#L167) calls processing functions directly, not the agent tools. It keeps its original frame sampler.
