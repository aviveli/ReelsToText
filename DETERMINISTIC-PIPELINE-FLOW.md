# Deterministic pipeline flow

Python controls the collection order. No agent chooses which tools to call.
Copilot interprets the evidence only after the application saves it locally.
The collection order is fixed, but the model can produce different replies.

## Production flow

Each box starts with its role. Follow `extract` for the full pipeline, or use `collect-evidence` to stop before any remote request.

```mermaid
flowchart TD
    X["CLI command: extract"] --> P
    C["CLI command: collect-evidence"] --> P

    subgraph Local["1. Local evidence collection"]
        P["Host code: Check the video and record its identity"]
        P --> D["Host code: Read the optional post description"]
        D --> S["Host code: Collect supplied and embedded subtitles"]
        S --> F["Local tool: FFmpeg samples frames at intervals"]
        F --> A{"Host check: Does the video have audio?"}
        A -->|Yes| W["Local tool: FFmpeg extracts audio"]
        W --> T["Local AI model: faster-whisper transcribes speech"]
        A -->|No| N["Host code: Record no_audio"]
        N --> B["Local data: manifest.json and frame images"]
        T --> B
    end

    B -->|collect-evidence| Stop["CLI output: Print the run directory and stop"]
    B -->|extract| Load
    R["CLI command: reinterpret"] -->|Existing run directory| Load

    subgraph Interpret["2. Interpretation and output"]
        Load["Host code: Load and check the saved evidence"]
        Load --> Prep["Host code: Prepare text, image sheets and profile instructions"]
        Prep --> AI["Remote AI model: Copilot produces structured recommendations"]
        AI --> Check{"Host check: Are the result and evidence references valid?"}
        Check -->|No| Fail["Host code: Record the failure and retain evidence"]
        Check -->|Yes| Save["Host code: Render the Hebrew reply and save both files"]
        Save --> Files["Local data: result.json and reply.txt"]
        Files --> Clean["Host code: Clean up temporary media"]
        Clean --> Print["CLI output: Print the saved Hebrew reply"]
    end
```

`reinterpret` starts a new interpretation attempt without reopening the original video or repeating collection.
`inspect-bundle` reads the saved evidence locally without calling Copilot.

## Production versus the comparison

The [comparison](src/reels_to_text/evaluation.py#L96) used a different fixed schedule to give both paths the same visual backend.
It did not change production defaults.

| Step | Production `extract` | Fixed comparison schedule |
| --- | --- | --- |
| Caller | Python calls processing functions directly. | Python calls the same dispatcher as the [agent](AGENT-TOOL-FLOW.md), without a controller. |
| Collection order | Description, subtitles, frames, speech. | Description, subtitles, speech if audio exists, then frames in multimodal mode. |
| Frame selection | FFmpeg samples at intervals. | Zakira selects scenes. FFmpeg adds the first and last decoded frames. Text-supported runs skip frames. |

## Where to find the code

| Stage | Implementation |
| --- | --- |
| Command routing and collection order | [CLI](src/reels_to_text/cli.py#L414) and [`collect_evidence`](src/reels_to_text/bundles.py#L167) |
| Text and images | [Description](src/reels_to_text/descriptions.py#L20), [subtitles](src/reels_to_text/subtitles.py#L247), and [frame sampling](src/reels_to_text/frames.py#L46) |
| Speech recognition | [Audio extraction](src/reels_to_text/speech.py#L53) and [local transcription](src/reels_to_text/speech_worker.py#L60) |
| Interpretation | [`reinterpret_bundle`](src/reels_to_text/extraction.py#L13), [image sheets](src/reels_to_text/contact_sheets.py#L23), and [Copilot adapter](src/reels_to_text/copilot_adapter.py) |
| Hebrew output | [Validation and rendering](src/reels_to_text/rendering.py#L80) and [saved files](src/reels_to_text/attempts.py#L126) |
