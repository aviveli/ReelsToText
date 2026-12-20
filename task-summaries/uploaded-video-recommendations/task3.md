# Task 3: Interpretation and Readable Results

## What we completed

OpenSpec marks **all ten subtasks (3.1 through 3.10) complete**. The pipeline
validates recommendations, saves readable Hebrew replies, and supports
reinterpretation from retained evidence. It now also supports three evidence
scopes, structured recommendations, and targeted visual lookup. The default
remote model is `claude-sonnet-5.5`.

| Subtask | Current behavior |
| --- | --- |
| 3.1-3.5 | The isolated Copilot adapter interprets evidence with the selected profile. The application validates the result, renders Hebrew, and saves each attempt separately. |
| 3.6 | New extraction defaults to `targeted`. `text-only` sends only text. `multimodal` sends retained text and contact sheets of selected frames. |
| 3.7 | The structured result groups steps and options under one procedure, keeps cautions separate, and preserves distinct picks and their citations. The CLI saves an evidence-rich `reply.txt` and reader-friendly `final-reply.md` and standalone `final-reply.html`. Both reader copies preserve source attribution and description-only name uncertainty, include a source link when available, and disclose that details were not checked against external sources. |
| 3.8 | Bundles and replies record the evidence scope and distinguish no search, no match, and lookup failure. Reinterpretation preserves earlier attempts and does not collect evidence again. |
| 3.9 | The first request returns a text draft and up to four specific visual questions. Each question needs a valid timed speech or subtitle cue. The prompt recognizes unresolved directions across languages. |
| 3.10 | One local capture batch can keep the cited frame and add a later frame in the same cue. Each window is at most five seconds, with at most eight frames in one additional request. The application retains the text draft if the visual request fails. |

Targeted and text-only reinterpretation send no images. Use explicit
`--evidence-scope multimodal` to use retained frames. Older bundles without
a saved scope keep their legacy multimodal behavior.

Synthetic tests with real FFmpeg and mocked Copilot responses cover both a sign
that resolves the gap and an irrelevant sign that leaves it unknown. An offline
replay on the taxi reel captured the readable Exit A sign at 9.0 seconds.
This verifies capture, not live model recognition. See [Task 5](task5.md).

## Historical checkpoint: 3.1 through 3.5

At this checkpoint, steps 3.1 through 3.5 established the interpretation path:
combine collected evidence, ask Copilot for grounded recommendations, validate
the response, produce a readable Hebrew reply, and save a separate durable
attempt. Existing evidence can be re-interpreted with another profile without
processing the original video again.

Steps **3.1 through 3.5 are marked complete** in OpenSpec. The previously
unchecked 3.1/3.2 entries have been reconciled with their completed implementation.
This is **not yet real-reel quality acceptance**, which remains task 5.1.

### 3.1 - Connect the isolated Copilot SDK adapter

We added `src\reels_to_text\copilot_adapter.py` and contact-sheet preparation in
`contact_sheets.py`.

The adapter sends collected speech, subtitles, sampled images, and optional post
descriptions together. The default vision model is `claude-haiku-4.5`, with a
configurable 180-second interpretation timeout.

Each transport attempt uses a fresh isolated session. Inherited instructions,
agents, skills, plugins, MCP servers, memory, and tool access are disabled and
checked before sending. Permission/tool attempts fail interpretation. Only a
transient transport failure can receive one retry; timeouts and invalid results
do not.

**Contact sheets** combine multiple labeled frames into each image to fit the
selected model's advertised limits. Every selected frame keeps its original
evidence ID and timestamp, and original sampled images remain unchanged.
Sheets and their tile-to-frame mapping are retained per attempt. If all frames
cannot fit, preparation fails rather than silently dropping any.

Interpretation is remote: selected text and images go to Copilot and consume
provider usage. Original source identities and authentication credentials are
not part of the evidence request. URLs in evidence are text, not fetch commands.

### 3.2 - Add editable extraction profiles

We added default **travel** and dining-focused **restaurants** profiles, plus
loading of custom local UTF-8 JSON profiles through `profiles.py`.

A profile defines its name, recommendation categories, and category guidance.
It does not remove evidence or override application-owned rules for citations,
uncertainty, source attribution, classification, or Hebrew output. Invalid
profiles fail explicitly instead of falling back silently.

### 3.3 - Validate results and format readable Hebrew

`extract_recommendations` connects the SDK response to result validation and the
renderer in `src\reels_to_text\rendering.py`.

The normal reply preserves evidenced name spellings, adds Hebrew descriptions,
shows supporting citations, and attributes claims to the video or supplied
description. Unknown names require uncertainty; unsupported optional details
remain absent. Conflicting evidence must not become an invented certain answer.

Video citations show video-relative times. Description-only recommendations
instead show a Hebrew post-description source label, without inventing `00:00`.
A valid empty result produces an explicit Hebrew no-recommendations message.

Malformed output, unknown references, incorrect citation timing, and missing
Hebrew in required reply fields produce errors, not an empty success.
Classification and factual grounding still depend on model quality; structural
validation alone cannot prove them.

