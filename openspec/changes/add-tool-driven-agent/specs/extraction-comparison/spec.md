# Spec Delta

## Purpose

Compare frame backends and agent-selected extraction on reproducible private inputs, separating backend changes from orchestration, tuning evidence from held-out checks, and quality from operating cost.

## ADDED Requirements

### Requirement: Private versioned dataset
The evaluation SHALL reference the 12 already downloaded reels using local case identifiers and verified file identities. Media, URLs, descriptions, transcripts, expectations, and raw model outputs MUST remain in ignored private storage. Missing or changed inputs MUST be reported before a paid batch, without automatic downloading.

#### Scenario: An evaluation input changed
- **WHEN** a selected input no longer matches its frozen identity
- **THEN** evaluation stops preflight with the affected case identifier and does not silently replace or download it

### Requirement: Frozen development and held-out split
The evaluation SHALL record a reproducible development/held-out partition before new agent tuning. Held-out outputs MUST NOT guide prompt or tool-policy tuning. Previously inspected cases MUST NOT be claimed as unseen. A reused holdout MUST be labeled retrospective and cannot substantiate an unseen-data claim.

#### Scenario: Developer revises the agent prompt
- **WHEN** a prompt or policy is tuned using development results
- **THEN** held-out outputs remain excluded until the candidate configuration is frozen

#### Scenario: All available reels were previously inspected
- **WHEN** no genuinely unseen examples remain in the saved dataset
- **THEN** the report labels its reserved subset retrospective and states that unseen generalization is unverified

### Requirement: Paired comparable execution
Each comparison SHALL freeze code version, prompts, models, profiles, scope, local speech settings, frame backend/version/policy, and input identities. Both paths MUST use the same authorized inputs and explicit evidence scope. Collection-inclusive and retained-evidence-only timings MUST be distinguished, and cache state MUST be recorded.

#### Scenario: Baseline and agent use different visual scope
- **WHEN** one candidate includes frames and the other does not
- **THEN** the report marks the comparison confounded and does not attribute the outcome solely to orchestration

#### Scenario: Historical baseline cannot be reproduced
- **WHEN** an earlier output used unknown settings or different inputs
- **THEN** it remains historical evidence and is not presented as a matched baseline

### Requirement: Separate backend and orchestration effects
Framing and orchestration comparisons SHALL identify the variable being changed. A framing comparison MUST hold orchestration and text/interpretation settings fixed. An orchestration comparison MUST use the same frame backend and policy, or label its backend difference confounded. Evaluation-only configuration MUST NOT change production deterministic defaults.

#### Scenario: New agent uses a different sampler
- **WHEN** an agent result uses the new backend and its baseline uses the legacy sampler
- **THEN** the report labels the backend difference and does not attribute quality changes solely to agent orchestration

#### Scenario: Matched-backend orchestration is evaluated
- **WHEN** evaluation explicitly selects the same backend/version/policy for both orchestration paths
- **THEN** production deterministic commands remain unchanged and actual visual coverage differences are still disclosed

### Requirement: Frame coverage assessment
A framing comparison SHALL inspect coverage of expected visual names/details, boundary anchors, actual timestamp alignment, duplicate reduction, and brief overlays. Frame counts and JSON validity MUST NOT establish semantic improvement. Cap failures, missing anchors, unreadable frames, and incomplete operations MUST remain in the report.

#### Scenario: Scene selection produces fewer frames
- **WHEN** a scene-based result contains fewer frames than interval sampling
- **THEN** the report checks expected visual details and boundary coverage rather than declaring it more efficient at equal quality

#### Scenario: A changing text overlay has no scene cut
- **WHEN** expected text changes inside a visually similar scene
- **THEN** assessment records whether the change was captured and discloses any miss without claiming perceptual grouping proves coverage

### Requirement: Grounded quality assessment
The evaluation SHALL score supported recommendation recall, false positives, unsupported details, duplicates, name/detail association, citation validity, uncertainty, source attribution, and Hebrew readability against frozen expectations. Structural validation MUST NOT be presented as proof of semantic correctness.

#### Scenario: Both outputs are schema-valid
- **WHEN** a paired case yields valid structured results from both paths
- **THEN** each result is still assessed for missed recommendations and unsupported or misassociated claims

#### Scenario: Expected recommendation is visual-only
- **WHEN** a text-supported run cannot recover a recommendation available only in pixels
- **THEN** the report distinguishes declared scope loss from unsupported hallucination or a missed text-supported recommendation

### Requirement: Complete operating measurements
The evaluation SHALL retain per-case success/failure, stage and end-to-end timings, tool selections and cache hits, controller and interpreter calls, and available token/usage metrics separately and in total. Missing metrics MUST be unavailable rather than zero. Unverified provider usage units MUST NOT be labeled currency.

#### Scenario: Agent uses an extra controller session
- **WHEN** the agent and baseline both invoke interpretation
- **THEN** the agent totals additionally include orchestration usage and runtime rather than reporting only the shared interpreter

#### Scenario: One paired run fails
- **WHEN** either path fails or exhausts a budget
- **THEN** the failed case remains in the report and success-rate denominator with its stage and retained artifact location

### Requirement: Deliberate bounded live evaluation
Live evaluation SHALL require an explicit invocation with a visible model-call ceiling and remote-data disclosure. Preparing datasets or running deterministic tests MUST NOT trigger provider calls. No new billing provider, credential workflow, or automatic full-dataset tuning loop SHALL be introduced.

#### Scenario: Evaluation is prepared offline
- **WHEN** dataset verification, split creation, or synthetic tests run without live opt-in
- **THEN** no model or acquisition service is contacted

#### Scenario: Separate URL smoke cases are available
- **WHEN** newly authorized URL/download experiments provide additional media and frame artifacts
- **THEN** their outcomes remain separate from the frozen twelve-case comparison and holdout
- **AND** anonymous acquisition success does not establish authenticated access, sustained reliability, or paid-provider redundancy

#### Scenario: Call ceiling would be exceeded
- **WHEN** another controller or interpreter call would exceed the approved batch ceiling
- **THEN** no such call starts and the remaining cases are recorded as not run

### Requirement: No automatic promotion
Evaluation SHALL produce a comparison report, not replace the deterministic default. Changing the default or removing the baseline MUST require a separate user decision informed by semantic quality, reliability, latency, usage, and holdout limitations.

#### Scenario: Agent improves development scores
- **WHEN** development results favor the agent
- **THEN** existing defaults remain unchanged and the report does not claim promotion or unseen-data success
