# Proposal

## Why

The CLI currently acquires public Instagram videos through SoClip, while the roadmap also requires TikTok and Facebook links. Supporting those links lets users submit reels from the platforms that SoClip already accepts.

## What Changes

- Accept supported public TikTok and Facebook video URLs as explicit acquisition inputs.
- Normalize direct URLs and resolve supported share links before sending the canonical URL to SoClip.
- Keep acquisition bounded, authenticated only to SoClip, and free of browser cookies or login access.
- Preserve Instagram acquisition behavior and report unsupported or private links clearly.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `video-evidence`: Extend explicit public URL acquisition to supported TikTok and Facebook URLs.

## Impact

- Update URL recognition, normalization, and share-link resolution in `src/reels_to_text/soclip.py`.
- Update CLI routing and acquisition disclosure in `src/reels_to_text/cli.py`.
- Add URL and redirect coverage to `tests/test_soclip.py` and `tests/test_cli.py`.
- Update `openspec/specs/video-evidence/spec.md`.
