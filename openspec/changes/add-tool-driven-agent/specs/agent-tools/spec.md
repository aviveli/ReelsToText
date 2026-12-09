# Spec Delta

## Purpose

Expose existing evidence-processing and interpretation behavior through typed, bounded tools that operate only on host-authorized resources for one extraction run.

## ADDED Requirements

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

### Requirement: Supplied-description tool
The system SHALL expose the authorized supplied description as separate untimed evidence, preserving retained text and supplied-file identity. Omission SHALL be valid absent evidence. The tool MUST NOT reread arbitrary files, fetch description links, fabricate timestamps, or claim live-post verification.

#### Scenario: Supplied description is present
- **WHEN** the description tool reads the host-authorized valid description
- **THEN** it returns untimed evidence identifiers and provenance without fetching embedded links

#### Scenario: Description is omitted
- **WHEN** the user supplies no description
- **THEN** the tool returns an explicit absent outcome without network acquisition

### Requirement: Optional visual tool
The system SHALL expose bounded timestamped frame sampling only in explicitly selected multimodal scope. Selected frames MUST remain inspectable and obey existing coverage limits. Sampling limitations MUST be disclosed; frame extraction MUST NOT be described as OCR or proof that all visible text was read.

#### Scenario: Multimodal sampling succeeds
- **WHEN** the frame tool completes in authorized multimodal scope
- **THEN** selected images retain stable evidence identifiers and actual timestamps, including coverage independent of speech

#### Scenario: Images cannot fit interpretation limits
- **WHEN** all selected frames cannot be delivered within the chosen model's supported image limits
- **THEN** preparation fails explicitly rather than silently dropping images

### Requirement: Idempotent bounded evidence access
Repeated equivalent evidence requests within a run SHALL reuse a completed result. Concurrent equivalent requests MUST NOT launch duplicate processing. Cache identity MUST include source identity and effective settings. Tool replies MUST be bounded; oversized evidence MUST remain intact locally and accessible by bounded pages rather than silently truncated.

#### Scenario: Transcription is requested twice
- **WHEN** two requests target the same source and recognition settings
- **THEN** at most one recognition worker runs and both requests refer to the same evidence identifiers
- **AND** both requests count toward the tool-invocation budget

#### Scenario: Transcript exceeds reply capacity
- **WHEN** retained evidence cannot fit one permitted tool reply
- **THEN** the reply exposes explicit pagination and retained identifiers without claiming an incomplete excerpt is complete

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
Agent tools and deterministic extraction SHALL use shared processing, validation, rendering, and cleanup behavior rather than independent copies. Existing valid saved bundles and results MUST remain readable without rewriting them. Tool-driven partial collection MUST NOT fabricate successful metadata for skipped stages.

#### Scenario: Speech is not applicable
- **WHEN** the video has no audio and the agent collects the remaining authorized evidence
- **THEN** metadata records the actual no-audio condition without pretending recognition ran successfully

#### Scenario: Legacy retained bundle is loaded
- **WHEN** an existing supported bundle is inspected after agent support is added
- **THEN** its meaning and file contents remain unchanged
