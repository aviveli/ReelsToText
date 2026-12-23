# Task 1: Bot setup, configuration, and lifecycle

## What we completed

- **1.1:** Added the optional `telegram` extra (`python-telegram-bot>=22,<23`) and the `reels-to-text-bot` entry point. The existing `reels-to-text` CLI and its help are unchanged.
- **1.2:** `reels-to-text-bot run` reads `TELEGRAM_BOT_TOKEN` and loads `.tools\telegram-allowed-users.json` before any network call. A missing or malformed token, or a missing, empty, or invalid allowlist, stops startup with a local error that never prints the token.
- **1.3:** Added `reels-to-text-bot allow add <id>`, `allow remove <id>`, and `allow list`. They never read the token. They reject IDs that are not positive decimal numbers, report duplicates and missing IDs without changing the file, and never overwrite a corrupt file.
- **1.4:** `run` uses Telegram long polling (`getUpdates`, 50-second timeout). No webhook or public endpoint is used. Ctrl+C stops polling. An active job finishes and gets its reply first, and a second Ctrl+C stops at once.

## Architecture

| File | Responsibility |
| --- | --- |
| `telegram_allowlist.py` | Allowlist file format, fail-closed loading, and atomic add/remove/list. |
| `telegram_bot.py` | Token validation, the `run` and `allow` commands, the long-polling loop, the message service, and log redaction. |
| `link_extraction.py` | Link-to-reply pipeline that reuses `extract` (task group 3). It now owns the default `.tools` paths, which `cli.py` imports so that the defaults cannot drift. |

The allowlist is a JSON list of numeric IDs in an ignored file rather than an environment variable. The running bot rereads it for each message, so changes apply without a restart. Writes use a temporary file plus atomic replace, with a short retry when Windows has the file open for reading.

Logging uses a formatter that replaces the token with `[redacted]`. The `httpx`, `httpcore`, and `telegram` loggers are set to WARNING because HTTP request logs contain the token in the URL.

## Checks and limitations

Mocked tests cover one and many IDs, every invalid allowlist and token form, configuration errors that prevent polling, all allow-command outcomes, invalid IDs that leave the file byte-identical, offsets and the timeout in the polling loop, network-error retry, and token rejection. Ctrl+C handling was reviewed but not exercised against live Telegram.

## Checkpoint

Subtasks 1.1 to 1.4 are complete. The whole change was implemented in one session, so all 13 of 13 tasks were complete at this checkpoint. A live run against Telegram is still the operator's step.
