# Task 1: Parse and resolve platform links

## What we completed

- **1.1:** Classify supported public HTTPS links from Instagram, TikTok, and Facebook. Normalize direct video URLs and identify supported share links.
- **1.2:** Resolve share links with at most four redirects. Validate each target before any next request and reject redirects outside the original platform.

## How it works

`soclip.py` checks the exact host and video path. It removes tracking parameters but keeps the Facebook watch ID and the app's share redirect flag where applicable.

The share resolver makes unauthenticated requests only to supported share URLs. It stops at a canonical direct video link without fetching that link. A failed resolution reports which platform could not resolve the share.

## Checks and checkpoint

Tests cover parsing, same-platform redirects, loops, unsafe targets, and the redirect limit. Tests used mocked redirects, not live posts. At this checkpoint, 2 of 5 tasks were complete. The next group connected the resolver to `extract`.

## Finalization

All five tasks are complete. The `video-evidence` delta is synced to the main spec, and the change is archived at `openspec/changes/archive/2026-12-21-support-tiktok-facebook-links/`. `openspec validate --specs` passes.
