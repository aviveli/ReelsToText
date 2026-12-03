# Task 1: Foundation and Feasibility

## What we completed

Task 1 now covers steps 1.1 through 1.4. Its purpose was to set up the project,
prove that Copilot can interpret text and images, and define the data contracts
before building the video-processing pipeline.

### 1.1 - Set up the Python project

We created:

- A Python application package under `src\reels_to_text`.
- A basic `reels-to-text` command that currently displays help.
- A `pyproject.toml` file declaring the package, dependencies, and tooling.
- An isolated `.venv` for Python dependencies.
- Tests using **pytest**, plus formatting and linting using **Ruff**.
- Git exclusions for local dependencies, tools, runtime state, and run output.

This gives us a consistent place to build and check the application. It does not
yet provide a command that processes a real video.

### 1.2 - Verify Copilot text-and-image interpretation

We installed FFmpeg and ffprobe locally under `.tools` and installed the Python
Copilot SDK in the virtual environment.

We built `scripts\check_copilot.py` and ran a controlled experiment:

1. Generate a synthetic image containing the name `HARBOR42`.
2. Supply synthetic speech text saying, "I recommend this cafe."
3. Send that text and image together to the vision-capable `claude-haiku-4.5` model.
4. Require a structured response and validate it.

The model recovered the image-only name, combined it with the speech, returned a
Hebrew description, and cited both evidence identifiers at the expected timestamp.
No private video or project files were sent.

#### Authentication and isolation

A **separate Copilot home** means app-specific configuration and session storage
under `.tools\copilot-home`, not a separate account. Browser sign-in used the
existing account, with credentials managed by Copilot and the system keychain.

The SDK's `empty` mode deliberately disables keychain access, so it could not use
that browser login. With approval, we used normal `coding-agent` mode with explicit
restrictions instead.

Before sending evidence, runtime inspection confirmed no exposed tools, inherited
instruction sources, MCP servers, skills, plugins, or agents. Memory and
cross-session context were disabled, and permission requests were denied.
The successful experiment produced **zero tool calls and zero permission requests**.

Interpretation is still a remote operation: selected text and images go to Copilot
and consume Copilot usage. Local transcription will not make the entire pipeline
offline.

#### Image-limit decision

Available models advertised limits below the planned maximum of 40 sampled
frames. We agreed to use **labeled contact sheets**: several frames combined into
each image, with original evidence IDs and timestamps.

The updated plan requires preserving every original frame and failing explicitly
rather than silently dropping frames. Contact-sheet generation is planned for a
later task; it is not implemented yet.

### 1.3 - Define evidence, results, and validation rules

We used Pydantic to introduce version-1 data contracts in
`src\reels_to_text\models.py`.

| Contract | What it represents |
| --- | --- |
| Evidence bundle | Source identity, video duration, timestamped text, and frame references |
| Recommendation | A name or an explicit unknown name, category, description, evidence citations, and optional details |
| Extraction result | The versioned list of recommendations, including a valid empty list |

Recommendations require evidence references. Optional details have their own
references, and an unnamed recommendation must include an uncertainty note.

### 1.4 - Support post descriptions without inventing timestamps

We extended the contracts to schema version 2. A supplied post description is now
a separate `post_description` evidence kind with its own identifier, retained
text, and supplied-file path/hash plus optional URL provenance.

Unlike speech, subtitles, and frames, the description has no position on the
video timeline. We therefore use two distinct citation shapes:

```json
{"evidence_id": "speech-1", "timestamp_seconds": 3.0}
```

```json
{"evidence_id": "description-1"}
```

For example, "I recommend Harbor Cafe" might appear only in the supplied
description. A version-2 result can cite that description alone, without
pretending the recommendation appeared at `00:00` in the video. Description-only
support means the recommendation relies on the description; it does not remove
the video requirement from the planned CLI.

We updated the Pydantic models and custom validation to:

- Allow timed and untimed citations together in version-2 results.
- Validate both recommendation citations and optional-detail citations.
- Reject timestamps on description citations, including an explicit `null`.
- Reject missing timestamps on speech, subtitle, and frame citations.
- Reject unknown evidence identifiers, unsupported schema versions, and invalid
  timed timestamps rather than returning an empty result.
- Continue reading valid version-1 data with its original timed-only meaning,
  without upgrading versions or rewriting saved files.

The interpretation request now has an optional `descriptions` list containing
only each description's identifier, kind, and text. Its local file path/hash and
URL provenance stay outside the provider-facing request. Blank descriptions are
rejected; nonblank text, including surrounding whitespace and newlines, is kept
unchanged. Neither these contracts nor their validators read files or fetch URLs.

