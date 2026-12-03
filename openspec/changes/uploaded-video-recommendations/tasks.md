# Tasks

Tasks target one evening-sized session or less, not guaranteed elapsed times. Complete this local slice before starting Telegram or trip-collection work. Model-dependent checks use deliberate user-provided or synthetic fixtures; do not commit personal reels or credentials.

## 1. Local foundation and feasibility

- [x] 1.1 Create the minimal Python package, isolated dependency manifest, CLI skeleton, pytest, and formatter/linter setup; verify installation, CLI help, and the initial tooling checks succeed.
- [x] 1.2 Verify actual local Python/FFmpeg support and run a bounded Copilot SDK text-plus-image experiment with restricted tools and isolated context; record supported versions, authentication method, vision model, structured-response behavior, and available usage metrics in local usage documentation, verifying an evidenced structured response and no tool execution. Stop and report incompatibility rather than switching billing providers.
- [x] 1.3 Introduce versioned evidence/result models and the narrow interpretation boundary; verify focused tests reject malformed schema, invalid evidence references, nonfinite/out-of-range timestamps, and recommendations with no supporting evidence.
- [x] 1.4 Extend evidence/result contracts, the interpretation boundary, and validators to version-2 post-description evidence with distinct timed/untimed citations; verify description-only support, rejection of mismatched citation timing and unknown versions, and valid version-1 read compatibility without changing saved inputs.

## 2. Video intake and evidence collection

- [x] 2.1 Implement local input probing and explicit stage errors with bounded, checked FFmpeg/ffprobe execution; verify missing/invalid files, zero duration, the accepted 180-second boundary, rejection above it before model calls, and paths containing spaces or Hebrew characters.
- [x] 2.2 Implement independent timestamped frame sampling with the documented five-second/40-frame defaults; verify synthetic silent and audio-bearing clips yield timeline coverage within the cap and actual timestamps, and document that brief content can be missed.
- [x] 2.3 Integrate local multilingual transcription and application-owned temporary audio; verify English/Hebrew timestamped segments on representative clips, no-audio continuation, and a recognizer failure reported as failure rather than silence. Document model download/setup and measure local runtime before tuning model size.
- [x] 2.4 Collect the first supported embedded text subtitle track and optional supplied SRT/WebVTT cues separately; verify track provenance, timestamp retention, absent-track behavior, burned-in-only handling, and explicit supplied-track parsing errors.
- [x] 2.5 Add optional `--description-file` collection as separate untimed evidence with UTF-8/BOM support, a 64-KiB input limit, supplied-file identity/hash, and optional URL provenance; verify multilingual text/paths, valid omission, explicit unreadable/invalid-encoding/empty/oversized-file errors without truncation, no URL fetching, and no modification of supplied files.
- [ ] 2.6 Persist the evidence manifest, retained frames, source identity, optional post-description text/provenance, and optional source URL in a unique run directory; verify round-trip loading, inspection without the supplied description file, and that source URLs or links in descriptions cause no acquisition request. Document the bundle layout and retained content.

## 3. Interpretation and readable results

- [ ] 3.1 Implement the tested Copilot SDK adapter with a fresh isolated session, disabled tool/context inheritance, denied permissions, configurable timeout, and at most one transient transport retry; generate and retain labeled contact sheets and tile-to-original-frame mappings for one text-plus-image request within the selected model's advertised image-count/size limits. Verify mocked transport/timeout failures, intended-evidence-only requests including separately labeled supplied descriptions without timestamp fabrication or authority to follow links/instructions, complete 40-frame coverage with original identifiers/timestamps, unchanged original frames, and explicit pre-request failure when all frames cannot fit; never silently drop frames.
- [ ] 3.2 Add configurable default travel and restaurant-focused profiles plus invariant grounding/classification/Hebrew-output instructions; verify profile selection changes category instructions without removing evidence, timed/untimed citation, source-attribution, or uncertainty rules, and document profile editing.
- [x] 3.3 Connect interpretation to result validation and Hebrew text formatting; verify positive, negative/incidental, unnamed/ambiguous, missing-detail, creator-claim, valid-empty, description-only, and conflicting-description/video fixtures produce the required output or explicit errors, with source spellings preserved, Hebrew description-source labels instead of fabricated timestamps, and no raw JSON as the normal reply.
- [x] 3.4 Persist result/reply attempts and model/profile provenance with success marked only after both outputs are durable; verify a simulated write failure is not reported as success and earlier successful attempts remain unchanged.
- [x] 3.5 Add re-interpretation from retained bundles, including retained descriptions; verify a changed-profile run creates a separate result/reply without invoking acquisition, FFmpeg, transcription, or reads of the supplied description file, and document both extraction and re-interpretation commands.

## 4. Media lifecycle and local operation

- [x] 4.1 Implement cleanup of explicit application-owned video/audio paths after durable success, including validated empty extraction; verify originals, supplied subtitle and description files, and retained evidence including descriptions survive, failed runs disclose remaining media, and cleanup errors are reported separately from saved extraction.
- [x] 4.2 Document local startup, model authentication, processing limits, optional description-file input and its provenance-only URL semantics, diagnostic locations, manual bundle deletion, and the remote text/frame disclosure including supplied descriptions; verify documented commands run as written and credentials are absent from saved bundles and ordinary logs.

## 5. End-to-end acceptance

- [ ] 5.1 Run the integrated local CLI on representative English, Hebrew, mixed-language, silent/text-led, negative/incidental, ambiguous-name, and no-recommendation videos, with supplied description fixtures covering additional recommendations/details and conflicts with video evidence; inspect saved evidence and Hebrew replies against the spec scenarios, including description-source labels without fabricated timestamps and English/Hebrew name and label legibility in contact sheets at the 40-frame cap, recording extraction quality, sampling/resizing limitations, runtime, and available provider usage without committing private media or post descriptions.
- [ ] 5.2 Run the complete focused test suite, formatter/linter checks, and an extraction-to-reinterpretation smoke check including a retained description; verify no user-owned media, subtitle, or description file is deleted, invalid model output and citation timing remain explicit failures, supported-version compatibility holds, and all tracked tasks are demonstrably complete before presenting the slice.

## Workflow follow-up

- Review this plan before asking to apply it; this proposal does not start implementation.
- Archive only after implementation and real-video acceptance are complete.
- Plan subsequent changes for private Telegram uploads, saved trip/destination lists with offline-readable text export, and best-effort Instagram links with upload fallback.
- Check Telegram file limits in its integration change; add Facebook/TikTok-specific acquisition and cloud deployment only after the local tool proves useful.
