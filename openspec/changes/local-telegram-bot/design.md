# Design

## Context

See proposal.md for motivation and specs/telegram-intake/spec.md for the behavior contract. The existing CLI recognizes supported social links, downloads public videos through SoClip, and runs the extraction flow that produces a Hebrew reply. The bot must preserve those boundaries and leave Telegram polling responsive during slow media and model work.

## Goals / Non-Goals

**Goals:**
- Keep Telegram as a thin local intake and reply adapter around existing link validation, acquisition, and extraction.
- Limit access to private chats with users on a local allowlist.
- Provide clear progress and distinguish download from extraction failures.

**Non-Goals:**
- Accept Telegram video uploads, save trips, or host the application remotely.
- Add browser sessions, platform login, or a new acquisition provider.
- Add group access.
- Change extraction behavior or the existing evidence and interpretation contracts.

## Decisions

- **Use long polling from a local bot process.** This avoids an inbound webhook and public endpoint. Validate the bot token configuration and allowlist before polling.
- **Store the allowlist in an ignored local file.** Use `.tools\telegram-allowed-users.json`, which `.gitignore` already excludes. Store a JSON object with `users`, `admins`, and `denied` lists of positive decimal Telegram user IDs. Every admin is also a user. Compare each sender's numeric ID, not their username. Ignore messages outside private chats. An environment variable was rejected because the running bot cannot see changes to it without a restart.
- **Reload the allowlist for each update.** Read the file before each authorization check so that changes take effect without a restart. If the file is missing, empty, or invalid at startup, do not poll. If it becomes invalid while the bot runs, reject all messages and log the problem locally until the file is valid again.
- **Manage the allowlist with local commands.** Provide `reels-to-text-bot allow add <id> [--admin]`, `allow remove <id>`, and `allow list`. `add` clears a denial, and `remove` also removes admin status. Reject IDs that are not positive decimal numbers. Report duplicates and missing IDs without changing the file. Write a temporary file and replace the original atomically so the bot never reads a partial list. Start the bot with `reels-to-text-bot run`. The allowlist commands never read or print the token.
- **Approve access requests in Telegram.** A private message from an unlisted, non-denied user without a pending request creates a request. The bot sends every admin the requester's name, username, and ID as plain text, with inline approve and deny buttons. The callback data holds only the action and the ID. On a button press, reload the allowlist and accept the decision only from a current admin. The first decision wins. Save approvals in `users` and denials in `denied`, notify the requester, edit every admin's request message to show the outcome, and answer later presses as already handled. Keep pending requests in memory: after a restart, a requester can ask again. Persist denials so a denied user does not notify admins again. Poll for `message` and `callback_query` updates only.
- **Keep Telegram handling separate from the extraction pipeline.** Validate chat and sender before dispatch. Reuse existing social-link recognition and the same acquisition/extraction services as the CLI rather than scraping Telegram messages in the media layer or shelling out to a second CLI process.
- **Run one extraction job at a time across all users.** Keep polling while the background worker runs. If another approved user sends a link, report busy without sharing active job details. Do not queue the link. Send progress, errors, and results only to the private chat that submitted the job. At shutdown, wait for or cancel owned work. Do not report a cancelled job as successful.
- **Map pipeline stages to brief progress updates.** Acknowledge before starting remote acquisition, then report acquisition and extraction separately. Send the validated Hebrew reply only after successful extraction. Keep technical diagnostics local and send bounded, user-safe errors.
- **Send the reader layout, not the evidence reply.** Render the validated result with the same structure as `final-reply.md`: numbered recommendations with icons, details, uncertainty notes, cautions, the source link, and the reader note. Use Telegram HTML (`b`, `i`, and `a` only) because Telegram cannot show list, paragraph, or `bdi` tags. Omit evidence identifiers and timestamps. They stay in `reply.txt` and the run files. Keep each line self-contained so that splitting at line boundaries keeps tags balanced. If Telegram rejects a chunk, send it again as plain text.
- **Keep access and credentials local.** Read the bot token from an environment variable or an ignored local configuration mechanism; never place it in evidence, messages, or ordinary logs. Do not retain Telegram chat content beyond what is required for processing. Explain SoClip URL acquisition and Copilot evidence transmission in startup help.
- **Do not infer privacy from generic provider errors.** Use a private/login-required explanation only if the acquisition layer exposes a reliable provider signal. Otherwise report retrieval failure and point to the existing local CLI path for a video the user can access.
- **Add the Telegram client as an explicit optional dependency.** Keep the existing CLI install and commands independent of Telegram. Provide a dedicated bot entry point and document local setup and startup without adding automatic credential creation or network calls during installation.

## Risks / Trade-offs

- [The provider may not distinguish private posts from other download failures] -> Use neutral retrieval wording unless a reliable typed signal exists.
- [Telegram stops clients from receiving a long reply in one message] -> Split the already formatted Hebrew reply at safe text boundaries and preserve the original order.
- [A PC sleep or process stop interrupts work] -> Report that processing stopped when possible; require the user to resubmit after restart rather than imply durable job recovery.
- [The token or allowlist is invalid] -> Stop before polling and report a local configuration error without printing the token.
- [The bot reads the allowlist while a command rewrites it] -> Replace the file atomically so readers see either the old or the new complete list.
- [Concurrent updates could race with job state] -> Protect the single active-job transition so only one accepted request can start work.
- [Unknown users could flood admins with requests] -> Notify admins once per pending request, and never again for denied IDs.
- [A forged or stale button press could grant access] -> Accept a decision only from a sender who is an admin on the reloaded allowlist, and only for a pending request.

## Migration Plan

Install the optional Telegram dependency. Set the `TELEGRAM_BOT_TOKEN` user environment variable. Add yourself with `reels-to-text-bot allow add <id> --admin`. Start the bot with `reels-to-text-bot run`. To roll back, stop the process and uninstall the optional dependency. The existing CLI workflow remains unchanged.