### 3.4 - Save durable results and attempt provenance

We added `src\reels_to_text\attempts.py`. Each attempt retains:

| File | Purpose |
| --- | --- |
| `attempt.json` | Status, model, profile snapshot, effective instructions, and failure stage/type when applicable |
| `result.json` | Validated structured recommendations |
| `reply.txt` | Evidence-rich readable Hebrew reply in UTF-8 |
| `final-reply.md` | Reader-facing Hebrew copy with numbered recommendations and right-to-left list direction |
| `final-reply.html` | Standalone, styled browser page with a copy button for RTL plain-text messages, including numbers, meaning-based emojis, bullets, and the source URL |
| Contact sheets and mapping | Inspectable visual evidence actually prepared for that attempt |

Model settings and profiles are snapshotted before asynchronous interpretation.
Outputs use exclusive temporary files, flush/fsync, and atomic replacement.
The canonical status becomes `succeeded` **only after both outputs are committed**.
Partial files or `pending`/`unvalidated` status are not completed extraction.

Storage failures are explicit and do not retry the model. Failed attempts retain
diagnostic stage/type without copying raw SDK diagnostics or credentials.
New attempts never replace earlier successes.

### 3.5 - Extract and re-interpret through the CLI

We added a retained-evidence orchestration helper in `extraction.py` and two
commands:

| Command | Purpose |
| --- | --- |
| `extract` | Collect a new evidence bundle, then interpret it and save a Hebrew reply |
| `reinterpret` | Interpret an existing retained bundle into a new attempt |

Both support bundled or custom profiles, an explicit authenticated Copilot home,
a configurable remote model, and an interpretation timeout. `--model` on
`extract` still selects the **local speech model**; `--copilot-model` selects the
**remote vision model**.

Re-interpretation needs no original video, supplied subtitle/description files,
FFmpeg, or speech inference. It uses retained text and frames, works after the
run directory is relocated, and leaves the manifest and earlier outputs unchanged.
Supported legacy version-1 manifests remain readable without rewriting them.

Normal standard output contains the Hebrew reply. Remote-processing disclosure,
saved locations, and errors go to standard error. Failed loading, interpretation,
validation, or storage produces a nonzero exit without a normal reply or
saved-success claim.

### Interpretation path at this checkpoint

```text
Local video + optional subtitle/description files
                        |
                        v
        Local collection and retained bundle
                        |
                        v
      Text + labeled contact sheets + profile
                        |
                        v
        Remote Copilot interpretation
                        |
                        v
      Validate result and render Hebrew reply
                        |
                        v
         Save a new durable attempt
```

Changing the profile starts again from the **retained bundle**, not the original
video. For example, a travel extraction can later be reconsidered with restaurant
guidance, including recommendations supported only by its retained description.
This changes interpretation, not the collected evidence or model weights.

After completing the speech/FFmpeg setup and using an already authenticated
Copilot home:

```powershell
.\.venv\Scripts\reels-to-text.exe extract 'C:\videos\my reel.mp4' `
  --output '.tools\runs' --model '.tools\speech-models\ivrit-turbo' --language he `
  --description-file 'C:\videos\my reel.description' `
  --copilot-home '.tools\copilot-home'

.\.venv\Scripts\reels-to-text.exe reinterpret '.tools\runs\run-<printed-unique-id>' `
  --profile restaurants --copilot-home '.tools\copilot-home'
```

Replace the run placeholder with the directory printed during extraction.
Attempts live under `RUN\attempts\attempt-<unique-id>`.

### Checks and limitations at this checkpoint

Focused checks cover isolation, complete 40-frame delivery, profile invariants,
validation/rendering, durable publication order, simulated write/fsync/rename
failures, and preservation of earlier successful attempts.

At the Task 3 checkpoint, the CLI/bundle/adapter/attempt selection passed **122 tests**. Its
extraction-to-reinterpretation check used a real synthetic silent video and
FFmpeg, with mocked Copilot responses. It removed the original inputs, relocated
the bundle, changed the profile, and verified that retained descriptions still
worked without media processing or original-file reads. This is not a live-model
quality or performance measurement.

Important remaining boundaries:

- Sampling/contact-sheet resizing can miss brief content or obscure small names.
- Schema validation and Hebrew-letter checks do not prove accurate recognition,
  recommendation classification, factual grounding, or fluent Hebrew.
- More supplied reels belong to **task 5.1 evaluation**, not model fine-tuning.
- Temporary-media cleanup is covered separately by **task 4.1**, now marked
  complete. Task 3 itself does not delete media; original inputs and retained
  evidence must remain preserved.
- Private text/images can remain in bundles and replies; keep run output outside Git.

### Progress at this checkpoint

Steps **3.1 through 3.5 are marked complete** in OpenSpec.
Current overall tracked progress after the checklist correction is **16 of 19
tasks**, including the separately completed task 4 work.

The CLI can now produce saved Hebrew recommendations and re-interpret retained
evidence. Media lifecycle and operational documentation are covered by task 4;
real-reel acceptance and final full-slice verification remain task 5.
