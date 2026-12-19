# ADR 0001: Keep the deterministic pipeline as the default

**Status:** Accepted

**Date:** 2026-12-19

> **We added an AI decision-maker, but it made almost exactly the decisions we had already programmed.**

## Decision

Keep Python in charge of evidence collection for `extract`. Keep the AI interpreter for Hebrew recommendations and retain `agent-extract` as an opt-in alternative.

This decision concerns **who chooses the collection steps**, not whether to use AI or keep the tools.

## What the agent actually did

We compared a fixed schedule with an AI controller on 12 reels. Both paths used the same tools, speech settings, Zakira frame policy, and final interpreter.
The controller reversed the first two steps but skipped no collection work.

```text
Fixed schedule                 Agent controller
--------------                 ----------------
read_description               extract_subtitles
extract_subtitles              read_description
speech_to_text                 speech_to_text
sample_frames                  sample_frames
interpret_evidence             interpret_evidence
```

Each path called all four collection tools on every reel. Neither called `read_evidence` for more pages.
Both reached `interpret_evidence` on 11 reels. The same reel exceeded the scene limit on both paths.

| Measurement across 12 reels | Fixed schedule | Agent controller |
| --- | ---: | ---: |
| Valid saved replies | 11/12 | 10/12 |
| Controller requests | 0 | 12 |
| Interpreter requests | 11 | 11 |
| Input tokens | 163,523 | 320,185 |
| Total elapsed time | 844 s | 935 s |

The agent used nearly twice as many input tokens without a consistent improvement in recommendations.
Local processing times varied, so the controller alone does not explain the 91-second difference.

## Why the agent had little room to improve

The host required subtitle discovery, transcription when audio existed, and collection of any supplied description.
The controller could skip frames in multimodal mode. It requested them every time.

The controller could decide **whether to sample frames**, but not **which frames to inspect**.
It received frame IDs and timestamps, not pixels. It could not request a closer view or investigate a gap after interpretation.

For example, a speaker said "this direction" while a sign identified the exit.
Both paths sampled frames before and after the sign appeared. Once the agent requested frames, it had no way to recover the missing sign.

In seven of the ten pairs with two saved replies, the interpreter received identical inputs.
When those replies differed, we could not credit the controller for a better answer.
The agent's additional validation failure also occurred with identical inputs.

## What we keep

| Component | Role after this decision |
| --- | --- |
| [Production pipeline](DETERMINISTIC-PIPELINE-FLOW.md) | Calls processing functions directly and keeps its interval-based frame sampler. |
| Shared processing code | Handles descriptions, subtitles, FFmpeg audio extraction, local Whisper transcription, evidence storage, and interpretation. |
| [Six tool interfaces](AGENT-TOOLS.md) and [agent controller](AGENT-TOOL-FLOW.md) | Remain available through `agent-extract`. The fixed comparison schedule also uses the tool interfaces, without the controller. |
| Zakira and the comparison harness | Support scene-based collection and future comparisons. The experiment did not compare Zakira with the production sampler. |

## When to reconsider

The [comparison](openspec/changes/add-tool-driven-agent/comparison-conclusion.md) covered eight development reels and four retrospective cases. It does not establish performance on unseen reels or rule out other agent designs.

The next useful experiment is a **hybrid pipeline**. Keep routine collection deterministic. Give an agent a specific unresolved question, such as which exit the speaker indicated.
Test whether targeted frame requests or crops recover the answer with a valid citation.

Reconsider the default if the agent reliably recovers missing facts on fresh reels or skips expensive work without losing accuracy.
Until then, the fixed schedule avoids an extra model request per reel.
