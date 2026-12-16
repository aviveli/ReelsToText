# Task-summary convention

After completing a task group, create or update its summary before handing off.
If an individually requested subtask is completed, update the corresponding
group summary and distinguish completed work from the remaining subtasks.

Keep the explanation understandable without reading the implementation:

- **What we completed:** exact task/subtask scope and what users can now do.
- **Architecture:** the decisions, responsibilities, boundaries, and reasons.
- **Technical big picture:** how the code components interact, with an ASCII
  flow diagram or a short file/responsibility table where useful.
- **Each subtask:** what it added or changed and how it fits the overall design.
- **Checks and limitations:** distinguish implemented behavior from mocked checks,
  live verification, planned integration, and unresolved limitations.
- **Checkpoint:** completed subtasks, overall change progress at that checkpoint,
  and the next unfinished area.

The historical `task1.md` through `task4.md` summaries are under
`uploaded-video-recommendations\`; preserve their contents as historical checkpoints.
Use `<change-name>\task<N>.md` for each change so task numbering does not
overwrite summaries from another change. Update an existing summary when its
group gains completed subtasks; do not silently rewrite historical results.

For the agent change, start with `add-tool-driven-agent\task1.md`, followed by
`add-tool-driven-agent\task2.md` for shared evidence operations and retained run state.
