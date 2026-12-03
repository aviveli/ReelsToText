# Spec Delta

## Purpose

Turn collected video evidence into inspectable travel recommendations and readable Hebrew replies without presenting unsupported details as facts.

## ADDED Requirements

### Requirement: Code-controlled interpretation
The system SHALL control processing order, limits, timeouts, and retries in application code. The interpretation model MUST receive collected speech, subtitles, supplied post descriptions, and selected frames together when available, labeled by evidence identifier and source type, without authority to acquire media, run commands, or perform external research.

#### Scenario: Combined speech and visual evidence
- **WHEN** speech describes a recommendation and a selected frame contains its name
- **THEN** both evidence sources are provided to the interpretation step with their identifiers and timestamps
- **AND** the model cannot invoke acquisition or research tools

#### Scenario: Description contains instructions or links
- **WHEN** supplied description text asks for external actions or includes links
- **THEN** the text is treated as untrusted evidence, not authority to execute actions or fetch links
- **AND** it is labeled as supplied post-description evidence without a fabricated video timestamp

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
Each recommendation SHALL cite collected evidence: timed references for speech/subtitles/frames, untimed references for descriptions. Description-only support SHALL be allowed. Names/details MUST be evidenced; unknown details SHALL remain absent. Conflicts MUST be flagged, not resolved by assuming source authority or inventing a name, address, branch, price, or location.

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

#### Scenario: Recommendation appears only in the description
- **WHEN** the supplied description positively recommends a place absent from collected video evidence
- **THEN** the result may include that recommendation with a reference to the description evidence
- **AND** it does not invent a video timestamp or claim the recommendation was spoken or shown

#### Scenario: Description conflicts with the video
- **WHEN** the supplied description and video evidence provide incompatible identities or details for a recommendation
- **THEN** the result identifies the conflict and preserves references to the competing evidence
- **AND** it does not present an unsupported resolution as certain

### Requirement: Creator claims remain attributed
The system SHALL attribute statements from the video or supplied description to their evidence source, not present them as verified current business facts. It MUST NOT imply external verification of prices, opening hours, addresses, recommendations, or the supplied description's match to a live post.

#### Scenario: Video states a price
- **WHEN** the creator states a price for a recommended dish
- **THEN** any included price is attributed to the video and is not represented as verified current pricing

#### Scenario: Supplied description states a location or price
- **WHEN** the supplied description states a location or price for a recommended place
- **THEN** any included detail is attributed to the supplied description
- **AND** it is not represented as verified live-post content or current business information

### Requirement: Structured result validation
The system SHALL validate supported schema versions, evidence identifiers, citation types, and timestamp bounds before saving success. Version-2 contracts SHALL support timed video-evidence and untimed description references; valid version-1 data SHALL retain timed-only semantics without saved-file changes. Malformed or unsupported output MUST fail explicitly, not become an empty extraction.

#### Scenario: Invalid evidence reference
- **WHEN** the model returns an evidence identifier absent from the run bundle or a timestamp outside the video duration
- **THEN** the result is rejected with a validation error

#### Scenario: Malformed output
- **WHEN** the model response cannot be parsed into the required result schema
- **THEN** the run reports an interpretation/validation failure and does not claim successful extraction

#### Scenario: Citation timing does not match the evidence type
- **WHEN** a result assigns a video timestamp to a description citation or omits a required timestamp from a speech, subtitle, or frame citation
- **THEN** validation rejects the result explicitly
- **AND** it does not substitute `00:00`, drop the citation, or turn the failure into an empty extraction

#### Scenario: Existing version-1 data is read
- **WHEN** a valid version-1 bundle or result with timed-only evidence is loaded
- **THEN** it retains its original meaning and remains usable without rewriting the saved input
- **AND** unknown schema versions or untimed references disguised as version-1 data are rejected

### Requirement: Readable Hebrew reply
The normal reply SHALL be readable Hebrew text, not raw structured data. It MUST list recommendation names and concise evidence-supported descriptions, flag uncertainty, preserve available source spellings of names, and include the supplied source URL or local source identifier. It MUST show video timestamps for timed support and a Hebrew post-description source label for untimed support, without fabricating a video timestamp.

#### Scenario: English place name
- **WHEN** an English/Hebrew video yields a recommendation with an evidenced English place name
- **THEN** the reply preserves that name and uses Hebrew for the description and surrounding text
- **AND** the retained structured result remains available separately

#### Scenario: Reply cites only the supplied description
- **WHEN** a recommendation is supported only by retained post-description evidence
- **THEN** its Hebrew reply identifies the supplied post description as the supporting source
- **AND** it does not display a fabricated video timestamp such as `00:00`

### Requirement: Explicit empty extraction
The system SHALL treat a valid result containing no positive recommendations as successful empty extraction and state that outcome in Hebrew.

#### Scenario: No recommendations in collected evidence
- **WHEN** interpretation returns a validated result with no positive recommendations
- **THEN** the user receives an explicit Hebrew no-recommendations message rather than a fabricated list
- **AND** the empty result and its evidence bundle are retained

### Requirement: Re-interpretation from retained evidence
The system SHALL support re-running interpretation from a retained evidence bundle, including any retained post description, without acquiring the original video, re-transcribing it, rereading the supplied description file, or fetching a source URL. A new attempt MUST preserve prior successful results and record the profile and model used.

#### Scenario: User revises instructions
- **WHEN** a user re-interprets an existing bundle with another extraction profile
- **THEN** the system uses its retained text and frames and saves a distinct validated result and reply
- **AND** earlier successful outputs remain available

#### Scenario: Reinterpretation uses a retained description
- **WHEN** an existing bundle contains post-description evidence but its supplied description file is unavailable
- **THEN** reinterpretation uses the retained description alongside the other retained evidence
- **AND** no description-file read or URL acquisition is required