Version compatibility is enforced explicitly: version-1 bundles cannot contain
description evidence, and version-1 results cannot contain untimed citations.
New description evidence and untimed citations require version 2.

The focused contract suite covers description-only and mixed-source support,
incorrect citation timing, source metadata excluded from interpretation input,
and byte-for-byte unchanged version-1 fixture files after reading.

Reading the optional description file, checking its UTF-8 encoding and 64-KiB
limit, and computing its hash are still task 2.5, not part of 1.4.

## Understanding 1.3 with an example

Think of the contracts as forms with required fields and rules.

Collected evidence might look like this:

```text
speech-1: "I recommend this cafe." - seconds 2 to 4
frame-1: An image showing "HARBOR42" - second 3
```

The AI's answer should then look conceptually like:

```text
Name: HARBOR42
Description: A cafe recommended by the creator
Supporting evidence: speech-1, frame-1
Timestamp: 3 seconds
```

This is a simplified illustration, not the complete JSON schema. The actual result
contract has a Hebrew-description field and timestamped evidence references.

Our validation checks the returned data before it can be accepted:

| Returned data | Outcome |
| --- | --- |
| A correctly structured recommendation citing existing evidence | Pass structural validation |
| A citation to nonexistent `frame-99` | Reject |
| A negative, nonfinite, or beyond-duration timestamp | Reject |
| A recommendation without evidence references | Reject |
| Malformed JSON or an unsupported schema version | Reject |
| A correctly structured empty recommendation list | Accept: no recommendations found |

An empty result must be explicit and valid. Broken output must never be silently
turned into "nothing found."

### What validation cannot prove

These checks do **not** prove that the name is actually visible in the cited image,
that the recommendation is factually correct, or that its Hebrew description is
good. Structural correctness and factual correctness are different things.
Real-video quality evaluation remains a later task.

### What the interpretation interface means

`src\reels_to_text\interpretation.py` defines a typed `Interpreter` interface:

```text
Collected text/descriptions + contact-sheet images/mappings + duration + profile
                                  |
                                  v
                            AI interpreter
                                  |
                                  v
                         Structured JSON response
                                  |
                                  v
                   Validate against the evidence bundle
```

This defines the handoff between the application and the AI provider. The request
does not include source-file identity, credentials, or tools.

`validate_result` parses the JSON and checks citation identifiers and timestamp
bounds against the bundle. The production SDK adapter that performs this handoff
is a later task; defining the interface is not the same as implementing it.

## What is Pydantic?

**Pydantic is a Python library for defining and validating data. It is not AI.**

For example:

```python
from pydantic import BaseModel, ConfigDict, Field


class ExampleRecommendation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    name: str
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)


# Valid: the fields have the expected types and the timestamp is nonnegative.
valid = ExampleRecommendation(name="HARBOR42", timestamp_seconds=3.0)

# Invalid: "yesterday" is not a numeric timestamp; raises ValidationError.
invalid = ExampleRecommendation(name="HARBOR42", timestamp_seconds="yesterday")
```

This small example is not our complete production model. It shows the mechanism:

- `BaseModel` lets us declare the expected fields.
- Type annotations describe the allowed data types.
- `Field` adds constraints, such as a nonnegative, finite timestamp.
- Strict mode avoids silently converting incompatible types.
- `extra="forbid"` rejects unexpected fields.

Pydantic validates structure and field rules. Our application code adds checks
that require the actual evidence bundle, such as whether a cited identifier
exists and whether a timestamp exceeds the video's duration.

Pydantic does not decide which cafe to recommend and does not verify AI claims.

## Historical checkpoint after 1.3

Steps **1.1 through 1.3 are complete**, with **50 passing tests** and passing
formatting/lint checks. Overall change progress is **3 of 17 tracked tasks**.

We stopped before section 2. Media probing and extraction, local transcription,
contact-sheet generation, the production SDK adapter, saved run bundles, cleanup,
and normal Hebrew replies are not implemented yet.

## Checkpoint after 1.4

Steps **1.1 through 1.4 are complete**. The focused contract suite has **83 passing
tests**, with passing formatting/lint checks. Overall change progress is **6 of
19 tracked tasks**, including the separately completed 2.1 and 2.2 work.

This update implements the description contracts and validation only. It does not
add description-file collection, speech recognition, contact-sheet generation,
or a production AI interpretation command.
