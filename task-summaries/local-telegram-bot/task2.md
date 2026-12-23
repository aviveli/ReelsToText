# Task 2: Access control, link intake, and the single job

## What we completed

- **2.1:** The bot checks the chat type and the sender's numeric ID before it does any other work. Only private chats from allowlisted IDs proceed. It rereads the allowlist for every message. Unlisted senders and group messages are ignored silently, and the console logs the unlisted ID with the exact `allow add` command. If the allowlist becomes invalid while the bot runs, it rejects everyone and logs the problem.
- **2.2:** The bot takes the first `http(s)` URL in the message and checks it with the existing `parse_social_video_url`. Unsupported links get an explanation and are never fetched. A message without a link gets a short prompt. `/start` and `/help` return the disclosure text.
- **2.3:** One job runs at a time across all users. The job slot is reserved before any `await`, so two updates cannot both start work. A link that arrives while a job runs gets a generic busy reply with no details of the other job, and it is not queued.

## Technical big picture

```
getUpdates --> incoming_from_update --> BotService.handle
                                         |
         not private / not allowlisted --+--> ignore (local log only)
         /start, /help ------------------+--> HELP_MESSAGE
         no link / unsupported link -----+--> explanation, no fetch
         job already active -------------+--> BUSY_MESSAGE
         supported link -----------------+--> create the job task (task group 3)
```

`BotService` depends only on a small `Transport` protocol (`send_message` and `edit_message`). Tests therefore use a fake transport and fake extractors instead of Telegram.

## Checks and limitations

Tests cover two approved users, unlisted users, group chats, IDs added and removed without a restart, corrupt and empty allowlists while the bot runs, five supported link forms (including share links and tracking parameters), and unsupported or missing links. A blocking extractor shows that a second user's link gets the busy reply, is not queued, and is not processed after the first job ends.

## Checkpoint

Subtasks 2.1 to 2.3 are complete, and 13 of 13 tasks are complete overall.
