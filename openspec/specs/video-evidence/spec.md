# video-evidence Specification

## Purpose

Provide bounded local video processing with subtitle-first text evidence, optional visual coverage, separate post-description evidence, and safe handling of user-owned files.

## Requirements

### Requirement: Bounded local video intake
The system SHALL accept a readable local video with a finite positive duration of at most 180 seconds. It MUST reject invalid or longer inputs before transcription or interpretation, without silently truncating them. Missing subtitles or unsupported subtitle lookup MUST NOT make an otherwise valid video ineligible.

#### Scenario: Accepted duration boundary
- **WHEN** a readable video has a duration of exactly 180 seconds
- **THEN** it is accepted for evidence collection

#### Scenario: Video exceeds the limit
- **WHEN** a video's duration exceeds 180 seconds
- **THEN** processing stops with a clear duration-limit error before model calls

#### Scenario: Invalid source
- **WHEN** the source is missing, unreadable, undecodable, or has no valid positive duration
- **THEN** processing stops with an explicit input error and no successful result

### Requirement: Explicit public social-video URL acquisition
The system SHALL accept explicit public Instagram, TikTok, and Facebook video URLs. It MUST NOT use browser sessions, cookies, or login access. It MUST follow at most four share-link redirects. Once it has a supported direct URL, it MUST make one SoClip resolution request without automatic retries. API responses MUST stay within 256 KiB and video downloads within 128 MiB. The SoClip request and download MUST stay within 120 seconds.

#### Scenario: User supplies a supported public URL
- **WHEN** a user supplies a supported public Instagram, TikTok, or Facebook video URL as the `extract` input
- **THEN** the system sends the canonical direct URL to SoClip and retains the downloaded MP4 under the output directory
- **AND** interpretation starts only after the video passes local validation

#### Scenario: User supplies a share link
- **WHEN** a user supplies a supported Instagram, TikTok, or Facebook share link, including `vt.tiktok.com`, Facebook `/share/r/` with `fb_share_wa_redirect=true`, or `fb.watch`
- **THEN** the system follows only bounded HTTPS redirects on the supported platform's share-link flow
- **AND** sends the canonical direct video URL to SoClip
- **AND** stops after four redirects

#### Scenario: User supplies a provenance-only URL
- **WHEN** a user supplies a local video and a source URL only for provenance
- **THEN** the system does not send that URL to SoClip or fetch it

#### Scenario: SoClip returns an unsafe redirect or oversized response
- **WHEN** SoClip or its media host returns a non-HTTPS redirect or exceeds a response limit
- **THEN** acquisition fails, partial downloads are removed, and interpretation does not start

#### Scenario: URL acquisition fails
- **WHEN** a share link cannot resolve, a URL is unsupported or private, or SoClip cannot provide an MP4
- **THEN** the system reports acquisition failure without a successful extraction

### Requirement: Timestamped speech evidence
The system SHALL complete subtitle discovery before starting local English/Hebrew speech recognition. It SHALL use recognition when captions are absent or inadequate and support supplementary recognition when caption coverage is uncertain. Speech MUST retain original-language text and video-relative timestamps. Missing audio SHALL be recorded as absent evidence, not a transcription failure.

#### Scenario: Mixed-language speech
- **WHEN** a supported video contains English and Hebrew speech and recognition is needed after subtitle discovery
- **THEN** transcription is attempted locally and its segments retain video-relative start and end timestamps

#### Scenario: Silent video
- **WHEN** a video has no audio stream or no recognized speech
- **THEN** the bundle records that condition and processing continues with the remaining text evidence
- **AND** visual processing is not required in the text-supported mode

#### Scenario: Caption coverage is uncertain
- **WHEN** usable captions exist but their speech coverage is uncertain and audio is available
- **THEN** supplementary local recognition can retain speech alongside the subtitle cues
- **AND** the bundle records why both sources were collected without overwriting either

### Requirement: Subtitle-first discovery
The system SHALL check supplied subtitle files and supported embedded tracks before starting speech recognition. It SHALL attempt supported downloadable-track lookup only on an explicit request for the intended source. Lookup MUST be bounded and distinguish found, absent, unsupported, failed, and not-requested outcomes. A provenance URL or description link alone MUST NOT trigger network access.

#### Scenario: Ordered lookup and fallback
- **WHEN** a video needs processing and an authorized subtitle lookup is supported
- **THEN** subtitle discovery and any requested retrieval finish before recognition starts
- **AND** absent or unusable captions lead to local speech recognition when audio is available

#### Scenario: Provider does not expose subtitles
- **WHEN** the current provider cannot expose downloadable subtitle tracks
- **THEN** the bundle records unsupported lookup, not proof that the reel has no native captions
- **AND** processing can continue with local recognition and the supplied description

