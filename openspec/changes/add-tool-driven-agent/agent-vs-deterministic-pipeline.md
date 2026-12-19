# Task 5: Agent vs. deterministic pipeline

**Decision pending.** Choose how to collect evidence for a single reel. Zakira
scene selection with host-decoded boundary frames is already chosen for visual
collection. We are not comparing frame samplers or changing production defaults.

## What could each approach win?

| Approach | Potential advantage | What could go wrong |
| --- | --- | --- |
| **Deterministic pipeline:** code follows a fixed collection policy | Predictable coverage, no controller request, fewer failure points | Collects unnecessary frames on speech-led reels in multimodal mode |
| **Agent pipeline:** a controller chooses among permitted tools | Can skip unnecessary visual work while retaining useful recommendations | Can miss a name shown only on screen, spend extra calls, or fail before interpretation |

Both use the same final interpreter. The agent must discover subtitles before
recognizing available audio, retain supplied evidence, and cannot rewrite the
reply. In text-only mode neither path may use frames. In multimodal mode the
agent may skip them. Skipping frames without losing quality is an efficiency
win only if the savings outweigh controller overhead. It is not a quality win.

## Experiment order

1. **Protect the comparison.** Verify the 12 local videos and descriptions
   offline. Freeze eight development and four reserved cases before tuning.
   Record prior exposure and label reused cases retrospective. Never download
   replacements or use reserved outputs to improve the candidate.
2. **Explore the minimum useful output first.** Using synthetic or development
   examples, agree on what counts as one recommendation, which details matter,
   what a short Hebrew summary may claim, and how to show sources, uncertainty
   and empty results. Defer layout, storage and cross-reel merging. The reviewer
   approves expected items, exclusions and source-backed details from the
   originals before seeing candidate answers. Mark visual-only facts separately.
3. **Clarify the agent's job.** Review its goal and tool descriptions: what
   each tool returns, when it is required, when frames may resolve missing
   information, and when collection is complete. Do not treat fluent speech as
   proof that no visual-only facts exist. Preserve host constraints. Record the
   original and revised instructions; allow one targeted revision after the
   development smoke run, not an open-ended tuning loop.
4. **Pair the runs.** Pin inputs, code, interpreter prompt/model, profile,
   speech settings and allowed scope. Give the deterministic evaluation path
   the same Zakira version and policy. Record actual evidence delivered, cache
   state and controller settings. Separate text-only from multimodal results.
   Flag mismatched configurations; do not rank historical runs as matched pairs.
5. **Run only with explicit approval.** Disclose remote data and set a request
   ceiling covering both model layers. Start with a small development smoke
   run, then compare the final candidate on all eight development cases.
   Freeze it and evaluate the reserved four once. Keep failures and budget
   skips visible. Report development and reserved results separately.

## How to judge each pair

| Measure | Review rule |
| --- | --- |
| Supported recall | Count distinct expected recommendations recovered out of those in the agreed scope. Report correct empty results separately. |
| False positives and duplicates | Count invented, incidental or discouraged items listed as positive, and repeated entries for one subject. |
| Details | Record missing key facts, unsupported claims and facts attached to the wrong item separately. |
| Grounding | Verify each cited source supports the claim, attribution and timing are correct, and conflicts remain uncertain. |
| Hebrew readability | Review without pipeline labels where possible: 1 = misleading or hard to follow, 3 = usable with edits, 5 = concise and ready to save. |
| Reliability and overhead | Report successes out of planned runs, failures by stage, not-run cases, elapsed time, cache hits, controller/interpreter requests and available usage. Separate full runs from reinterpretation. Missing usage is not zero. |

For each material difference, trace **tool choice -> evidence delivered ->
claim in the reply**. For example, if a name is missing, check whether frames
were skipped, the name was unreadable, or the interpreter ignored a readable
frame. A visual-only name is outside text-only scope, but skipping frames in
an agreed multimodal run does not remove it from the expected answer. If both
paths supplied identical evidence, mark the cause of differing replies unknown
unless further evidence explains it.

## Decision and conclusion

Prioritize grounded, correctly associated recommendations over extra detail or
polish. Compare recall after examining serious errors, then weigh reliability,
latency and usage. Prefer the deterministic pipeline on a quality tie unless the agent
demonstrates a meaningful net operating benefit. If results differ by reel type,
report that pattern rather than declaring a universal winner.

After evaluation, write `comparison-conclusion.md` beside this plan. Record the
recommended approach or an inconclusive result, where each path won or lost,
the evidence explaining those outcomes, overhead, holdout limitations and what
would change the decision. Keep raw reports and case content private. A default
switch requires a separate decision.
