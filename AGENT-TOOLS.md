# ReelsToText agent tools

The controller can call six tools for one local video. Select a tool name to open its Python handler.
See [Tool flow](AGENT-TOOL-FLOW.md) for the callers, dependencies, and execution order.

| Tool | When to use it | What it returns |
| --- | --- | --- |
| [`extract_subtitles`](src/reels_to_text/agent_collection.py#L552) | Required for every run, before speech recognition. | The status of supplied and embedded subtitle tracks, plus available timed cues. It does not read text in pixels. |
| [`speech_to_text`](src/reels_to_text/agent_collection.py#L579) | Required if the video has audio, even with subtitles. | Timed speech from local `faster-whisper`, or an explicit `no_audio` or `no_speech` result. |
| [`read_description`](src/reels_to_text/agent_collection.py#L591) | Required if the caller supplied a post description. | The untimed text that the host validated during preflight, or `absent`. It does not open links. |
| [`sample_frames`](src/reels_to_text/agent_collection.py#L603) | Optional in multimodal mode. Useful for signs, lists, missing names, and phrases such as "this way." | Frame IDs and timestamps. The host keeps the images for the interpreter. This tool does not perform OCR. |
| [`read_evidence`](src/reels_to_text/agent_collection.py#L634) | Optional when the controller needs another page to decide what to collect. | A page of existing text or frame metadata. It does not collect new evidence. |
| [`interpret_evidence`](src/reels_to_text/agent_collection.py#L639) | Call once after collection, even if no recommendation is apparent. | A result ID after the host validates and saves the Hebrew reply. This ends the run. |

## Where to make changes

- **Goal and stopping rules:** [controller instructions](src/reels_to_text/agent.py#L55).
- **Tool names, descriptions, and input and output types:** [tool catalog](src/reels_to_text/agent_tools.py#L219).
- **Connection between each name and its handler:** [handler registry](src/reels_to_text/agent_collection.py#L274).
- **Prerequisites, scope, and budgets:** [host dispatcher](src/reels_to_text/agent.py#L213). A change to a tool description does not change these checks.
