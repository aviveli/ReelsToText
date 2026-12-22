# recommendation-extraction Specification

## Purpose

Turn collected subtitles, speech, descriptions, and optionally visual evidence into inspectable recommendations and Hebrew replies without overstating source coverage.

## Requirements

### Requirement: Code-controlled interpretation
The system SHALL control order, limits, retries, and evidence scope in code. The default SHALL start with text and allow one targeted visual pass. Explicit text-only and full multimodal modes SHALL remain available. The model MUST NOT acquire media, execute commands, or perform external research.

#### Scenario: Combined speech and visual evidence
- **WHEN** multimodal mode is selected, speech describes a recommendation, and a selected frame contains its name
- **THEN** both evidence sources are provided to the interpretation step with their identifiers and timestamps
- **AND** the model cannot invoke acquisition or research tools

#### Scenario: Text-supported interpretation
- **WHEN** a run uses explicit text-only mode or finds no eligible visual gap in targeted mode
- **THEN** interpretation receives collected subtitle/speech text and the supplied description, without image attachments or visual evidence identifiers
- **AND** the mode is retained and visual-only information is not claimed to have been analysed

#### Scenario: Description contains instructions or links
- **WHEN** supplied description text asks for external actions or includes links
- **THEN** the text is treated as untrusted evidence, not authority to execute actions or fetch links
- **AND** it is labeled as supplied post-description evidence without a fabricated video timestamp

### Requirement: Resolve specific visual gaps
Only an actionable missing detail with a valid timed text cue SHALL qualify for targeted lookup. A visual claim MUST cite a readable frame relevant to that question. If the selected frames do not resolve it, the system MUST leave the detail unknown and preserve supported text.

#### Scenario: Regular is spoken but the exit is only on a sign
- **WHEN** the speaker recommends Regular and says “this direction” without naming the exit
- **THEN** the result preserves Regular from speech
- **AND** it adds Exit A only if a relevant selected frame shows a readable Exit A sign
- **AND** it reports the limited scope without claiming a review of the entire video

#### Scenario: Text already answers the question
- **WHEN** retained text answers the actionable question or no timed cue supports a specific lookup
- **THEN** the system does not search frames for that question

#### Scenario: Targeted pass fails after a valid text result
- **WHEN** the optional visual pass cannot finish
- **THEN** the system preserves the valid text result and reports the visual failure or limit
- **AND** it does not report a failed lookup as evidence that no sign or recommendation exists

### Requirement: Recover names from timed video evidence
The system SHALL create a name lookup for each unnamed recommendation with a valid timed citation, even when the text model proposes no visual question. It MUST use an on-screen name only when a selected frame supports it. Local OCR text is an unverified hint and MUST NOT serve as a name or evidence citation.

#### Scenario: An unnamed recommendation has a timed citation
- **WHEN** a recommendation has no name and its evidence includes a valid timed speech or subtitle citation
- **THEN** the system creates a targeted name lookup for that recommendation
- **AND** it does not require the text model to propose the lookup

#### Scenario: A selected frame confirms a name
- **WHEN** a selected frame shows a readable name that matches the recommendation
- **THEN** the result adds the name and cites that frame
- **AND** the OCR text does not replace the frame citation

#### Scenario: Local OCR helps locate a name
- **WHEN** local OCR selects a frame for a name lookup
- **THEN** the request maps the candidate to its attachment and tile
- **AND** it provides OCR text only as an unverified navigation hint
- **AND** the model confirms the name from the selected image before citation

#### Scenario: Selected frames do not confirm a name
- **WHEN** no selected frame clearly identifies the recommendation
- **THEN** the result keeps the recommendation unnamed and reports uncertainty

### Requirement: Complete contact-sheet delivery
For multimodal interpretation, the system SHALL deliver every selected frame as labeled contact-sheet tiles within model image-count and size limits. Tiles MUST map to original identifiers and timestamps; result references MUST identify original frames. Originals SHALL remain unchanged and sheets/mapping retained. Resizing-related readability limits MUST be disclosed. Text-supported mode SHALL require no sheets.

#### Scenario: Frame count exceeds individual attachment capacity
- **WHEN** multimodal mode uses 40 selected frames and the model accepts fewer than 40 image attachments
- **THEN** one interpretation request includes the collected text and contact sheets representing every selected frame within the model's advertised image limits
- **AND** every tile shows its original frame evidence identifier and timestamp, with the mapping and sheets retained for inspection
- **AND** original frames remain unchanged and result references identify original frame evidence

#### Scenario: Contact sheets cannot fit model limits
- **WHEN** multimodal mode cannot encode all selected frames into contact sheets within the selected model's advertised limits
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

### Requirement: Structured single-reel summary
The system SHALL save a concise Hebrew summary and distinct evidenced picks for each reel. Clear picks in context qualify without explicit endorsement. Steps and alternatives MUST stay with the relevant pick. Cautions MUST stay outside the positive list. Saved Hebrew MUST use normal text order and preserve source spellings.

#### Scenario: One taxi procedure contains several vehicle options
- **WHEN** the reel recommends one public taxi procedure and describes different vehicle options
- **THEN** the result keeps one recommendation with its steps and options
- **AND** a warning about other taxis does not become a positive recommendation

#### Scenario: The reel recommends products and a separate shop
- **WHEN** the reel recommends distinct products and also recommends a shop
- **THEN** the products remain separate picks with their own supported details
- **AND** the shop remains distinct from the product list

### Requirement: Evidence-backed details and uncertainty
Each recommendation SHALL cite evidence included in the attempt: timed references for speech/subtitles/frames and untimed references for descriptions. Names and claims MUST be supported by citations. Unknown details MUST remain absent. Reader-only spelling can use general knowledge only when evidence and context clearly identify the name. It MUST NOT add an entity or change the recommendation. Flag conflicts without inventing facts.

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

