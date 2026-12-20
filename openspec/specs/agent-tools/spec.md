# agent-tools Specification

## Purpose

Expose existing evidence-processing and interpretation behavior through typed, bounded tools that operate only on host-authorized resources for one extraction run.

## Requirements

### Requirement: Typed run-scoped tool interface
Each tool SHALL declare a stable name, purpose, typed arguments, and a typed outcome. Unknown fields, invalid values, and unauthorized resources MUST be rejected before side effects. Arguments MUST use host-issued resource identifiers rather than arbitrary paths, URLs, executables, provider credentials, or unrestricted instructions.

#### Scenario: Tool receives an arbitrary input path
- **WHEN** a request supplies a filesystem path instead of an authorized resource identifier
- **THEN** argument validation rejects the request without opening the path

#### Scenario: Tool completes without evidence
- **WHEN** an authorized operation finds no evidence
- **THEN** its typed outcome distinguishes confirmed absence from unsupported, unrequested, failed, and not-yet-run states

### Requirement: Subtitle extraction tool
The system SHALL expose collection of supported embedded and supplied subtitle tracks, preserving cue text, video-relative timing, source identity, and discovery outcomes. Burned-in captions and post descriptions MUST NOT be mislabeled as subtitle tracks. This tool MUST NOT fetch source URLs.

#### Scenario: Supplied and embedded subtitles exist
- **WHEN** the subtitle tool runs for a video with both supported sources
- **THEN** both are retained separately with stable identifiers and track provenance

#### Scenario: Only visual captions exist
- **WHEN** no supported subtitle track exists but the video can contain burned-in captions
- **THEN** the outcome does not claim that visual captions were transcribed or that no captions exist anywhere

### Requirement: Local speech tool
The system SHALL expose local speech recognition using host-selected model and language settings after subtitle discovery. Returned evidence MUST preserve original-language text and valid video-relative timestamps. No audio and no recognized speech MUST remain distinguishable from recognizer failure.

#### Scenario: Recognition fails
- **WHEN** the recognizer or a required dependency fails
- **THEN** the run reports transcription failure and does not return empty successful evidence or invoke a remote speech provider

#### Scenario: Captions and speech disagree
- **WHEN** supplementary recognition differs from retained subtitle cues
- **THEN** both sources remain available without overwriting their text or provenance

#### Scenario: Visual backend changes
- **WHEN** the frame backend changes independently of local recognition
- **THEN** recognition retains the host-selected local Hebrew model and settings without invoking the frame backend's speech service

### Requirement: Supplied-description tool
The system SHALL expose the authorized supplied description as separate untimed evidence, preserving retained text and supplied-file identity. Omission SHALL be valid absent evidence. The tool MUST NOT reread arbitrary files, fetch description links, fabricate timestamps, or claim live-post verification.

#### Scenario: Supplied description is present
- **WHEN** the description tool reads the host-authorized valid description
- **THEN** it returns untimed evidence identifiers and provenance without fetching embedded links

#### Scenario: Description is omitted
- **WHEN** the user supplies no description
- **THEN** the tool returns an explicit absent outcome without network acquisition

### Requirement: Optional visual tool
The system SHALL expose bounded timestamped frame sampling only in explicitly selected multimodal scope. The complete selection MUST include scene frames and first/last decoded-frame anchors within the existing 40-frame cap. Frames MUST remain inspectable. Sampling MUST NOT be described as OCR or exhaustive visual coverage.

#### Scenario: Multimodal sampling succeeds
- **WHEN** the frame tool completes in authorized multimodal scope
- **THEN** selected images retain stable evidence identifiers and actual timestamps, including coverage independent of speech

#### Scenario: Images cannot fit interpretation limits
- **WHEN** all selected frames cannot be delivered within the chosen model's supported image limits
- **THEN** preparation fails explicitly rather than silently dropping images

#### Scenario: No scene boundary occurs near the video ends
- **WHEN** scene detection omits the opening or closing decoded frame
- **THEN** the complete selection additionally includes those boundary anchors independently of speech
- **AND** identical decoded-frame identities are deduplicated without merging distinct captures solely on perceptual similarity

#### Scenario: Scenes and anchors exceed the frame budget
- **WHEN** the combined selection exceeds 40 frames or scene detection reports its configured cap reached
- **THEN** collection fails explicitly without truncating scenes, dropping anchors, or publishing a partial successful selection

### Requirement: Validated external frame import
External frame artifacts SHALL be validated before entering the canonical evidence bundle. Imports MUST enforce supported schemas, authorized source/settings, bounded artifacts, unique identities, readable images, and contained non-linked paths. Original artifacts and an external-to-application identity mapping MUST remain inspectable.

