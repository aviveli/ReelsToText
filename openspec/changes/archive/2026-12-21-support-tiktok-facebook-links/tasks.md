# Tasks

## 1. Platform URL parsing and resolution

- [x] 1.1 Add platform-aware validation and canonicalization for Instagram, TikTok, and Facebook direct video URLs, including `vt.tiktok.com` and Facebook `/share/r/` URLs with tracking query parameters; verify supported forms and rejected schemes, credentials, hosts, and malformed URLs in `tests/test_soclip.py`.
- [x] 1.2 Add bounded share-link resolution for TikTok and Facebook using platform-specific HTTPS host allowlists; verify redirect success, loops, cross-platform targets, unsafe schemes, and the four-redirect limit in `tests/test_soclip.py`.

## 2. CLI integration and documentation

- [x] 2.1 Route supported platform URLs through SoClip and disclose the platform sent; verify each platform route and provenance-only behavior in `tests/test_cli.py`.
- [x] 2.2 Document supported TikTok and Facebook URL forms and public-content limitations in `README.md`; verify the documented examples match the implemented parser.

## 3. Integration validation

- [x] 3.1 Run the full test suite, Ruff, `git diff --check`, and `openspec validate --specs`; resolve any failures caused by this change.
