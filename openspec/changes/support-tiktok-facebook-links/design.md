# Design

## Context

See proposal.md for motivation. `soclip.py` currently validates Instagram URLs, resolves Instagram share links, and sends the resolved URL to SoClip. The CLI recognizes this route as Instagram-specific. The existing acquisition limits and redirect protections remain in force.

## Goals / Non-Goals

**Goals:**

- Route supported public Instagram, TikTok, and Facebook video URLs through the existing SoClip acquisition flow.
- Normalize direct links and resolve short or app-share links within the existing redirect, time, and size limits.
- Preserve the current Instagram behavior and make the CLI disclosure identify the platform being sent to SoClip.

**Non-Goals:**

- Add X support, browser automation, login access, or acquisition for private content.
- Change SoClip credentials, response parsing, media validation, or evidence processing.

## Decisions

- Replace Instagram-only URL recognition with a platform-aware parser. Accept HTTPS URLs only, reject credentials and unsupported hosts, and map each accepted URL to its platform and canonical direct video URL.
- Support direct TikTok video URLs and the `vm.tiktok.com` and `vt.tiktok.com` short-link hosts. Support direct Facebook reel, watch, video, and `/share/r/` URLs, plus `fb.watch` links. Keep existing Instagram reel, post, and share forms.
- Resolve short links with redirects disabled in the HTTP client. Validate each redirect target against the HTTPS host allowlist for the original platform, reject cross-platform or unrelated hosts, and stop after four redirects.
- Pass the resulting canonical URL to the existing SoClip endpoint. Keep its one-request behavior, API and video size caps, overall timeout, credential isolation, and partial-file cleanup unchanged.
- Update CLI detection and download disclosure to use the parsed platform rather than an Instagram-only branch. Keep provenance-only URLs local and unfetched.
- Add parameterized tests for supported direct URL forms, short-link resolution, invalid hosts and schemes, redirect loops and limits, and CLI routing. Mock network responses and SoClip so tests do not access external services.

## Risks / Trade-offs

- [Platform share URLs can change] → Keep accepted host and path patterns explicit. Fail with a clear unsupported-link error and cover each supported form with tests.
- [A redirect can lead to an unrelated or malicious host] → Validate every HTTPS redirect against the source platform's allowlist before following it.
- [Some posts need login or are not available through SoClip] → Report acquisition failure and do not fall back to browser cookies or another provider.

## Migration Plan

No data migration is required. Existing Instagram links and local-video workflows remain unchanged. Roll back by restoring the Instagram-only URL route.
