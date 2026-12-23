# Task 3: Extraction, progress, failures, and disclosure

## What we completed

- **3.1:** `link_extraction.extract_social_link` runs the same pipeline as `extract` with its defaults: share-link resolution, SoClip download (with the provider title as description evidence), `collect_evidence` with `frame_mode="none"`, and `extract_bundle` with targeted scope and the `travel` profile. The bot runs it in a daemon worker thread, so polling, `/help`, and busy replies stay responsive.
- **3.2:** Each job sends a status message to its own chat and edits it as the job moves from downloading to extracting to done. Then the bot sends the Hebrew reply. Long replies are split at paragraph, line, or hard boundaries within Telegram's 4096-character limit, with their order and content preserved.
- **3.3:** Failures map to distinct Hebrew messages, and the status never shows "done" after a failure:
  - A download failure gets a neutral message and the local CLI fallback. It does not claim that the post is private.
  - A confirmed private post (a typed `PrivateContentError`) gets the private-post message and the same fallback.
  - A failure after download gets the extraction-failure message, which says it is not an empty result.
  - Any other error gets a generic failure message.

  Error details go only to the local log.
- **3.4:** `/start` and `/help` disclose that the link goes to SoClip and that selected speech, subtitles, description, and frames can go to Copilot. Tests show that this text and the log output exclude the token.

## Technical big picture

```
job task (event loop)                 daemon thread
---------------------                 -------------
send ACK (status message)
run extractor ---------------------> resolve + download   --> LinkAcquisitionError
                                     on_stage("extracting") --> edit status (thread-safe)
                                     collect + interpret  --> LinkExtractionError
wait for progress edits
edit status: done or failure
send reply chunks
```

Progress callbacks from the thread use `run_coroutine_threadsafe`. The job waits for them before the final edit, so messages arrive in order.

## Checks and limitations

Tests cover message order and chat isolation, long-reply splitting, each failure class with raw details hidden, the pipeline's acquisition and extraction error mapping, the `extract` defaults it passes, the disclosure text, and token redaction. SoClip documents no private-post error ([docs](https://soclip.dev/docs)). Nothing raises `PrivateContentError` yet, so live private posts get the neutral download message. Successful runs with cleanup or operational issues still deliver the reply and log the issue locally.

## Checkpoint

Subtasks 3.1 to 3.4 are complete, and 13 of 13 tasks are complete overall.
