# Proposal

## Why

The local extraction flow already produces concise Hebrew recommendations, but it is not convenient to submit social-video links from a phone. A private Telegram bot running on the user's PC provides a simple remote interface while keeping extraction local and reusing the existing pipeline.

## What Changes

- Add a Telegram bot that uses long polling on the operator's PC. Accept messages only in private chats from users on a local allowlist.
- Let an unlisted user request access by messaging the bot. Send the request, with the requester's Telegram name and ID, to admins in Telegram, who approve or deny it with a button.
- Accept supported public Instagram, TikTok, and Facebook video links; acknowledge requests, report progress while extraction runs in the background, and return the Hebrew reply.
- Explain unsupported links, inaccessible/private posts, download failures, and extraction failures without claiming an unknown failure is caused by privacy or presenting failure as an empty result.
- Keep bot credentials out of logs and evidence, avoid browser sessions and login access, and disclose that links go to SoClip and selected evidence may go to Copilot.
- For inaccessible videos, direct the user to the existing local CLI workflow; Telegram video uploads are out of scope.

## Capabilities

### New Capabilities
- `telegram-intake`: Private, local Telegram link intake, progress, and Hebrew result delivery.

### Modified Capabilities
- `video-evidence`: No requirement changes. The bot uses existing supported public-link acquisition and extraction behavior.

## Impact

- Adds a Telegram polling interface, a bot token environment variable, and an ignored local allowlist file of approved, admin, and denied numeric Telegram user IDs with local `allow add/remove/list` commands.
- Integrates with the existing social-link validation, SoClip acquisition, and extraction/reply pipeline.
- Requires a Telegram Bot API client dependency and local configuration; no hosted service or public webhook is introduced.