#### Scenario: Automatic lookup fails
- **WHEN** a bounded automatic subtitle lookup fails
- **THEN** the failure and fallback reason are visible and retained
- **AND** the failure is not relabeled as confirmed absence or successful retrieval

#### Scenario: Provenance is not retrieval consent
- **WHEN** a source URL is supplied only as provenance and no subtitle lookup is explicitly requested
- **THEN** that URL is not fetched and remote lookup is recorded as not requested

### Requirement: Separate subtitle evidence
The system SHALL retain usable supported embedded, supplied, or explicitly retrieved subtitle cues as timestamped evidence separate from speech recognition and descriptions. It MUST preserve track provenance and reject invalid supplied files explicitly. Parsing success MUST NOT be presented as proof of complete or accurate speech coverage. Burned-in captions are image content, not a separate track.

#### Scenario: Subtitle track is available
- **WHEN** a supported subtitle track accompanies the video
- **THEN** its cues are retained separately with their timestamps and source type

#### Scenario: Explicitly supplied subtitles are invalid
- **WHEN** a supplied subtitle file cannot be read or parsed into valid timed cues
- **THEN** collection reports an explicit subtitle error before interpretation
- **AND** the file is not silently discarded or relabeled as absent

#### Scenario: Automatic captions are unusable
- **WHEN** automatically discovered cues are empty, malformed, or incompatible with the video timeline
- **THEN** the unusable-track outcome and reason are recorded visibly
- **AND** the system can fall back to local recognition without treating those cues as valid evidence

#### Scenario: Only burned-in captions exist
- **WHEN** captions are visible in the video but no subtitle track is available
- **THEN** the absence of a separate track is recorded without claiming that the pixels were transcribed
- **AND** text-supported processing can use speech and descriptions while disclosing unanalysed visual content

### Requirement: Visual coverage independent of speech
Full multimodal runs SHALL collect scene frames and first/last decoded-frame anchors independently of speech. The set MUST fit within 40 frames, including anchors. The system MUST disclose that scene sampling can miss brief content. Text-only runs MUST NOT collect frames.

#### Scenario: Silent section includes a place name
- **WHEN** a multimodal video run includes a silent section within the sampling coverage
- **THEN** frame selection does not exclude that section because no speech was detected
- **AND** selected frames retain timestamps and stable evidence identifiers

#### Scenario: Full scene collection exceeds its cap
- **WHEN** scene detection reaches its limit or scenes and anchors exceed the frame cap
- **THEN** collection reports a framing error without silently truncating or switching to intervals

#### Scenario: Text-supported video has only visual recommendations
- **WHEN** text-supported mode receives no usable recommendation text but the video may contain visual-only recommendations
- **THEN** no visual names or details are invented
- **AND** the run discloses its text-only coverage rather than claiming the whole video contains no recommendations

### Requirement: Targeted visual collection
In targeted mode, the system SHALL collect frames only within bounded windows around accepted timed text cues. It MUST collect no frames if no cue qualifies. It SHALL retain each attempted question, cue, outcome, and selected frame identifier and decoded timestamp. It MUST NOT make a full-video model request.

#### Scenario: A spoken instruction points to an unspecified sign
- **WHEN** a timed speech cue leaves the direction unresolved and qualifies for visual lookup
- **THEN** the system collects one bounded batch near the cue and retains actual decoded timestamps
- **AND** a requested seek time is not treated as the actual frame time

#### Scenario: The visual pass cannot finish
- **WHEN** targeted collection fails or reaches its budget
- **THEN** the outcome is recorded separately from a completed search with no match
- **AND** the system does not start another pass

### Requirement: Local OCR scan for missing names
When a timed name lookup is eligible and Windows OCR is available, the host SHALL sample up to 120 frames across the video for local OCR. It SHALL use roughly one-second spacing when the cap permits and wider spacing for longer videos. Name windows MUST span no more than eight seconds and sample up to nine frames.

#### Scenario: No recommendation name is missing
- **WHEN** every recommendation has a name or no timed name cue qualifies
- **THEN** the system does not run the full-reel OCR scan

### Requirement: Local OCR evidence boundaries
The host MUST keep label-scan frames local and treat OCR text as an unverified hint. It MUST send no more than 40 selected frames for interpretation. If OCR is unavailable or finds no name-like text, it SHALL use cue-window frames.

#### Scenario: A timed recommendation has no name
- **WHEN** a recommendation has no name and a valid timed text cue
- **THEN** Windows OCR scans up to 120 frames locally
- **AND** the host sends only selected name frames and other eligible cue-window frames for interpretation
- **AND** the full scan is not sent to a service

