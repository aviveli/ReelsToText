# Spec Delta

## Purpose

Provide bounded local video processing, timestamped video evidence, and separate optional post-description evidence without deleting user-owned source files.

## ADDED Requirements

### Requirement: Bounded local video intake
The system SHALL accept a readable local video with a finite positive duration of at most 180 seconds. It MUST reject invalid or longer inputs before transcription or interpretation, without silently truncating them.

#### Scenario: Accepted duration boundary
- **WHEN** a readable video has a duration of exactly 180 seconds
- **THEN** it is accepted for evidence collection

#### Scenario: Video exceeds the limit
- **WHEN** a video's duration exceeds 180 seconds
- **THEN** processing stops with a clear duration-limit error before model calls

#### Scenario: Invalid source
- **WHEN** the source is missing, unreadable, undecodable, or has no valid positive duration
- **THEN** processing stops with an explicit input error and no successful result

### Requirement: Timestamped speech evidence
The system SHALL use local speech recognition first for English, Hebrew, and mixed English/Hebrew audio. Speech evidence MUST retain original-language text and video-relative timestamps. A missing audio stream SHALL be recorded as absent evidence, not a transcription failure.

#### Scenario: Mixed-language speech
- **WHEN** a supported video contains English and Hebrew speech
- **THEN** transcription is attempted locally and its segments retain video-relative start and end timestamps

#### Scenario: Silent video
- **WHEN** a video has no audio stream or no recognized speech
- **THEN** the bundle records that condition and visual processing continues

### Requirement: Separate subtitle evidence
The system SHALL collect supported embedded or explicitly supplied subtitle tracks as timestamped evidence separate from speech recognition. Burned-in captions MUST be treated as image content, not assumed to be an available subtitle track.

#### Scenario: Subtitle track is available
- **WHEN** a supported subtitle track accompanies the video
- **THEN** its cues are retained separately with their timestamps and source type

#### Scenario: Only burned-in captions exist
- **WHEN** captions are visible in the video but no subtitle track is available
- **THEN** the absence of a separate track is recorded and frames remain available for interpretation

### Requirement: Visual coverage independent of speech
The system SHALL collect timestamped frames across the video's timeline, including silent sections, under a documented sampling policy and finite frame-count limit. It MUST disclose that sampling can miss brief visual content.

#### Scenario: Silent section includes a place name
- **WHEN** a video includes a silent section within the sampling coverage
- **THEN** frame selection does not exclude that section because no speech was detected
- **AND** selected frames retain timestamps and stable evidence identifiers

### Requirement: Separate optional post-description evidence
The system SHALL accept an optional local UTF-8 post/reel description (BOM allowed; at most 64 KiB) as separate untimed evidence associated with the video by the user. It MUST retain the text, a stable identifier, supplied-file path/SHA-256 identity, and optional source URL. It MUST NOT fabricate video timestamps, silently truncate input, or present the text as verified live-post content.

#### Scenario: Supplied description contains additional information
- **WHEN** a valid description file contains place names or details absent from the video evidence
- **THEN** its text and provenance are collected separately for interpretation
- **AND** its evidence identifier has no fabricated video timestamp

#### Scenario: No description is supplied
- **WHEN** the user supplies a video, optionally with a source URL, but no description file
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
The system SHALL retain a local run bundle containing source identity, duration, transcript segments, subtitle cues when available, selected frames, supplied description text and provenance when available, and evidence identifiers. An optional source URL MUST be preserved as provenance only, not fetched by this slice.

#### Scenario: Evidence is collected successfully
- **WHEN** evidence collection completes
- **THEN** the retained bundle permits inspection of the collected text and frames without the original video
- **AND** source identity and any supplied source URL remain available

#### Scenario: Supplied description file is no longer available
- **WHEN** a bundle containing a collected post description is inspected after its supplied input file becomes unavailable
- **THEN** the retained description text, identifier, and provenance remain inspectable without reading that input file or fetching its URL

### Requirement: Safe temporary media cleanup
After validated results and the readable reply are durably written, the system SHALL delete application-owned temporary video copies and extracted audio. It MUST preserve user-supplied video, subtitle, and description files and retained evidence. A cleanup failure MUST be reported separately from extraction success.

#### Scenario: Successful run
- **WHEN** a run finishes writing its validated results and reply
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