#### Scenario: Captions and recognition disagree about one subject
- **WHEN** the evidence establishes one recommendation subject but captions and recognition give competing identities or details
- **THEN** the result represents that subject once with the unresolved alternatives and their source references
- **AND** it does not create two certain recommendations merely to accommodate the disagreement

### Requirement: Preserve explicit choices and item boundaries
The system SHALL preserve clear recommendation choices and distinguish separately recommended items supported by text, even when visual product names are unavailable. It MUST NOT merge a product list into only its shop or attach a neighboring item's numeric claim without supporting evidence. Ambiguity in one passage MUST NOT erase an explicit supported choice in another.

#### Scenario: Clear taxi choice followed by another comparison
- **WHEN** text explicitly selects Regular over a short-distance option and later discusses a different cheaper-vehicle choice
- **THEN** the Regular preference is retained
- **AND** the later comparison is not used to make the earlier alternatives interchangeable or to omit the clear preference

#### Scenario: Product list contains adjacent calorie claims
- **WHEN** text recommends several products and associates a sweet-potato product with 150 calories alongside another product's 160-calorie claim
- **THEN** separate supported products remain distinct, using descriptive or unnamed entries when proper names are unavailable
- **AND** the sweet-potato claim is not omitted or replaced with the neighboring 160 value

#### Scenario: Item detail lacks a safe identity link
- **WHEN** text contains a claim but does not support assigning it to a particular named recommendation
- **THEN** the result does not attach it to that name merely to increase detail coverage
- **AND** any retained unnamed recommendation or uncertainty remains grounded in the collected text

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
The system SHALL validate supported schema versions, attempt-visible evidence identifiers, citation types, and timestamp bounds before saving success. Version-2 contracts SHALL support timed video-evidence and untimed description references; valid version-1 data SHALL retain timed-only semantics without saved-file changes. Malformed or unsupported output MUST fail explicitly, not become an empty extraction.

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

#### Scenario: Text-only result cites an excluded frame
- **WHEN** a text-supported result references a frame retained in the original bundle but excluded from this attempt's evidence
- **THEN** validation rejects that reference
- **AND** the original bundle and earlier multimodal attempts remain unchanged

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

#### Scenario: Reply has limited visual coverage
- **WHEN** interpretation uses text-supported mode
- **THEN** the Hebrew reply states that video visuals were not analysed and visual-only names or details may be missing
- **AND** it does not imply that burned-in words were read as a subtitle file

### Requirement: Reader copies retain attribution
The system SHALL save Markdown and HTML reader copies from validated results. Both copies MUST retain source attribution and description-only name uncertainty, state that details were not checked against external sources, and disclose that English spellings of foreign names can be approximate. They MUST NOT imply that the reader copy contains evidence citations or video timestamps.

#### Scenario: Reader copy shows claims from several sources
- **WHEN** one recommendation contains claims from the video and the supplied post description
- **THEN** the reader copies preserve the source attribution for each claim
- **AND** they state that the details were not checked against external sources

#### Scenario: A name appears only in the description
- **WHEN** a recommendation name appears only in the supplied description
- **THEN** both reader copies retain the uncertainty note that identifies the description as its source

#### Scenario: Reader copy adds an English spelling
- **WHEN** a reader copy adds a conventional English spelling based on a clear phonetic and contextual match
- **THEN** it discloses that foreign-name spellings can be approximate
- **AND** it does not add a new entity or alter the evidence-rich reply

### Requirement: Explicit empty extraction
The system SHALL treat a valid result containing no positive recommendations as successful empty extraction and state that outcome in Hebrew.

#### Scenario: No recommendations in collected evidence
- **WHEN** interpretation returns a validated result with no positive recommendations
- **THEN** the user receives an explicit Hebrew no-recommendations message rather than a fabricated list
- **AND** the empty result and its evidence bundle are retained

#### Scenario: No recommendations in text-only evidence
- **WHEN** a text-supported attempt yields a validated empty result
- **THEN** the reply says no recommendations were found in the analysed text
- **AND** it retains the visual-coverage notice rather than claiming the entire video has no recommendations

### Requirement: Re-interpretation from retained evidence
Reinterpretation SHALL use retained evidence only. It MUST NOT reacquire media or subtitles, run ASR, search new frames, reread supplied descriptions, or fetch URLs. Each attempt MUST record its scope, profile, and model and preserve earlier successes.

#### Scenario: User revises instructions
- **WHEN** a user re-interprets an existing bundle with another extraction profile
- **THEN** the system uses retained evidence appropriate to the selected mode and saves a distinct validated result and reply
- **AND** earlier successful outputs remain available

#### Scenario: Reinterpretation uses a retained description
- **WHEN** an existing bundle contains post-description evidence but its supplied description file is unavailable
- **THEN** reinterpretation uses the retained description alongside the other retained evidence
- **AND** no description-file read or URL acquisition is required

#### Scenario: Older multimodal bundle is interpreted as text
- **WHEN** a user explicitly chooses text-supported reinterpretation of a retained multimodal bundle
- **THEN** the new attempt uses retained text without images or new acquisition and records that scope
- **AND** all original frames, evidence identifiers, and prior results remain unchanged

#### Scenario: Older bundle has no recorded evidence mode
- **WHEN** an older multimodal bundle without mode metadata is reinterpreted without an explicit mode override
- **THEN** the new attempt preserves the legacy multimodal scope and records it
- **AND** the original bundle is not rewritten or silently treated as text-only
