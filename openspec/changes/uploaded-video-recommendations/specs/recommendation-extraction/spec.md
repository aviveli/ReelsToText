# Spec Delta

## Purpose

Turn collected video evidence into inspectable travel recommendations and readable Hebrew replies without presenting unsupported details as facts.

## ADDED Requirements

### Requirement: Code-controlled interpretation
The system SHALL control processing order, limits, timeouts, and retries in application code. The interpretation model MUST receive collected text and selected frames together when available, without authority to acquire media, run commands, or perform external research.

#### Scenario: Combined speech and visual evidence
- **WHEN** speech describes a recommendation and a selected frame contains its name
- **THEN** both evidence sources are provided to the interpretation step with their identifiers and timestamps
- **AND** the model cannot invoke acquisition or research tools

### Requirement: Complete contact-sheet delivery
The system SHALL deliver every selected frame as labeled contact-sheet tiles within the selected model's advertised image-count and per-image size limits. Tiles MUST map to original evidence identifiers and video-relative timestamps; result references MUST identify original frames. Originals SHALL remain unchanged, and each attempt's sheets/mapping SHALL be retained. Resizing-related small-text readability limits MUST be disclosed.

#### Scenario: Frame count exceeds individual attachment capacity
- **WHEN** a bundle contains 40 selected frames and the model accepts fewer than 40 image attachments
- **THEN** one interpretation request includes the collected text and contact sheets representing every selected frame within the model's advertised image limits
- **AND** every tile shows its original frame evidence identifier and timestamp, with the mapping and sheets retained for inspection
- **AND** original frames remain unchanged and result references identify original frame evidence

#### Scenario: Contact sheets cannot fit model limits
- **WHEN** all selected frames cannot be encoded into contact sheets within the selected model's advertised limits
- **THEN** interpretation preparation fails explicitly before a model request
- **AND** no selected frames are silently omitted

### Requirement: Configurable extraction profile
The system SHALL accept an editable extraction profile defining recommendation categories and interpretation instructions, with travel recommendations as the default. Profile changes MUST preserve evidence, validation, and Hebrew-output requirements.

#### Scenario: Category instructions change
- **WHEN** a user selects a restaurant-focused profile instead of the default travel profile
- **THEN** extraction uses those category instructions without changing pipeline code
- **AND** the result remains subject to evidence and output validation

### Requirement: Recommendation classification
The system SHALL distinguish positive recommendations from negative and incidental mentions. Negative or incidental mentions MUST NOT appear as positive recommendations.

#### Scenario: Creator warns against a place
- **WHEN** the evidence explicitly advises avoiding a named place
- **THEN** the place is not listed as a positive recommendation

#### Scenario: Place is only mentioned incidentally
- **WHEN** a place is mentioned without recommendation intent
- **THEN** it is not promoted into the recommendation list solely because its name appears

### Requirement: Evidence-backed details and uncertainty
Each recommendation SHALL include supporting evidence references and video-relative timestamps. Names and optional details MUST be supported by collected evidence; unknown details SHALL remain absent. Ambiguous or conflicting evidence MUST be flagged, not resolved by inventing a name, address, branch, price, or location.

#### Scenario: Missing location
- **WHEN** a restaurant is recommended but its location is not stated in collected evidence
- **THEN** the result omits its location rather than guessing an address or neighborhood

#### Scenario: Conflicting name evidence
- **WHEN** audio and visible text provide incompatible candidate names
- **THEN** the result marks the conflict and retains the competing evidence
- **AND** it does not present a guessed identity as certain

#### Scenario: Name is unavailable
- **WHEN** recommendation intent is clear but no reliable name can be recovered
- **THEN** the result identifies it as an unnamed recommendation with uncertainty rather than fabricating a name

### Requirement: Creator claims remain attributed
The system SHALL describe statements from the video as creator claims, not verified current business facts. It MUST NOT imply external verification of prices, opening hours, addresses, or recommendations.

#### Scenario: Video states a price
- **WHEN** the creator states a price for a recommended dish
- **THEN** any included price is attributed to the video and is not represented as verified current pricing

### Requirement: Structured result validation
Before saving a successful result, the system SHALL validate its schema, evidence identifiers, and timestamp bounds against the run bundle. Malformed or unsupported output MUST produce an explicit interpretation/validation error, not a successful empty list.

#### Scenario: Invalid evidence reference
- **WHEN** the model returns an evidence identifier absent from the run bundle or a timestamp outside the video duration
- **THEN** the result is rejected with a validation error

#### Scenario: Malformed output
- **WHEN** the model response cannot be parsed into the required result schema
- **THEN** the run reports an interpretation/validation failure and does not claim successful extraction

### Requirement: Readable Hebrew reply
The normal reply SHALL be readable Hebrew text, not raw structured data. It MUST list recommendation names and concise evidence-supported descriptions, flag uncertainty, preserve available source spellings of names, and include the supplied source URL or local source identifier.

#### Scenario: English place name
- **WHEN** an English/Hebrew video yields a recommendation with an evidenced English place name
- **THEN** the reply preserves that name and uses Hebrew for the description and surrounding text
- **AND** the retained structured result remains available separately

### Requirement: Explicit empty extraction
The system SHALL treat a valid result containing no positive recommendations as successful empty extraction and state that outcome in Hebrew.

#### Scenario: No recommendations in collected evidence
- **WHEN** interpretation returns a validated result with no positive recommendations
- **THEN** the user receives an explicit Hebrew no-recommendations message rather than a fabricated list
- **AND** the empty result and its evidence bundle are retained

### Requirement: Re-interpretation from retained evidence
The system SHALL support re-running interpretation from a retained evidence bundle without acquiring the original video or re-transcribing it. A new attempt MUST preserve prior successful results and record the profile and model used.

#### Scenario: User revises instructions
- **WHEN** a user re-interprets an existing bundle with another extraction profile
- **THEN** the system uses its retained text and frames and saves a distinct validated result and reply
- **AND** earlier successful outputs remain available