#### Scenario: Frame artifact escapes its operation directory
- **WHEN** an external frame path is absolute, linked, traverses outside its directory, or resolves outside the authorized workspace
- **THEN** import fails before the path is opened as evidence or sent to interpretation

#### Scenario: External result has an unsupported schema or source
- **WHEN** artifacts have an unsupported version or do not match the bound source and effective collection settings
- **THEN** collection fails explicitly instead of guessing a conversion or reusing the result

#### Scenario: External backend returns partial artifacts
- **WHEN** a process fails, reports a partial operation, or omits a required scene or anchor result
- **THEN** no subset is published as successful visual evidence and no legacy or remote fallback runs

### Requirement: Actual frame timing and provenance
Imported frames SHALL use finite actual capture times normalized to the application's decoded-video clock and within its validated duration. Missing actual times MUST NOT be fabricated from requested times. Backend selection/grouping metadata and warnings MUST remain separate from source text and interpreted claims.

#### Scenario: Sharpness selection moves a capture
- **WHEN** a spot capture selects a different decoded instant from the requested time
- **THEN** citations use its validated actual time and metadata retains the requested time separately

#### Scenario: Video begins on a nonzero media clock
- **WHEN** the source has nonzero-start or variable-rate decoded timestamps
- **THEN** imported scene and anchor times remain aligned with local speech and subtitles on the same first-decoded-video-frame clock

#### Scenario: Similar frames are grouped
- **WHEN** the backend records perceptual similarity or a representative frame group
- **THEN** that metadata does not establish that all text was read or that the group was continuously visible between sampled instants

### Requirement: Idempotent bounded evidence access
Repeated equivalent evidence requests within a run SHALL reuse a completed result. Concurrent equivalent requests MUST NOT launch duplicate processing. Cache identity MUST include source identity and effective settings. Tool replies MUST be bounded; oversized evidence MUST remain intact locally and accessible by bounded pages rather than silently truncated.

#### Scenario: Transcription is requested twice
- **WHEN** two requests target the same source and recognition settings
- **THEN** at most one recognition worker runs and both requests refer to the same evidence identifiers
- **AND** both requests count toward the tool-invocation budget

#### Scenario: Transcript exceeds reply capacity
- **WHEN** retained evidence cannot fit one permitted tool reply
- **THEN** the reply exposes explicit pagination and retained identifiers without claiming an incomplete excerpt is complete

#### Scenario: Frame executable or policy changes
- **WHEN** the backend executable, media-tool versions, adapter/schema version, or effective scene/anchor/grouping/sharpness/crop settings differ
- **THEN** the old visual cache result is not reused under the new configuration
- **AND** equivalent concurrent requests under the same bound configuration still share one operation

### Requirement: Interpretation and frozen evidence
The system SHALL expose at most one interpretation operation per agent run. It MUST freeze and persist the approved evidence view, invoke the existing isolated interpreter, and return a handle to its saved validated result. The controller MUST NOT weaken citation validation, rewrite the reply, or mutate evidence after interpretation begins.

#### Scenario: Agent requests interpretation before required collection
- **WHEN** required subtitle discovery, supplied evidence, or required recognition is incomplete
- **THEN** interpretation is denied without a model call and identifies the unmet prerequisites

#### Scenario: Agent requests another interpretation
- **WHEN** an equivalent interpretation has already succeeded
- **THEN** the existing saved result is returned without another paid interpretation call
- **AND** changed evidence or profile requests are rejected for that run

#### Scenario: Selected collection failed
- **WHEN** a selected evidence-processing stage failed before finalization
- **THEN** interpretation cannot hide the failure by dropping that stage

### Requirement: Shared processing semantics
Agent and deterministic extraction SHALL share text processing, evidence validation, rendering, and cleanup rules rather than duplicating them. Agent visuals MAY use a separately identified backend without changing deterministic sampling defaults. Existing bundles MUST remain readable unchanged, and skipped stages MUST NOT receive fabricated successful metadata.

#### Scenario: Speech is not applicable
- **WHEN** the video has no audio and the agent collects the remaining authorized evidence
- **THEN** metadata records the actual no-audio condition without pretending recognition ran successfully

#### Scenario: Legacy retained bundle is loaded
- **WHEN** an existing supported bundle is inspected after agent support is added
- **THEN** its meaning and file contents remain unchanged

#### Scenario: Agent adopts external frame collection
- **WHEN** the new visual backend is enabled for agent extraction
- **THEN** deterministic commands retain their existing sampler and old evidence semantics
- **AND** imported frames pass the same canonical citation and interpretation validation as other supported evidence