#### Scenario: Local OCR is unavailable or finds no label
- **WHEN** the local OCR engine is unavailable or finds no name-like text
- **THEN** the system uses the bounded cue-window frames
- **AND** it records the OCR outcome without treating OCR text as evidence

### Requirement: Separate optional post-description evidence
The system SHALL retain optional user-supplied UTF-8 descriptions and titles returned by explicit SoClip acquisition as separate untimed evidence. User-supplied files MUST accept an optional BOM and stay within 64 KiB. Each item MUST retain its origin, text, stable identifier, source path/SHA-256 identity, and optional source URL. The system MUST NOT fabricate video timestamps, silently truncate input, or present description text as verified live-post content.

#### Scenario: User-supplied description contains additional information
- **WHEN** a valid description file contains place names or details absent from the video evidence
- **THEN** its text and provenance are collected separately for interpretation
- **AND** its evidence identifier has no fabricated video timestamp

#### Scenario: SoClip returns a post title
- **WHEN** acquisition from a supported URL returns a SoClip title and the user supplies no description file
- **THEN** the title is retained as untimed description evidence with `soclip` origin
- **AND** inspection does not label the title as user-supplied

#### Scenario: User description overrides the provider title
- **WHEN** the user supplies a description file with a supported video URL
- **THEN** the file is retained with `user_supplied` origin instead of the SoClip title

#### Scenario: No description is available
- **WHEN** the user supplies a local video with only a provenance URL and no description file or explicit subtitle-lookup request
- **THEN** description evidence is recorded as absent and video processing can continue
- **AND** the system does not fetch the URL or invent a description

#### Scenario: Supplied description is invalid
- **WHEN** an explicitly supplied description file is unreadable, invalid UTF-8, empty/whitespace-only, or larger than 64 KiB
- **THEN** collection fails explicitly at the description stage before interpretation
- **AND** the system does not silently ignore or truncate the supplied description

#### Scenario: Description contains links
- **WHEN** a supplied description contains URLs
- **THEN** those URLs remain text evidence and do not trigger acquisition requests

### Requirement: Inspectable evidence bundle
The system SHALL retain source identity, duration, collected text, provenance, evidence identifiers, lookup outcomes, routing reasons, and evidence scope. It SHALL retain collected frames and capture provenance. Source URLs MUST remain provenance-only unless the user explicitly supplies a supported video URL for acquisition or requests subtitle lookup.

#### Scenario: Evidence is collected successfully
- **WHEN** evidence collection completes
- **THEN** the retained bundle permits inspection of the collected text and any collected frames without the original video
- **AND** source identity and any supplied source URL remain available

#### Scenario: Both captions and speech are retained
- **WHEN** recognition supplements a subtitle track
- **THEN** both evidence sources, their provenance, and the routing reason remain inspectable
- **AND** captions are not silently replaced by the recognition output

#### Scenario: Supplied description file is no longer available
- **WHEN** a bundle containing a collected post description is inspected after its supplied input file becomes unavailable
- **THEN** the retained description text, identifier, and provenance remain inspectable without reading that input file or fetching its URL

#### Scenario: Local OCR scans frames that are not submitted
- **WHEN** local OCR captures more frames than the visual request uses
- **THEN** attempt metadata retains all captured frames and their mappings
- **AND** it distinguishes submitted frame identifiers from local captures

### Requirement: Safe temporary media cleanup
After the validated result, Hebrew reply, and reader copies are durably written, the system SHALL delete application-owned temporary video copies and extracted audio. It MUST preserve user-supplied video, subtitle, and description files and retained evidence. A cleanup failure MUST be reported separately from extraction success.

#### Scenario: Successful run
- **WHEN** a run finishes writing its validated result, Hebrew reply, and Markdown and HTML reader copies
- **THEN** its application-owned temporary video and audio are removed
- **AND** the original input file, supplied subtitle and description files, and retained evidence remain unchanged

#### Scenario: Processing fails
- **WHEN** processing fails before durable successful output
- **THEN** the failed stage and remaining temporary-data location are reported
- **AND** the application does not label the run successful or delete user-owned files

#### Scenario: Cleanup fails
- **WHEN** validated outputs are saved but temporary media cannot be removed
- **THEN** the system explicitly reports that extraction succeeded and cleanup remains incomplete

### Requirement: Explicit processing failures
The system SHALL report failed evidence-processing stages, including missing tools and transcription errors. It MUST NOT silently replace an unsuccessful required stage with empty evidence or switch to a separately billed speech API without approval.

#### Scenario: Transcription fails
- **WHEN** an audio-bearing video cannot be transcribed because the recognizer or its dependencies fail
- **THEN** the run reports a transcription failure rather than claiming there was no speech
- **AND** no paid transcription provider is invoked automatically
