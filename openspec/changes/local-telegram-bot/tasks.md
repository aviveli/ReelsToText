# Tasks

## 1. Bot Setup and Lifecycle

- [x] 1.1 Add an optional Telegram dependency and local bot entry point; verify the existing CLI still installs and its help command remains unchanged.
- [x] 1.2 Read `TELEGRAM_BOT_TOKEN` and load `.tools\telegram-allowed-users.json` at startup. Test one ID, multiple IDs, and a missing, empty, or invalid file. Verify configuration errors prevent polling and do not expose the token.
- [x] 1.3 Add `reels-to-text-bot allow add`, `remove`, and `list` with atomic file replacement. Test adding, removing, duplicate and missing IDs, invalid IDs that leave the file unchanged, and that the commands never read the token.
- [x] 1.4 Implement `reels-to-text-bot run` with local long polling and graceful shutdown; verify the bot starts without a webhook and stops polling cleanly using mocked Telegram updates.

## 2. Access Control and Link Intake

- [x] 2.1 Check the sender's numeric ID and private chat type before dispatch. Reload the allowlist for each update. Test that multiple approved users can submit links, that added and removed IDs take effect without a restart, and that unlisted users, group messages, and an allowlist that becomes invalid cannot start acquisition.
- [x] 2.2 Reuse supported social-link recognition and reject unsupported inputs; test supported Instagram, TikTok, and Facebook links dispatch while unsupported links never trigger network calls.
- [x] 2.3 Allow one active job across all users. Test that a second approved user's link gets a generic busy response and does not start or queue a job.

## 3. Extraction, Progress, and Replies

- [x] 3.1 Connect accepted links to existing acquisition and extraction services in a background worker; test polling remains responsive while mocked extraction is pending.
- [x] 3.2 Send progress, errors, and the Hebrew reply only to the private chat that submitted the job. Test chat isolation, message order, and safe splitting of long replies.
- [x] 3.3 Handle inaccessible/private acquisition and extraction failures without false success or raw diagnostics; test generic download failures use neutral wording, confirmed private signals use the private-content message, and extraction errors remain distinct.
- [x] 3.4 Add tests for startup disclosure and verify the link-to-SoClip and evidence-to-Copilot notices contain no credentials.

## 4. Documentation and Integration

- [x] 4.1 Document bot setup, startup, processing disclosures, and the CLI fallback. Show the `allow add`, `remove`, and `list` commands and state that changes apply without a restart. Verify each command against the implementation.
- [x] 4.2 Run the focused Telegram tests and existing social-link/CLI tests; verify the complete suite passes with `python -m pytest`.

## 5. Access Requests Approved in Telegram

- [x] 5.1 Change the allowlist file to `users`, `admins`, and `denied` lists. Add `allow add --admin`, clear denials on `add`, remove admin status on `remove`, and mark admins in `allow list`. Test each transition and that invalid files remain unchanged.
- [x] 5.2 Send each new access request to every admin with name, username, ID, and approve and deny buttons. Test single notification for pending and denied users, the requester's acknowledgement, and the no-admin fallback log.
- [x] 5.3 Handle approve and deny button presses from current admins only. Test that the allowlist is updated, the requester is notified, every admin message is edited, a non-admin press changes nothing, and a second press is reported as already handled.
- [x] 5.4 Update the README for admin setup and in-Telegram approval. Run the full suite with `python -m pytest`.

## 6. Reader-Formatted Telegram Reply

- [x] 6.1 Render the validated result as Telegram HTML with the `final-reply.md` layout and no evidence identifiers. Send it with HTML formatting, and fall back to plain text for a rejected chunk. Test the layout, HTML escaping, absent IDs, safe splitting, and the fallback. Run the full suite with `python -m pytest`.
