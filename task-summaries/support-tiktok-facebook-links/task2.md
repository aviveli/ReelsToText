# Task 2: Connect platform links to extraction

## What we completed

- **2.1:** Route public video links from all three platforms through SoClip in `extract`. Name the platform in the download and interpretation notices.
- **2.2:** Document accepted direct and share link formats, public access limits, and the local video fallback.

## How it works

`extract` resolves an explicit share URL before it calls SoClip. The downloader uses the same request and downloads the MP4 without forwarding the API key to the media host.

The CLI passes the canonical direct URL to the existing extraction pipeline as provenance. A local video with `--source-url` does not trigger a download. A user description still takes precedence over a SoClip title.

## Checks and checkpoint

CLI and download tests used mocks. All 12 README examples and both supplied URLs matched the parser offline. A live SoClip download was not part of these checks. At this checkpoint, 4 of 5 tasks were complete. Repository validation remained.
