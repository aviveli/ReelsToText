# ReelsToText

Local, evidence-backed extraction of travel recommendations from short videos.
Implementation is in progress: the package, CLI skeleton, validated data contracts,
and synthetic Copilot feasibility check are available.
Video extraction and re-interpretation commands are not implemented yet.

## Development setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev,copilot]'
.\.venv\Scripts\reels-to-text.exe --help
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

The package requires Python 3.11 or newer. Dependencies are isolated in `.venv`;
the optional `copilot` extra pins the SDK used for feasibility checks.

## Data contracts and interpretation boundary

`src\reels_to_text\models.py` defines version-1 evidence bundles and extraction
results. Evidence retains source identity, timestamped speech/subtitles, and
bundle-relative frame references. Recommendations require evidence citations;
optional details have their own citations, and unnamed recommendations require
an uncertainty note. Unknown fields/versions and invalid timestamps are rejected.

`src\reels_to_text\interpretation.py` defines the typed `Interpreter` interface.
Its request carries only text evidence, contact-sheet bytes/frame mappings, video
duration, and profile instructions, not source-file identity or credentials.
`validate_result` parses raw model JSON and checks citation identifiers and
timestamp bounds against the bundle. A valid empty list is accepted; malformed
output raises an explicit validation error. Structural validation cannot prove
that a cited image/text supports a claim or that a description is good Hebrew.

This is the foundation only: media collection, contact-sheet generation, the
production SDK adapter, persistence, and normal Hebrew replies are later tasks.

## Project-local FFmpeg

The portable Windows essentials build was downloaded with WinGet, which verified
the archive against its package manifest checksum. It is not added to the system
PATH. On the current setup, enable it for a PowerShell process with:

```powershell
$env:PATH = "$(Join-Path $PWD '.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin');$env:PATH"
ffmpeg -version
ffprobe -version
```

The `.tools` directory is ignored by Git. This installation is specific to the
current Windows machine; it is not included in the Python package.

## Copilot feasibility checkpoint

Observed locally on 2026-12-03:

| Component | Observation |
| --- | --- |
| Python | 3.14.10; editable package installation and initial tooling work |
| FFmpeg / ffprobe | Portable essentials 9.0.2; both version commands succeed |
| Python SDK | `microsoft-copilot-sdk==2.0.3`; installed successfully; dependency check succeeds |
| SDK runtime | SDK downloaded its pinned runtime 1.0.116 to its normal local cache |
| Existing authentication | SDK authentication-status check recognizes the existing user login |
| Separate-home browser sign-in | CLI sign-in completed using `.tools\copilot-home` |
| SDK authentication | `coding-agent` mode uses the separate home's browser login and system keychain |
| Vision model / image limits | `claude-haiku-4.5`; advertises 5 images/request, 3,145,728 bytes/image |
| Structured response | SDK `response_schema` produced a validated observation using both synthetic speech and an image-only name |
| Usage | Successful check: 877 input tokens, 391 output tokens (including 301 reasoning tokens); SDK `cost=0.33` |
| Runtime | Successful check took 9.76 seconds including setup |
| Tool execution | Zero tool-execution events and zero permission requests |

The SDK requires explicit storage for `mode="empty"` and deliberately disables
system keychain access in that mode. Browser sign-in to the separate home
succeeded, but did not make its securely stored credential available to empty
mode. With user approval, the experiment instead uses `coding-agent` mode with
explicit restrictions. Before sending evidence, runtime inspection confirmed
an empty tool allowlist and no instruction sources, configured MCP servers,
skills, plugins, or agents.

The session uses a temporary working/config directory outside the repository,
a replacement system prompt, no config discovery, and no built-in plugin
directories. It disables inherited instructions, skills, agents, MCP, repository
hooks, extensions, scheduling, memory, cross-session storage/retrieval, host Git
operations, and infinite-session compaction. Permission requests and pre-tool
hooks deny execution as additional safeguards. It preserves the separate Copilot
home only for authentication and runtime state. No separately billed provider
has been configured as a fallback.

The experiment sends only the fixed synthetic speech and one generated PNG.
It recovered `HARBOR42` from the image, cited both evidence IDs at the expected
timestamp, and returned a Hebrew description validated against the response
schema. `cost` is the SDK-reported metric, not a verified dollar amount or a
promise of free usage. The image limits above are advertised capabilities, not
an empirical maximum-payload stress test. Available models advertised limits of
1, 5, or 10 images per request: sending all of the planned maximum 40 frames as
individual attachments requires a design decision before implementation.

Copilot CLI supports browser/device-code sign-in with `copilot login`. It keeps
account-selection state under `COPILOT_HOME` and normally stores credentials in the
operating-system credential store. If secure storage is unavailable, the CLI can
fall back to a plaintext config file. Do not copy credentials into this repository,
evidence bundles, or ordinary logs, or paste tokens into chat.

Interpretation sends selected text and frames to Copilot; local speech recognition
does not make that step offline. To repeat only the no-model isolation check:

```powershell
.\.venv\Scripts\python.exe .\scripts\check_copilot.py `
  --ffmpeg .\.tools\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe `
  --inspect-only
```

Omit `--inspect-only` to send the synthetic evidence and consume Copilot usage.
The response wait defaults to 180 seconds; the full experiment is also bounded.
`--home` selects an already authenticated Copilot home and `--model` selects an
available vision model. The script's diagnostic JSON escapes Hebrew for Windows
consoles that cannot print Unicode; this is not the application's normal reply
format. All generated media is temporary and is deleted when the check exits.
