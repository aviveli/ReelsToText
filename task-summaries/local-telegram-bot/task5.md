# Task 5: Access requests approved in Telegram

## What we completed

- **5.1:** The allowlist file is now a JSON object with `users`, `admins`, and `denied` lists. The earlier plain list still loads as `users`. `allow add <id> --admin` approves an admin or promotes an existing user. `add` also clears a denial, `remove` also removes admin status, and `list` marks `(admin)` and `(denied)`. A file with an admin who is not a user, or an ID that is both approved and denied, is invalid and never overwritten.
- **5.2:** A private message from an unlisted user who is not denied and has no pending request starts an access request. Every admin gets one plain-text notice with the user's name, @username, and numeric ID, plus approve and deny buttons. The requester is told that the request was sent, and later messages get a "still pending" reply without notifying admins again. If no admin exists or none can be reached, the bot logs the name, username, ID, and the `allow add` command, and tells the requester that a request cannot be sent now.
- **5.3:** For each button press, the bot reloads the allowlist and accepts the decision only from a current admin. The first decision wins:
  - Approval saves the ID to `users` and sends the requester the welcome and help text.
  - Denial saves the ID to `denied`, so admins are never notified about that user again, even after a restart.

  Every admin's notice is edited to show the outcome without buttons. Later presses get "already handled", and non-admins (including the requester) get a refusal.
- **5.4:** The README describes admin setup, the Telegram approval flow, and the new `allow` options. Each documented command was run in a temporary directory.

## Architecture

```
unlisted private message --> denied?        --> ignore
                         --> pending?       --> "still pending" to requester
                         --> new request    --> notice + buttons to each admin
                                                   |
admin presses button --> admin on reloaded file? --no--> refuse
                         --> pending request?  --no--> "already handled"
                         --> save users/denied --> notify requester, edit all notices
```

Pending requests live in memory in `BotService._requests`. A request is reserved before any `await`, so repeated messages cannot notify admins twice. Callback data holds only `approve:<id>` or `deny:<id>`. Polling now also receives `callback_query` updates. If an ID is approved locally while its request is pending, the request is dropped on that user's next message.

## Checks and limitations

New mocked tests cover the file format, legacy lists, promotion, clearing a denial, the one notification per request, buttons, pending replies, approval and denial flows (including the decision persisting after a restart), refusal of non-admin and self presses, unreachable admins, and dispatch of `callback_query` updates. The full suite passes: 916 passed and 32 real-media checks skipped. Bot-side writes and local `allow` commands can race if both change the file at the same moment. Atomic replace keeps the file valid, but one change can be lost. Buttons were not exercised against live Telegram.

## Checkpoint

Subtasks 5.1 to 5.4 are complete. 17 of 17 tasks are complete overall. Next, do a live run, then review and archive the change.
